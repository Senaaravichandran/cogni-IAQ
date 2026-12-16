// One detailed page per reading: CO2, PM2.5, TVOC, temperature, humidity.
import { $, $$, PARAMS, PNAME, PNAME_TXT, PUNIT, PCOLOR, PDEC, RISK_COLOR, RISK_CLASS, fmt, api, toast, ICON, severity, wallTime } from "../util.js";
import { lineChart, histogram, curveChart } from "../charts.js";

const INFO = {
  co2: {
    lead: "Exhaled breath. The clearest sign that a full room is not getting enough fresh air.",
    why: [
      "Every person in the room adds CO₂ with each breath. In a closed classroom it climbs steadily from about 420 ppm outdoors, so it works as a live gauge of ventilation.",
      "A 2023 meta-analysis by Fan and colleagues found that performance on complex tasks drops once CO₂ passes 1000 ppm. Satish and colleagues (2012) measured lower decision-making scores at 1000 ppm than at 600 ppm.",
    ],
    sources: "More people, longer lectures, closed windows and doors.",
    actions: [["open_windows", "window", "Open windows"], ["fan_on", "fan", "Exhaust fan on"]],
    scale: [400, 2500], eps: 3,
    sensor: { name: "MH-Z19B", how: "Non-dispersive infrared: CO₂ absorbs light at 4.26 µm", range: "0 to 5000 ppm", acc: "±(50 ppm + 5 %)", bus: "UART2, 9600 baud", pins: "GPIO16, GPIO17", frame: (h) => h.bus.mhz19_rx, note: "Answers a 9-byte frame with a checksum." },
  },
  pm25: {
    lead: "Fine dust below 2.5 µm. Small enough to reach deep into the lungs.",
    why: [
      "In a classroom it comes from board dusting, sweeping, people moving around and road traffic outside. The WHO 2021 guideline is 15 µg/m³ as a 24-hour average.",
      "Cedeño Laurent and colleagues (2021) tested office workers in six countries. Higher indoor PM2.5 went together with slower responses on attention tests.",
    ],
    sources: "Chalk dust, sweeping, shoes, traffic and smoke coming through windows.",
    actions: [["purifier_on", "filter", "Purifier on"], ["pause_activity", "pause", "Pause dusty activity"]],
    scale: [0, 100], eps: 0.4,
    sensor: { name: "SDS011", how: "Laser scattering: particles crossing the beam flash and are counted", range: "0 to 999.9 µg/m³", acc: "±15 % and ±10 µg/m³", bus: "UART1, 9600 baud", pins: "GPIO4, GPIO5", frame: (h) => h.bus.sds011, note: "Also reports PM10 in the same 10-byte frame." },
  },
  tvoc: {
    lead: "Total volatile organic compounds. Vapours from markers, cleaning agents, paint and people.",
    why: [
      "These gases build up after cleaning or when solvent markers are used, and they clear with fresh air or a carbon filter.",
      "In the COGfx study, Allen and colleagues (2016) recorded cognitive scores 61 % higher on days with low VOC levels than on days with typical office levels.",
    ],
    sources: "Cleaning sprays, whiteboard markers, new furniture, perfume.",
    actions: [["open_windows", "window", "Open windows"], ["purifier_on", "filter", "Purifier on"]],
    scale: [0, 1000], eps: 3,
    sensor: { name: "MQ-135", how: "Heated metal-oxide layer: its resistance falls when gases reach it", range: "Shown as 0 to 1000 ppb", acc: "Indicative, needs clean-air calibration", bus: "ADC1 channel 6, 12 bit", pins: "GPIO34", frame: (h) => `raw ${h.adc.gpio34} = ${h.adc.mv} mV`, note: "Reacts to several gases, so treat it as a trend, not a lab value." },
  },
  temp: {
    lead: "A warm room makes it harder to concentrate, long before it feels unbearable.",
    why: [
      "Body heat, projectors and sun through the windows warm a full classroom by several degrees over a lecture.",
      "Wargocki and colleagues (2019) combined 18 school studies and estimated that cooling a classroom from 30 °C to 20 °C improves performance on school tasks by about 20 %.",
    ],
    sources: "People, projectors and PCs, direct sun, hot outdoor air.",
    actions: [["ac_on", "wind", "Switch AC on"], ["fan_on", "fan", "Exhaust fan on"]],
    scale: [16, 35], eps: 0.04,
    sensor: { name: "DHT22", how: "Thermistor read by a small chip inside the sensor", range: "-40 to 80 °C", acc: "±0.5 °C", bus: "Single wire, 40 bits", pins: "GPIO15", frame: (h) => h.bus.dht22, note: "One reading every 2 seconds, shared with humidity." },
  },
  rh: {
    lead: "Comfort sits between 30 and 60 %. Above that, heat feels heavier and mould can grow.",
    why: [
      "People add moisture as they breathe, so humidity rises with occupancy. The US EPA advises keeping indoor air below 60 %.",
      "Very dry air irritates eyes and throat. Humid air slows the evaporation of sweat, which makes a warm room feel warmer than it is.",
    ],
    sources: "Breathing, wet weather, mopping, air conditioning (which dries the air).",
    actions: [["ac_on", "wind", "Switch AC on"], ["open_windows", "window", "Open windows"]],
    scale: [15, 90], eps: 0.25,
    sensor: { name: "DHT22", how: "Polymer film whose capacitance changes with moisture", range: "0 to 100 %RH", acc: "±2 %RH", bus: "Single wire, 40 bits", pins: "GPIO15", frame: (h) => h.bus.dht22, note: "One reading every 2 seconds, shared with temperature." },
  },
};
const WORD = ["Good", "Elevated", "High"];
const RANGES = [["15", "15 min"], ["60", "1 hour"], ["0", "All"]];
let range = "60";

const mean = (a) => a.reduce((s, v) => s + v, 0) / a.length;
function pearson(a, b) {
  const ma = mean(a), mb = mean(b);
  let sab = 0, saa = 0, sbb = 0;
  for (let i = 0; i < a.length; i++) { const x = a[i] - ma, y = b[i] - mb; sab += x * y; saa += x * x; sbb += y * y; }
  return saa && sbb ? sab / Math.sqrt(saa * sbb) : 0;
}

// zones along the value axis: [from, to, class]
function zones(p, rules) {
  const [lo, hi] = INFO[p].scale, r = rules[p];
  const z = [];
  if (p === "rh") z.push([lo, r.low_high, 2], [r.low_high, r.low, 1], [r.low, r.moderate, 0]);
  else if (p === "temp") z.push([lo, r.low, 1], [r.low, r.moderate, 0]);
  else z.push([lo, r.moderate, 0]);
  z.push([r.moderate, r.high, 1], [r.high, hi, 2]);
  return z.map(([a, b, c]) => [Math.max(lo, Math.min(hi, a)), Math.max(lo, Math.min(hi, b)), c]).filter(([a, b]) => b > a);
}
const statusOf = (p, v, rules) => {
  const r = rules[p];
  if (p === "rh") return v >= r.high || v < r.low_high ? 2 : v >= r.moderate || v < r.low ? 1 : 0;
  if (p === "temp") return v >= r.high ? 2 : v >= r.moderate || v < r.low ? 1 : 0;
  return v >= r.high ? 2 : v >= r.moderate ? 1 : 0;
};

export default function paramPage(p) {
  const I = INFO[p];
  let root = null;

  function visible(S) {
    const h = S.history;
    if (range === "0" || !h.length) return h;
    const end = h[h.length - 1].room_t;
    return h.filter((x) => x.room_t > end - Number(range) * 60 && x.room_t <= end);
  }

  function hero(S) {
    const t = S.tick; if (!t) return;
    const R = S.settings.rules, v = t.r[p], st = t.rule.status[p], slope = t.slopes[p] || 0;
    const el = $("#pHero", root);
    el.dataset.st = RISK_CLASS[st];
    $("#pVal", root).textContent = fmt(p, v);
    $("#pWord", root).textContent = WORD[st];
    const steady = Math.abs(slope) < I.eps;
    const next = slope > 0 ? [R[p].moderate, R[p].high].find((x) => x > v) : undefined;
    const mins = next !== undefined && !steady ? (next - v) / slope : null;
    $("#pTrend", root).textContent = t.buf < 10 ? "Collecting the first 10 samples." : steady ? "Holding steady."
      : `${slope > 0 ? "Rising" : "Falling"} ${Math.abs(slope).toFixed(p === "co2" || p === "tvoc" ? 0 : 2)} ${PUNIT[p]} per minute.${mins !== null && mins < 90 ? ` At this rate it reaches ${next} ${PUNIT[p]} in about ${Math.max(1, Math.round(mins))} min.` : ""}`;
    const [lo, hi] = I.scale;
    $("#pMark", root).style.left = `${Math.max(0, Math.min(100, (100 * (v - lo)) / (hi - lo)))}%`;
  }

  function scale(S) {
    const [lo, hi] = I.scale, z = zones(p, S.settings.rules), pc = (x) => (100 * (x - lo)) / (hi - lo);
    $("#pZones", root).innerHTML = z.map(([a, b, c]) => `<i style="width:${pc(b) - pc(a)}%;background:${RISK_COLOR[c]}"></i>`).join("");
    const marks = [lo, ...z.slice(1).map((x) => x[0]), hi];
    $("#pTicks", root).innerHTML = marks.map((m, i) => `<span style="left:${pc(m)}%" class="${i === 0 ? "first" : i === marks.length - 1 ? "last" : ""}">${m}</span>`).join("");
  }

  function charts(S) {
    const h = visible(S); if (!h.length) return;
    const R = S.settings.rules, vals = h.map((x) => x[p]);
    const lo = Math.min(...vals), hi = Math.max(...vals);
    const thr = [{ y: R[p].moderate, color: RISK_COLOR[1], label: `elevated from ${R[p].moderate}` }, { y: R[p].high, color: RISK_COLOR[2], label: `high from ${R[p].high}` }]
      .filter((x) => x.y <= hi + (hi - lo) * 1.2 + (x.y === R[p].moderate ? 1e9 : 0));
    lineChart($("#pChart", root), {
      series: [{ data: vals, color: PCOLOR[p], width: 2.2, fill: true, name: PNAME_TXT[p] }], labels: h.map((x) => x.clock || ""), thresholds: thr,
      hover: (i) => `${h[i].clock || ""}   ${fmt(p, h[i][p])} ${PUNIT[p]}`, xTicks: 8,
    });
    $("#pCount", root).textContent = `${h.length} samples, ${h[0].clock || ""} to ${h[h.length - 1].clock || ""} room time`;
    const m = mean(vals), sd = Math.sqrt(mean(vals.map((x) => (x - m) ** 2)));
    const share = [0, 1, 2].map((c) => (100 * vals.filter((x) => statusOf(p, x, R) === c).length) / vals.length);
    $("#pStats", root).innerHTML = [["Lowest", lo], ["Average", m], ["Highest", hi], ["Spread (σ)", sd]]
      .map(([k, v]) => `<div><dt>${k}</dt><dd>${v.toFixed(PDEC[p] || (k[0] === "S" ? 1 : 0))} <small>${PUNIT[p]}</small></dd></div>`).join("");
    $("#pShare", root).innerHTML = `<div class="sharebar">${share.map((s, c) => (s ? `<i style="width:${s}%;background:${RISK_COLOR[c]}"></i>` : "")).join("")}</div>
      <div class="sharekey">${share.map((s, c) => `<span><b>${s.toFixed(0)}%</b> ${WORD[c].toLowerCase()}</span>`).join("")}</div>`;
    histogram($("#pHist", root), vals, { colorOf: (x) => RISK_COLOR[statusOf(p, x, R)], dec: PDEC[p] });
    const others = PARAMS.filter((q) => q !== p).map((q) => [q, h.length > 12 ? pearson(vals, h.map((x) => x[q])) : null]);
    $("#pCorr", root).innerHTML = others.map(([q, c]) => `<a class="corr" href="#/${q}"><span>${PNAME[q]}</span>
      <span class="cbar"><i style="${c >= 0 ? `left:50%;width:${50 * c}%` : `right:50%;width:${-50 * c}%`};background:${PCOLOR[q]}"></i></span><b class="mono">${c === null ? "–" : (c >= 0 ? "+" : "−") + Math.abs(c).toFixed(2)}</b></a>`).join("");
  }

  function risk(S) {
    const t = S.tick, M = S.risk_model; if (!t || !M) return;
    const c = t.contrib, w = M.weights[p], sev = severity(M.curves[p], t.r[p]);
    const ranked = [...PARAMS].sort((a, b) => c[b] - c[a]);
    $("#pRisk", root).innerHTML = `
      <div><dt>Severity now</dt><dd>${sev.toFixed(2)} <small>of 3</small></dd></div>
      <div><dt>Weight in the risk rule</dt><dd>× ${w.toFixed(1)}</dd></div>
      <div><dt>Rank among the five</dt><dd>${sev > 0 ? `${ranked.indexOf(p) + 1}` : "none"} <small>${sev > 0 && ranked[0] === p ? "main driver" : ""}</small></dd></div>
      <div><dt>SNN input (0 to 1)</dt><dd>${t.x[PARAMS.indexOf(p)].toFixed(3)}</dd></div>`;
    curveChart($("#pCurve", root), { xs: M.curves[p][0], ys: M.curves[p][1], range: I.scale, x: t.r[p], y: sev, color: PCOLOR[p], colors: RISK_COLOR, unit: PUNIT[p], dec: PDEC[p] });
  }

  function sensor(S) {
    const h = S.hw; if (!h) return;
    $("#pFrame", root).textContent = I.sensor.frame(h) || "no raw frame from this source";
  }

  function events(S) {
    const key = { co2: ["CO2", "ventilation"], pm25: ["PM25", "particulate"], tvoc: ["TVOC", "pollution sources"], temp: ["TEMP", "heat"], rh: ["RH", "umidity"] }[p];
    const ev = S.events.filter((e) => key.some((k) => `${e.title} ${e.detail}`.includes(k))).slice(-6).reverse();
    $("#pEvents", root).innerHTML = ev.length ? ev.map((e) => `<div class="ev"><span class="mk ${e.kind}"></span><div><div class="tt">${e.title}</div><div class="dd">${e.detail || ""}</div></div><span class="tm">${e.clock || wallTime(e.ts)}</span></div>`).join("")
      : `<p class="muted" style="margin:0">No alerts or actions about ${PNAME_TXT[p]} in this session.</p>`;
  }

  return {
    mount(el, S) {
      root = el;
      const s = I.sensor;
      el.innerHTML = `
      <section class="p-hero" id="pHero" data-st="low">
        <div class="p-now">
          <div class="p-lead">${I.lead}</div>
          <div class="p-value"><span id="pVal">–</span><small>${PUNIT[p]}</small></div>
          <div class="p-state"><b id="pWord">–</b><span id="pTrend"></span></div>
        </div>
        <div class="p-side">
          <div class="p-scale"><div class="p-mark" id="pMark"></div><div class="p-zones" id="pZones"></div><div class="p-ticks" id="pTicks"></div></div>
          <div class="p-act"><span>What helps</span>${I.actions.map(([a, ic, l]) => `<button class="btn" data-action="${a}">${ICON[ic]}${l}</button>`).join("")}</div>
        </div>
      </section>
      <section class="card">
        <div class="card-h"><h3>${PNAME[p]} over time</h3><span class="sub" id="pCount"></span>
          <div class="right"><div class="seg" id="pRange">${RANGES.map(([v, l]) => `<button data-v="${v}" class="${v === range ? "on" : ""}">${l}</button>`).join("")}</div></div></div>
        <div class="card-b"><div class="chart-wrap tall"><canvas id="pChart"></canvas></div></div>
      </section>
      <div class="grid three">
        <section class="card"><div class="card-h"><h3>In this period</h3></div><div class="card-b"><dl class="facts two" id="pStats"></dl><div id="pShare"></div></div></section>
        <section class="card"><div class="card-h"><h3>How often each level occurs</h3></div><div class="card-b"><div class="chart-wrap short"><canvas id="pHist"></canvas></div></div></section>
        <section class="card"><div class="card-h"><h3>Moves together with</h3></div><div class="card-b"><div id="pCorr"></div><p class="note">Correlation over the period shown. +1 means they rise together, 0 means no link.</p></div></section>
      </div>
      <div class="grid two-wide">
        <section class="card"><div class="card-h"><h3>Effect on the risk score</h3></div><div class="card-b split"><div class="chart-wrap short"><canvas id="pCurve"></canvas></div><dl class="facts" id="pRisk"></dl></div></section>
        <section class="card"><div class="card-h"><h3>Why it matters</h3></div><div class="card-b prose">${I.why.map((x) => `<p>${x}</p>`).join("")}<p><b>Typical sources.</b> ${I.sources}</p></div></section>
      </div>
      <div class="grid two-wide">
        <section class="card"><div class="card-h"><h3>Sensor: ${s.name}</h3><div class="right"><a class="btn sm" href="#/lab">See the wiring</a></div></div><div class="card-b">
          <dl class="facts rows"><div><dt>How it works</dt><dd>${s.how}</dd></div><div><dt>Range</dt><dd>${s.range}</dd></div><div><dt>Accuracy</dt><dd>${s.acc}</dd></div><div><dt>Connection</dt><dd>${s.bus}, ${s.pins}</dd></div></dl>
          <div class="frame"><span>Latest raw data</span><code id="pFrame">–</code></div><p class="note">${s.note}</p></div></section>
        <section class="card"><div class="card-h"><h3>Related events</h3></div><div class="card-b"><div class="timeline" id="pEvents"></div></div></section>
      </div>`;
      $$("#pRange button", el).forEach((b) => b.addEventListener("click", () => { range = b.dataset.v; $$("#pRange button", el).forEach((x) => x.classList.toggle("on", x === b)); charts(S); }));
      $$("[data-action]", el).forEach((b) => b.addEventListener("click", async () => {
        const r = await api("/api/action", { action: b.dataset.action });
        toast(r.ok ? "Action recorded" : "Not possible", r.ok ? `${b.textContent.trim()}. The readings will show whether it helps.` : r.error);
      }));
      if (S.ready) scale(S);
    },
    update(S, kind) {
      if (!root) return;
      if (kind === "all" || kind === "settings") scale(S);
      if (["all", "tick", "settings"].includes(kind)) { hero(S); charts(S); risk(S); }
      if (kind === "all" || kind === "hw") sensor(S);
      if (kind === "all" || kind === "event") events(S);
    },
    unmount() { root = null; },
  };
}
