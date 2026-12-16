import { $, $$, api, toast, ICON, roomClock, PCOLOR } from "../util.js";
import { lineChart } from "../charts.js";

let root, fsel = "co2";
const FNAME = { co2: "CO₂ (ppm)", pm25: "PM2.5 (µg/m³)", tvoc: "TVOC (ppb)", R: "Risk index R" };
const BELIEF = {
  occupancy: ["Inferred occupancy", "people"], G: ["CO₂ generation", "ppm/min"], lam0_h: ["Base air change", "/h"],
  d_fan_h: ["Exhaust-fan effect", "/h"], d_win_h: ["Open-window effect", "/h"], k_pur_h: ["Purifier PM removal", "/h"],
  k_c_h: ["Carbon-filter VOC removal", "/h"], k_dep_h: ["PM deposition", "/h"], p_out: ["Outdoor PM2.5 estimate", "µg/m³"],
  S_pm: ["PM source term", "µg/m³/min"], S_tvoc: ["VOC source term", "ppb/min"],
};
const TOOLS = {
  read_sensors: "read_sensors()", snn_classify: "snn_classify(window)", rule_check: "rule_check(reading)",
  estimate_model: "estimate_mass_balance()", forecast: "forecast(plans, 15 min)", set_relay: "set_relay(ch, on)",
  notify_staff: "notify_staff(msg)", escalate: "escalate(facilities)",
};

export default {
  mount(el, S) {
    root = el;
    el.innerHTML = `
    <div id="standby"></div>
    <div class="grid agent-top">
      <div class="card">
        <div class="card-h"><h3>Look-ahead forecast</h3><span class="sub" id="fcSub">every possible plan, simulated ahead</span>
          <div class="right"><div class="seg" id="fcSeg">${Object.keys(FNAME).map((k) => `<button data-k="${k}" class="${k === fsel ? "on" : ""}">${k === "R" ? "Risk R" : k === "co2" ? "CO₂" : k === "pm25" ? "PM2.5" : "TVOC"}</button>`).join("")}</div></div>
        </div>
        <div class="card-b">
          <div style="height:240px"><canvas id="fc" style="width:100%;height:100%"></canvas></div>
          <div class="legend" style="margin-top:6px"><span><i style="background:#9a9da3"></i>hold course (no action)</span><span><i style="background:#0d6d76"></i>chosen plan</span><span class="muted" id="fcPlan"></span></div>
          <div class="hr"></div>
          <div class="eyebrow" style="margin-bottom:6px">Plans evaluated this cycle</div>
          <table class="t" id="plans"></table>
        </div>
      </div>
      <div class="grid" style="gap:14px;align-content:start">
        <div class="card">
          <div class="card-h"><h3>Agent status</h3><div class="right" id="agState"></div></div>
          <div class="card-b">
            <div class="small" id="goal" style="margin-bottom:10px"></div>
            <div class="fw-grid" id="agGrid"></div>
          </div>
        </div>
        <div class="card">
          <div class="card-h"><h3>Beliefs</h3><span class="sub">re-estimated from the measured trend every cycle</span></div>
          <div class="card-b"><div class="belief" id="beliefs"></div></div>
        </div>
        <div class="card">
          <div class="card-h"><h3>Tools</h3><span class="sub">call counts</span></div>
          <div class="card-b"><div class="tools" id="tools"></div></div>
        </div>
      </div>
    </div>
    <div class="card" style="margin-top:14px">
      <div class="card-h"><h3>Reasoning trace</h3><span class="sub">perceive → forecast → plan → act → verify → reflect, newest first</span>
        <div class="right"><span class="tiny muted mono" id="trCount"></span></div></div>
      <div class="card-b"><div class="trace" id="trace"></div></div>
    </div>`;
    $$("#fcSeg button", el).forEach((b) => b.addEventListener("click", () => {
      fsel = b.dataset.k; $$("#fcSeg button", el).forEach((x) => x.classList.toggle("on", x === b)); render(S);
    }));
    el.addEventListener("click", async (e) => {
      if (e.target.closest("#activate")) {
        await api("/api/settings", { engine: "agent" });
        toast("Autonomous Agent activated", "The agent now drives decisions and the relays.");
      }
    });
  },
  update(S, kind) { if (root && (kind === "tick" || kind === "all" || kind === "settings")) render(S); },
  unmount() { root = null; },
};

function render(S) {
  const a = S.agent;
  const active = S.settings.engine === "agent";
  $("#standby", root).innerHTML = active ? "" : `
    <div class="standby" style="margin-bottom:14px">${ICON.bot.replace("<svg", '<svg style="width:22px;height:22px;stroke:#0d6d76"')}
      <div style="flex:1"><b>Agent in standby.</b> <span class="muted">The SNN is in control right now. Activate the agent to watch it plan and switch the relays.</span></div>
      <button class="btn primary" id="activate">Activate agent</button></div>`;
  $("#agState", root).innerHTML = active ? `<span class="pill agent">${a && a.autonomy === "advisory" ? "Advisory" : "Full autonomy"}</span>` : `<span class="pill neutral">Standby</span>`;
  if (!a) return;
  $("#goal", root).innerHTML = `<span class="muted">Goal:</span> ${a.goal}`;
  const out = (S.tick && S.tick.out) || {};
  $("#agGrid", root).innerHTML = [
    ["Assessment", a.assessed], ["Projected", `${a.projected} in ${a.horizon} min`],
    ["Exhaust fan", out.fan ? "ON (GPIO27)" : "off"], ["Purifier", out.purifier ? "ON (GPIO14)" : "off"],
    ["Energy used", `${a.energy_wh.toFixed(1)} Wh`], ["Windows", a.window_confirmed ? "confirmed open" : a.asked_window ? "requested" : "closed / unknown"],
  ].map(([k, v]) => `<div><div class="k">${k}</div><div class="v">${v}</div></div>`).join("");
  $("#beliefs", root).innerHTML = Object.entries(BELIEF).map(([k, [n, u]]) => {
    let v = a.beliefs[k];
    if (["occupancy", "G", "S_pm", "S_tvoc"].includes(k) && !a.plan) v = "–";
    if (k === "occupancy") v = String(v);
    return v === undefined ? "" : `<span class="muted">${n}</span><span class="v">${typeof v === "number" ? (Math.abs(v) >= 100 ? v.toFixed(0) : v.toFixed(2)) : v} <span class="muted">${u}</span></span>`;
  }).join("");
  $("#tools", root).innerHTML = Object.entries(TOOLS).map(([k, n]) => `<div class="tool"><span>${n}</span><b>${a.tools[k] || 0}</b></div>`).join("");

  const f = a.forecast;
  if (!f) lineChart($("#fc", root), { series: [], empty: active ? "First forecast appears when the 10-sample window is full" : "Activate the agent to see its forecast" });
  if (f) {
    const key = fsel;
    const thr = key === "co2" ? [{ y: 1000, color: "#d08a11", label: "1000 ppm" }, { y: 1500, color: "#c13a29", label: "1500 ppm" }]
      : key === "pm25" ? [{ y: 35, color: "#b06f12", label: "35" }, { y: 55, color: "#c13a29", label: "55" }]
      : key === "tvoc" ? [{ y: 220, color: "#b06f12", label: "220 ppb" }, { y: 660, color: "#c13a29", label: "660 ppb" }]
      : [{ y: 1, color: "#b06f12", label: "MODERATE" }, { y: 2, color: "#c13a29", label: "HIGH" }];
    lineChart($("#fc", root), {
      series: [{ data: f.hold[key], color: "#9a9da3", width: 2, dash: [5, 4] }, { data: f.plan[key], color: "#0d6d76", width: 2.4, fill: true }],
      labels: f.t.map((m) => (m === 0 ? "now" : `+${m}m`)), xTicks: 6, thresholds: thr,
    });
    $("#fcPlan", root).textContent = `plan: ${f.plan_name}`;
    $("#fcSub", root).textContent = `${FNAME[key]} over the next ${f.horizon} min of room time`;
  }
  if (a.plan) {
    $("#plans", root).innerHTML = `<tr><th>Plan</th><th class="num">Mean R</th><th class="num">R at horizon</th><th>Projected</th><th class="num">Cost</th></tr>` +
      a.plan.candidates.map((c) => `<tr class="${c.name === a.plan.chosen ? "chosen" : ""}"><td>${c.name}</td><td class="num mono">${c.meanR.toFixed(2)}</td><td class="num mono">${c.endR.toFixed(2)}</td><td><span class="pill ${c.proj === "HIGH" ? "high" : c.proj === "MODERATE" ? "mod" : "low"}">${c.proj}</span></td><td class="num mono">${c.cost.toFixed(2)}</td></tr>`).join("");
  } else {
    $("#plans", root).innerHTML = `<tr><td class="muted">The agent plans once the 10-sample window is full${active ? "" : " and the agent is active"}.</td></tr>`;
  }
  const tr = (a.trace || []).slice().reverse();
  $("#trCount", root).textContent = `${tr.length} entries`;
  $("#trace", root).innerHTML = tr.length ? tr.map((x) => `<div class="tr"><span class="ph ${x.phase}">${x.phase}</span><span>${x.text}</span><span class="tm">${roomClock(x.room_t)}</span></div>`).join("")
    : `<div class="muted small">No reasoning yet. ${active ? "Waiting for the first full window." : "Activate the agent to watch it think."}</div>`;
}
