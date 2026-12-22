"""Decision engine (report Sec. 3.16-3.18).

* Fusion: the more cautious (higher-risk) of SNN and rule-based assessments wins.
* Hysteresis: HIGH is adopted immediately, MODERATE after RAISE_AFTER consecutive
  windows (one noisy sample is not an alert); a lower level only after
  CLEAR_AFTER consecutive windows agree (prevents LED/buzzer chatter).
* Explanation: per-parameter weighted severity identifies the dominant factors.
* Recommendation: parameter-specific guidance (system guidance, not medical advice).
"""

from __future__ import annotations

from .config import RISK_LABELS, PARAMS
from .labeling import contributions

CLEAR_AFTER = 3
RAISE_AFTER = 2

RECOMMENDATIONS = {
    "co2": ("Improve classroom ventilation",
            "Open windows and the door, or switch on the exhaust fan. CO₂ is building up from occupancy."),
    "pm25": ("Check possible particulate sources",
             "Pause board dusting or sweeping and switch on the air purifier. Keep road-facing windows closed if outdoor PM is high."),
    "tvoc": ("Check possible pollution sources",
             "Look for cleaning agents, solvent markers or paints. Ventilate the room and run the purifier's carbon stage."),
    "temp_hi": ("Reduce the heat load",
                "Switch on ceiling fans or AC, draw the blinds and switch off unused projectors or PCs."),
    "temp_lo": ("Room is too cold",
                "Close the windows, switch a heater on or raise the AC set-point."),
    "rh_hi": ("Reduce humidity",
              "Ventilate or run the AC in dry mode. High humidity combined with heat lowers comfort."),
    "rh_lo": ("Air is too dry",
              "Reduce AC dehumidification and avoid continuous heating."),
}


def outdoor_advice(key: str, latest: dict, out: dict) -> tuple | None:
    """Advice that depends on the air outside.  out: pm25, temp, rh_in (outdoor RH at room temperature)."""
    dirty, cold, hot = out["pm25"] >= 35, out["temp"] < 12, out["temp"] >= max(30.0, latest["temp"])
    if key == "co2" and dirty:
        return ("Short ventilation only",
                f"CO₂ is building up, but the air outside has {out['pm25']:.0f} µg/m³ of PM2.5. Give students a break outside "
                "this room, open the windows for a few minutes at most and keep the purifier on.")
    if key == "co2" and (cold or hot):
        return ("Short ventilation only",
                f"CO₂ is building up, but it is {out['temp']:.0f} °C outside. Open the windows for about five minutes, then close them again.")
    if key == "pm25" and dirty:
        return ("Keep outdoor particulate matter out",
                f"The air outside has {out['pm25']:.0f} µg/m³ of PM2.5. Close windows and doors and switch on the air purifier. "
                "The exhaust fan would pull more of it in.")
    if key == "temp_hi" and hot:
        return ("Reduce the heat load",
                f"It is {out['temp']:.0f} °C outside, so keep the windows closed. Use the AC, draw the blinds and switch off unused equipment.")
    if key == "rh_hi" and out["rh_in"] >= 60:
        return ("Reduce humidity",
                "The air outside is just as damp, so opening windows will not dry the room. Run the AC in dry mode.")
    if key == "rh_lo" and out["rh_in"] < 30:
        return ("Air is too dry",
                "The air outside holds very little water. Use a humidifier or a bowl of water, and ventilate in short bursts.")
    return None


def fuse(snn_cls: int | None, rule_cls: int) -> tuple[int, str]:
    if snn_cls is None:
        return rule_cls, "RULES"
    if snn_cls == rule_cls:
        return snn_cls, "AGREE"
    return (snn_cls, "SNN") if snn_cls > rule_cls else (rule_cls, "RULES")


def dominant(latest: dict, k: int = 2) -> list:
    c = contributions(latest)
    ranked = sorted(c.items(), key=lambda kv: kv[1], reverse=True)
    return [p for p, v in ranked[:k] if v >= 0.35] or ([ranked[0][0]] if ranked[0][1] > 0 else [])


def recommendation_key(p: str, latest: dict) -> str:
    if p == "temp":
        return "temp_lo" if latest["temp"] < 20 else "temp_hi"
    if p == "rh":
        return "rh_lo" if latest["rh"] < 35 else "rh_hi"
    return p


def recommendations(latest: dict, level: int, outdoor: dict | None = None) -> list:
    if level == 0:
        return []
    out = []
    for p in dominant(latest):
        key = recommendation_key(p, latest)
        title, body = (outdoor and outdoor_advice(key, latest, outdoor)) or RECOMMENDATIONS[key]
        out.append({"param": p, "key": key, "title": title, "body": body})
    return out


class AlertLevel:
    def __init__(self):
        self.level = 0
        self._lower_streak = 0
        self._raise_streak = 0

    def update(self, fused: int) -> int:
        if fused > self.level:
            self._lower_streak = 0
            self._raise_streak += 1
            if fused == 2 or self._raise_streak >= RAISE_AFTER:
                self.level = fused
                self._raise_streak = 0
            return self.level
        self._raise_streak = 0
        if fused == self.level:
            self._lower_streak = 0
        else:
            self._lower_streak += 1
            if self._lower_streak >= CLEAR_AFTER:
                self.level = fused
                self._lower_streak = 0
        return self.level


def outputs(level: int, alert_on_moderate: bool, buzzer_on_high: bool, muted: bool) -> dict:
    led = level >= 2 or (level == 1 and alert_on_moderate)
    buzzer = level >= 2 and buzzer_on_high and not muted
    return {"led": led, "buzzer": buzzer, "label": RISK_LABELS[level]}


__all__ = ["fuse", "dominant", "recommendations", "AlertLevel", "outputs", "PARAMS"]
