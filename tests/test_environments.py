"""Recorded environments: the data, the room physics and what the engines do with them."""
import asyncio
import random

import pytest

from cogniaq import environments as envs
from cogniaq.room import Classroom
from test_system import Rig


@pytest.mark.parametrize("key", envs.ENVIRONMENTS)
def test_record_is_complete_and_sourced(key):
    d, e = envs.DATA[key], envs.ENVIRONMENTS[key]
    for k in ("pm25", "temp", "rh", "wind", "vis", "wx", "pm_urls"):
        assert len(d[k]) == 24 and None not in d[k]
    assert all(0 <= v <= 1000 for v in d["pm25"]) and all(0 < v <= 100 for v in d["rh"])
    assert e["research"] and all(r["url"].startswith("https://") and r["finding"] for r in e["research"])
    assert len(set(d["pm_urls"])) == 24
    # exact values at the recorded times, straight line in between
    m = d["minute"]
    assert envs.at(key, 9 * 60 + m)["pm25"] == d["pm25"][9]
    assert envs.at(key, 9 * 60 + m + 30)["pm25"] == pytest.approx((d["pm25"][9] + d["pm25"][10]) / 2, abs=0.01)


def test_text_matches_the_numbers():
    D = envs.DATA
    assert max(D["clean"]["pm25"]) < 6 and max(D["snow"]["pm25"]) < 10
    assert min(D["smog"]["pm25"]) == 479 and max(D["smog"]["pm25"]) == 1000
    assert (D["dust"]["pm25"][7], D["dust"]["pm25"][8]) == (174, 680)
    assert D["smoke"]["pm25"][10] == 83.3 and D["smoke"]["pm25"][14] == 412
    assert max(D["fireworks"]["pm25"]) == 681 and max(D["cold"]["pm25"]) == 376
    assert max(D["heat"]["temp"]) == 46 and min(D["cold"]["temp"]) == -38
    assert min(D["fog"]["vis"]) == 0


@pytest.mark.parametrize("key", envs.ENVIRONMENTS)
def test_room_stays_physical_for_a_full_day(key):
    r = Classroom(seed=1)
    envs.enter(r, key, 0)
    for m in range(1440):
        envs.set_outdoor(r, key, m)
        r.step(60)
        s = r.state
        assert -10 <= s.temp <= 55 and 5 <= s.rh <= 99 and 380 <= s.co2 < 6000 and 0 < s.pm25 < 1000
    if r.inputs.heater:
        assert 17 < r.state.temp < 24


def test_closed_room_smoke_ratio_is_inside_the_measured_range():
    c = envs.compare("smoke", 14 * 60)["choices"][0]
    assert 0.22 <= c["end"]["pm25"] / 412 <= 0.91


def test_verdicts():
    for k in ("smoke", "dust", "smog", "traffic", "fog", "cold"):
        assert envs.compare(k, envs.ENVIRONMENTS[k]["start"] * 60)["verdict"].startswith("Keep the room closed")
    for k in ("clean", "rain", "snow"):
        assert envs.compare(k, envs.ENVIRONMENTS[k]["start"] * 60)["verdict"].startswith("Let the outdoor air in")


def test_weather_codes_in_words():
    assert envs.weather_text("+SN BLSN") == "heavy snow, blowing snow"
    assert envs.weather_text("-SHRA") == "light rain" and envs.weather_text("") == ""


@pytest.mark.parametrize("engine", ["snn", "agent"])
@pytest.mark.parametrize("key", envs.ENVIRONMENTS)
def test_every_environment_runs_through_the_whole_system(key, engine):
    async def go():
        async with Rig(engine) as rig:
            h = rig.hub
            assert (await h.dispatch("/api/sim", body={"environment": key}))[0] == 200
            await rig.run(60)
            assert h.env["environment"]["id"] == key and h.tick["seq"] >= 60      # no reading was rejected
            assert h.tick["clock"].startswith(f"{envs.ENVIRONMENTS[key]['start'] + 1:02d}")
            assert h.parity["checked"] == h.parity["match"] > 20
            assert h.agent.beliefs["p_out"] == h.env["outdoor"]["pm25"]
    asyncio.run(go())


@pytest.mark.parametrize("key", ["smoke", "dust", "smog"])
def test_agent_keeps_bad_outdoor_air_out(key):
    async def go():
        async with Rig("agent") as rig:
            h = rig.hub
            await h.dispatch("/api/sim", body={"environment": key})
            for _ in range(100):
                await rig.run(1)
                assert not h.agent.act["fan"] and not h.agent.asked_window
            assert h.agent.act["purifier"]
    asyncio.run(go())


def test_advice_follows_the_outdoor_air_and_resets():
    async def go():
        async with Rig("snn") as rig:
            h = rig.hub
            await h.dispatch("/api/sim", body={"environment": "smoke"})
            await rig.run(30)
            text = " ".join(r["body"] for r in h.tick["recs"])
            assert "outside" in text and "switch on the exhaust fan" not in text
            await h.dispatch("/api/sim", body={"hour": 3})
            await rig.run(2)
            assert h.tick["clock"].startswith("03:")
            await h.dispatch("/api/sim", body={"environment": "off"})
            await rig.run(2)
            assert h.env["environment"] is None and h.outdoor is None and h.agent.beliefs["p_out"] == 24.0
            assert h.env["outdoor"]["pm25"] == 24.0 and not h.env["inputs"]["heater"]
            await h.dispatch("/api/sim", body={"environment": "cold"})
            await h.dispatch("/api/sim", body={"scenario": "hot"})
            await rig.run(2)
            assert h.env["environment"] is None and h.env["outdoor"]["temp"] == 34.5
    asyncio.run(go())


def test_bad_requests_are_refused():
    async def go():
        async with Rig("snn") as rig:
            h = rig.hub
            assert (await h.dispatch("/api/sim", body={"environment": "mars"}))[0] == 400
            assert (await h.dispatch("/api/sim", body={"hour": 24}))[0] == 400
            assert (await h.dispatch("/api/environment_compare", query={"id": "fog", "hour": "x"}))[0] == 400
            assert (await h.dispatch("/api/environment_compare", query={"id": "fog", "hour": "8"}))[1]["ok"]
            assert len((await h.dispatch("/api/environments"))[1]["items"]) == 13
    asyncio.run(go())


def test_clean_air_ends_at_low_risk():
    async def go():
        async with Rig("snn") as rig:
            await rig.hub.dispatch("/api/sim", body={"environment": "clean"})
            await rig.run(40)
            assert rig.hub.tick["level"] == 0
    asyncio.run(go())


def test_first_alert_already_knows_the_outdoor_air():
    async def go():
        async with Rig("snn", scenario="fresh") as rig:
            await rig.run(12)
            await rig.hub.dispatch("/api/sim", body={"environment": "fog"})
            await rig.run(3)
            alerts = [e for e in rig.hub.events if e["kind"] == "alert"]
            assert alerts[-1]["clock"].startswith("08:") and "Short ventilation only" in alerts[-1]["detail"]
    asyncio.run(go())
