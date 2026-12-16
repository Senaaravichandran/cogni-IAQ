"""Interpretable rule-based IAQ assessment (report Sec. 3.13 / 3.16.1).

Per parameter, the most recent reading is compared with its MODERATE and HIGH
bounds.  Overall status:
  HIGH      if any parameter is in its HIGH band, or >= 2 pollutants (CO2, PM2.5,
            TVOC) are simultaneously above their MODERATE bound;
  MODERATE  if any parameter is above its MODERATE bound;
  LOW       otherwise.
The 10-sample trend of each parameter is also reported (units per minute of room time).
"""

from __future__ import annotations

from .config import DEFAULT_RULES, PARAMS

POLLUTANTS = ("co2", "pm25", "tvoc")


def param_status(p: str, v: float, rules: dict) -> int:
    r = rules[p]
    if p in POLLUTANTS:
        return 2 if v >= r["high"] else 1 if v >= r["moderate"] else 0
    if p == "temp":
        if v >= r["high"]:
            return 2
        if v >= r["moderate"] or v < r["low"]:
            return 1
        return 0
    if p == "rh":
        if v >= r["high"] or v < r["low_high"]:
            return 2
        if v >= r["moderate"] or v < r["low"]:
            return 1
        return 0
    return 0


def assess(latest: dict, rules: dict | None = None) -> dict:
    rules = rules or DEFAULT_RULES
    st = {p: param_status(p, latest[p], rules) for p in PARAMS}
    n_poll_mod = sum(1 for p in POLLUTANTS if st[p] >= 1)
    if any(v == 2 for v in st.values()) or n_poll_mod >= 2:
        cls = 2
    elif any(v == 1 for v in st.values()):
        cls = 1
    else:
        cls = 0
    flagged = [p for p in PARAMS if st[p] > 0]
    return {"cls": cls, "status": st, "flagged": flagged}


def trends(window_raw: list, minutes_span: float) -> dict:
    """Least-squares slope of each parameter over the window, per minute."""
    n = len(window_raw)
    if n < 2 or minutes_span <= 0:
        return {p: 0.0 for p in PARAMS}
    xs = [i * minutes_span / (n - 1) for i in range(n)]
    mx = sum(xs) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    out = {}
    for k, p in enumerate(PARAMS):
        ys = [row[k] for row in window_raw]
        my = sum(ys) / n
        out[p] = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    return out
