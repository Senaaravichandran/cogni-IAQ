"""SNN, rule check, risk curves and alert hysteresis."""
import random

import pytest

from cogniaq.config import DEFAULT_RULES, PARAMS
from cogniaq.decision import AlertLevel, fuse, recommendations
from cogniaq.labeling import contributions
from cogniaq.rules import assess
from cogniaq.snn import SNN
from cogniaq.config import normalise

GOOD = {"co2": 600, "pm25": 10, "temp": 24, "rh": 50, "tvoc": 60}
BAD = {"co2": 2200, "pm25": 70, "temp": 31, "rh": 68, "tvoc": 700}


def window(r):
    return [[normalise(p, r[p]) for p in PARAMS]] * 10


def test_snn_separates_a_good_room_from_a_bad_one():
    snn = SNN.load()
    assert snn.infer(window(GOOD), 1).label == "LOW"
    assert snn.infer(window(BAD), 1).label == "HIGH"


def test_snn_is_repeatable():
    snn = SNN.load()
    a, b = snn.infer(window(BAD), 7), snn.infer(window(BAD), 7)
    assert a.counts == b.counts and a.out_mem == b.out_mem


@pytest.mark.parametrize("change,cls", [
    ({}, 0), ({"co2": 1000}, 1), ({"co2": 999.9}, 0), ({"co2": 1500}, 2),
    ({"co2": 1100, "pm25": 40}, 2),          # two pollutants elevated together
    ({"co2": 1100, "temp": 28}, 1),          # comfort readings do not count as pollutants
    ({"temp": 17}, 1), ({"rh": 24}, 2)])
def test_rule_check(change, cls):
    assert assess({**GOOD, **change}, DEFAULT_RULES)["cls"] == cls


def test_fusion_takes_the_more_cautious_side():
    assert fuse(0, 2) == (2, "RULES") and fuse(2, 1) == (2, "SNN") and fuse(None, 1) == (1, "RULES")


def test_alert_level_ignores_one_noisy_sample_but_not_a_high_one():
    a = AlertLevel()
    assert [a.update(x) for x in (1, 0, 1, 1, 0, 0, 0, 2)] == [0, 0, 0, 1, 1, 1, 0, 2]


def test_worse_air_never_scores_lower():
    for p, values in {"co2": range(400, 3000, 50), "pm25": range(0, 200, 5), "tvoc": range(0, 1500, 20)}.items():
        s = [contributions({**GOOD, p: float(v)})[p] for v in values]
        assert s == sorted(s), p


def test_recommendation_names_the_main_cause():
    assert recommendations({**GOOD, "co2": 1900}, 2)[0]["param"] == "co2"
    assert recommendations({**GOOD, "pm25": 90}, 2)[0]["param"] == "pm25"
    assert recommendations(GOOD, 0) == []


def test_random_windows_always_give_a_valid_answer():
    snn, rnd = SNN.load(), random.Random(3)
    for seq in range(200):
        r = snn.infer([[rnd.random() for _ in PARAMS] for _ in range(10)], seq)
        assert r.cls in (0, 1, 2) and all(0 <= c <= 10 for c in r.counts)
