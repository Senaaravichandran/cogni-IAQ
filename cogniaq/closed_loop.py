"""Closed-loop alert lifecycle (survey Fig. 3 / report Fig. 3.5).

MONITOR -> ANALYSE -> PREDICT -> ALERT -> RECOMMEND -> ACT -> RE-MONITOR -> VERIFY
        -> (resolved: back to MONITOR) | (not improved: retry, then ESCALATE)

An incident opens when the fused level reaches the alert threshold.  After a
corrective action is reported (by staff in SNN mode, by the agent in Agent mode)
the loop re-monitors for `verify_min` minutes of room time (at least 5 fresh windows) and compares the post-action
state with the snapshot taken when the action was reported.  Improvement = risk class dropped, or the
dominant parameter's weighted severity fell by >= 10 %, or its reading (mean of 3) fell by >= 3 %
since the last check.  If staff do not act within `action_timeout_min` minutes, or `escalate_after` verifications fail, the incident is
escalated (persistent alert + facilities notification).
"""

from __future__ import annotations

import itertools
import math
import time
from collections import deque

from .config import RISK_LABELS
from .labeling import contributions

STAGES = ["monitor", "analyse", "predict", "alert", "recommend", "act", "remonitor", "verify", "escalate"]
_ids = itertools.count(1)


class Incident:
    def __init__(self, level: int, latest: dict, recs: list, room_t: float):
        self.id = next(_ids)
        self.opened_wall = time.time()
        self.opened_room_t = room_t
        self.level = level
        self.peak = level
        self.pre = dict(latest)
        self.pre_contrib = contributions(latest)
        self.pre_level = level
        self.recs = recs
        self.dominant = recs[0]["param"] if recs else max(self.pre_contrib, key=self.pre_contrib.get)
        self.stage = "recommend"
        self.actions = []
        self.waiting_since = None
        self.worst = latest[self.dominant]      # highest reading of the dominant parameter so far
        self.verify_left = 0
        self.failures = 0
        self.escalated = False
        self.resolved = False
        self.outcome = None
        self.history = [("alert", room_t, f"{RISK_LABELS[level]} risk detected")]

    def to_dict(self) -> dict:
        return {"id": self.id, "level": RISK_LABELS[self.level], "peak": RISK_LABELS[self.peak],
                "stage": self.stage, "dominant": self.dominant, "recs": self.recs,
                "actions": self.actions, "failures": self.failures, "escalated": self.escalated,
                "resolved": self.resolved, "outcome": self.outcome, "pre": self.pre,
                "opened_room_t": self.opened_room_t, "verify_left": self.verify_left,
                "history": [{"stage": s, "room_t": t, "text": x} for s, t, x in self.history[-12:]]}


class ClosedLoop:
    def __init__(self, emit):
        self.emit = emit           # emit(kind, level, title, detail)
        self.incident: Incident | None = None
        self.closed: list = []
        self.stage = "monitor"
        self.recent = deque(maxlen=3)
        self.early: list = []      # actions taken before the alert (e.g. the agent acting on a forecast)
        self.dt_room = 2.0

    @property
    def latest(self) -> dict | None:
        """Mean of the last three readings, so sensor noise does not decide a verification."""
        if not self.recent:
            return None
        return {p: sum(r[p] for r in self.recent) / len(self.recent) for p in self.recent[-1]}

    @property
    def verify_cycles(self) -> int:
        return max(5, math.ceil(self.verify_min * 60.0 / max(self.dt_room, 0.1)))

    def configure(self, verify_min: float, escalate_after: int, alert_threshold: int, action_timeout_min: float = 10):
        self.action_timeout_min = action_timeout_min
        self.verify_min = verify_min
        self.escalate_after = escalate_after
        self.alert_threshold = alert_threshold

    # called once per new window
    def step(self, level: int, latest: dict, recs: list, room_t: float, buffer_full: bool,
             dt_room: float = 2.0) -> dict:
        self.dt_room = dt_room
        if not buffer_full:
            self.stage = "monitor"
            return self.state()
        self.recent.append(dict(latest))
        inc = self.incident
        if inc is None:
            if level >= self.alert_threshold:
                inc = self.incident = Incident(level, latest, recs, room_t)
                self.stage = "recommend"
                titles = "; ".join(r["title"] for r in recs) or "Review room conditions"
                self.emit("alert", level, f"{RISK_LABELS[level]} cognitive-performance risk", titles)
                early = [a for a in self.early if room_t - a["room_t"] <= 30 * 60]
                self.early = []
                if early:          # something is already being done: check whether it works
                    inc.actions = early
                    inc.stage = self.stage = "remonitor"
                    inc.verify_left = self.verify_cycles
                    inc.history.append(("act", room_t, "Already in progress: " + ", ".join(a["action"] for a in early)))
            else:
                self.stage = "predict"
            return self.state()

        if level > inc.peak:
            inc.history.append(("alert", room_t, f"Risk rose to {RISK_LABELS[level]}"))
            self.emit("alert", level, f"Risk rose to {RISK_LABELS[level]}", "; ".join(r["title"] for r in recs))
        inc.level = level
        inc.peak = max(inc.peak, level)
        inc.worst = max(inc.worst, self.latest[inc.dominant])
        if recs:
            inc.recs = recs
        if inc.stage in ("recommend", "escalate"):
            if inc.waiting_since is None:
                inc.waiting_since = room_t
            if not inc.escalated and room_t - inc.waiting_since >= self.action_timeout_min * 60.0:
                self._escalate(inc, room_t, "No further action was recorded in time" if inc.actions
                               else "No corrective action was recorded in time")
        elif inc.stage in ("remonitor", "verify"):
            inc.verify_left -= 1
            inc.stage = "verify" if inc.verify_left <= self.verify_cycles // 2 else "remonitor"
            if inc.verify_left <= 0:
                self._verify(inc, level, self.latest, room_t)
        if level == 0 and inc.stage in ("recommend", "escalate"):
            if inc.actions:
                self.emit("verified", level, "Improvement verified", f"{inc.dominant.upper()} is back in range; risk now LOW")
                self._close(inc, room_t, "resolved")
            else:          # condition cleared on its own (e.g. the class left)
                self.emit("info", level, "Risk cleared", "Back to LOW without a recorded action")
                self._close(inc, room_t, "cleared without intervention")
        self.stage = inc.stage if self.incident else "monitor"
        return self.state()

    def record_action(self, action: str, by: str, room_t: float):
        inc = self.incident
        if inc is None:
            self.early = (self.early + [{"action": action, "by": by, "room_t": room_t}])[-4:]
            self.emit("action", 0, f"Early action: {action}", f"by {by}, before an alert was needed")
            return
        if inc.stage in ("recommend", "escalate") and self.latest:
            inc.pre, inc.pre_contrib, inc.pre_level = dict(self.latest), contributions(self.latest), inc.level
        inc.actions.append({"action": action, "by": by, "room_t": room_t})
        inc.stage = "remonitor"
        inc.verify_left = self.verify_cycles
        inc.history.append(("act", room_t, f"{action} ({by})"))
        self.stage = "remonitor"
        self.emit("action", inc.level, f"Corrective action: {action}", f"by {by}; re-monitoring for {self.verify_min:g} min of room time")

    def _verify(self, inc: Incident, level: int, latest: dict, room_t: float):
        post = contributions(latest)
        d = inc.dominant
        pre_s, post_s = inc.pre_contrib.get(d, 0.0), post.get(d, 0.0)
        pre_v, post_v = inc.pre[d], latest[d]
        improved = level < inc.pre_level or (pre_s > 0 and post_s <= 0.90 * pre_s) or post_v <= 0.97 * pre_v
        if improved and level < self.alert_threshold:
            inc.history.append(("verify", room_t, f"Improvement verified ({d}: {pre_s:.2f} -> {post_s:.2f})"))
            self.emit("verified", level, "Improvement verified",
                      f"{d.upper()} {pre_v:.0f} → {post_v:.0f}; risk now {RISK_LABELS[level]}")
            self._close(inc, room_t, "resolved")
            return
        if improved:
            # improving but still above threshold: keep re-monitoring
            inc.history.append(("verify", room_t, "Improving, still above threshold"))
            inc.verify_left = self.verify_cycles
            inc.stage = "remonitor"
            self.emit("info", level, "Improving, continuing to re-monitor",
                      f"{d.upper()} {pre_v:.0f} → {post_v:.0f}, still {RISK_LABELS[level]}")
            inc.pre, inc.pre_contrib, inc.pre_level = dict(latest), post, level
            return
        inc.failures += 1
        # compare with the moment the alert opened, so a room that improved and then levelled off is not called a failure
        levelled = level < inc.peak and latest[d] <= 0.97 * max(inc.worst, pre_v)
        inc.history.append(("verify", room_t, "Levelled off above the target" if levelled else f"Not improved (attempt {inc.failures})"))
        if inc.failures >= self.escalate_after:
            self._escalate(inc, room_t, f"{d.upper()} has levelled off at {post_v:.0f}; the room needs more than the actions taken" if levelled
                           else f"No improvement after {inc.failures} checks")
        else:
            inc.stage = "recommend"
            inc.waiting_since = None
            self.emit("info", level, "Improvement has levelled off" if levelled else "Action did not improve the room",
                      f"{d.upper()} {pre_v:.0f} → {post_v:.0f}, still {RISK_LABELS[level]}; another action is needed")

    def _escalate(self, inc: Incident, room_t: float, why: str):
        inc.escalated = True
        inc.stage = "escalate"
        inc.waiting_since = None
        inc.history.append(("escalate", room_t, why))
        self.emit("escalation", 2, "Escalated to facilities", why)

    def _close(self, inc: Incident, room_t: float, outcome: str):
        inc.resolved = outcome == "resolved"
        inc.outcome = outcome
        inc.stage = "monitor"
        self.closed.append(inc.to_dict())
        self.closed = self.closed[-30:]
        self.incident = None
        self.stage = "monitor"

    def room_changed(self):
        """The simulated room was reset: drop the open incident without judging it."""
        self.incident = None
        self.early = []
        self.stage = "monitor"
        self.recent.clear()

    def acknowledge(self, room_t: float):
        if self.incident:
            self.incident.history.append(("ack", room_t, "Acknowledged by staff"))

    def state(self) -> dict:
        return {"stage": self.stage, "incident": self.incident.to_dict() if self.incident else None,
                "closed": self.closed[-8:]}
