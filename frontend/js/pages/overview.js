import { $, $$, PARAMS, PNAME, PUNIT, SENSOR, PCOLOR, LABELS, RISK_CLASS, RISK_COLOR, fmt, riskPill, api, toast, ICON, wallTime, PNAME_TXT, severity } from "../util.js";
import { sparkline, lineChart, timeMap, severityColor } from "../charts.js";

let root, sel = "co2";
const STAGE_LABEL = { monitor: "Monitor", analyse: "Analyse", predict: "Predict", alert: "Alert", recommend: "Recommend", act: "Act", remonitor: "Re-monitor", verify: "Verify", escalate: "Escalate" };
const STAGES = Object.keys(STAGE_LABEL);
const STATUS_TXT = ["In range", "Elevated", "High"];

function thresholds(S, p) {
  const r = S.settings.rules || {};
  const t = r[p] || {};
  if (p === "rh") return [{ y: t.moderate, color: "#d08a11", label: "comfort upper" }, { y: t.high, color: "#cf3b2b", label: "high" }];
  return [{ y: t.moderate, color: "#d08a11", label: "moderate" }, { y: t.high, color: "#cf3b2b", label: "high" }];
}

export default {
  mount(el, S) {
    root = el;
    el.innerHTML = `
    <div class="grid ov-top">
      <div class="card risk-card" id="riskCard">
        <div style="display:flex;align-items:center;gap:8px">
          <span class="risk-k">Cognitive-performance risk</span>
          <span style="margin-left:auto" id="riskEngine"></span>
        </div>
        <div>
          <div class="risk-word" id="riskWord">–</div>
          <div class="muted" id="riskSince" style="margin-top:7px"></div>
        </div>
        <div class="risk-gauge" id="riskGauge"><div></div><div></div><div></div></div>
        <div class="votes" id="votes"></div>
        <div class="disclaimer">Environmental-risk indicator derived from CO<sub>2</sub>, PM2.5, TVOC, temperature and humidity.
          It is not a measurement of any student’s cognition. Recommendations are system guidance, not medical advice.</div>
      </div>
      <div class="card loop-card">
        <div style="display:flex;align-items:center;gap:10px">
          <h3 class="h">Response</h3>
          <span class="small muted">what the system is doing about it, step by step</span>
        </div>
        <div class="stepper" id="stepper">${STAGES.map((s, i) => `<div class="step" data-s="${s}"><div class="b">${i + 1}</div><div class="l">${STAGE_LABEL[s]}</div></div>`).join("")}</div>
        <div id="incident"></div>
      </div>
    </div>
    <div class="grid tiles" style="margin-top:14px">
      ${PARAMS.map((p) => `
      <a class="card tile" href="#/${p}">
        <div class="hd"><span class="nm">${PNAME[p]}</span><span id="st-${p}"></span></div>
        <div class="val"><span class="n" id="v-${p}">–</span><span class="u">${PUNIT[p]}</span></div>
        <canvas id="sp-${p}"></canvas>
        <div class="ft"><span>${SENSOR[p]}</span><span class="trend" id="tr-${p}"></span></div>
      </a>`).join("")}
    </div>
    <div class="grid ov-mid" style="margin-top:14px">
      <div class="card">
        <div class="card-h"><h3 id="chTitle">CO<sub>2</sub> concentration</h3><span class="sub" id="chSub"></span>
          <div class="right"><div class="seg" id="chSeg">${PARAMS.map((p) => `<button data-p="${p}" class="${p === sel ? "on" : ""}">${PNAME[p]}</button>`).join("")}</div></div>
        </div>
        <div class="card-b">
          <div class="chart-wrap"><canvas id="mainChart"></canvas></div>
          <div class="bandstrip" id="band"></div>
          <div style="display:flex;justify-content:space-between;margin-top:8px">
            <div class="legend"><span><i style="background:${RISK_COLOR[0]}"></i>LOW</span><span><i style="background:${RISK_COLOR[1]}"></i>MODERATE</span><span><i style="background:${RISK_COLOR[2]}"></i>HIGH</span><span class="muted">risk band per sample (alert level)</span></div>
            <span class="tiny muted mono" id="chCount"></span>
          </div>
        </div>
      </div>
      <div class="card">
        <div class="card-h"><h3>Activity</h3></div>
        <div class="card-b"><div class="timeline" id="timeline"></div></div>
      </div>
    </div>
    <div class="card" style="margin-top:14px">
      <div class="card-h"><h3>Air quality map</h3><span class="sub" id="mapSub"></span>
        <div class="right map-key"><span>good</span><i style="background:linear-gradient(90deg,${[0, 0.6, 1, 1.5, 2, 3].map(severityColor).join(",")})"></i><span>high</span></div></div>
      <div class="card-b map"><div class="map-l">${PARAMS.map((p) => `<a href="#/${p}">${PNAME[p]}</a>`).join("")}</div><div><canvas id="map"></canvas><div class="map-x" id="mapX"></div></div></div>
    </div>`;
    $$("#chSeg button", el).forEach((b) => b.addEventListener("click", () => select(b.dataset.p, S)));
    el.addEventListener("click", async (ev) => {
      const b = ev.target.closest("[data-action]");
      if (!b) return;
      const a = b.dataset.action;
      if (a === "mute") { await api("/api/mute", { on: true }); toast("Buzzer muted", "Alert acknowledged by staff."); return; }
      await api("/api/action", { action: a });
      toast("Action recorded", b.textContent.trim() + ". Re-monitoring started.");
    });
  },
  update(S, kind) {
    if (!root) return;
    if (kind === "tick" || kind === "all" || kind === "settings") { risk(S); loop(S); tiles(S); chart(S); map(S); }
    if (kind === "event" || kind === "all") timeline(S);
  },
  unmount() { root = null; },
};

function select(p, S) {
  sel = p;
  $$("#chSeg button", root).forEach((b) => b.classList.toggle("on", b.dataset.p === p));
  chart(S);
}

function risk(S) {
  const t = S.tick;
  const card = $("#riskCard", root);
  const agentMode = S.settings.engine === "agent";
  $("#riskEngine", root).innerHTML = agentMode ? `<span class="pill clear">Autonomous agent</span>` : `<span class="pill clear">SNN + rules</span>`;
  if (!t) return;
  const lvl = t.buf < 10 ? null : t.level;
  card.dataset.lvl = lvl === null ? "wait" : RISK_CLASS[lvl];
  $("#riskWord", root).textContent = lvl === null ? "Warming up" : LABELS[lvl];
  $("#riskSince", root).textContent = lvl === null ? `${t.buf} of 10 samples collected` : `at ${t.clock}, from the last 10 samples`;
  $$("#riskGauge div", root).forEach((d, i) => { d.className = lvl !== null && i <= lvl ? "on" : ""; });
  const v = $("#votes", root);
  if (agentMode && t.agent) {
    const a = t.agent;
    v.innerHTML = `
      <div><div class="k">Agent assessment</div><div class="v">${a.assessed}</div><div class="s">R = ${a.R_now ?? "–"}</div></div>
      <div><div class="k">Projected ${a.horizon} min</div><div class="v">${a.projected}</div><div class="s">${a.plan ? a.plan.chosen : "planning"}</div></div>
      <div><div class="k">Rules check</div><div class="v">${LABELS[t.rule.cls]}</div><div class="s">${t.rule.flagged.map((f) => f.toUpperCase()).join(" ") || "no flags"}</div></div>`;
  } else {
    const snn = t.snn;
    v.innerHTML = `
      <div><div class="k">SNN</div><div class="v">${snn ? snn.label : "–"}</div><div class="s">${snn ? "spikes " + snn.counts.join("/") : "needs 10 samples"}</div></div>
      <div><div class="k">Rules check</div><div class="v">${LABELS[t.rule.cls]}</div><div class="s">${t.rule.flagged.map((f) => f.toUpperCase()).join(" ") || "no flags"}</div></div>
      <div><div class="k">Decision</div><div class="v">${LABELS[t.level]}</div><div class="s">${t.src === "AGREE" ? "both agree" : "from " + (t.src === "RULES" ? "rules" : t.src)}</div></div>`;
  }
}

// how close each parameter is to its first rule threshold
function headroom(S) {
  const t = S.tick, r = S.settings.rules || {};
  return `<div class="contrib">${PARAMS.map((p) => {
    const lim = (r[p] || {}).moderate;
    if (!lim) return "";
    const st = t.rule.status ? t.rule.status[p] : 0;
    const base = { co2: 400, temp: 18, rh: 20 }[p] || 0;
    const f = Math.max(0, Math.min(1, (t.r[p] - base) / (lim - base)));
    return `<div class="r"><span>${PNAME[p]}</span><span class="bar"><i style="width:${(100 * f).toFixed(1)}%;background:${st ? RISK_COLOR[st] : "#8a929b"}"></i></span><span class="x">${fmt(p, t.r[p])} / ${lim}</span></div>`;
  }).join("")}</div>`;
}

// a recorded environment with polluted air outside: windows should stay closed
const keepShut = (S) => S.settings.source === "virtual" && S.env && S.env.environment && S.env.outdoor.pm25 >= 35;

function loop(S) {
  const t = S.tick;
  if (!t) return;
  const L = t.loop || {};
  const stage = L.stage || "monitor";
  const inc = L.incident;
  const agentMode = S.settings.engine === "agent";
  let curIdx = STAGES.indexOf(stage);
  if (!inc) curIdx = t.buf < 10 ? 0 : 2;
  $$(".step", root).forEach((s, i) => {
    s.classList.toggle("done", i < curIdx);
    s.classList.toggle("cur", i === curIdx);
    s.classList.toggle("esc", i === curIdx && stage === "escalate");
  });
  const box = $("#incident", root);
  if (!inc) {
    const last = (L.closed || []).slice(-1)[0];
    box.className = "incident calm";
    box.innerHTML = `<div class="rec"><b>No open incident</b><span>${t.buf < 10 ? `Filling the 10 × 5 window (${t.buf}/10 samples) before the first prediction.` : `Every new sample shifts the 10 × 5 window and produces a fresh ${agentMode ? "agent assessment and plan" : "SNN prediction and rule check"}.`}
      ${last ? `Last incident #${last.id}: peak ${last.peak}, ${last.outcome}.` : ""}</span></div>${headroom(S)}`;
    return;
  }
  box.className = "incident";
  const recs = inc.recs && inc.recs.length ? inc.recs : [{ title: "Review room conditions", body: "" }];
  const vl = inc.verify_left;
  const status = stage === "escalate" ? `<span class="pill high">Escalated to facilities</span>`
    : stage === "remonitor" || stage === "verify" ? `<span class="pill accent">Re-monitoring, ${vl} reading${vl === 1 ? "" : "s"} to go</span>`
    : `<span class="pill mod">Awaiting action</span>`;
  const acts = inc.actions.length ? `<div class="small muted" style="margin-top:8px">Done so far: ${inc.actions.map((a) => `${a.action} (${a.by})`).join(" · ")}</div>` : "";
  const right = agentMode
    ? `<div class="actions">
        <span class="pill agent">Fan ${S.tick.out && S.tick.out.fan ? "ON" : "off"}</span>
        <span class="pill agent">Purifier ${S.tick.out && S.tick.out.purifier ? "ON" : "off"}</span>
        <button class="btn sm" data-action="open_windows">${ICON.window}Windows opened</button>
        <button class="btn sm" data-action="mute">${ICON.mute}Mute buzzer</button>
      </div>`
    : `<div class="actions">
        ${keepShut(S) ? `<button class="btn sm" data-action="close_windows">${ICON.window}Closed windows</button>` : `<button class="btn sm" data-action="open_windows">${ICON.window}Opened windows</button>`}
        ${t.r.temp < 18 ? `<button class="btn sm" data-action="heater_on">${ICON.sun}Heater on</button>` : ""}
        ${keepShut(S) ? "" : `<button class="btn sm" data-action="fan_on">${ICON.fan}Exhaust fan on</button>`}
        <button class="btn sm" data-action="purifier_on">${ICON.filter}Purifier on</button>
        <button class="btn sm" data-action="pause_activity">${ICON.pause}Paused activity</button>
        <button class="btn sm" data-action="mute">${ICON.mute}Mute buzzer</button>
      </div>`;
  box.innerHTML = `
    <div>
      <div style="display:flex;gap:8px;align-items:center;margin-bottom:8px;flex-wrap:wrap">
        <b>Incident #${inc.id}</b>${riskPill(LABELS.indexOf(inc.level))}${status}
        <span class="tiny muted">main cause: ${PNAME[inc.dominant]}${inc.failures ? `, ${inc.failures} failed check${inc.failures > 1 ? "s" : ""}` : ""}</span>
      </div>
      ${recs.map((r) => `<div class="rec"><b>${r.title}</b><span>${r.body}</span></div>`).join("")}
      ${acts}
    </div>${right}`;
}

function tiles(S) {
  const t = S.tick;
  if (!t) return;
  const hist = S.history.slice(-90);
  PARAMS.forEach((p) => {
    $(`#v-${p}`, root).textContent = fmt(p, t.r[p]);
    const st = t.rule.status ? t.rule.status[p] : 0;
    $(`#st-${p}`, root).innerHTML = `<span class="pill ${RISK_CLASS[st]}">${STATUS_TXT[st]}</span>`;
    const s = t.slopes ? t.slopes[p] : 0;
    const tr = $(`#tr-${p}`, root);
    const dec = p === "co2" || p === "tvoc" ? 0 : 2;
    tr.textContent = `${s >= 0 ? "▲" : "▼"} ${Math.abs(s).toFixed(dec)}/min`;
    tr.className = "trend mono" + (st > 0 && s > (p === "co2" ? 2 : 0.05) ? " up" : "");
    const thr = (S.settings.rules || {})[p];
    sparkline($(`#sp-${p}`, root), hist.map((h) => h[p]), PCOLOR[p], thr ? thr.moderate : undefined);
  });
}

function chart(S) {
  const hist = S.history.slice(-300);
  $("#chTitle", root).innerHTML = `${PNAME[sel]} <span class="muted" style="font-weight:400">${PUNIT[sel]}</span>`;
  $("#chSub", root).textContent = hist.length ? `${hist.length} samples · ${hist[0].clock || ""} → ${hist[hist.length - 1].clock || ""} room time` : "";
  lineChart($("#mainChart", root), {
    series: [{ data: hist.map((h) => h[sel]), color: PCOLOR[sel], width: 2, fill: true }],
    labels: hist.map((h) => h.clock || ""), hover: (i) => `${hist[i].clock || ""}   ${fmt(sel, hist[i][sel])} ${PUNIT[sel]}`,
    thresholds: thresholds(S, sel).filter((x) => x.y !== undefined),
  });
  const band = $("#band", root);
  band.innerHTML = hist.map((h) => `<div style="flex:1;background:${h.level === null || h.level === undefined ? "#e2e5e8" : RISK_COLOR[h.level]};opacity:${h.level ? 0.9 : 0.55}"></div>`).join("");
  $("#chCount", root).textContent = S.tick ? `latest #${S.tick.seq}` : "";
}

function map(S) {
  const M = S.risk_model, all = S.history;
  if (!M || !all.length) return;
  const step = Math.max(1, Math.ceil(all.length / 240)), h = [];
  for (let i = all.length - 1; i >= 0; i -= step) h.unshift(all[i]);
  timeMap($("#map", root), PARAMS.map((p) => h.map((x) => severity(M.curves[p], x[p]))), (r, c) => `${h[c].clock || ""}  ${PNAME_TXT[PARAMS[r]]} ${fmt(PARAMS[r], h[c][PARAMS[r]])} ${PUNIT[PARAMS[r]]}`);
  $("#mapSub", root).textContent = "colour shows how strongly each reading pushes the risk";
  $("#mapX", root).innerHTML = [0, 0.25, 0.5, 0.75, 1].map((f) => `<span>${h[Math.round(f * (h.length - 1))].clock || ""}</span>`).join("");
}

function timeline(S) {
  const ev = S.events.slice(-40).reverse();
  $("#timeline", root).innerHTML = ev.length ? ev.map((e) => `
    <div class="ev"><span class="mk ${e.kind}"></span>
      <div><div class="tt">${e.title}</div><div class="dd">${e.detail || ""}</div></div>
      <span class="tm">${e.clock || (e.kind === "device" ? "start" : wallTime(e.ts))}</span></div>`).join("")
    : `<div class="muted small">No activity yet. Events appear here when the decision engine raises an alert, an action is taken or an improvement is verified.</div>`;
}
