"""CognIAQ inside a browser tab (Pyodide).

The hosted site has no server process, so the gateway and the virtual ESP32 both run here,
in a Web Worker.  It is the same code as on a PC: cogniaq.hub.Hub and simulator/virtual_node.py.
Only the edges differ: the node is attached in-process instead of over TCP, and readings are
kept in memory instead of SQLite.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from collections import deque

sys.path[:0] = [".", "simulator"]

from cogniaq.hub import BaseLink, Hub  # noqa: E402
from virtual_node import Node  # noqa: E402


class MemoryStore:
    """Same interface as cogniaq.store.Store."""

    def __init__(self):
        self.rows = deque(maxlen=20000)
        self.log = deque(maxlen=2000)
        self.count = {"readings": 0, "alerts": 0, "verified": 0, "escalations": 0}

    def add_reading(self, r):
        self.rows.append(r)
        self.count["readings"] += 1

    def add_event(self, e):
        self.log.append(e)
        key = {"alert": "alerts", "verified": "verified", "escalation": "escalations"}.get(e["kind"])
        if key:
            self.count[key] += 1

    def readings(self, since=None, limit=5000):
        since = since or time.time() - 3600
        return [r for r in self.rows if r["ts"] >= since][-limit:]

    def events(self, limit=200):
        return list(self.log)[::-1][:limit]

    def stats(self):
        return dict(self.count)

    def flush(self):
        pass


class InProcessLink(BaseLink):
    kind = "virtual"
    node = None

    async def start(self):
        if InProcessLink.node is None:
            n = InProcessLink.node = Node(0, self.hub.settings["sim_speed"])
            n.attach(self._line)
            self.task = asyncio.create_task(n.run_loop())
        self.status = "online"
        self.detail = "in-browser virtual ESP32 (same firmware logic as the PC build)"

    def _line(self, line):
        self.rx_lines += 1
        self.last_rx = time.time()
        self.hub.on_line(line)

    async def send(self, obj):
        self.tx_cmds += 1
        await InProcessLink.node.handle_cmd(obj)


class Console:
    def __init__(self, post):
        self.post = post

    async def send_text(self, data):
        self.post(data)


hub: Hub | None = None


async def start(saved_json, post, save):
    """post(str) sends a push message to the page, save(str) stores settings in the browser."""
    global hub
    saved = json.loads(saved_json or "{}")
    saved["source"] = "virtual"
    hub = Hub(MemoryStore(), InProcessLink, saved, lambda s: save(json.dumps(s)))
    hub.loop = asyncio.get_running_loop()
    hub.clients.add(Console(post))
    await hub.start_link()
    hub.beat = asyncio.create_task(hub.heartbeat())
    post(json.dumps({"type": "hello", "state": hub.snapshot()}, default=str))


async def call(path, query_json, body_json):
    query, body = json.loads(query_json), json.loads(body_json)
    if path == "/api/settings" and body.get("source", "virtual") != "virtual":
        return json.dumps([409, {"ok": False, "error": "Wokwi and USB need the PC version"}])
    return json.dumps(await hub.dispatch(path, query, body), default=str)
