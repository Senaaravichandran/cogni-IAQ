"""Compile the firmware's own C++ core for the PC and compare it with the Python gateway.

Needs a C++ compiler: g++, clang++, or `pip install ziglang`. Skipped when there is none.
"""
import importlib.util
import os
import random
import shutil
import subprocess
import sys

import pytest

from cogniaq.config import DEFAULT_RULES, PARAMS, normalise
from cogniaq.decision import AlertLevel, fuse
from cogniaq.rules import assess
from cogniaq.snn import SNN

HERE = os.path.dirname(os.path.abspath(__file__))


def compiler():
    for name in ("g++", "clang++"):
        if shutil.which(name):
            return [name]
    if importlib.util.find_spec("ziglang"):
        return [sys.executable, "-m", "ziglang", "c++"]
    return None


@pytest.mark.skipif(compiler() is None, reason="no C++ compiler (pip install ziglang)")
def test_firmware_core_matches_python(tmp_path):
    exe = str(tmp_path / "core.exe")
    subprocess.run(compiler() + ["-O2", os.path.join(HERE, "firmware_main.cpp"), "-o", exe], check=True, cwd=HERE)

    rnd = random.Random(11)
    ranges = {"co2": (400, 2600), "pm25": (0, 160), "temp": (16, 36), "rh": (18, 92), "tvoc": (0, 1100)}
    cases = []
    for _ in range(5000):
        base = {p: rnd.uniform(*ranges[p]) for p in PARAMS}
        cases.append([[base[p] * rnd.uniform(0.95, 1.05) for p in PARAMS] for _ in range(10)])
    text = "\n".join(f"{i} " + " ".join(repr(v) for row in w for v in row) for i, w in enumerate(cases))
    out = subprocess.run([exe], input=text, capture_output=True, text=True, check=True).stdout.split("\n")

    snn, alert, seen = SNN.load(), AlertLevel(), set()
    for i, w in enumerate(cases):
        r = snn.infer([[normalise(p, v) for p, v in zip(PARAMS, row)] for row in w], i)
        rule = assess(dict(zip(PARAMS, w[-1])), DEFAULT_RULES)["cls"]
        level = alert.update(fuse(r.cls, rule)[0])
        assert list(map(int, out[i].split())) == [r.cls, *r.counts, rule, level], f"case {i}"
        seen.add(r.cls)
    assert seen == {0, 1, 2}
