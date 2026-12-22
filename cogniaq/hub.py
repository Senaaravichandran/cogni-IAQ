"""CognIAQ hub: everything between a stream of device lines and the console.

    device lines -> validate -> mirror 10x5 buffer -> SNN mirror + parity check -> rules
                 -> engine (SNN closed loop | autonomous agent) -> store -> push to consoles

Only the standard library is used, so the same file runs in two places:
  backend/server.py   on a PC, with FastAPI, SQLite and the TCP / MQTT / USB links
  web/browser.py      inside a browser tab (Pyodide), with the virtual node in-process
"""

from __future__ import annotations

import asyncio
import csv
import io
import json
import os
import time
from collections import deque

from . import __version__
from .config import (PARAMS, PARAM_META, PLAUSIBLE, DEFAULT_SETTINGS, RISK_LABELS, WINDOW,
                     NORM_MIN, NORM_MAX, ROOM_NAME, DEVICE_ID, normalise)
from .snn import SNN
from . import rules as rulemod
from .decision import fuse, AlertLevel, recommendations, dominant
from .closed_loop import ClosedLoop, STAGES
from .agent import AutonomousAgent
from .labeling import contributions, CURVES, WEIGHTS
from . import environments as envs

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CARD_PATH = os.path.join(ROOT, "model", "artifacts", "model_card.json")
TEAM_PATH = os.path.join(ROOT, "data", "team.json")

ACTIONS = {
    "open_windows": ("Opened windows", {"cmd": "env", "window": 1.0}),
    "open_door": ("Opened the door", {"cmd": "env", "door": 1.0}),
    "fan_on": ("Switched on exhaust fan", {"cmd": "relay", "ch": "fan", "on": True}),
    "purifier_on": ("Switched on air purifier", {"cmd": "relay", "ch": "purifier", "on": True}),
    "pause_activity": ("Paused dusty activity", None),
    "close_windows": ("Closed windows and door", {"cmd": "env", "window": 0.0, "door": 0.0}),
    "heater_on": ("Switched on the heater", {"cmd": "env", "heater": True}),
    "ac_on": ("Switched on AC", {"cmd": "env", "ac": True}),
}


SOURCES = {"virtual": "Virtual ESP32", "mqtt": "Wokwi / MQTT", "serial": "USB serial"}


def check_settings(s: dict) -> str | None:
    """Return a message when a setting is unusable, else None."""
    if s["engine"] not in ("snn", "agent"):
        return "engine must be snn or agent"
    if s["source"] not in ("virtual", "mqtt", "serial"):
        return "unknown device source"
    limits = {"verify_min": (1, 60), "action_timeout_min": (1, 120), "escalate_after": (1, 6),
              "agent_horizon_min": (5, 60), "agent_energy_weight": (0, 2), "sim_speed": (1, 120)}
    for k, (lo, hi) in limits.items():
        if isinstance(s[k], bool) or not isinstance(s[k], (int, float)) or not lo <= s[k] <= hi:
            return f"{k} must be between {lo} and {hi}"
    for p, r in s["rules"].items():
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in r.values()):
            return f"{p} limits must be numbers"
        if not r["moderate"] < r["high"]:
            return f"{p}: the moderate limit must be below the high limit"
    return None


class BaseLink:
    kind = "base"

    def __init__(self, hub: "Hub"):
        self.hub = hub
        self.status = "idle"
        self.detail = ""
        self.rx_lines = 0
        self.tx_cmds = 0
        self.last_rx = 0.0

    async def start(self): ...
    async def stop(self): ...
    async def send(self, obj: dict): ...

    def info(self) -> dict:
        return {"kind": self.kind, "status": self.status, "detail": self.detail, "rx": self.rx_lines,
                "tx": self.tx_cmds, "last_rx": self.last_rx}


class Hub:
    """Decision pipeline and API, independent of how readings arrive or who is watching.

    store      object with add_reading/add_event/readings/events/stats/flush
    make_link  callable(hub) -> BaseLink for the current settings["source"]
    saved      previously saved settings (dict); `save` is called with every change
    """

    def __init__(self, store, make_link, saved: dict | None = None, save=lambda s: None):
        self.settings = self._merge_settings(saved or {})
        self.save = save
        self._link_factory = make_link
        self.store = store
        self.snn = SNN.load()
        self.card = json.load(open(CARD_PATH, encoding="utf-8")) if os.path.exists(CARD_PATH) else {}
        if os.path.exists(TEAM_PATH):      # optional {"Team": "...", "Institution": "..."} for the About page
            self.card["team"] = json.load(open(TEAM_PATH, encoding="utf-8"))
        self.clients: set = set()
        self.link: BaseLink | None = None
        self.loop: asyncio.AbstractEventLoop | None = None
        self.serial = deque(maxlen=700)
        self.events = deque(maxlen=200)
        self.history = deque(maxlen=1200)
        self.buf = deque(maxlen=WINDOW)
        self.raw = deque(maxlen=WINDOW)
        self.last_seq = None
        self.device = {}
        self.tel = None
        self.hw = None
        self.env = None
        self.outdoor = None          # set while a recorded environment is replayed
        self.tick = None
        self.parity = {"checked": 0, "match": 0, "last": None}
        self.alert = AlertLevel()
        self.loop_engine = ClosedLoop(self.emit)
        self.agent = AutonomousAgent(self.send_cmd_soon, self.emit, self._agent_action)
        self._configure_engines()
        self.started = time.time()
        for e in reversed(self.store.events(80)):
            self.events.append(e)

    # ------------------------------------------------------------- settings
    @staticmethod
    def _merge_settings(saved: dict) -> dict:
        s = json.loads(json.dumps(DEFAULT_SETTINGS))
        merged = dict(s, **{k: v for k, v in saved.items() if k in s})
        try:
            return s if check_settings(merged) else merged
        except (KeyError, TypeError, AttributeError):      # damaged settings file
            return s

    def _configure_engines(self):
        s = self.settings
        self.loop_engine.configure(float(s["verify_min"]), int(s["escalate_after"]),
                                   1 if s["alert_on_moderate"] else 2, float(s["action_timeout_min"]))
        self.agent.configure(s["agent_autonomy"], int(s["agent_horizon_min"]), float(s["agent_energy_weight"]))

    # ------------------------------------------------------------- links
    async def start_link(self):
        if self.link:
            await self.link.stop()
        self.buf.clear(); self.raw.clear(); self.last_seq = None
        self.env = None
        self._outdoor(None)
        self.link = self._link_factory(self)
        await self.link.start()
        await asyncio.sleep(0.1)

    # ------------------------------------------------------------- outbound
    def send_cmd_soon(self, obj: dict):
        if self.loop and self.link:
            self.loop.create_task(self.link.send(obj))

    def sync_device(self):
        """Push gateway settings to a node that has just booted or (re)connected."""
        s = self.settings
        self.send_cmd_soon({"cmd": "cfg", "rules": s["rules"], "alert_on_moderate": s["alert_on_moderate"],
                            "buzzer_on_high": s["buzzer_on_high"]})
        self.send_cmd_soon({"cmd": "engine", "name": s["engine"]})
        if s["source"] == "virtual":
            self.send_cmd_soon({"cmd": "env", "speed": s["sim_speed"]})

    async def send_cmd(self, obj: dict):
        if self.link:
            await self.link.send(obj)

    def emit(self, kind: str, level: int, title: str, detail: str = ""):
        rt = self.tel["room_t"] if self.tel and "room_t" in self.tel else None
        e = {"ts": time.time(), "room_t": rt, "kind": kind, "level": level, "title": title, "detail": detail,
             "engine": self.settings["engine"], "clock": self.tel.get("clock") if self.tel else None}
        self.events.append(e)
        self.store.add_event(e)
        self.broadcast({"type": "event", "event": e})

    def _agent_action(self, action: str, by: str, room_t: float):
        self.loop_engine.record_action(action, by, room_t)
        self.send_cmd_soon({"cmd": "note", "text": "AGT: " + action.upper()[:14]})

    def broadcast(self, msg: dict):
        if not self.clients:
            return
        data = json.dumps(msg, separators=(",", ":"), default=str)
        for ws in list(self.clients):
            asyncio.ensure_future(self._safe_send(ws, data))

    async def _safe_send(self, ws, data):
        try:
            await ws.send_text(data)
        except Exception:
            self.clients.discard(ws)

    # ------------------------------------------------------------- inbound
    def on_line(self, line: str):
        if not line:
            return
        if line.startswith("{"):
            try:
                obj = json.loads(line)
            except ValueError:
                self._serial(line, "log")
                return
            t = obj.get("t")
            if t == "tel":
                self._serial(self._compact(obj), "json")
                self.process_tel(obj)
            elif t == "hw":
                self.hw = obj
                self.broadcast({"type": "hw", "hw": obj})
            elif t == "env":
                self.env = obj
                self._outdoor(obj if obj.get("environment") else None)
                self.broadcast({"type": "env", "env": obj})
            elif t == "boot":
                self.device.update(obj)
                if not obj.get("replay"):
                    self.buf.clear(); self.raw.clear(); self.last_seq = None
                    self.emit("device", 0, "Node booted", f"{obj.get('dev')} firmware v{obj.get('fw')}")
                self.broadcast({"type": "device", "device": self.device})
                self.sync_device()
            return
        self._serial(line, "log")

    def _outdoor(self, env: dict | None):
        """Tell the agent and the recommendations what the air outside is like (None = the usual day)."""
        if env:
            o = env["outdoor"]
            self.outdoor = {"pm25": o["pm25"], "temp": o["temp"], "rh_in": env["rh_out_indoors"]}
            self.agent.outdoor(o["pm25"], o["temp"], env["rh_out_indoors"])
        elif self.outdoor:
            self.outdoor = None
            self.agent.outdoor()

    def _compact(self, tel: dict) -> str:
        r = tel["r"]
        snn = tel.get("snn") or {}
        return (f'{{"t":"tel","seq":{tel.get("seq")},"r":{{"co2":{r["co2"]:.0f},"pm25":{r["pm25"]:.1f},'
                f'"temp":{r["temp"]:.1f},"rh":{r["rh"]:.1f},"tvoc":{r["tvoc"]:.0f}}},'
                f'"snn":{json.dumps(snn.get("counts"))},"lvl":{tel.get("level")}}}')

    def _serial(self, line: str, kind: str):
        item = {"ts": time.time(), "line": line, "kind": kind}
        self.serial.append(item)
        self.broadcast({"type": "serial", "item": item})

    def process_tel(self, tel: dict):
        s = self.settings
        r = {p: float(tel["r"][p]) for p in PARAMS}
        if any(not (PLAUSIBLE[p][0] <= r[p] <= PLAUSIBLE[p][1]) for p in PARAMS):
            self.emit("warning", 1, "Implausible reading discarded", json.dumps(r))
            return
        if "room_t" not in tel:      # physical or Wokwi node: room time is wall-clock time
            lt = time.localtime()
            tel["room_t"] = lt.tm_hour * 3600 + lt.tm_min * 60 + lt.tm_sec - 34800
            tel["clock"] = time.strftime("%H:%M", lt)
        seq = int(tel.get("seq", 0))
        if self.last_seq is not None and seq <= self.last_seq:
            self.buf.clear(); self.raw.clear()
        self.last_seq = seq
        x = tel.get("x") or [normalise(p, r[p]) for p in PARAMS]
        self.buf.append([float(v) for v in x])
        self.raw.append([r[p] for p in PARAMS])
        self.tel = tel
        self.device.update({"dev": tel.get("dev"), "fw": tel.get("fw"), "rssi": tel.get("rssi"),
                            "heap": tel.get("heap"), "ms": tel.get("ms"), "engine_tag": tel.get("engine")})
        full = len(self.buf) == WINDOW
        room_t = float(tel.get("room_t", time.time() - self.started))
        dt_room = float(tel.get("dt_room", 2.0))

        snn_res = None
        if full:
            snn_res = self.snn.infer(list(self.buf), seq)
            dev_snn = tel.get("snn")
            if dev_snn and dev_snn.get("counts") is not None:
                ok = list(dev_snn["counts"]) == list(snn_res.counts) and dev_snn.get("cls") == snn_res.cls
                self.parity["checked"] += 1
                self.parity["match"] += int(ok)
                self.parity["last"] = ok
        rule = rulemod.assess(r, s["rules"])
        slopes = rulemod.trends(list(self.raw), dt_room * (len(self.raw) - 1) / 60.0)

        engine = s["engine"]
        agent_state = None
        if not any((tel.get("out") or {}).get(k) for k in ("fan", "purifier")):
            self.loop_engine.early = [e for e in self.loop_engine.early if e["by"] != "agent"]
        if engine == "agent" and full:
            relays = {"fan": bool(tel.get("out", {}).get("fan")), "purifier": bool(tel.get("out", {}).get("purifier"))}
            agent_state = self.agent.step(r, list(self.raw), slopes, room_t,
                                          snn_res.to_dict(full=False) if snn_res else None, rule, relays)
            decided = agent_state["assessed_cls"]
            fused, src = max(decided, rule["cls"] if rule["cls"] == 2 else 0), "AGENT"
        else:
            fused, src = fuse(snn_res.cls if snn_res else None, rule["cls"])
        level = self.alert.update(fused) if full else 0
        recs = recommendations(r, level, self.outdoor)
        loop_state = self.loop_engine.step(level, r, recs, room_t, full, dt_room)

        rec = {"ts": time.time(), "room_t": room_t, "seq": seq, **r,
               "snn": snn_res.cls if snn_res else None, "rule": rule["cls"], "fused": fused, "level": level,
               "engine": engine, "source": s["source"]}
        self.store.add_reading(rec)
        point = {"ts": rec["ts"], "room_t": room_t, "clock": tel.get("clock"), **{p: r[p] for p in PARAMS},
                 "snn": rec["snn"], "rule": rule["cls"], "level": level}
        self.history.append(point)

        self.tick = {
            "seq": seq, "clock": tel.get("clock"), "room_t": room_t, "dt_room": dt_room, "r": r, "x": x,
            "buf": len(self.buf), "window_raw": list(self.raw), "window_norm": list(self.buf),
            "snn": snn_res.to_dict() if snn_res else None, "device_snn": tel.get("snn"),
            "rule": rule, "fused": fused, "src": src, "level": level, "label": RISK_LABELS[level],
            "recs": recs, "dominant": dominant(r), "contrib": contributions(r), "slopes": slopes,
            "loop": loop_state, "engine": engine, "agent": agent_state if agent_state else None,
            "out": tel.get("out"), "muted": tel.get("muted"), "parity": self.parity, "point": point,
            "device": {k: self.device.get(k) for k in ("dev", "fw", "rssi", "heap", "ms")},
        }
        self.broadcast({"type": "tick", "tick": self.tick, "link": self.link.info() if self.link else None})

    # ------------------------------------------------------------- snapshot
    def snapshot(self) -> dict:
        return {
            "version": __version__, "room": ROOM_NAME, "device_id": DEVICE_ID,
            "settings": self.settings, "device": self.device, "link": self.link.info() if self.link else None,
            "tick": self.tick, "hw": self.hw, "env": self.env, "history": list(self.history)[-600:],
            "events": list(self.events)[-80:], "serial": list(self.serial)[-300:],
            "card": self.card, "params": PARAM_META, "norm": {"min": NORM_MIN, "max": NORM_MAX},
            "stages": STAGES, "agent": self.agent.state(), "loop": self.loop_engine.state(),
            "parity": self.parity, "stats": self.store.stats(),
            "risk_model": {"weights": WEIGHTS, "curves": CURVES}, "uptime": time.time() - self.started,
        }

    # ------------------------------------------------------------- API
    async def dispatch(self, path: str, query: dict | None = None, body: dict | None = None):
        """One entry point for every API call -> (status, JSON-able object or text)."""
        q, b = query or {}, body or {}
        if path == "/api/state":
            return 200, self.snapshot()
        if path == "/api/history":
            return 200, self.store.readings(time.time() - int(q.get("minutes", 60)) * 60, limit=20000)
        if path == "/api/events":
            return 200, self.store.events(300)
        if path == "/api/environments":
            return 200, envs.catalogue()
        if path == "/api/environment_compare":
            try:
                hour = float(q.get("hour", 9))
            except ValueError:
                hour = -1.0
            if q.get("id") not in envs.ENVIRONMENTS or not 0 <= hour < 24:
                return 400, {"ok": False, "error": "unknown environment or hour"}
            return 200, {"ok": True, **envs.compare(q["id"], hour * 60, self.settings["rules"])}
        if path == "/api/model":
            return 200, {"card": self.card, "W1": self.snn.W[0], "W2": self.snn.W[1], "W3": self.snn.W[2],
                         "beta": self.snn.beta, "vth": self.snn.vth, "encoding": self.snn.encoding}
        if path == "/api/export.csv":
            return 200, self.export_csv(int(q.get("minutes", 240)))
        if path == "/api/settings":
            return await self._set_settings(b)
        if path == "/api/action":
            return await self._action(b.get("action"))
        if path == "/api/relay":
            await self.send_cmd({"cmd": "relay", "ch": b.get("ch"), "on": bool(b.get("on"))})
            return 200, {"ok": True}
        if path == "/api/mute":
            await self.send_cmd({"cmd": "mute", "on": bool(b.get("on", True))})
            if self.tick:
                self.loop_engine.acknowledge(self.tick["room_t"])
            return 200, {"ok": True}
        if path == "/api/sim":
            return await self._sim(dict(b))
        if path == "/api/device":
            if b.get("cmd") in ("reboot", "ping"):
                await self.send_cmd({"cmd": b["cmd"]})
            return 200, {"ok": True}
        return 404, {"ok": False, "error": "not found"}

    async def _set_settings(self, body: dict):
        old = json.loads(json.dumps(self.settings))
        new = dict(self.settings, **{k: v for k, v in body.items() if k in self.settings})
        err = check_settings(new)
        if err:
            return 400, {"ok": False, "error": err}
        self.settings.update(new)
        self.save(self.settings)
        self._configure_engines()
        s = self.settings
        if s["engine"] != old["engine"]:
            name = "Autonomous Agent" if s["engine"] == "agent" else "LIF-SNN closed loop"
            self.emit("engine", 0, f"Decision engine: {name}", "switched from Settings")
            await self.send_cmd({"cmd": "engine", "name": s["engine"]})
            await self.send_cmd({"cmd": "note", "text": ""})
            if s["engine"] == "snn":
                for ch in ("fan", "purifier"):
                    if self.agent.act.get(ch):
                        await self.send_cmd({"cmd": "relay", "ch": ch, "on": False})
                        self.agent.act[ch] = False
        if any(s[k] != old[k] for k in ("rules", "alert_on_moderate", "buzzer_on_high")):
            await self.send_cmd({"cmd": "cfg", "rules": s["rules"], "alert_on_moderate": s["alert_on_moderate"],
                                 "buzzer_on_high": s["buzzer_on_high"]})
        if s["sim_speed"] != old["sim_speed"]:
            await self.send_cmd({"cmd": "env", "speed": s["sim_speed"]})
        link_keys = ("source", "virtual_host", "virtual_port", "mqtt_host", "mqtt_port", "mqtt_topic",
                     "serial_port", "serial_baud")
        if any(s[k] != old[k] for k in link_keys):
            self.emit("device", 0, "Device source changed", f"{SOURCES[old['source']]} → {SOURCES[s['source']]}")
            await self.start_link()
        self.broadcast({"type": "settings", "settings": s})
        return 200, {"ok": True, "settings": s}

    async def _action(self, key: str):
        if key not in ACTIONS:
            return 400, {"ok": False, "error": "unknown action"}
        label, cmd = ACTIONS[key]
        virtual = self.settings["source"] == "virtual"
        if cmd and (cmd["cmd"] != "env" or virtual):
            await self.send_cmd(cmd)
        if key == "pause_activity" and virtual:
            await self.send_cmd({"cmd": "env", "activity": "exam"})
        rt = self.tick["room_t"] if self.tick else 0.0
        self.agent.staff_action(key, rt)
        self.loop_engine.record_action(label, "staff", rt)
        return 200, {"ok": True}

    async def _sim(self, b: dict):
        if self.settings["source"] != "virtual":
            return 409, {"ok": False, "error": "environment control only exists for the virtual node"}
        if b.get("environment") not in (None, "off", *envs.ENVIRONMENTS):
            return 400, {"ok": False, "error": "unknown environment"}
        if "hour" in b:
            h = b["hour"]
            if isinstance(h, bool) or not isinstance(h, (int, float)) or not 0 <= h < 24:
                return 400, {"ok": False, "error": "hour must be between 0 and 24"}
        b["cmd"] = "env"
        await self.send_cmd(b)
        if b.get("window") == 0:
            self.agent.window_confirmed = False
        if b.get("environment"):
            e = envs.ENVIRONMENTS.get(b["environment"])
            self.emit("device", 0, f"Environment: {e['name']}" if e else "Environment: usual day",
                      f"recorded in {e['place']}" if e else "recorded day switched off")
        if b.get("environment") or "hour" in b:
            self.agent.room_changed()
            self.loop_engine.room_changed()
        if "scenario" in b:
            label = ((self.env or {}).get("scenarios") or {}).get(b["scenario"], b["scenario"])
            self.emit("device", 0, f"Scenario: {label}", "set in the Hardware Lab")
            if b["scenario"] in ("fresh", "packed"):     # these two jump to a new room state
                self.agent.room_changed()
                self.loop_engine.room_changed()
        if "speed" in b:
            self.settings["sim_speed"] = b["speed"]
            self.save(self.settings)
            self.broadcast({"type": "settings", "settings": self.settings})
        return 200, {"ok": True}

    def export_csv(self, minutes: int) -> str:
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["timestamp", "room_time_s", "co2_ppm", "pm25_ugm3", "temp_c", "rh_pct", "tvoc_ppb",
                    "snn_class", "rule_class", "fused_class", "alert_level", "engine", "source"])
        for r in self.store.readings(time.time() - minutes * 60, limit=100000):
            w.writerow([time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(r["ts"])), r["room_t"], r["co2"], r["pm25"],
                        r["temp"], r["rh"], r["tvoc"], "" if r["snn"] is None else RISK_LABELS[r["snn"]],
                        RISK_LABELS[r["rule"]], RISK_LABELS[r["fused"]], RISK_LABELS[r["level"]], r["engine"], r["source"]])
        return out.getvalue()

    async def heartbeat(self):
        while True:
            await asyncio.sleep(3)
            self.broadcast({"type": "link", "link": self.link.info() if self.link else None, "stats": self.store.stats()})
