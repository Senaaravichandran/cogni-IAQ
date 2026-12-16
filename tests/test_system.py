"""The whole system without waiting: virtual ESP32 -> hub -> decision engine -> relays -> room."""
import asyncio
import random

from browser import MemoryStore
from cogniaq.hub import BaseLink, Hub
from virtual_node import Node


class DirectLink(BaseLink):
    kind = "virtual"

    async def start(self):
        self.node = Node(0, self.hub.settings["sim_speed"])
        self.node.attach(self.hub.on_line)
        self.status = "online"

    async def send(self, obj):
        await self.node.handle_cmd(obj)


class Rig:
    def __init__(self, engine, scenario="packed", **settings):
        self.engine, self.scenario, self.settings = engine, scenario, settings

    async def __aenter__(self):
        random.seed(5)
        self.hub = Hub(MemoryStore(), DirectLink, {"engine": self.engine, "sim_speed": 30, **self.settings})
        self.hub.loop = asyncio.get_running_loop()
        await self.hub.start_link()
        await self.hub.dispatch("/api/sim", body={"scenario": self.scenario})
        return self

    async def __aexit__(self, *a):
        pass

    async def run(self, n, until=None):
        for i in range(n):
            await self.hub.link.node.tick()
            await asyncio.sleep(0)
            await asyncio.sleep(0)
            if until and until():
                return i + 1
        return None

    def titles(self):
        return [e["title"] for e in self.hub.events]


def test_snn_mode_full_loop_alert_action_verified():
    async def go():
        async with Rig("snn") as rig:
            h = rig.hub
            assert await rig.run(60, lambda: h.tick["level"] == 2), "packed room must reach HIGH"
            for action in ("open_windows", "fan_on", "ac_on"):
                assert (await h.dispatch("/api/action", body={"action": action}))[0] == 200
            await h.dispatch("/api/sim", body={"occupants": 30})
            assert await rig.run(200, lambda: h.loop_engine.closed)
            assert h.loop_engine.closed[-1]["outcome"] == "resolved"
            assert h.tick["level"] == 0
            assert h.parity["checked"] > 20 and h.parity["checked"] == h.parity["match"]
    asyncio.run(go())


def test_snn_mode_escalates_when_nobody_acts():
    async def go():
        async with Rig("snn") as rig:
            assert await rig.run(120, lambda: "Escalated to facilities" in rig.titles())
            assert rig.hub.loop_engine.incident.escalated
    asyncio.run(go())


def test_agent_switches_the_fan_itself_and_it_counts_as_an_action():
    async def go():
        async with Rig("agent") as rig:
            h = rig.hub
            assert await rig.run(60, lambda: h.tick["out"]["fan"] == 1), "agent must switch the fan on"
            await rig.run(40)
            assert 45 <= h.agent.beliefs["occupancy"] <= 80      # 60 people are simulated
            inc = h.loop_engine.incident or h.loop_engine.closed[-1]
            actions = inc["actions"] if isinstance(inc, dict) else inc.actions
            assert any(a["by"] == "agent" for a in actions)
            assert not any("No corrective action" in e["detail"] for e in h.events)
            assert h.agent.beliefs["d_fan_h"] > 1.5              # it must not lose faith in a working fan
    asyncio.run(go())


def test_agent_recovers_the_room_with_staff_help_and_switches_off():
    async def go():
        async with Rig("agent") as rig:
            h = rig.hub
            await rig.run(60, lambda: h.agent.asked_window)
            assert h.agent.asked_window
            await h.dispatch("/api/action", body={"action": "open_windows"})
            await h.dispatch("/api/sim", body={"occupants": 25, "ac": True})
            assert await rig.run(200, lambda: h.loop_engine.closed)
            assert h.loop_engine.closed[-1]["outcome"] == "resolved"
            await h.dispatch("/api/sim", body={"occupants": 0})
            assert await rig.run(200, lambda: h.tick["out"]["fan"] == 0), "fan must not run for an empty clean room"
    asyncio.run(go())


def test_advisory_agent_never_touches_the_relays():
    async def go():
        async with Rig("agent", agent_autonomy="advisory") as rig:
            await rig.run(60)
            out = rig.hub.tick["out"]
            assert out["fan"] == out["purifier"] == 0
            assert rig.hub.agent.tools["set_relay"] == 0
    asyncio.run(go())


def test_settings_are_validated_and_saved():
    async def go():
        async with Rig("snn") as rig:
            saved = []
            rig.hub.save = saved.append
            for bad in ({"engine": "gpt"}, {"sim_speed": -1}, {"verify_min": "x"}):
                status, r = await rig.hub.dispatch("/api/settings", body=bad)
                assert status == 400 and not r["ok"], bad
            assert not saved
            status, r = await rig.hub.dispatch("/api/settings", body={"engine": "agent"})
            assert status == 200 and saved[-1]["engine"] == "agent"
    asyncio.run(go())


def test_damaged_settings_fall_back_to_defaults():
    h = Hub(MemoryStore(), DirectLink, {"engine": 5, "rules": "x", "nonsense": 1})
    assert h.settings["engine"] == "snn" and h.settings["rules"]["co2"]["high"] == 1500


def test_csv_export_has_one_row_per_reading():
    async def go():
        async with Rig("snn") as rig:
            await rig.run(15)
            status, text = await rig.hub.dispatch("/api/export.csv", {"minutes": "60"})
            assert status == 200 and len(text.strip().splitlines()) == 16
    asyncio.run(go())
