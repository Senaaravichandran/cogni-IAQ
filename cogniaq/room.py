"""Single-zone classroom model (the physical world the virtual node senses).

Well-mixed mass balances, integrated with explicit Euler steps of <= 5 s:

  dC/dt   = N*g/V*1e6           - lam*(C - C_out)                        CO2 [ppm]
  dP/dt   = N*e_p + E_p(t)      + lam*(f*P_out - P) - (k_dep + k_pur)*P  PM2.5 [ug/m3]
  dV/dt   = e_v0 + N*e_v + E_v  - lam*(V - V_out) - k_carbon*V            TVOC [ppb]
  dT/dt   = (N*q + Q_eq)/C_th   - (lam/3 + u)*(T - T_out) - ac*k_ac*(T - T_set)
  dRH/dt  = N*m                 - lam*(RH - RH_out) - ac*k_dry*(RH - 50)

  lam = ACH/3600, ACH = infiltration + window + door + exhaust fan.

Default constants describe a 9 m x 7 m x 3.2 m (~200 m3) naturally ventilated
classroom on a cool-season morning in Puducherry (outdoor 25.5 C, 55 %RH,
PM2.5 24 ug/m3).  The "hot" scenario switches to summer-afternoon weather.
The Environment page replaces the outdoor values with recorded ones
(cogniaq/environments.py).  Outdoor air can then be far colder or hotter than the
room, so `true_humidity` converts outdoor RH to the RH that air has at room
temperature, and a thermostat heater (setpoint 21 C) can be switched on.  Both are
off by default, which is the model the SNN was trained on.
CO2 generation 0.0045 L/s per seated student (ASHRAE / Persily 2017 range).
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field, asdict

VOLUME_M3 = 9.0 * 7.0 * 3.2


def saturation(temp: float) -> float:
    """Saturation vapour pressure of water [hPa], Magnus formula."""
    return 6.112 * math.exp(17.62 * temp / (243.12 + temp))


@dataclass
class Outdoor:
    co2: float = 420.0
    pm25: float = 24.0
    temp: float = 25.5
    rh: float = 55.0
    tvoc: float = 35.0


@dataclass
class RoomInputs:
    occupants: int = 36
    window: float = 0.0        # 0 closed .. 1 fully open
    door: float = 0.0          # 0 closed .. 1 open
    fan: bool = False          # exhaust fan relay (actuator CH1)
    purifier: bool = False     # HEPA + carbon purifier relay (actuator CH2)
    ac: bool = False           # split AC (not controlled by CognIAQ)
    heater: bool = False       # room heater with thermostat (cold environments only)
    activity: str = "lecture"  # lecture | exam | lab | break | empty


@dataclass
class RoomState:
    co2: float = 650.0
    pm25: float = 22.0
    temp: float = 25.8
    rh: float = 54.0
    tvoc: float = 110.0


@dataclass
class Pulse:
    kind: str          # "chalk" | "cleaning" | "marker"
    remaining: float   # seconds
    rate: float        # per-second source strength


class Classroom:
    INFILTRATION_ACH = 0.6
    WINDOW_ACH = 4.5
    DOOR_ACH = 1.4
    FAN_ACH = 3.2
    G_CO2 = 0.0045e-3          # m3/s per occupant
    E_PM_PER_PERSON = 0.0004   # ug/m3/s resuspension
    K_DEP = 0.4 / 3600.0
    K_PURIFIER = 1.5 / 3600.0  # CADR 300 m3/h in 200 m3
    K_CARBON = 0.6 / 3600.0
    PENETRATION = 0.8
    E_V0 = 0.02
    E_V_PER_PERSON = 0.0015
    Q_PERSON = 75.0            # W sensible
    Q_EQUIP = 450.0            # W projector, lights, PCs
    C_TH = 3.6e6               # J/K effective (air + furnishings)
    U_ENV = 0.08 / 3600.0
    K_AC = 2.2 / 3600.0
    T_SET = 24.0
    K_HEAT = 8.0 / 3600.0
    T_HEAT = 21.0
    M_PERSON = 0.00008         # %RH/s
    K_DRY = 1.0 / 3600.0

    def __init__(self, seed: int | None = None, volume: float = VOLUME_M3):
        self.rng = random.Random(seed)
        self.V = volume
        self.state = RoomState()
        self.inputs = RoomInputs()
        self.outdoor = Outdoor()
        self.pulses: list[Pulse] = []
        self.true_humidity = False
        self.t = 0.0  # seconds of room time

    # ------------------------------------------------------------------ helpers
    def ach(self) -> float:
        i = self.inputs
        return (self.INFILTRATION_ACH + self.WINDOW_ACH * i.window
                + self.DOOR_ACH * i.door + (self.FAN_ACH if i.fan else 0.0))

    def add_event(self, kind: str):
        if kind == "chalk":
            self.pulses.append(Pulse("chalk", 75.0, 2.6))      # board dusting
        elif kind == "cleaning":
            self.pulses.append(Pulse("cleaning", 120.0, 3.4))  # spray cleaner / phenyl
        elif kind == "marker":
            self.pulses.append(Pulse("marker", 300.0, 0.35))   # solvent markers

    def outdoor_rh_indoors(self, temp: float) -> float:
        """RH that the outdoor air has once it is warmed or cooled to `temp`."""
        return min(99.0, self.outdoor.rh * saturation(self.outdoor.temp) / saturation(temp))

    def snapshot(self) -> dict:
        return {"t": self.t, "state": asdict(self.state), "inputs": asdict(self.inputs),
                "outdoor": asdict(self.outdoor), "ach": round(self.ach(), 2),
                "events": [p.kind for p in self.pulses]}

    # ------------------------------------------------------------------ physics
    def step(self, dt: float):
        n = max(1, int(math.ceil(dt / 5.0)))
        h = dt / n
        for _ in range(n):
            self._euler(h)
        self.t += dt

    def _euler(self, h: float):
        s, i, o = self.state, self.inputs, self.outdoor
        lam = self.ach() / 3600.0
        N = i.occupants
        e_pm = sum(p.rate for p in self.pulses if p.kind == "chalk")
        e_v = sum(p.rate for p in self.pulses if p.kind in ("cleaning", "marker"))
        act = {"lecture": 1.0, "exam": 0.6, "lab": 1.6, "break": 2.2, "empty": 0.0}.get(i.activity, 1.0)

        dC = N * self.G_CO2 / self.V * 1e6 - lam * (s.co2 - o.co2)
        dP = (N * self.E_PM_PER_PERSON * act + e_pm + lam * (self.PENETRATION * o.pm25 - s.pm25)
              - (self.K_DEP + (self.K_PURIFIER if i.purifier else 0.0)) * s.pm25)
        dV = (self.E_V0 + N * self.E_V_PER_PERSON + e_v - lam * (s.tvoc - o.tvoc)
              - (self.K_CARBON if i.purifier else 0.0) * s.tvoc)
        dT = ((N * self.Q_PERSON + self.Q_EQUIP) / self.C_TH
              - (lam / 3.0 + self.U_ENV) * (s.temp - o.temp)
              - (self.K_AC * (s.temp - self.T_SET) if i.ac else 0.0)
              + (self.K_HEAT * max(0.0, self.T_HEAT - s.temp) if i.heater else 0.0))
        rh_out = self.outdoor_rh_indoors(s.temp) if self.true_humidity else o.rh
        dH = (N * self.M_PERSON - lam * (s.rh - rh_out)
              - (self.K_DRY * (s.rh - 50.0) if i.ac else 0.0))
        if self.true_humidity:      # warming the same air lowers its relative humidity
            dH -= s.rh * 17.62 * 243.12 / (243.12 + s.temp) ** 2 * dT

        r = self.rng
        s.co2 = max(380.0, s.co2 + dC * h + r.gauss(0, 0.15) * math.sqrt(h))
        s.pm25 = max(0.5, s.pm25 + dP * h + r.gauss(0, 0.02) * math.sqrt(h))
        s.tvoc = max(5.0, s.tvoc + dV * h + r.gauss(0, 0.05) * math.sqrt(h))
        s.temp = s.temp + dT * h + r.gauss(0, 0.002) * math.sqrt(h)
        s.rh = min(99.0, max(5.0, s.rh + dH * h + r.gauss(0, 0.004) * math.sqrt(h)))

        for p in self.pulses:
            p.remaining -= h
        self.pulses = [p for p in self.pulses if p.remaining > 0]
