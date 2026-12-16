"""CognIAQ local gateway: FastAPI + WebSocket around cogniaq.hub.Hub.

Run:  python backend/server.py        (opens on http://127.0.0.1:8077)
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import threading
import time
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, WebSocket, Request
from fastapi.responses import JSONResponse, PlainTextResponse, FileResponse, Response
from fastapi.staticfiles import StaticFiles

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from cogniaq import __version__  # noqa: E402
from cogniaq.hub import Hub, BaseLink  # noqa: E402
from cogniaq.store import Store  # noqa: E402

DATA = os.path.join(ROOT, "data")
FRONTEND = os.path.join(ROOT, "frontend")
SETTINGS_PATH = os.path.join(DATA, "settings.json")
PORT = int(os.environ.get("COGNIAQ_PORT", "8077"))
NO_WINDOW = 0x08000000 if os.name == "nt" else 0


# =========================================================================== links
class VirtualLink(BaseLink):
    """TCP 'serial port' to the virtual ESP32 node; starts the node if it is not running."""
    kind = "virtual"

    def __init__(self, hub, host, port):
        super().__init__(hub)
        self.host, self.port = host, int(port)
        self.writer = None
        self.task = None
        self.proc = None

    def _spawn(self):
        if self.proc and self.proc.poll() is None:
            return
        log = open(os.path.join(DATA, "virtual_node.log"), "a", encoding="utf-8")
        self.proc = subprocess.Popen(
            [sys.executable, os.path.join(ROOT, "simulator", "virtual_node.py"), "--port", str(self.port),
             "--speed", str(self.hub.settings.get("sim_speed", 10)), "--auto-exit"],
            cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
        self.detail = f"spawned virtual node pid {self.proc.pid}"

    async def start(self):
        self.task = asyncio.create_task(self._run())

    async def _run(self):
        while True:
            try:
                self.status = "connecting"
                try:
                    reader, self.writer = await asyncio.open_connection(self.host, self.port)
                except OSError:
                    self._spawn()
                    await asyncio.sleep(1.2)
                    reader, self.writer = await asyncio.open_connection(self.host, self.port)
                self.status = "online"
                self.detail = f"socket://{self.host}:{self.port} @115200 (virtual ESP32)"
                while True:
                    raw = await reader.readline()
                    if not raw:
                        break
                    self.rx_lines += 1
                    self.last_rx = time.time()
                    self.hub.on_line(raw.decode("utf-8", "replace").rstrip("\r\n"))
            except (ConnectionError, OSError) as e:
                self.detail = f"link error: {e.__class__.__name__}"
            except asyncio.CancelledError:
                break
            self.status = "offline"
            self.writer = None
            await asyncio.sleep(1.5)

    async def send(self, obj):
        if self.writer:
            try:
                self.writer.write((json.dumps(obj) + "\n").encode())
                await self.writer.drain()
                self.tx_cmds += 1
            except (ConnectionError, OSError):
                pass

    async def stop(self):
        if self.task:
            self.task.cancel()
        if self.writer:
            try:
                self.writer.close()
            except Exception:
                pass

    def kill_node(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()


class MQTTLink(BaseLink):
    """Wokwi-simulated or physical ESP32 publishing to an MQTT broker."""
    kind = "mqtt"

    def __init__(self, hub, host, port, topic):
        super().__init__(hub)
        self.host, self.port, self.topic = host, int(port), topic.rstrip("/")
        self.client = None

    async def start(self):
        try:
            import paho.mqtt.client as mqtt
            from paho.mqtt.enums import CallbackAPIVersion
        except ImportError:
            self.status, self.detail = "error", "paho-mqtt not installed"
            return
        loop = asyncio.get_running_loop()
        c = mqtt.Client(CallbackAPIVersion.VERSION2, client_id=f"cogniaq-gw-{os.getpid()}")

        def on_connect(cl, userdata, flags, reason_code, properties):
            if reason_code == 0:
                cl.subscribe(self.topic + "/#")
                self.status = "online"
                self.detail = f"mqtt://{self.host}:{self.port}  sub {self.topic}/#"
            else:
                self.status, self.detail = "error", f"broker refused: {reason_code}"

        def on_disconnect(cl, userdata, flags, reason_code, properties):
            self.status = "connecting"

        def on_message(cl, userdata, msg):
            sub = msg.topic[len(self.topic):].lstrip("/")
            if sub == "cmd":
                return
            self.rx_lines += 1
            self.last_rx = time.time()
            text = msg.payload.decode("utf-8", "replace")
            for line in text.splitlines():
                loop.call_soon_threadsafe(self.hub.on_line, line)

        c.on_connect, c.on_disconnect, c.on_message = on_connect, on_disconnect, on_message
        self.client = c
        self.status, self.detail = "connecting", f"mqtt://{self.host}:{self.port}"
        try:
            c.connect_async(self.host, self.port, keepalive=30)
            c.loop_start()
        except Exception as e:  # noqa: BLE001
            self.status, self.detail = "error", str(e)

    async def send(self, obj):
        if self.client:
            self.client.publish(self.topic + "/cmd", json.dumps(obj), qos=0)
            self.tx_cmds += 1

    async def stop(self):
        if self.client:
            self.client.loop_stop()
            try:
                self.client.disconnect()
            except Exception:
                pass


class SerialLink(BaseLink):
    """Physical ESP32 on a USB COM port (requires pyserial)."""
    kind = "serial"

    def __init__(self, hub, port, baud):
        super().__init__(hub)
        self.port, self.baud = port, int(baud)
        self.ser = None
        self.thread = None
        self.running = False

    async def start(self):
        try:
            import serial  # noqa: F401
        except ImportError:
            self.status, self.detail = "error", "pyserial not installed (pip install pyserial)"
            return
        loop = asyncio.get_running_loop()
        self.running = True

        def worker():
            import serial
            while self.running:
                try:
                    self.status, self.detail = "connecting", f"{self.port} @{self.baud}"
                    self.ser = serial.Serial(self.port, self.baud, timeout=1)
                    self.status = "online"
                    while self.running:
                        raw = self.ser.readline()
                        if raw:
                            self.rx_lines += 1
                            self.last_rx = time.time()
                            loop.call_soon_threadsafe(self.hub.on_line, raw.decode("utf-8", "replace").rstrip())
                except Exception as e:  # noqa: BLE001
                    self.status, self.detail = "offline", f"{self.port}: {e}"
                    time.sleep(2)

        self.thread = threading.Thread(target=worker, daemon=True)
        self.thread.start()

    async def send(self, obj):
        if self.ser:
            try:
                self.ser.write((json.dumps(obj) + "\n").encode())
                self.tx_cmds += 1
            except Exception:
                pass

    async def stop(self):
        self.running = False
        if self.ser:
            try:
                self.ser.close()
            except Exception:
                pass


def make_link(hub: Hub) -> BaseLink:
    s = hub.settings
    if s["source"] == "mqtt":
        return MQTTLink(hub, s["mqtt_host"], s["mqtt_port"], s["mqtt_topic"])
    if s["source"] == "serial":
        return SerialLink(hub, s["serial_port"], s["serial_baud"])
    return VirtualLink(hub, s["virtual_host"], s["virtual_port"])


def load_settings() -> dict:
    try:
        with open(SETTINGS_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (ValueError, OSError):
        return {}


def save_settings(s: dict):
    with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
        json.dump(s, f, indent=2)


# =========================================================================== app
os.makedirs(DATA, exist_ok=True)
hub = Hub(Store(os.path.join(DATA, "cogniaq.db")), make_link, load_settings(), save_settings)


@asynccontextmanager
async def lifespan(app: FastAPI):
    hub.loop = asyncio.get_running_loop()
    await hub.start_link()
    hb = asyncio.create_task(hub.heartbeat())
    yield
    hb.cancel()
    hub.store.flush()
    if hub.link:
        await hub.link.stop()
        if isinstance(hub.link, VirtualLink):
            hub.link.kill_node()


app = FastAPI(title="CognIAQ Gateway", version=__version__, lifespan=lifespan)

FILES = {"cogniaq_esp32.ino": "firmware/cogniaq_esp32/cogniaq_esp32.ino",
         "snn_model.h": "firmware/cogniaq_esp32/snn_model.h",
         "cogniaq_core.h": "firmware/cogniaq_esp32/cogniaq_core.h",
         "diagram.json": "wokwi/diagram.json", "sketch.ino": "wokwi/sketch.ino",
         "libraries.txt": "wokwi/libraries.txt"}


@app.get("/api/firmware/{name}")
async def api_firmware(name: str):
    if name not in FILES:
        return PlainTextResponse("not found", status_code=404)
    return FileResponse(os.path.join(ROOT, FILES[name]), filename=name)


@app.get("/api/{name}")
async def api_get(name: str, req: Request):
    status, out = await hub.dispatch(f"/api/{name}", query=dict(req.query_params))
    if isinstance(out, str):
        return Response(out, media_type="text/csv",
                        headers={"Content-Disposition": "attachment; filename=cogniaq_readings.csv"})
    return JSONResponse(out, status_code=status)


@app.post("/api/{name}")
async def api_post(name: str, req: Request):
    # only the console itself may change things (blocks other web pages from posting to localhost)
    origin = req.headers.get("origin")
    if origin and origin.split("://", 1)[-1] != req.headers.get("host"):
        return JSONResponse({"ok": False, "error": "cross-origin request refused"}, status_code=403)
    try:
        body = await req.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        return JSONResponse({"ok": False, "error": "expected a JSON object"}, status_code=400)
    status, out = await hub.dispatch(f"/api/{name}", body=body)
    return JSONResponse(out, status_code=status)


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    hub.clients.add(ws)
    try:
        await ws.send_text(json.dumps({"type": "hello", "state": hub.snapshot()}, default=str))
        while True:
            await ws.receive_text()
    except Exception:  # disconnects of every kind end the session
        pass
    finally:
        hub.clients.discard(ws)


@app.get("/")
async def index():
    return FileResponse(os.path.join(FRONTEND, "index.html"))


app.mount("/", StaticFiles(directory=FRONTEND), name="static")


if __name__ == "__main__":
    print(f"CognIAQ gateway v{__version__} on http://127.0.0.1:{PORT}", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
