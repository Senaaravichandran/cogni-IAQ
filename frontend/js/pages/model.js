import { $, PARAMS, PNAME, PNAME_TXT, LABELS, RISK_COLOR, fmt, api } from "../util.js";
import { raster, heatmap, lineChart, divergent } from "../charts.js";

let root, weights = null;

export default {
  mount(el, S) {
    root = el;
    el.innerHTML = `
    <div class="grid kpis" id="kpis"></div>
    <div class="grid model-live" style="margin-top:14px">
      <div class="card">
        <div class="card-h"><h3>Live inference</h3><span class="sub" id="liveSub">waiting for a full window</span>
          <div class="right"><span id="livePred"></span></div></div>
        <div class="card-b">
          <div class="eyebrow" style="margin-bottom:6px">10 × 5 temporal window (normalised, Eq. 1) · oldest at top</div>
          <div style="display:grid;grid-template-columns:repeat(5,1fr);font-size:11px;color:var(--muted);margin-bottom:3px;text-align:center">
            ${PARAMS.map((p) => `<span>${PNAME[p]}</span>`).join("")}</div>
          <canvas id="winHeat" style="width:100%;height:230px;display:block;border-radius:6px"></canvas>
          <div class="hr"></div>
          <div class="eyebrow" style="margin-bottom:8px">Spike activity over the 10 time steps (time →)</div>
          <div class="raster-grid">
            <div class="lbl" id="inLbl">Input<br>5 currents</div><canvas id="rIn" style="height:52px"></canvas>
            <div class="lbl">Hidden L1<br>32 LIF</div><canvas id="rH1" style="height:150px"></canvas>
            <div class="lbl">Hidden L2<br>16 LIF</div><canvas id="rH2" style="height:92px"></canvas>
            <div class="lbl">Output<br>3 LIF</div><canvas id="rOut" style="height:48px"></canvas>
          </div>
        </div>
      </div>
      <div class="grid" style="gap:14px">
        <div class="card">
          <div class="card-h"><h3>Network</h3><span class="sub">lit neurons fired in this window</span></div>
          <div class="card-b" style="padding-top:4px"><svg class="netsvg" id="net" viewBox="0 0 620 342"></svg></div>
        </div>
        <div class="card">
          <div class="card-h"><h3>Output neurons</h3><span class="sub">membrane potential U[t] vs threshold V<sub>th</sub></span></div>
          <div class="card-b">
            <div style="height:150px"><canvas id="memChart" style="width:100%;height:100%"></canvas></div>
            <div class="counts" id="counts" style="margin-top:12px"></div>
          </div>
        </div>
      </div>
    </div>
    <div class="grid model-low">
      <div class="card">
        <div class="card-h"><h3>Held-out test</h3><span class="sub" id="evSub"></span></div>
        <div class="card-b"><div class="cm" id="cm"></div><div class="hr"></div><table class="t" id="prf"></table></div>
      </div>
      <div class="card">
        <div class="card-h"><h3>Input-encoding study</h3><span class="sub">same network, same data</span></div>
        <div class="card-b">
          <table class="t" id="encTable"></table>
          <div style="height:150px;margin-top:10px"><canvas id="curve" style="width:100%;height:100%"></canvas></div>
          <div class="legend" style="margin-top:6px"><span><i style="background:#2747c5"></i>direct-current encoding (deployed)</span><span><i style="background:#b0532a"></i>rate (Bernoulli) encoding</span><span class="muted">validation accuracy per epoch</span></div>
        </div>
      </div>
      <div class="card">
        <div class="card-h"><h3>First-layer weights</h3><span class="sub">5 inputs × 32 hidden</span></div>
        <div class="card-b">
          <canvas id="w1" style="width:100%;height:120px;display:block"></canvas>
          <div style="display:grid;grid-template-columns:repeat(5,1fr);font-size:10.5px;color:var(--muted);margin-top:4px"></div>
          <div class="legend" style="margin-top:8px"><span><i style="background:#2747c5"></i>excitatory (w &gt; 0)</span><span><i style="background:#c13a29"></i>inhibitory (w &lt; 0)</span></div>
          <div class="hr"></div>
          <div class="small" id="modelFacts"></div>
        </div>
      </div>
    </div>`;
    api("/api/model").then((m) => { weights = m; static_(S); live(S); });
  },
  update(S, kind) {
    if (!root) return;
    if (kind === "all") static_(S);
    if (kind === "tick" || kind === "all") { live(S); kpis(S); }
  },
  unmount() { root = null; },
};

function kpis(S) {
  const c = S.card || {};
  const te = c.test_exact || {};
  const rb = c.baseline_rule_last_reading || {};
  const p = S.parity || {};
  const pct = p.checked ? ((100 * p.match) / p.checked).toFixed(1) + "%" : "–";
  const items = [
    ["Deployed model", "5-32-16-3", `LIF, ${c.deployed_encoding || ""} input, β ${c.beta}, V<sub>th</sub> ${c.vth}`],
    ["Test accuracy", te.accuracy !== undefined ? (100 * te.accuracy).toFixed(1) + "%" : "–", `${(c.test_samples_evaluated || 0).toLocaleString()} unseen windows`],
    ["Macro-F1", te.macro_f1 !== undefined ? te.macro_f1.toFixed(3) : "–", "LOW / MODERATE / HIGH"],
    ["Rule baseline", rb.accuracy !== undefined ? (100 * rb.accuracy).toFixed(1) + "%" : "–", `macro-F1 ${rb.macro_f1 !== undefined ? rb.macro_f1.toFixed(3) : "–"}`],
    ["Footprint", `${((c.flash_bytes_float32 || 2880) / 1024).toFixed(1)} KB`, `${c.parameters || 720} float32 weights`],
    ["Device parity", pct, `${p.match || 0}/${p.checked || 0} windows identical`],
  ];
  $("#kpis", root).innerHTML = items.map(([k, v, s]) => `<div class="card kpi"><div class="eyebrow">${k}</div><div class="v">${v}</div><div class="s">${s}</div></div>`).join("");
}

function static_(S) {
  if (!root) return;
  kpis(S);
  const c = S.card || {};
  const te = c.test_exact;
  if (te) {
    const m = te.confusion;
    const max = Math.max(...m.flat());
    $("#cm", root).innerHTML = `<div class="h"></div>${LABELS.map((l) => `<div class="h">pred ${l === "MODERATE" ? "MOD" : l}</div>`).join("")}` +
      m.map((row, i) => `<div class="h" style="text-align:right">true ${i === 1 ? "MOD" : LABELS[i]}</div>` +
        row.map((v, j) => `<div style="background:${i === j ? `rgba(29,132,86,${0.12 + 0.7 * v / max})` : `rgba(193,58,41,${v ? 0.06 + 0.5 * v / max : 0.03})`};color:${i === j && v / max > 0.5 ? "#fff" : "#16171a"}">${v}</div>`).join("")).join("");
    $("#evSub", root).textContent = `${(c.test_samples_evaluated || 0).toLocaleString()} windows, exact device inference`;
    $("#prf", root).innerHTML = `<tr><th>Class</th><th class="num">Precision</th><th class="num">Recall</th><th class="num">F1</th></tr>` +
      LABELS.map((l, i) => `<tr><td><span style="color:${RISK_COLOR[i]};font-weight:600">${l}</span></td><td class="num mono">${te.precision[i].toFixed(3)}</td><td class="num mono">${te.recall[i].toFixed(3)}</td><td class="num mono">${te.f1[i].toFixed(3)}</td></tr>`).join("");
  }
  const enc = c.encodings || {};
  const rb = c.baseline_rule_last_reading || {};
  const row = (name, m, extra, dep) => `<tr${dep ? ' class="chosen"' : ""}><td>${name}${dep ? ' <span class="pill accent" style="margin-left:6px">deployed</span>' : ""}</td><td class="num mono">${m ? (100 * m.accuracy).toFixed(1) + "%" : "–"}</td><td class="num mono">${m ? m.macro_f1.toFixed(3) : "–"}</td><td class="num mono">${extra}</td></tr>`;
  $("#encTable", root).innerHTML = `<tr><th>Method</th><th class="num">Accuracy</th><th class="num">Macro-F1</th><th class="num">Syn. events</th></tr>` +
    row("SNN · direct current", enc.direct && enc.direct.test_exact, enc.direct ? Math.round(enc.direct.avg_synops) : "–", c.deployed_encoding === "direct") +
    row("SNN · rate (Bernoulli)", enc.rate && enc.rate.test_exact, enc.rate ? Math.round(enc.rate.avg_synops) : "–", c.deployed_encoding === "rate") +
    row("Rule check (last reading)", rb.accuracy !== undefined ? rb : null, "–", false);
  if (enc.direct && enc.rate) {
    lineChart($("#curve", root), {
      series: [{ data: enc.direct.history.map((h) => h.val_acc * 100), color: "#2747c5", width: 2 },
               { data: enc.rate.history.map((h) => h.val_acc * 100), color: "#b0532a", width: 2 }],
      labels: enc.direct.history.map((h) => "ep " + h.epoch), xTicks: 5, pad: 0.1,
    });
  }
  if (weights) {
    const W1 = weights.W1;
    const amax = Math.max(...W1.flat().map(Math.abs));
    heatmap($("#w1", root), W1, (v) => divergent(v, amax));
    const ds = c.dataset || {};
    $("#modelFacts", root).innerHTML = `
      <div style="display:grid;grid-template-columns:1fr auto;gap:5px 10px">
        <span class="muted">Neuron model</span><span class="mono">LIF, reset-to-zero, no bias</span>
        <span class="muted">Surrogate gradient</span><span class="mono">fast-sigmoid, k=10</span>
        <span class="muted">Training windows</span><span class="mono">${(ds.train || 0).toLocaleString()}</span>
        <span class="muted">Class balance L/M/H</span><span class="mono">${(ds.class_counts || []).join(" / ")}</span>
        <span class="muted">Dense MACs / window</span><span class="mono">${c.dense_macs_per_inference || 7200}</span>
        <span class="muted">Event-driven ops / window</span><span class="mono">${c.avg_synops_per_inference || "–"}</span>
      </div>
      <p class="tiny muted" style="margin:10px 0 0">${c.note || ""} Training data comes from the CognIAQ digital-twin classroom simulator; labels follow the documented rule in <span class="mono">cogniaq/labeling.py</span>.</p>`;
  }
}

function live(S) {
  if (!root) return;
  const t = S.tick;
  if (!t) return;
  const wn = t.window_norm || [];
  const wr = t.window_raw || [];
  if (wn.length) {
    const pad = Array.from({ length: 10 - wn.length }, () => [null, null, null, null, null]);
    const rows = [...pad, ...wn];
    const raws = [...pad, ...wr];
    heatmap($("#winHeat", root), rows, (v) => v === null ? "#f3f2ee" : `rgba(39,71,197,${0.08 + 0.85 * v})`, {
      text: (v, r, c) => (raws[r][c] === null ? "" : fmt(PARAMS[c], raws[r][c])),
      textColor: (v) => (v !== null && v > 0.55 ? "#fff" : "#16171a"),
    });
  }
  const snn = t.snn;
  $("#liveSub", root).textContent = snn ? `window #${t.seq} · ${t.clock} · ${snn.synops} synaptic events` : `buffer ${t.buf}/10`;
  $("#livePred", root).innerHTML = snn ? `<span class="pill ${["low", "mod", "high"][snn.cls]}">SNN → ${snn.label}</span>` : "";
  if (!snn) return;
  const direct = (S.card && S.card.deployed_encoding) === "direct";
  $("#inLbl", root).innerHTML = direct ? "Input<br>5 currents" : "Input<br>5 spikes";
  raster($("#rIn", root), snn.in_spikes, "#16171a", { analog: direct });
  raster($("#rH1", root), snn.h1_spikes, "#2747c5");
  raster($("#rH2", root), snn.h2_spikes, "#0d6d76");
  raster($("#rOut", root), snn.out_spikes.map((r) => r.map((v, k) => v * (k + 1))), "#16171a");
  // output raster colouring per class
  const cv = $("#rOut", root), ctx = cv.getContext("2d");
  const w = cv.clientWidth, h = cv.clientHeight, cw = w / 10, ch = h / 3;
  snn.out_spikes.forEach((row, ti) => row.forEach((v, k) => { if (v) { ctx.fillStyle = RISK_COLOR[k]; ctx.fillRect(ti * cw + 2, k * ch + 1.5, cw - 4, ch - 3); } }));
  lineChart($("#memChart", root), {
    series: [0, 1, 2].map((k) => ({ data: snn.out_mem.map((r) => r[k]), color: RISK_COLOR[k], width: 2 })),
    labels: snn.out_mem.map((_, i) => "t" + i), xTicks: 10,
    thresholds: [{ y: 1.0, color: "#16171a", label: "Vth = 1.0" }],
  });
  const tot = Math.max(1, ...snn.counts);
  $("#counts", root).innerHTML = snn.counts.map((c, k) => `
    <div class="countrow"><span style="font-weight:${k === snn.cls ? 600 : 400};color:${RISK_COLOR[k]}">${LABELS[k]}</span>
      <div class="countbar"><i style="width:${(100 * c) / 10}%;background:${RISK_COLOR[k]}"></i></div>
      <span class="mono" style="text-align:right">${c}</span></div>`).join("") +
    `<div class="tiny muted">Predicted class = output neuron with the most spikes over the window (ties: higher summed membrane potential). Device counts: <span class="mono">${t.device_snn ? t.device_snn.counts.join("/") : "–"}</span></div>`;
  net(snn);
}

function net(snn) {
  const sizes = [5, 32, 16, 3];
  const xs = [100, 248, 384, 506];
  const pos = sizes.map((n, l) => Array.from({ length: n }, (_, i) => [xs[l], 16 + (i * 290) / (n - 1)]));
  const act = [
    snn.in_spikes[0].map((_, j) => snn.in_spikes.reduce((s, r) => s + (r[j] ? 1 : 0), 0)),
    snn.h1_spikes[0].map((_, j) => snn.h1_spikes.reduce((s, r) => s + r[j], 0)),
    snn.h2_spikes[0].map((_, j) => snn.h2_spikes.reduce((s, r) => s + r[j], 0)),
    snn.counts,
  ];
  let svg = "";
  for (let l = 0; l < 3; l++) {
    for (let i = 0; i < sizes[l]; i++) {
      for (let j = 0; j < sizes[l + 1]; j++) {
        const on = act[l][i] > 0 && act[l + 1][j] > 0;
        const [x1, y1] = pos[l][i], [x2, y2] = pos[l + 1][j];
        svg += `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${on ? (l === 2 ? RISK_COLOR[j] : "#2747c5") : "#16171a"}" stroke-opacity="${on ? 0.22 : 0.035}" stroke-width="${on ? 0.9 : 0.6}"/>`;
      }
    }
  }
  const labels = ["Input", "Hidden L1", "Hidden L2", "Output"];
  sizes.forEach((n, l) => {
    const r = l === 1 ? 3.6 : l === 2 ? 5 : 7;
    pos[l].forEach(([x, y], i) => {
      const a = act[l][i];
      const fill = a ? (l === 3 ? RISK_COLOR[i] : l === 0 ? "#16171a" : "#2747c5") : "#fff";
      const op = a ? Math.min(1, 0.35 + a / 10) : 1;
      svg += `<circle cx="${x}" cy="${y}" r="${r}" fill="${fill}" fill-opacity="${op}" stroke="${a ? fill : "#bdbab0"}" stroke-width="1"/>`;
    });
    svg += `<text x="${xs[l]}" y="334" text-anchor="middle" font-size="10.5" fill="#777a81" font-family="Plex Sans">${labels[l]} · ${n}</text>`;
  });
  PARAMS.forEach((p, i) => { svg += `<text x="${xs[0] - 14}" y="${pos[0][i][1] + 3.5}" text-anchor="end" font-size="10.5" fill="#3f4248" font-family="Plex Mono">${PNAME_TXT[p]}</text>`; });
  LABELS.forEach((l, i) => { svg += `<text x="${xs[3] + 14}" y="${pos[3][i][1] + 3.5}" font-size="10.5" fill="${RISK_COLOR[i]}" font-weight="600" font-family="Plex Sans">${l} ${snn.counts[i]}</text>`; });
  $("#net", root).innerHTML = svg;
}
