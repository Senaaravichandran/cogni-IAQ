"""CognIAQ virtual hardware node: a software-in-the-loop ESP32 twin.

Runs as its own process and behaves like the physical node on a USB cable:

  classroom physics (cogniaq.room)  ->  sensor models + wire protocols (cogniaq.sensors)
  -> firmware twin (same pipeline as firmware/cogniaq_esp32.ino: validate, normalise,
     10x5 FIFO, LIF-SNN, rule check, fusion, hysteresis, LED / buzzer / relays / OLED)
  -> line protocol on a TCP "serial port" (default 127.0.0.1:7373, 115200-baud framing)

Lines starting with '{' are JSON frames (tel / hw / env), everything else is the
human-readable ESP-IDF style log that a serial monitor would show.  Commands come
back as JSON lines ({"cmd": "relay", ...}).

Usage:  python simulator/virtual_node.py [--port 7373] [--speed 10]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import random
import sys
import time
from collections import deque

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from cogniaq import __version__ as FW_VERSION  # noqa: E402
from cogniaq.config import PARAMS, PLAUSIBLE, DEFAULT_RULES, RISK_LABELS, WINDOW, DEVICE_ID, normalise  # noqa: E402
from cogniaq.room import Classroom  # noqa: E402
from cogniaq import environments as envs  # noqa: E402
from cogniaq.sensors import SensorSuite  # noqa: E402
from cogniaq.snn import SNN  # noqa: E402
from cogniaq import rules as rulemod  # noqa: E402
from cogniaq.decision import fuse, AlertLevel, dominant  # noqa: E402
from oled import Framebuffer, render_status  # noqa: E402

SAMPLE_INTERVAL = 2.0
CLOCK_START = 9 * 3600 + 40 * 60       # 09:40 first period

PINS = {
    "mhz19": {"bus": "UART2", "tx": 17, "rx": 16, "baud": 9600},
    "sds011": {"bus": "UART1", "tx": 4, "rx": 5, "baud": 9600},
    "dht22": {"bus": "1-Wire", "pin": 15},
    "mq135": {"bus": "ADC1_CH6", "pin": 34},
    "oled": {"bus": "I2C", "sda": 21, "scl": 22, "addr": "0x3C"},
    "led": 25, "buzzer": 26, "fan": 27, "purifier": 14,
}

SCENARIOS = {
    "fresh":     {"label": "Fresh start, lecture",      "state": dict(co2=640, pm25=20, temp=25.6, rh=53, tvoc=100), "outdoor": dict(temp=25.5, rh=55, pm25=24),
                  "inputs": dict(occupants=36, window=0.0, door=0.0, activity="lecture", ac=False)},
    "packed":    {"label": "Packed lecture, room sealed", "state": dict(co2=980, pm25=26, temp=26.2, rh=56, tvoc=180), "outdoor": dict(temp=25.5, rh=55, pm25=24),
                  "inputs": dict(occupants=60, window=0.0, door=0.0, activity="lecture", ac=False)},
    "chalk":     {"label": "Board dusting episode", "event": "chalk"},
    "cleaning":  {"label": "Cleaning chemicals used", "event": "cleaning"},
    "hot":       {"label": "Hot humid afternoon", "outdoor": dict(temp=34.5, rh=72, pm25=52),
                  "inputs": dict(ac=False, occupants=48, activity="lecture")},
    "break":     {"label": "Break, students leave", "inputs": dict(occupants=4, door=1.0, activity="break")},
    "exam":      {"label": "Exam hall, 45 candidates", "inputs": dict(occupants=45, window=0.0, door=0.0, activity="exam")},
}


class FirmwareTwin:
    def __init__(self, speed: float):
        self.room = Classroom(seed=11)
        self.sensors = SensorSuite(seed=5)
        self.snn = SNN.load()
        self.speed = speed
        self.seq = 0
        self.boot_wall = time.time()
        self.buffer: deque = deque(maxlen=WINDOW)
        self.raw_buffer: deque = deque(maxlen=WINDOW)
        self.alert = AlertLevel()
        self.rules = json.loads(json.dumps(DEFAULT_RULES))
        self.alert_on_moderate = True
        self.buzzer_on_high = True
        self.muted = False
        self.relays = {"fan": False, "purifier": False}
        self.engine = "SNN"
        self.note = ""
        self.fb = Framebuffer()
        self.rejects = 0
        self.last = None
        self.clock_base = CLOCK_START
        self.environment = None         # id of the recorded day being replayed
        self.weather = None
        self.apply_scenario("fresh")

    # ------------------------------------------------------------------ control
    def apply_scenario(self, name: str):
        sc = SCENARIOS.get(name)
        if not sc:
            return
        if self.environment and "outdoor" in sc:      # these scenarios bring their own weather
            self.leave_environment()
        for k, v in sc.get("state", {}).items():
            setattr(self.room.state, k, float(v))
        for k, v in sc.get("inputs", {}).items():
            setattr(self.room.inputs, k, v)
        for k, v in sc.get("outdoor", {}).items():
            setattr(self.room.outdoor, k, float(v))
        if "event" in sc:
            self.room.add_event(sc["event"])
        if "state" in sc:
            self.sensors.lag = None

    def enter_environment(self, name: str, minute: float, keep_inputs: bool = False):
        i = self.room.inputs
        keep = {k: getattr(i, k) for k in ("occupants", "activity", "window", "door", "ac", "heater")} if keep_inputs else None
        if not keep_inputs:
            self.relays = {"fan": False, "purifier": False}
        i.fan, i.purifier = self.relays["fan"], self.relays["purifier"]
        self.environment = name
        self.clock_base = minute * 60.0 - self.room.t
        self.weather = envs.enter(self.room, name, minute, keep)
        self.sensors.lag = None

    def leave_environment(self):
        self.environment = self.weather = None
        self.clock_base = CLOCK_START
        envs.leave(self.room)
        self.sensors.lag = None

    def minute(self) -> float:
        return (self.clock_base + self.room.t) / 60.0 % 1440

    def ms(self) -> int:
        return int((time.time() - self.boot_wall) * 1000)

    # ------------------------------------------------------------------ loop
    def sample(self):
        dt_room = SAMPLE_INTERVAL * self.speed
        self.room.inputs.fan = self.relays["fan"]
        self.room.inputs.purifier = self.relays["purifier"]
        if self.environment:
            self.weather = envs.set_outdoor(self.room, self.environment, self.minute())
        self.room.step(dt_room)
        true = {p: getattr(self.room.state, p) for p in PARAMS}
        r = self.sensors.read(true, dt_room)
        self.seq += 1

        # preprocessing: plausibility check
        bad = [p for p in PARAMS if not (PLAUSIBLE[p][0] <= r[p] <= PLAUSIBLE[p][1])]
        if bad:
            self.rejects += 1
            return {"rejected": bad, "r": r}
        x = [normalise(p, r[p]) for p in PARAMS]
        self.buffer.append(x)
        self.raw_buffer.append([r[p] for p in PARAMS])

        snn_res, t_snn = None, 0.0
        rule = rulemod.assess(r, self.rules)
        if len(self.buffer) == WINDOW:
            snn_res = self.snn.infer(list(self.buffer), seq=self.seq)
            dense = 5 * 32 * WINDOW if self.snn.encoding == "direct" else 0
            sparse = snn_res.synops - dense
            t_snn = (dense * 96 + sparse * 58 + 2600) / 240.0      # est. cycles @240 MHz soft-double
            fused, src = fuse(snn_res.cls, rule["cls"])
        else:
            fused, src = rule["cls"], "RULES"
        level = self.alert.update(fused) if len(self.buffer) == WINDOW else 0
        led = level >= 2 or (level == 1 and self.alert_on_moderate)
        buzzer = level >= 2 and self.buzzer_on_high and not self.muted
        self.last = dict(r=r, x=x, snn=snn_res, rule=rule, fused=fused, src=src, level=level,
                         led=led, buzzer=buzzer, t_snn=t_snn, dt_room=dt_room, true=true)
        return self.last

    def clock(self) -> str:
        t = int(self.clock_base + self.room.t) % 86400
        return f"{t // 3600:02d}:{t % 3600 // 60:02d}"

    def oled(self) -> str:
        L = self.last
        if not L:
            return self.fb.b64()
        level = RISK_LABELS[L["level"]]
        alert = ""
        if L["level"] >= 1 and len(self.buffer) == WINDOW:
            dom = dominant(L["r"])
            msg = {"co2": "VENTILATE ROOM", "pm25": "CHECK DUST SOURCE", "tvoc": "CHECK VOC SOURCE",
                   "temp": "REDUCE HEAT", "rh": "CHECK HUMIDITY"}
            alert = ("! " + msg.get(dom[0], "CHECK ROOM")) if dom else "! CHECK ROOM"
        if self.note:
            alert = self.note[:19]
        render_status(self.fb, room="R204", engine=self.engine, level=level,
                      counts=L["snn"].counts if L["snn"] else [0, 0, 0], buf=len(self.buffer),
                      r=L["r"], alert_text=alert, wifi=True, clock=self.clock(),
                      blink=(self.seq % 2 == 0), relays=self.relays)
        return self.fb.b64()


class Node:
    def __init__(self, port: int, speed: float, auto_exit: bool = False):
        self.port = port
        self.auto_exit = auto_exit          # stop when the gateway has gone away
        self.fw = FirmwareTwin(speed)
        self.clients: set = set()
        self.log_tail: deque = deque(maxlen=400)
        self.paused = False

    # ------------------------------------------------------------------ output
    def ts(self) -> str:
        return f"{self.fw.ms():>7d}"

    async def send(self, line: str):
        self.log_tail.append(line)
        dead = []
        for w in self.clients:
            try:
                w.write((line + "\n").encode("utf-8"))
                await w.drain()
            except (ConnectionError, OSError):
                dead.append(w)
        for w in dead:
            self.clients.discard(w)

    async def log(self, level: str, tag: str, msg: str):
        await self.send(f"{level} ({self.ts()}) {tag}: {msg}")

    async def frame(self, obj: dict):
        line = json.dumps(obj, separators=(",", ":"))
        dead = []
        for w in self.clients:
            try:
                w.write((line + "\n").encode("utf-8"))
                await w.drain()
            except (ConnectionError, OSError):
                dead.append(w)
        for w in dead:
            self.clients.discard(w)

    # ------------------------------------------------------------------ boot
    async def boot(self):
        fw = self.fw
        fw.boot_wall = time.time()
        rom = ["ets Jul 29 2019 12:21:46", "",
               "rst:0x1 (POWERON_RESET),boot:0x13 (SPI_FAST_FLASH_BOOT)",
               "configsip: 0, SPIWP:0xee",
               "clk_drv:0x00,q_drv:0x00,d_drv:0x00,cs0_drv:0x00,hd_drv:0x00,wp_drv:0x00",
               "mode:DIO, clock div:1", "load:0x3fff0030,len:1184", "load:0x40078000,len:13232",
               "load:0x40080400,len:3028", "entry 0x400805e4"]
        for ln in rom:
            await self.send(ln)
            await asyncio.sleep(0.03)
        m = fw.snn.meta
        steps = [
            ("I", "cpu", "ESP32-D0WD-V3 rev3.1 @ 240 MHz, 2 cores, 4 MB flash, 320 KB SRAM"),
            ("I", "cogniaq", f"CognIAQ node firmware v{FW_VERSION} ({DEVICE_ID})"),
            ("I", "i2c", "SDA=GPIO21 SCL=GPIO22 400 kHz, scanning... found 0x3C"),
            ("I", "oled", "SSD1306 128x64 initialised"),
            ("I", "mhz19b", "UART2 9600 8N1 (TX=17 RX=16), ABC off, range 5000 ppm, fw 0430"),
            ("I", "sds011", "UART1 9600 8N1 (TX=4 RX=5), query mode, id A1B2, fw 18-11-16"),
            ("I", "dht22", "single-wire on GPIO15, first read OK"),
            ("I", "mq135", "ADC1_CH6 (GPIO34) 12-bit 11 dB, R0 = 20.0 kOhm (clean-air cal.)"),
            ("I", "snn", f"model {m.get('model_id', '?')} loaded: LIF 5-32-16-3, beta={fw.snn.beta}, "
                         f"Vth={fw.snn.vth}, T={WINDOW}, encoding={fw.snn.encoding}, 720 weights (2880 B)"),
            ("I", "gpio", "LED=25 BUZZER=26(LEDC 2.7 kHz) RELAY_FAN=27 RELAY_PURIFIER=14"),
            ("I", "wifi", "STA connected SSID=virtual-ap ch 6 RSSI -58 dBm ip 10.0.4.37"),
            ("I", "link", "telemetry over USB-CDC 115200 (gateway mode), MQTT idle"),
            ("I", "cogniaq", f"sampling every {SAMPLE_INTERVAL:.0f} s, window {WINDOW}x5, warming up buffer"),
        ]
        for lv, tag, msg in steps:
            await self.log(lv, tag, msg)
            await asyncio.sleep(0.05)
        await self.frame({"t": "boot", "dev": DEVICE_ID, "fw": FW_VERSION, "model": m.get("model_id"),
                          "encoding": fw.snn.encoding, "pins": PINS, "interval": SAMPLE_INTERVAL})

    # ------------------------------------------------------------------ main loop
    async def run_loop(self):
        await self.boot()
        next_t = time.monotonic()
        while True:
            next_t += SAMPLE_INTERVAL
            if not self.paused:
                await self.tick()
            await asyncio.sleep(max(0.0, next_t - time.monotonic()))

    async def env_frame(self):
        fw = self.fw
        room = fw.room.snapshot()
        await self.frame({"t": "env", "seq": fw.seq, "speed": fw.speed, "clock": fw.clock(),
                          "true": {k: round(v, 2) for k, v in room["state"].items()},
                          "inputs": room["inputs"], "outdoor": room["outdoor"], "ach": room["ach"],
                          "events": room["events"],
                          "environment": ({"id": fw.environment, "name": envs.ENVIRONMENTS[fw.environment]["name"],
                                           "minute": round(fw.minute(), 1), **fw.weather} if fw.environment else None),
                          "rh_out_indoors": round(fw.room.outdoor_rh_indoors(fw.room.state.temp), 1),
                          "scenarios": {k: v["label"] for k, v in SCENARIOS.items()}})

    async def tick(self):
        fw = self.fw
        t0 = time.perf_counter()
        L = fw.sample()
        if "rejected" in L:
            await self.log("W", "pre", f"sample {fw.seq} rejected, implausible {','.join(L['rejected'])}")
            return
        r = L["r"]
        snn = L["snn"]
        loop_us = int((time.perf_counter() - t0) * 1e6)
        tel = {"t": "tel", "dev": DEVICE_ID, "fw": FW_VERSION, "seq": fw.seq, "ms": fw.ms(),
               "room_t": round(fw.room.t, 1), "dt_room": L["dt_room"], "clock": fw.clock(),
               "r": r, "x": L["x"], "buf": len(fw.buffer),
               "snn": ({"cls": snn.cls, "counts": snn.counts, "us": int(L["t_snn"])} if snn else None),
               "rule": {"cls": L["rule"]["cls"], "flags": L["rule"]["flagged"]},
               "fused": L["fused"], "src": L["src"], "level": L["level"],
               "out": {"led": int(L["led"]), "buzzer": int(L["buzzer"]), "fan": int(fw.relays["fan"]),
                       "purifier": int(fw.relays["purifier"])},
               "muted": int(fw.muted), "engine": fw.engine,
               "rssi": -58 + int(3 * math.sin(fw.seq / 7.0)) + random.randint(-1, 1),
               "heap": 231_400 - (fw.seq % 9) * 112 - random.randint(0, 64)}
        await self.frame(tel)
        s = fw.sensors
        adc = s.raw["mq135_adc"]
        hw = {"t": "hw", "seq": fw.seq,
              "bus": {"mhz19_tx": "FF 01 86 00 00 00 00 00 79", "mhz19_rx": s.frames["mhz19"],
                      "sds011": s.frames["sds011"], "dht22": s.frames["dht22"],
                      "i2c": f"3C 00 21 00 7F 22 00 07 40 + 1024 B"},
              "adc": {"gpio34": adc, "mv": int(adc * 3300 / 4095)},
              "pm10": s.raw["pm10"],
              "oled": fw.oled(), "loop_us": loop_us, "snn_us": int(L["t_snn"]),
              "pins": {"25": int(L["led"]), "26": int(L["buzzer"]), "27": int(fw.relays["fan"]),
                       "14": int(fw.relays["purifier"]), "15": 1, "16": 1, "17": 1, "4": 1, "5": 1,
                       "21": 1, "22": 1, "34": adc}}
        await self.frame(hw)
        await self.env_frame()
        # human-readable serial log, like the real firmware prints
        await self.log("I", "sense", f"#{fw.seq} CO2={r['co2']:.0f}ppm PM2.5={r['pm25']:.1f} "
                                     f"T={r['temp']:.1f}C RH={r['rh']:.1f}% TVOC={r['tvoc']:.0f}ppb (adc {adc})")
        if snn:
            await self.log("I", "snn", f"window #{fw.seq} -> {snn.label:<8} spikes L/M/H="
                                       f"{snn.counts[0]}/{snn.counts[1]}/{snn.counts[2]}  "
                                       f"rules={RISK_LABELS[L['rule']['cls']]} fused={RISK_LABELS[L['fused']]}  "
                                       f"~{int(L['t_snn'])} us")
        else:
            await self.log("I", "buf", f"buffer {len(fw.buffer)}/{WINDOW}")
        if L["led"] or L["buzzer"]:
            await self.log("W", "alert", f"level={RISK_LABELS[L['level']]} LED={'ON' if L['led'] else 'off'} "
                                         f"BUZZER={'ON' if L['buzzer'] else ('muted' if fw.muted else 'off')}")

    # ------------------------------------------------------------------ commands
    async def handle_cmd(self, c: dict):
        fw = self.fw
        cmd = c.get("cmd")
        if cmd == "relay" and c.get("ch") in fw.relays:
            fw.relays[c["ch"]] = bool(c.get("on"))
            await self.log("I", "relay", f"{c['ch']} -> {'ON' if fw.relays[c['ch']] else 'OFF'} "
                                         f"(GPIO{PINS[c['ch']]})")
        elif cmd == "mute":
            fw.muted = bool(c.get("on", True))
            await self.log("I", "alert", f"buzzer {'muted' if fw.muted else 'unmuted'}")
        elif cmd == "cfg":
            if "rules" in c:
                fw.rules = c["rules"]
            fw.alert_on_moderate = bool(c.get("alert_on_moderate", fw.alert_on_moderate))
            fw.buzzer_on_high = bool(c.get("buzzer_on_high", fw.buzzer_on_high))
            await self.log("I", "cfg", "configuration updated from gateway")
        elif cmd == "engine":
            fw.engine = "AGT" if c.get("name") == "agent" else "SNN"
            await self.log("I", "cfg", f"decision engine tag -> {fw.engine}")
        elif cmd == "note":
            fw.note = str(c.get("text", ""))[:19].upper()
        elif cmd == "reboot":
            fw.buffer.clear(); fw.raw_buffer.clear(); fw.seq = 0; fw.alert = AlertLevel()
            await self.boot()
        elif cmd == "ping":
            await self.frame({"t": "pong", "ms": fw.ms()})
        elif cmd == "env":
            await self.handle_env(c)

    async def handle_env(self, c: dict):
        fw, room = self.fw, self.fw.room
        changes = []
        if "scenario" in c:
            fw.apply_scenario(c["scenario"])
            changes.append(f"scenario={c['scenario']}")
        if "environment" in c:
            name = c["environment"]
            if name in envs.ENVIRONMENTS:
                hour = float(c.get("hour", envs.ENVIRONMENTS[name]["start"]))
                fw.enter_environment(name, hour * 60.0)
                changes.append(f"recorded day={name} from {fw.clock()}")
            elif fw.environment:
                fw.leave_environment()
                fw.apply_scenario("fresh")
                changes.append("recorded day off")
        elif "hour" in c and fw.environment:
            fw.enter_environment(fw.environment, float(c["hour"]) * 60.0, keep_inputs=True)
            changes.append(f"recorded time={fw.clock()}")
        for k in ("occupants", "window", "door", "ac", "heater", "activity"):
            if k in c:
                v = c[k]
                if k == "occupants":
                    v = int(v)
                elif k in ("window", "door"):
                    v = float(v)
                elif k in ("ac", "heater"):
                    v = bool(v)
                setattr(room.inputs, k, v)
                changes.append(f"{k}={v}")
        if "outdoor_pm" in c and not fw.environment:
            room.outdoor.pm25 = float(c["outdoor_pm"]); changes.append(f"outdoor_pm={c['outdoor_pm']}")
        if "event" in c:
            room.add_event(c["event"]); changes.append(f"event={c['event']}")
        if "speed" in c:
            fw.speed = max(1.0, min(120.0, float(c["speed"]))); changes.append(f"speed={fw.speed:g}x")
        if "pause" in c:
            self.paused = bool(c["pause"]); changes.append("paused" if self.paused else "resumed")
        if changes:
            await self.send(f"# [sim] environment: {', '.join(changes)}")
            await self.env_frame()      # the gateway needs the new outdoor air before the next reading

    # ------------------------------------------------------------------ server
    async def on_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        self.clients.add(writer)
        peer = writer.get_extra_info("peername")
        try:
            for line in list(self.log_tail)[-120:]:
                writer.write((line + "\n").encode("utf-8"))
            writer.write((json.dumps({"t": "boot", "dev": DEVICE_ID, "fw": FW_VERSION,
                                      "model": self.fw.snn.meta.get("model_id"),
                                      "encoding": self.fw.snn.encoding, "pins": PINS,
                                      "interval": SAMPLE_INTERVAL, "replay": True}) + "\n").encode())
            await writer.drain()
            await self.send(f"# [sim] serial monitor attached from {peer[0]}:{peer[1]}")
            while True:
                raw = await reader.readline()
                if not raw:
                    break
                try:
                    c = json.loads(raw.decode("utf-8").strip())
                except (ValueError, UnicodeDecodeError):
                    continue
                await self.handle_cmd(c)
        except (ConnectionError, OSError):
            pass
        finally:
            self.clients.discard(writer)
            try:
                writer.close()
            except Exception:
                pass

    # ------------------------------------------------------------------ in-process use (browser build)
    def attach(self, on_line):
        """Deliver every output line to `on_line(str)` instead of a TCP client."""
        class Port:
            def write(self, data: bytes):
                for line in data.decode("utf-8").splitlines():
                    on_line(line)

            async def drain(self):
                pass

        port = Port()
        self.clients.add(port)
        return port

    async def watchdog(self):
        idle = 0
        while True:
            await asyncio.sleep(1)
            idle = 0 if self.clients else idle + 1
            if idle >= 20:
                os._exit(0)

    async def main(self):
        server = await asyncio.start_server(self.on_client, "127.0.0.1", self.port)
        print(f"[virtual-node] ESP32 twin listening on socket://127.0.0.1:{self.port}", flush=True)
        async with server:
            jobs = [server.serve_forever(), self.run_loop()]
            if self.auto_exit:
                jobs.append(self.watchdog())
            await asyncio.gather(*jobs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=7373)
    ap.add_argument("--speed", type=float, default=10.0)
    ap.add_argument("--auto-exit", action="store_true", help="exit after 20 s without a client")
    a = ap.parse_args()
    try:
        asyncio.run(Node(a.port, a.speed, a.auto_exit).main())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
