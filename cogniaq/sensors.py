"""Sensor models with datasheet behaviour and on-the-wire protocols.

MH-Z19B  NDIR CO2, UART 9600 8N1. Host sends FF 01 86 00 00 00 00 00 79, sensor
         answers FF 86 HH LL TT SS U U CS (CO2 = HH*256+LL, CS = (~sum(1..7))+1).
         Accuracy +-(50 ppm + 5 %), T90 < 120 s.
SDS011   laser PM sensor, UART 9600 8N1, 10-byte frame
         AA C0 P25L P25H P10L P10H ID1 ID2 CS AB, PM = value/10, CS = sum(2..7).
DHT22    single-wire, 40 bits: RH*10 (16) | T*10 (16, MSB = sign) | checksum (8).
         +-0.5 C, +-2 %RH, minimum read period 2 s.
MQ-135   metal-oxide gas sensor on a 5 V module (RL = 10 k), AO -> 10k/20k divider
         -> ESP32 GPIO34 (ADC1_CH6, 12-bit, 11 dB attenuation).
         Rs/R0 = 3.6 * (c/100 + 1)^-0.45  (TVOC-equivalent ppb, fitted to the
         datasheet curve); firmware inverts this to report ppb.
"""

from __future__ import annotations

import math
import random

MQ_VC = 5.0
MQ_RL = 10_000.0
MQ_R0 = 20_000.0
MQ_A = 3.6
MQ_B = -0.45
DIVIDER = 2.0 / 3.0
ADC_VREF = 3.3
ADC_MAX = 4095


def mhz19_frame(ppm: int, temp_c: float) -> bytes:
    hh, ll = (ppm >> 8) & 0xFF, ppm & 0xFF
    body = [0x86, hh, ll, int(temp_c + 40) & 0xFF, 0x00, 0x00, 0x00]
    cs = ((0xFF - (sum(body) & 0xFF)) + 1) & 0xFF
    return bytes([0xFF] + body + [cs])


def mhz19_parse(frame: bytes) -> int | None:
    if len(frame) != 9 or frame[0] != 0xFF or frame[1] != 0x86:
        return None
    cs = ((0xFF - (sum(frame[1:8]) & 0xFF)) + 1) & 0xFF
    if cs != frame[8]:
        return None
    return frame[2] * 256 + frame[3]


def sds011_frame(pm25: float, pm10: float, dev_id: int = 0xA1B2) -> bytes:
    p25 = max(0, min(9999, int(round(pm25 * 10))))
    p10 = max(0, min(9999, int(round(pm10 * 10))))
    d = [p25 & 0xFF, p25 >> 8, p10 & 0xFF, p10 >> 8, dev_id >> 8, dev_id & 0xFF]
    return bytes([0xAA, 0xC0] + d + [sum(d) & 0xFF, 0xAB])


def sds011_parse(frame: bytes):
    if len(frame) != 10 or frame[0] != 0xAA or frame[1] != 0xC0 or frame[9] != 0xAB:
        return None
    if (sum(frame[2:8]) & 0xFF) != frame[8]:
        return None
    return (frame[2] | frame[3] << 8) / 10.0, (frame[4] | frame[5] << 8) / 10.0


def dht22_frame(rh: float, t: float) -> bytes:
    h = int(round(rh * 10)) & 0xFFFF
    tt = int(round(abs(t) * 10)) & 0x7FFF
    if t < 0:
        tt |= 0x8000
    b = [h >> 8, h & 0xFF, tt >> 8, tt & 0xFF]
    return bytes(b + [sum(b) & 0xFF])


def dht22_parse(frame: bytes):
    if len(frame) != 5 or (sum(frame[:4]) & 0xFF) != frame[4]:
        return None
    rh = (frame[0] << 8 | frame[1]) / 10.0
    traw = frame[2] << 8 | frame[3]
    t = (traw & 0x7FFF) / 10.0
    return rh, (-t if traw & 0x8000 else t)


def mq135_adc_from_ppb(ppb: float) -> float:
    ratio = MQ_A * (max(ppb, 0.0) / 100.0 + 1.0) ** MQ_B
    rs = MQ_R0 * ratio
    vout = MQ_VC * MQ_RL / (MQ_RL + rs)
    return vout * DIVIDER / ADC_VREF * ADC_MAX


def mq135_ppb_from_adc(raw: int) -> float:
    """Exactly what the firmware does (cogniaq_core.h: mq135_ppb)."""
    v_adc = raw * ADC_VREF / ADC_MAX
    vout = v_adc / DIVIDER
    if vout < 0.01:
        return 0.0
    rs = MQ_RL * (MQ_VC - vout) / vout
    ratio = rs / MQ_R0
    c = 100.0 * ((ratio / MQ_A) ** (1.0 / MQ_B) - 1.0)
    return max(0.0, c)


class SensorSuite:
    """Converts the true room state into what each physical sensor reports."""

    def __init__(self, seed: int | None = None):
        self.rng = random.Random(seed)
        self.lag = None
        self.co2_bias = self.rng.uniform(-25.0, 25.0)         # per-unit calibration offset
        self.pm_gain = self.rng.uniform(0.94, 1.08)
        self.t_bias = self.rng.uniform(-0.3, 0.3)
        self.rh_bias = self.rng.uniform(-1.5, 1.5)
        self.frames = {}
        self.raw = {}

    def read(self, true: dict, dt_room: float) -> dict:
        tau = {"co2": 40.0, "pm25": 12.0, "temp": 25.0, "rh": 18.0, "tvoc": 30.0}
        if self.lag is None:
            self.lag = dict(true)
        for k, v in true.items():
            a = 1.0 - math.exp(-dt_room / tau[k])
            self.lag[k] += a * (v - self.lag[k])
        L, r = self.lag, self.rng

        co2 = int(round(L["co2"] + self.co2_bias + r.gauss(0, 6.0 + 0.008 * L["co2"])))
        co2 = max(0, min(5000, co2))
        pm25 = max(0.0, L["pm25"] * self.pm_gain + r.gauss(0, 0.6 + 0.03 * L["pm25"]))
        pm10 = pm25 * r.uniform(1.25, 1.45)
        t = L["temp"] + self.t_bias + r.gauss(0, 0.08)
        rh = min(99.9, max(0.0, L["rh"] + self.rh_bias + r.gauss(0, 0.35)))
        adc = int(round(mq135_adc_from_ppb(L["tvoc"]) + r.gauss(0, 6.0)))
        adc = max(0, min(ADC_MAX, adc))

        f_co2 = mhz19_frame(co2, t)
        f_pm = sds011_frame(pm25, pm10)
        f_dht = dht22_frame(rh, t)
        self.frames = {"mhz19": f_co2.hex(" ").upper(), "sds011": f_pm.hex(" ").upper(),
                       "dht22": f_dht.hex(" ").upper()}
        self.raw = {"mq135_adc": adc, "pm10": round(pm10, 1)}

        # decode exactly like the firmware does
        co2_d = mhz19_parse(f_co2)
        pm_d = sds011_parse(f_pm)
        rh_d, t_d = dht22_parse(f_dht)
        tvoc_d = mq135_ppb_from_adc(adc)
        return {"co2": float(co2_d), "pm25": pm_d[0], "temp": t_d, "rh": rh_d,
                "tvoc": round(tvoc_d, 1)}
