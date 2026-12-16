"""Documented labelling rule for LOW / MODERATE / HIGH cognitive-performance risk.

The survey (Sec. 6.6) requires "a documented labelling rule for LOW, MODERATE and
HIGH grounded in the concentration bands of the literature".  This module is that
rule.  It is applied to the *true* (noise-free) room state over a 10-sample window,
while the SNN only ever sees the *noisy sensor readings*, so the network has to
learn temporal integration and noise rejection rather than copy a threshold.

Severity per parameter is a piecewise-linear score in [0, 3]:
    0 = no concern, 1 = moderate band reached, 2 = high band, 3 = extreme.
Window risk index:
    R = max_p (w_p * mean_t sev_p)  +  0.25 * sum_{other p} (w_p * mean_t sev_p)
Label: R < 1 -> LOW, 1 <= R < 2 -> MODERATE, R >= 2 -> HIGH.
"""

from __future__ import annotations

WEIGHTS = {"co2": 1.0, "pm25": 0.9, "tvoc": 0.8, "temp": 0.7, "rh": 0.5}

# severity curves: value -> severity, linear in between, flat outside
CURVES = {
    "co2":  ([600.0, 1000.0, 1500.0, 2500.0], [0.0, 1.0, 2.0, 3.0]),
    "pm25": ([12.0, 35.0, 55.0, 150.0],       [0.0, 1.0, 2.0, 3.0]),
    "tvoc": ([65.0, 220.0, 660.0, 1000.0],    [0.0, 1.0, 2.0, 3.0]),
    "temp": ([14.0, 18.0, 25.0, 27.5, 30.5, 35.0], [1.5, 0.0, 0.0, 1.0, 2.0, 3.0]),
    "rh":   ([15.0, 25.0, 30.0, 60.0, 70.0, 80.0, 90.0], [2.0, 1.0, 0.0, 0.0, 1.0, 2.0, 3.0]),
}


def severity(param: str, value):
    xs, ys = CURVES[param]
    if hasattr(value, "__len__"):       # arrays: only the training code needs numpy
        import numpy as np
        return np.interp(np.asarray(value, dtype=float), xs, ys)
    if value <= xs[0]:
        return ys[0]
    for i in range(1, len(xs)):
        if value <= xs[i]:
            return ys[i - 1] + (ys[i] - ys[i - 1]) * (value - xs[i - 1]) / (xs[i] - xs[i - 1])
    return ys[-1]


def risk_index(window: dict) -> float:
    """window: {param: sequence of 10 true values}."""
    scores = {p: WEIGHTS[p] * sum(float(x) for x in severity(p, window[p])) / len(window[p]) for p in WEIGHTS}
    top = max(scores, key=scores.get)
    rest = sum(v for k, v in scores.items() if k != top)
    return scores[top] + 0.25 * rest


def label_from_index(r: float) -> int:
    if r >= 2.0:
        return 2
    if r >= 1.0:
        return 1
    return 0


def contributions(values: dict) -> dict:
    """Per-parameter weighted severity for a single reading (for explanations)."""
    return {p: round(WEIGHTS[p] * float(severity(p, values[p])), 3) for p in WEIGHTS}
