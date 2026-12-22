"""Autonomous agent: an alternative decision engine to the SNN closed loop.

Where the SNN engine classifies the current window and asks staff to act, the
agent runs a perceive -> forecast -> plan -> act -> verify -> reflect loop and
operates the node's two relays itself (CH1 exhaust fan, CH2 HEPA/carbon purifier),
asking staff only for things it cannot actuate (windows) or escalating when its
own actions do not work.

World model (room-time minutes, first-order mass balance per pollutant):
    CO2 :  x' = G - lam (x - 420)                 lam = lam0 + fan*d_fan + win*d_win
    PM  :  x' = S - (k_dep + lam + pur*k_pur) x   S shifts by d(lam)*0.8*P_out when lam changes
    TVOC:  x' = S - (lam + pur*k_c) x
G and S are re-estimated every cycle from the measured 10-sample trend, so the
agent infers e.g. occupancy (N = G*V / (g*1e6)).  Each candidate plan
(fan x purifier x ask-for-windows; windows count as open only after staff confirm) is rolled out analytically over the horizon;
cost = mean risk index R(t) (same documented rule as the SNN labels)
       + energy_weight*(fan 0.6 + purifier 0.45) + 0.5*ask_staff + 0.08*switches
       (+ mean PM2.5 above 55 / 100 while a recorded outdoor environment is replayed).
After acting, the observed trajectory is compared with the prediction and the
actuator-effectiveness beliefs are updated (reflection).
"""

from __future__ import annotations

import math
import time
from collections import deque

from .config import RISK_LABELS
from .labeling import severity, WEIGHTS, label_from_index

V_ROOM = 9.0 * 7.0 * 3.2
G_PERSON_PPM_MIN = 0.0045e-3 / V_ROOM * 1e6 * 60.0     # ppm/min per occupant


def risk_R(vals: dict) -> float:
    sc = {p: WEIGHTS[p] * float(severity(p, vals[p])) for p in WEIGHTS}
    top = max(sc, key=sc.get)
    return sc[top] + 0.25 * sum(v for k, v in sc.items() if k != top)


class AutonomousAgent:
    PLAN_EVERY = 4
    MIN_ON_MIN = 3.0

    def __init__(self, send_cmd, emit, record_action):
        self.send_cmd = send_cmd
        self.emit = emit
        self.record_action = record_action
        self.trace = deque(maxlen=160)
        self.tools = {k: 0 for k in ("read_sensors", "snn_classify", "rule_check", "estimate_model",
                                     "forecast", "set_relay", "notify_staff", "escalate")}
        self.beliefs = {"lam0_h": 0.6, "d_fan_h": 3.2, "d_win_h": 4.5, "k_pur_h": 1.5, "k_c_h": 0.6,
                        "k_dep_h": 0.4, "p_out": 24.0, "t_out": None, "rh_out": None, "G": 0.0, "occupancy": 0, "S_pm": 0.0, "S_tvoc": 0.0}
        self.act = {"fan": False, "purifier": False}
        self.on_since = {"fan": None, "purifier": None}
        self.asked_window = False
        self.window_confirmed = False      # only true once staff confirm (never assumed)
        self.counter = 0
        self.last_plan = None
        self.forecast = None
        self.pending_verify = None
        self.failures = 0
        self.escalated = False
        self.energy_wh = 0.0
        self.last_room_t = None
        self.autonomy = "full"
        self.horizon = 15
        self.energy_weight = 0.35
        self.assessed = 0
        self.projected = 0
        self.goal = "Keep the room at LOW risk with minimum energy"

    # ----------------------------------------------------------------- utils
    def configure(self, autonomy: str, horizon: int, energy_weight: float):
        self.autonomy, self.horizon, self.energy_weight = autonomy, int(horizon), float(energy_weight)

    def log(self, room_t: float, phase: str, text: str, data: dict | None = None):
        self.trace.append({"room_t": round(room_t, 1), "wall": time.time(), "phase": phase,
                           "text": text, "data": data or {}})

    def staff_action(self, key: str, room_t: float):
        if key == "open_windows":
            self.window_confirmed = True
            self.asked_window = False
            self.log(room_t, "PERCEIVE", "Staff confirmed the windows are open. Updated my ventilation model.")
        elif key == "close_windows":
            self.window_confirmed = False
            self.log(room_t, "PERCEIVE", "Staff closed the windows. Updated my ventilation model.")

    def room_changed(self):
        """The simulated room was reset: old plans and predictions no longer apply."""
        self.window_confirmed = self.asked_window = self.escalated = False
        self.pending_verify = self.last_plan = None
        self.failures = 0
        self.beliefs["G"] = 0.0

    def outdoor(self, pm25: float = 24.0, temp: float | None = None, rh: float | None = None):
        """Outdoor conditions, when an outdoor record is available (rh as it would be at room temperature)."""
        self.beliefs.update(p_out=pm25, t_out=temp, rh_out=rh)

    def sync_actuators(self, relays: dict):
        for k in ("fan", "purifier"):
            if k in relays:
                self.act[k] = bool(relays[k])

    # ----------------------------------------------------------------- model
    def _rates(self, fan, pur, win):
        b = self.beliefs
        lam = (b["lam0_h"] + (b["d_fan_h"] if fan else 0) + (b["d_win_h"] * 0.8 if win else 0)) / 60.0
        k_pm = b["k_dep_h"] / 60.0 + lam + (b["k_pur_h"] / 60.0 if pur else 0)
        k_v = lam + (b["k_c_h"] / 60.0 if pur else 0)
        return lam, k_pm, k_v

    def estimate(self, latest: dict, slopes: dict):
        b = self.beliefs
        lam, k_pm, k_v = self._rates(self.act["fan"], self.act["purifier"], self.window_confirmed)
        g = max(0.0, slopes["co2"] + lam * (latest["co2"] - 420.0))
        b["G"] = 0.6 * b["G"] + 0.4 * g if b["G"] else g      # smooth the noisy 10-sample slope
        b["occupancy"] = int(round(b["G"] / G_PERSON_PPM_MIN))
        b["S_pm"] = max(0.0, slopes["pm25"] + k_pm * latest["pm25"])
        b["S_tvoc"] = max(0.0, slopes["tvoc"] + k_v * latest["tvoc"])
        b["_lam_cur"] = lam
        self.tools["estimate_model"] += 1

    def rollout(self, latest: dict, slopes: dict, fan: bool, pur: bool, win: bool) -> dict:
        b = self.beliefs
        lam0, _, _ = self._rates(self.act["fan"], self.act["purifier"], self.window_confirmed)
        lam, k_pm, k_v = self._rates(fan, pur, win)
        S_pm = b["S_pm"] + (lam - lam0) * 0.8 * b["p_out"]
        G = b["G"]
        H = self.horizon
        ts = list(range(0, H + 1))
        out = {"co2": [], "pm25": [], "tvoc": [], "temp": [], "rh": [], "R": []}
        eq_c = 420.0 + G / lam
        eq_p = S_pm / k_pm
        eq_v = b["S_tvoc"] / k_v
        for t in ts:
            c = eq_c + (latest["co2"] - eq_c) * math.exp(-lam * t)
            p = eq_p + (latest["pm25"] - eq_p) * math.exp(-k_pm * t)
            v = eq_v + (latest["tvoc"] - eq_v) * math.exp(-k_v * t)
            tm = latest["temp"] + max(-0.08, min(0.08, slopes["temp"])) * t
            rh = latest["rh"] + max(-0.3, min(0.3, slopes["rh"])) * t * (0.5 if (fan or win) else 1.0)
            if b["t_out"] is not None:      # extra air also brings outdoor heat, cold and moisture
                tm += (b["t_out"] - tm) * (1 - math.exp(-(lam - lam0) / 3.0 * t))
                rh += (b["rh_out"] - rh) * (1 - math.exp(-(lam - lam0) * t))
            vals = {"co2": c, "pm25": p, "tvoc": v, "temp": tm, "rh": rh}
            for k in vals:
                out[k].append(round(vals[k], 2))
            out["R"].append(round(risk_R(vals), 3))
        out["t"] = ts
        return out

    # ----------------------------------------------------------------- loop
    def step(self, latest: dict, window_raw: list, slopes: dict, room_t: float,
             snn: dict | None, rule: dict, relays: dict) -> dict:
        self.sync_actuators(relays)
        if self.last_room_t is not None:
            dt_h = max(0.0, room_t - self.last_room_t) / 3600.0
            self.energy_wh += dt_h * ((60.0 if self.act["fan"] else 0) + (45.0 if self.act["purifier"] else 0))
        self.last_room_t = room_t
        self.counter += 1
        self.tools["read_sensors"] += 1
        win_mean = {p: sum(r[i] for r in window_raw) / len(window_raw)
                    for i, p in enumerate(["co2", "pm25", "temp", "rh", "tvoc"])}
        R_now = risk_R(win_mean)
        self.assessed = label_from_index(R_now)
        if self.assessed == 0:
            self.escalated, self.failures = False, 0

        replan = (self.counter % self.PLAN_EVERY == 0 or self.last_plan is None
                  or (snn and snn["cls"] == 2 and not (self.act["fan"] or self.act["purifier"])))
        if self.pending_verify and room_t >= self.pending_verify["at"]:
            self._verify(latest, room_t)
        if not replan:
            return self.state(R_now)

        # PERCEIVE
        if snn:
            self.tools["snn_classify"] += 1
        self.tools["rule_check"] += 1
        self.estimate(latest, slopes)
        b = self.beliefs
        flag = ", ".join(p.upper() for p in rule.get("flagged", [])) or "none"
        self.log(room_t, "PERCEIVE",
                 f"CO₂ {latest['co2']:.0f} ppm ({slopes['co2']:+.0f}/min), PM2.5 {latest['pm25']:.1f}, "
                 f"TVOC {latest['tvoc']:.0f} ppb. SNN says {snn['label'] if snn else 'n/a'}"
                 f"{' ' + str(snn['counts']) if snn else ''}, rules flag {flag}. "
                 f"Inferred occupancy ≈ {b['occupancy']} people.",
                 {"R_now": round(R_now, 3)})

        # FORECAST + PLAN
        self.tools["forecast"] += 1
        cands = []
        for fan in (False, True):
            for pur in (False, True):
                for win in ((True,) if self.window_confirmed else (False, True)):
                    ro = self.rollout(latest, slopes, fan, pur, win)
                    meanR = sum(ro["R"]) / len(ro["R"])
                    energy = self.energy_weight * ((0.6 if fan else 0) + (0.45 if pur else 0))
                    switches = (fan != self.act["fan"]) + (pur != self.act["purifier"])
                    cost = meanR + energy + (0.5 if (win and not self.window_confirmed) else 0) + 0.08 * switches
                    if self.beliefs["t_out"] is not None:
                        # the risk scale stops at 150 ug/m3, so in smoke or dust it cannot tell bad from far worse
                        cost += sum(max(0.0, x - 55.0) for x in ro["pm25"]) / len(ro["pm25"]) / 100.0
                    # minimum on-time: do not switch off a relay that just came on
                    for k, want in (("fan", fan), ("purifier", pur)):
                        if self.act[k] and not want and self.on_since[k] is not None \
                                and (room_t - self.on_since[k]) / 60.0 < self.MIN_ON_MIN:
                            cost += 5.0
                    name = " + ".join([n for n, f in (("Exhaust fan", fan), ("Purifier", pur),
                                                     ("Ask staff: open windows", win)) if f]) or "Hold (no action)"
                    cands.append({"name": name, "fan": fan, "purifier": pur, "window": win,
                                  "cost": round(cost, 3), "meanR": round(meanR, 3),
                                  "endR": ro["R"][-1], "proj": RISK_LABELS[label_from_index(ro["R"][-1])],
                                  "ro": ro})
        cands.sort(key=lambda c: c["cost"])
        best = cands[0]
        hold = next(c for c in cands if not c["fan"] and not c["purifier"] and c["window"] == self.window_confirmed)
        self.projected = label_from_index(best["endR"])
        self.forecast = {"t": best["ro"]["t"], "plan": {k: best["ro"][k] for k in ("co2", "pm25", "tvoc", "R")},
                         "hold": {k: hold["ro"][k] for k in ("co2", "pm25", "tvoc", "R")},
                         "plan_name": best["name"], "horizon": self.horizon}
        self.last_plan = {"chosen": best["name"],
                          "candidates": [{k: c[k] for k in ("name", "cost", "meanR", "endR", "proj")} for c in cands],
                          "room_t": room_t}
        self.log(room_t, "FORECAST",
                 f"Holding course → {hold['proj']} in {self.horizon} min (R {hold['endR']:.2f}). "
                 f"Best plan → {best['proj']} (R {best['endR']:.2f}).")
        changed = (best["fan"] != self.act["fan"]) or (best["purifier"] != self.act["purifier"]) \
            or (best["window"] and not self.asked_window)
        self.log(room_t, "PLAN", f"Chose “{best['name']}” out of {len(cands)} plans (cost {best['cost']:.2f}).",
                 {"cands": self.last_plan["candidates"]})

        # ACT
        if changed:
            self._act(best, cands, latest, room_t)
        return self.state(R_now)

    def _act(self, plan: dict, cands: list, latest: dict, room_t: float):
        acts, switched_on = [], []
        for k, label in (("fan", "exhaust fan"), ("purifier", "air purifier")):
            if plan[k] != self.act[k]:
                if self.autonomy == "full":
                    self.send_cmd({"cmd": "relay", "ch": k, "on": plan[k]})
                    self.act[k] = plan[k]
                    self.on_since[k] = room_t if plan[k] else None
                    self.tools["set_relay"] += 1
                acts.append(f"{label} {'ON' if plan[k] else 'OFF'}")
                if plan[k]:
                    switched_on.append(f"{label} on")
        if plan["window"] and not self.asked_window and not self.window_confirmed:
            self.asked_window = True
            self.tools["notify_staff"] += 1
            acts.append("asked staff to open windows")
            self.emit("agent", 1, "Agent request to staff", "Please open the windows; the relays alone are not enough.")
        if not plan["window"] and self.asked_window:
            self.asked_window = False
        if not acts:
            return
        verb = "Executed" if self.autonomy == "full" else "Proposed (advisory mode)"
        self.log(room_t, "ACT", f"{verb}: " + ", ".join(acts) + ".")
        turning_on = plan["fan"] or plan["purifier"] or plan["window"]
        if self.autonomy == "full" and turning_on:
            if switched_on:      # a request to staff is not an action until they confirm it
                self.record_action(", ".join(switched_on).capitalize(), "agent", room_t)
            # judge only what really changed: windows count once staff confirm them
            ro = next(c["ro"] for c in cands if c["fan"] == plan["fan"] and c["purifier"] == plan["purifier"]
                      and c["window"] == self.window_confirmed)
            idx = min(4, len(ro["t"]) - 1)
            dom = max(("co2", "pm25", "tvoc"), key=lambda p: WEIGHTS[p] * float(severity(p, latest[p])))
            self.pending_verify = {"at": room_t + idx * 60.0, "param": dom, "start": latest[dom],
                                   "pred": ro[dom][idx], "plan": plan["name"]}
        elif not turning_on:
            self.emit("agent", 0, "Agent switched equipment off",
                      f"Forecast stays {plan['proj']} without it; saving energy.")

    def _verify(self, latest: dict, room_t: float):
        pv, self.pending_verify = self.pending_verify, None
        p = pv["param"]
        pred_drop = pv["start"] - pv["pred"]
        real_drop = pv["start"] - latest[p]
        ratio = real_drop / pred_drop if abs(pred_drop) > 1e-6 else 1.0
        if pred_drop <= 0.03 * pv["start"]:       # smaller than sensor noise: nothing to judge
            self.log(room_t, "VERIFY", f"{p.upper()} now {latest[p]:.0f}; the plan was only meant to stop the rise.")
            return
        if ratio >= 0.6:
            self.failures = 0
            self.log(room_t, "VERIFY",
                     f"{p.upper()} fell {real_drop:.1f} vs {pred_drop:.1f} predicted ({ratio * 100:.0f}%). Plan is working.")
        else:
            self.failures += 1
            key = {"co2": "d_fan_h", "pm25": "k_pur_h", "tvoc": "k_c_h"}[p]
            old = self.beliefs[key]
            self.beliefs[key] = max(0.3, old * max(0.4, ratio if ratio > 0 else 0.4))
            self.log(room_t, "REFLECT",
                     f"{p.upper()} fell only {real_drop:.1f} vs {pred_drop:.1f} predicted. Lowered my belief "
                     f"about this actuator ({key}: {old:.2f} → {self.beliefs[key]:.2f}/h) and will replan.")
            if self.failures >= 2 and not self.escalated:
                self.escalated = True
                self.tools["escalate"] += 1
                self.log(room_t, "ESCALATE", "Two plans in a row under-performed. Escalating to facilities staff.")
                self.emit("escalation", 2, "Agent escalated to facilities",
                          "Relays are not restoring air quality. Please check ventilation in person.")

    def state(self, R_now: float | None = None) -> dict:
        return {"assessed": RISK_LABELS[self.assessed], "assessed_cls": self.assessed,
                "projected": RISK_LABELS[self.projected], "R_now": round(R_now, 3) if R_now is not None else None,
                "beliefs": {k: (round(v, 3) if isinstance(v, float) else v) for k, v in self.beliefs.items()
                            if not k.startswith("_")},
                "actuators": dict(self.act), "asked_window": self.asked_window,
                "window_confirmed": self.window_confirmed,
                "plan": self.last_plan, "forecast": self.forecast, "tools": dict(self.tools),
                "autonomy": self.autonomy, "horizon": self.horizon, "goal": self.goal,
                "energy_wh": round(self.energy_wh, 2), "escalated": self.escalated,
                "trace": list(self.trace)[-60:]}
