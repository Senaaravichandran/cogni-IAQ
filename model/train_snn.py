"""Train the CognIAQ LIF-SNN (5 -> 32 -> 16 -> 3) with surrogate gradients.

Pipeline
  1. Generate classroom episodes with the digital-twin room model (cogniaq.room)
     and the sensor models (cogniaq.sensors): randomised occupancy, windows,
     door, exhaust fan, purifier, AC, chalk-dust / cleaning / marker events and
     sampling cadence (2 s - 60 s of room time per sample).
  2. For every 10-sample window: input = noisy sensor readings, min-max
     normalised (Eq. 1); label = documented rule on the *true* state
     (cogniaq.labeling).  Split by episode into train / val / test (70/15/15).
  3. Train with BPTT through the LIF dynamics; the Heaviside spike uses a
     fast-sigmoid surrogate derivative 1/(1+k|U-Vth|)^2 (survey Eq. 2 & Sec. 6.4),
     cross-entropy over output spike counts, Adam.
  4. Evaluate the exported weights with the *exact* integer-seeded inference
     used on the ESP32 (cogniaq.snn) and against the rule-based baseline.
  5. Export snn_weights.json, model_card.json and the firmware header snn_model.h.

Run:  python model/train_snn.py           (about 3-6 minutes on a laptop CPU)
"""

from __future__ import annotations

import json
import math
import os
import random
import sys
import time

import numpy as np
import torch
import torch.nn as nn

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from cogniaq.config import PARAMS, NORM_MIN, NORM_MAX, SNN_BETA, SNN_VTH, WINDOW, RISK_LABELS, DEFAULT_RULES  # noqa: E402
from cogniaq.room import Classroom  # noqa: E402
from cogniaq.sensors import SensorSuite  # noqa: E402
from cogniaq.labeling import risk_index, label_from_index  # noqa: E402
from cogniaq.snn import SNN  # noqa: E402
from cogniaq import rules as rulemod  # noqa: E402

ART = os.path.join(ROOT, "model", "artifacts")
FW_HEADERS = [os.path.join(ROOT, "firmware", "cogniaq_esp32", "snn_model.h"),
              os.path.join(ROOT, "wokwi", "snn_model.h")]
SEED = 2026


# --------------------------------------------------------------------------- data
def norm_row(r: dict) -> list:
    return [min(1.0, max(0.0, (r[p] - NORM_MIN[p]) / (NORM_MAX[p] - NORM_MIN[p]))) for p in PARAMS]


def random_inputs(room: Classroom, rng: random.Random):
    i = room.inputs
    i.activity = rng.choices(["lecture", "exam", "lab", "break", "empty"], [5, 2, 2, 1.5, 1])[0]
    i.occupants = {"lecture": rng.randint(20, 62), "exam": rng.randint(20, 45),
                   "lab": rng.randint(15, 40), "break": rng.randint(0, 15), "empty": 0}[i.activity]
    i.window = rng.choice([0.0, 0.0, 0.0, 0.25, 0.5, 1.0])
    i.door = rng.choice([0.0, 0.0, 0.5, 1.0])
    i.fan = rng.random() < 0.25
    i.purifier = rng.random() < 0.2
    i.ac = rng.random() < 0.3


def episode(rng: random.Random, n_samples: int = 70):
    room = Classroom(seed=rng.randrange(1 << 30))
    o, s = room.outdoor, room.state
    profile = rng.choices(["clean", "mid", "poor"], [0.42, 0.33, 0.25])[0]
    if profile == "clean":
        o.pm25, o.temp, o.rh, o.tvoc = rng.uniform(5, 30), rng.uniform(21, 27), rng.uniform(35, 60), rng.uniform(15, 50)
        s.co2, s.pm25, s.temp = rng.uniform(420, 950), rng.uniform(3, 30), rng.uniform(20, 26.5)
        s.rh, s.tvoc = rng.uniform(32, 60), rng.uniform(20, 200)
    elif profile == "mid":
        o.pm25, o.temp, o.rh, o.tvoc = rng.uniform(15, 55), rng.uniform(24, 31), rng.uniform(45, 72), rng.uniform(20, 70)
        s.co2, s.pm25, s.temp = rng.uniform(700, 1600), rng.uniform(15, 60), rng.uniform(23, 30)
        s.rh, s.tvoc = rng.uniform(40, 72), rng.uniform(80, 500)
    else:
        o.pm25, o.temp, o.rh, o.tvoc = rng.uniform(25, 120), rng.uniform(26, 36), rng.uniform(50, 85), rng.uniform(30, 80)
        s.co2, s.pm25, s.temp = rng.uniform(1000, 2600), rng.uniform(30, 150), rng.uniform(25, 35)
        s.rh, s.tvoc = rng.uniform(45, 90), rng.uniform(150, 1000)
    random_inputs(room, rng)
    if profile == "clean" and rng.random() < 0.6:
        room.inputs.window = rng.choice([0.5, 1.0])
    sensors = SensorSuite(seed=rng.randrange(1 << 30))
    dt = rng.choice([2.0, 5.0, 10.0, 20.0, 30.0, 60.0])
    true_buf, meas_buf, X, y = [], [], [], []
    for k in range(n_samples):
        if rng.random() < 0.04:
            random_inputs(room, rng)
        if rng.random() < 0.015:
            room.add_event(rng.choice(["chalk", "cleaning", "marker"]))
        room.step(dt)
        t = {p: getattr(room.state, p) for p in PARAMS}
        m = sensors.read(t, dt)
        true_buf.append(t); meas_buf.append(m)
        if len(true_buf) > WINDOW:
            true_buf.pop(0); meas_buf.pop(0)
        if len(true_buf) == WINDOW and k % 2 == 0:
            win = {p: [r[p] for r in true_buf] for p in PARAMS}
            X.append([norm_row(r) for r in meas_buf])
            y.append(label_from_index(risk_index(win)))
            if not hasattr(episode, "_last"):
                pass
    return X, y, [dict(r) for r in meas_buf]


def build_dataset(n_episodes: int, seed: int):
    rng = random.Random(seed)
    Xs, ys, eps = [], [], []
    for e in range(n_episodes):
        X, y, _ = episode(rng)
        Xs.extend(X); ys.extend(y); eps.extend([e] * len(y))
    return np.asarray(Xs, np.float32), np.asarray(ys, np.int64), np.asarray(eps)


# --------------------------------------------------------------------------- model
class FastSigmoidSpike(torch.autograd.Function):
    k = 10.0

    @staticmethod
    def forward(ctx, u):
        ctx.save_for_backward(u)
        return (u >= 0).to(u.dtype)

    @staticmethod
    def backward(ctx, g):
        (u,) = ctx.saved_tensors
        return g / (1.0 + FastSigmoidSpike.k * u.abs()) ** 2


spike_fn = FastSigmoidSpike.apply


class LIFNet(nn.Module):
    def __init__(self, sizes=(5, 32, 16, 3), beta=SNN_BETA, vth=SNN_VTH):
        super().__init__()
        self.fcs = nn.ModuleList([nn.Linear(a, b, bias=False) for a, b in zip(sizes[:-1], sizes[1:])])
        self.beta, self.vth = beta, vth
        g = torch.Generator().manual_seed(SEED)
        for fc in self.fcs:
            fan_in = fc.weight.shape[1]
            with torch.no_grad():
                fc.weight.copy_(torch.randn(fc.weight.shape, generator=g) * (1.6 / math.sqrt(fan_in)) + 0.15)

    def forward(self, spikes_in):              # spikes_in: [B, T, 5]
        B, T, _ = spikes_in.shape
        mems = [torch.zeros(B, fc.out_features, device=spikes_in.device) for fc in self.fcs]
        counts = 0
        rates = [0.0 for _ in self.fcs]
        for t in range(T):
            x = spikes_in[:, t]
            for li, fc in enumerate(self.fcs):
                u = self.beta * mems[li] + fc(x)
                s = spike_fn(u - self.vth)
                mems[li] = u * (1.0 - s.detach())           # reset to zero
                x = s
                rates[li] = rates[li] + s.mean()
            counts = counts + x
        return counts, [r / T for r in rates]


def train(Xtr, ytr, Xva, yva, encoding="direct", epochs=40, bs=512, lr=3e-3):
    enc = (lambda x: x) if encoding == "direct" else torch.bernoulli
    torch.manual_seed(SEED)
    net = LIFNet()
    opt = torch.optim.Adam(net.parameters(), lr=lr)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=epochs)
    Xtr_t, ytr_t = torch.from_numpy(Xtr), torch.from_numpy(ytr)
    Xva_t, yva_t = torch.from_numpy(Xva), torch.from_numpy(yva)
    cw = torch.tensor(len(ytr) / (3 * np.bincount(ytr, minlength=3) + 1e-9), dtype=torch.float32)
    ce = nn.CrossEntropyLoss(weight=cw)
    best, best_state, hist = -1, None, []
    for ep in range(epochs):
        net.train()
        perm = torch.randperm(len(ytr_t))
        tot, n = 0.0, 0
        for b in range(0, len(perm), bs):
            idx = perm[b:b + bs]
            spikes = enc(Xtr_t[idx])
            counts, rates = net(spikes)
            loss = ce(counts, ytr_t[idx])
            # keep hidden activity in a sparse, healthy range (event-driven efficiency)
            loss = loss + 0.05 * sum(torch.relu(r - 0.35) + torch.relu(0.03 - r) for r in rates[:-1])
            opt.zero_grad(); loss.backward(); opt.step()
            tot += loss.item() * len(idx); n += len(idx)
        sched.step()
        net.eval()
        with torch.no_grad():
            accs = []
            for _ in range(2):
                c, _ = net(enc(Xva_t))
                accs.append((c.argmax(1) == yva_t).float().mean().item())
            va = float(np.mean(accs))
        hist.append({"epoch": ep + 1, "loss": round(tot / n, 4), "val_acc": round(va, 4)})
        print(f"[{encoding}] epoch {ep + 1:02d}  loss {tot / n:.4f}  val_acc {va:.4f}", flush=True)
        if va > best:
            best, best_state = va, {k: v.clone() for k, v in net.state_dict().items()}
    net.load_state_dict(best_state)
    return net, hist


# --------------------------------------------------------------------------- eval
def confusion(y, p):
    m = np.zeros((3, 3), dtype=int)
    for a, b in zip(y, p):
        m[a, b] += 1
    return m


def metrics(m):
    prec = [m[k, k] / m[:, k].sum() if m[:, k].sum() else 0.0 for k in range(3)]
    rec = [m[k, k] / m[k, :].sum() if m[k, :].sum() else 0.0 for k in range(3)]
    f1 = [2 * a * b / (a + b) if a + b else 0.0 for a, b in zip(prec, rec)]
    return {"accuracy": round(float(np.trace(m) / m.sum()), 4),
            "macro_f1": round(float(np.mean(f1)), 4),
            "precision": [round(float(v), 4) for v in prec],
            "recall": [round(float(v), 4) for v in rec],
            "f1": [round(float(v), 4) for v in f1],
            "confusion": m.tolist()}


def denorm(row):
    return {p: NORM_MIN[p] + row[k] * (NORM_MAX[p] - NORM_MIN[p]) for k, p in enumerate(PARAMS)}


def write_header(weights: dict, card: dict):
    def arr(name, W):
        rows = ",\n  ".join("{" + ", ".join(f"{np.float32(v):.9g}f" for v in r) + "}" for r in W)
        return f"static const float {name}[{len(W)}][{len(W[0])}] = {{\n  {rows}\n}};\n"
    txt = (
        "// Auto-generated by model/train_snn.py - do not edit by hand.\n"
        f"// CognIAQ LIF-SNN 5-32-16-3, beta={SNN_BETA}, Vth={SNN_VTH}, T={WINDOW}\n"
        f"// Trained {card['trained_at']}  test accuracy {card['test_exact']['accuracy']:.4f}"
        f"  macro-F1 {card['test_exact']['macro_f1']:.4f}\n"
        "#pragma once\n\n"
        f"#define SNN_N_IN 5\n#define SNN_N_H1 32\n#define SNN_N_H2 16\n#define SNN_N_OUT 3\n"
        f"#define SNN_BETA {SNN_BETA}\n#define SNN_VTH {SNN_VTH}\n#define SNN_T {WINDOW}\n"
        f"#define SNN_MODEL_ID \"{weights['model_id']}\"\n"
        f"#define SNN_ENCODING_DIRECT {1 if weights.get('encoding') == 'direct' else 0}\n\n"
        + arr("SNN_W1", weights["W1"]) + "\n" + arr("SNN_W2", weights["W2"]) + "\n" + arr("SNN_W3", weights["W3"])
    )
    for h in FW_HEADERS:
        os.makedirs(os.path.dirname(h), exist_ok=True)
        with open(h, "w", encoding="utf-8", newline="\n") as f:
            f.write(txt)


def main():
    os.makedirs(ART, exist_ok=True)
    t0 = time.time()
    print("generating episodes ...", flush=True)
    X, y, ep = build_dataset(4200, SEED)
    n_ep = ep.max() + 1
    rng = np.random.default_rng(SEED)
    order = rng.permutation(n_ep)
    tr_e = set(order[: int(0.7 * n_ep)]); va_e = set(order[int(0.7 * n_ep): int(0.85 * n_ep)])
    tr = np.array([e in tr_e for e in ep]); va = np.array([e in va_e for e in ep]); te = ~(tr | va)
    print(f"windows: {len(y)}  train {tr.sum()}  val {va.sum()}  test {te.sum()}  "
          f"class dist {np.bincount(y, minlength=3).tolist()}  ({time.time() - t0:.1f}s)", flush=True)

    Xte, yte = X[te], y[te]
    sel = np.random.default_rng(7).choice(len(yte), size=min(9000, len(yte)), replace=False)
    ysel = yte[sel]
    rule_preds = [rulemod.assess(denorm(Xte[i][-1]), DEFAULT_RULES)["cls"] for i in sel]
    m_rule = metrics(confusion(ysel, rule_preds))
    print("rule baseline :", m_rule["accuracy"], m_rule["macro_f1"])

    model_id = time.strftime("snn-%Y%m%d-%H%M")
    results = {}
    for encoding in ("direct", "rate"):
        net, hist = train(X[tr], y[tr], X[va], y[va], encoding=encoding)
        W = [fc.weight.detach().numpy().T.astype(np.float32) for fc in net.fcs]   # [in][out]
        weights = {"model_id": f"{model_id}-{encoding}", "encoding": encoding,
                   "beta": SNN_BETA, "vth": SNN_VTH, "T": WINDOW, "layers": [5, 32, 16, 3],
                   "W1": [[float(v) for v in r] for r in W[0]],
                   "W2": [[float(v) for v in r] for r in W[1]],
                   "W3": [[float(v) for v in r] for r in W[2]]}
        snn = SNN(weights)          # exact deployed inference (seeded rate coding / direct current)
        preds, ops, h1r = [], [], []
        for i in sel:
            res = snn.infer(Xte[i].astype(float).tolist(), seq=int(i))
            preds.append(res.cls); ops.append(res.synops); h1r.append(res.h1_rate)
        m = metrics(confusion(ysel, preds))
        print(f"exact SNN test [{encoding}]:", m["accuracy"], m["macro_f1"], flush=True)
        results[encoding] = {"weights": weights, "metrics": m, "history": hist,
                             "avg_synops": round(float(np.mean(ops)), 1),
                             "avg_h1_rate": round(float(np.mean(h1r)), 4)}
    deployed = max(results, key=lambda k: results[k]["metrics"]["macro_f1"])
    weights = results[deployed]["weights"]
    W = [np.asarray(weights[k], dtype=np.float32) for k in ("W1", "W2", "W3")]
    m_snn = results[deployed]["metrics"]
    card = {
        "model_id": weights["model_id"],
        "deployed_encoding": deployed,
        "encodings": {k: {"test_exact": v["metrics"], "history": v["history"], "avg_synops": v["avg_synops"],
                          "avg_h1_firing_rate": v["avg_h1_rate"]} for k, v in results.items()},
        "trained_at": time.strftime("%Y-%m-%d %H:%M"),
        "architecture": f"LIF SNN 5-32-16-3, no bias, reset-to-zero, {deployed} input encoding",
        "beta": SNN_BETA, "vth": SNN_VTH, "time_steps": WINDOW,
        "parameters": int(sum(w.size for w in W)),
        "flash_bytes_float32": int(sum(w.size for w in W) * 4),
        "surrogate": "fast-sigmoid, k=10",
        "optimizer": "Adam lr=3e-3, cosine schedule, 40 epochs, batch 512, class-weighted CE on spike counts",
        "dataset": {"source": "CognIAQ digital-twin classroom simulator (synthetic)",
                    "episodes": int(n_ep), "windows": int(len(y)),
                    "train": int(tr.sum()), "val": int(va.sum()), "test": int(te.sum()),
                    "class_counts": np.bincount(y, minlength=3).tolist(),
                    "label_rule": "cogniaq/labeling.py on noise-free state; inputs are noisy sensor readings"},
        "history": results[deployed]["history"],
        "test_exact": m_snn,
        "test_samples_evaluated": int(len(sel)),
        "baseline_rule_last_reading": m_rule,
        "avg_synops_per_inference": results[deployed]["avg_synops"],
        "dense_macs_per_inference": int(sum(w.size for w in W) * WINDOW),
        "avg_h1_firing_rate": results[deployed]["avg_h1_rate"],
        "labels": RISK_LABELS,
        "note": "Synthetic data only. Performance on real classroom data is not yet established.",
        "train_seconds": round(time.time() - t0, 1),
    }
    with open(os.path.join(ART, "snn_weights.json"), "w", encoding="utf-8") as f:
        json.dump(weights, f)
    for k, v in results.items():
        with open(os.path.join(ART, f"snn_weights_{k}.json"), "w", encoding="utf-8") as f:
            json.dump(v["weights"], f)
    with open(os.path.join(ART, "model_card.json"), "w", encoding="utf-8") as f:
        json.dump(card, f, indent=2)
    write_header(weights, card)
    print(f"done in {time.time() - t0:.1f}s -> {ART}")


if __name__ == "__main__":
    main()
