"""LIF Spiking Neural Network inference: 5 -> 32 -> 16 -> 3 (survey Eq. 2).

    U_j[t] = beta * U_j[t-1] + sum_i w_ij * s_i[t]
    S_j[t] = H(U_j[t] - V_th);   U_j[t] <- 0 after a spike (reset to zero)

Input encoding (stored with the weights):
  direct  the normalised reading is fed as input current at every step.  This is the
          encoding of the shipped model.
  rate    input neuron p fires at step t with probability x_hat[t, p].  Randomness comes
          from a xorshift32 generator seeded by the window sequence number.
Both are implemented identically in the ESP32 firmware (cogniaq_core.h), so device and
server give the same prediction for the same window ("parity check").

All arithmetic is IEEE-754 double in the same accumulation order as the C code.
Predicted class = argmax of output spike counts; ties are broken by the summed
output membrane potential, then towards the more cautious (higher-risk) class.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass

from .config import SNN_BETA, SNN_VTH, WINDOW, RISK_LABELS

MASK32 = 0xFFFFFFFF


class XorShift32:
    def __init__(self, seed: int):
        s = (seed * 2654435761 + 0x9E3779B9) & MASK32
        self.x = s if s != 0 else 0x12345678

    def next_u32(self) -> int:
        x = self.x
        x ^= (x << 13) & MASK32
        x ^= x >> 17
        x ^= (x << 5) & MASK32
        self.x = x & MASK32
        return self.x

    def uniform(self) -> float:
        return (self.next_u32() >> 8) * (1.0 / 16777216.0)


@dataclass
class SNNResult:
    cls: int
    label: str
    counts: list
    in_spikes: list       # [T][5]
    h1_spikes: list       # [T][32]
    h2_spikes: list       # [T][16]
    out_spikes: list      # [T][3]
    out_mem: list         # [T][3] membrane before reset
    h1_rate: float
    h2_rate: float
    synops: int           # synaptic operations actually executed (event-driven)

    def to_dict(self, full: bool = True) -> dict:
        d = {"cls": self.cls, "label": self.label, "counts": self.counts,
             "h1_rate": round(self.h1_rate, 4), "h2_rate": round(self.h2_rate, 4),
             "synops": self.synops}
        if full:
            d.update({"in_spikes": self.in_spikes, "h1_spikes": self.h1_spikes,
                      "h2_spikes": self.h2_spikes, "out_spikes": self.out_spikes,
                      "out_mem": [[round(v, 4) for v in row] for row in self.out_mem]})
        return d


class SNN:
    def __init__(self, weights: dict):
        self.W = [weights["W1"], weights["W2"], weights["W3"]]
        self.beta = float(weights.get("beta", SNN_BETA))
        self.vth = float(weights.get("vth", SNN_VTH))
        self.encoding = weights.get("encoding", "rate")
        self.meta = {k: v for k, v in weights.items() if k not in ("W1", "W2", "W3")}

    @classmethod
    def load(cls, path: str | None = None) -> "SNN":
        if path is None:
            path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "model", "artifacts", "snn_weights.json")
        with open(path, "r", encoding="utf-8") as f:
            return cls(json.load(f))

    def _layer(self, W, s_in, U, analog=False):
        n_out = len(W[0])
        beta, vth = self.beta, self.vth
        spikes = [0] * n_out
        pre = [0.0] * n_out
        ops = 0
        active = [i for i, s in enumerate(s_in) if s]
        for j in range(n_out):
            acc = 0.0
            if analog:
                for i in range(len(s_in)):
                    acc += W[i][j] * s_in[i]
            else:
                for i in active:
                    acc += W[i][j]
            ops += len(s_in) if analog else len(active)
            u = beta * U[j] + acc
            pre[j] = u
            if u >= vth:
                spikes[j] = 1
                U[j] = 0.0
            else:
                U[j] = u
        return spikes, pre, ops

    def infer(self, window_norm: list, seq: int) -> SNNResult:
        """window_norm: list of WINDOW rows, each [co2, pm25, temp, rh, tvoc] in [0,1]."""
        assert len(window_norm) == WINDOW
        rng = XorShift32(seq)
        U1 = [0.0] * len(self.W[0][0])
        U2 = [0.0] * len(self.W[1][0])
        U3 = [0.0] * len(self.W[2][0])
        ins, h1s, h2s, outs, mems = [], [], [], [], []
        counts = [0, 0, 0]
        memsum = [0.0, 0.0, 0.0]
        ops = 0
        direct = self.encoding == "direct"
        for t in range(WINDOW):
            if direct:
                s0 = [float(v) for v in window_norm[t]]
            else:
                s0 = [1 if rng.uniform() < window_norm[t][p] else 0 for p in range(5)]
            s1, _, o1 = self._layer(self.W[0], s0, U1, analog=direct)
            s2, _, o2 = self._layer(self.W[1], s1, U2)
            s3, pre3, o3 = self._layer(self.W[2], s2, U3)
            ops += o1 + o2 + o3
            for k in range(3):
                counts[k] += s3[k]
                memsum[k] += pre3[k]
            ins.append(s0); h1s.append(s1); h2s.append(s2); outs.append(s3); mems.append(pre3)
        best = 0
        for k in (1, 2):
            if (counts[k] > counts[best]
                    or (counts[k] == counts[best] and memsum[k] > memsum[best])
                    or (counts[k] == counts[best] and memsum[k] == memsum[best])):
                best = k
        h1_rate = sum(map(sum, h1s)) / (WINDOW * len(U1))
        h2_rate = sum(map(sum, h2s)) / (WINDOW * len(U2))
        return SNNResult(best, RISK_LABELS[best], counts, ins, h1s, h2s, outs, mems,
                         h1_rate, h2_rate, ops)
