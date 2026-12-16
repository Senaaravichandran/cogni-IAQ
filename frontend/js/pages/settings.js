import { $, $$, api, toast, ICON } from "../util.js";
import { HOSTED } from "../transport.js";
import model from "./model.js";
import agent from "./agent.js";

let root, tab = null, sub = null;

const THR = [
  ["co2", "CO₂", "ppm", ["moderate", "high"]],
  ["pm25", "PM2.5", "µg/m³", ["moderate", "high"]],
  ["tvoc", "TVOC", "ppb", ["moderate", "high"]],
  ["temp", "Temperature", "°C", ["moderate", "high"]],
  ["rh", "Humidity", "%RH", ["moderate", "high"]],
];

const row = (t, d, ctl) => `<label class="set-row"><span><span class="t">${t}</span><span class="d">${d}</span></span><span>${ctl}</span></label>`;
const tog = (k, on, label) => `<span class="toggle"><input type="checkbox" data-k="${k}" data-label="${label}" ${on ? "checked" : ""}><span></span></span>`;
const num = (k, v, label, min, max, step = 1) => `<input class="input mono" type="number" min="${min}" max="${max}" step="${step}" data-num="1" data-k="${k}" data-label="${label}" value="${v}" style="width:90px">`;

// ---------------------------------------------------------------- engine
const engine = {
  mount(el, S) {
    el.innerHTML = `
      <div class="engine-cards" role="radiogroup" aria-label="Decision engine">
        <div class="engine-opt snn" data-engine="snn" role="radio" tabindex="0">
          <span class="radio"></span><div class="ttl"><span class="ico">${ICON.snn}</span>Use our model: the SNN</div>
          <p>The CognIAQ spiking neural network reads the last 10 samples of all five sensors and rates the room LOW, MODERATE or HIGH. A rule check runs beside it and the more cautious answer wins.</p>
          <ul><li>Runs on the ESP32 itself</li><li>Tells staff what to do, then checks that the room improved</li><li>Escalates when nothing helps</li></ul>
          <a class="more" href="#/settings/snn">Look inside the model</a>
        </div>
        <div class="engine-opt agent" data-engine="agent" role="radio" tabindex="0">
          <span class="radio"></span><div class="ttl"><span class="ico">${ICON.bot}</span>Use the autonomous agent</div>
          <p>An agent that works towards a goal. It forecasts the next minutes for every possible plan, picks the cheapest one that keeps the room healthy and switches the relays itself.</p>
          <ul><li>Controls the exhaust fan and the purifier</li><li>Uses the SNN and the rules as tools</li><li>Compares its forecast with reality and corrects itself</li></ul>
          <a class="more" href="#/settings/agent">Watch the agent think</a>
        </div>
      </div>
      <div class="card" style="margin-top:14px"><div class="card-h"><h3>Agent options</h3><span class="sub">used while the agent is in control</span></div><div class="card-b" id="agentOpts"></div></div>`;
    $$(".engine-opt", el).forEach((c) => {
      const pick = async () => {
        const e = c.dataset.engine;
        if (S.settings.engine === e) return;
        await save({ engine: e }, e === "agent" ? "The agent is now in control" : "The SNN is now in control",
          e === "agent" ? "It plans ahead and switches the relays itself." : "Staff get recommendations and the result is checked.");
      };
      c.addEventListener("click", (ev) => { if (!ev.target.closest("a")) pick(); });
      c.addEventListener("keydown", (ev) => { if (ev.target === c && (ev.key === "Enter" || ev.key === " ")) { ev.preventDefault(); pick(); } });
    });
    this.render(el, S);
  },
  render(el, S) {
    const s = S.settings;
    $$(".engine-opt", el).forEach((c) => { const on = c.dataset.engine === s.engine; c.classList.toggle("on", on); c.setAttribute("aria-checked", on); });
    $("#agentOpts", el).innerHTML =
      row("Autonomy", "Full: the agent switches the relays. Advisory: it only proposes.", `<select class="input" data-k="agent_autonomy" data-label="Autonomy" style="width:140px"><option value="full" ${s.agent_autonomy === "full" ? "selected" : ""}>Full</option><option value="advisory" ${s.agent_autonomy === "advisory" ? "selected" : ""}>Advisory</option></select>`) +
      row("Planning horizon", "Minutes of room time each plan is simulated ahead.", num("agent_horizon_min", s.agent_horizon_min, "Planning horizon", 5, 60)) +
      row("Energy weight", "Higher values make the agent slower to run equipment.", num("agent_energy_weight", s.agent_energy_weight, "Energy weight", 0, 2, 0.05));
  },
};

// ---------------------------------------------------------------- alerts
const alerts = {
  mount(el, S) {
    el.innerHTML = `<div class="grid two-wide">
      <div class="card"><div class="card-h"><h3>Alerts and follow-up</h3></div><div class="card-b" id="alerting"></div></div>
      <div class="card"><div class="card-h"><h3>Limits for the rule check</h3><div class="right"><button class="btn sm primary" id="saveThr">Save limits</button></div></div>
        <div class="card-b"><table class="t thr" id="thr"></table>
          <p class="note">Saving sends the limits to the node as well. Defaults: CO₂ 1000 and 1500 ppm (bands used by Fan et al., 2023), PM2.5 35 µg/m³ (WHO interim target 3 is 37.5 for 24 h, the guideline is 15) and 55, TVOC 220 and 660 ppb (German UBA level 3), temperature 27 and 30 °C, humidity 60 and 70 %RH.</p></div></div>
    </div>`;
    $("#saveThr", el).addEventListener("click", async () => {
      const rules = JSON.parse(JSON.stringify(S.settings.rules));
      for (const i of $$("#thr input", el)) {
        if (i.value.trim() === "" || Number.isNaN(Number(i.value))) { toast("Not saved", "Every limit needs a number.", "high"); i.focus(); return; }
        rules[i.dataset.p][i.dataset.f] = Number(i.value);
      }
      await save({ rules }, "Limits saved", "Sent to the node and used from the next reading.");
    });
    this.render(el, S);
  },
  render(el, S) {
    const s = S.settings;
    $("#alerting", el).innerHTML =
      row("Alert on MODERATE", "Light the LED and open an incident at MODERATE. Off: only at HIGH.", tog("alert_on_moderate", s.alert_on_moderate, "Alert on MODERATE")) +
      row("Buzzer on HIGH", "Sound the buzzer while the risk is HIGH.", tog("buzzer_on_high", s.buzzer_on_high, "Buzzer on HIGH")) +
      row("Re-monitoring time", "Minutes of room time to watch after an action before judging it.", num("verify_min", s.verify_min, "Re-monitoring time", 1, 60)) +
      row("Staff response time", "Minutes of room time to wait for an action before escalating.", num("action_timeout_min", s.action_timeout_min, "Staff response time", 1, 120)) +
      row("Escalate after", "Number of failed checks before facilities are called.", num("escalate_after", s.escalate_after, "Escalate after", 1, 6));
    $("#thr", el).innerHTML = `<tr><th>Reading</th><th class="num">Elevated from</th><th class="num">High from</th><th>Unit</th></tr>` +
      THR.map(([p, n, u, f]) => `<tr><td>${n}</td>${f.map((k) => `<td class="num"><input class="input" inputmode="decimal" aria-label="${n} ${k}" data-p="${p}" data-f="${k}" value="${s.rules[p][k]}"></td>`).join("")}<td class="muted">${u}</td></tr>`).join("");
  },
};

// ---------------------------------------------------------------- device
const device = {
  mount(el, S) {
    el.innerHTML = `<div class="grid two-wide">
      <div class="card"><div class="card-h"><h3>Where the readings come from</h3></div><div class="card-b" id="source"></div></div>
      <div class="card"><div class="card-h"><h3>Run the real firmware in Wokwi (free)</h3></div><div class="card-b">
        <ol class="steps-list">
          <li>Open <a href="https://wokwi.com/projects/new/esp32" target="_blank" rel="noopener">wokwi.com/projects/new/esp32</a>.</li>
          <li>Replace <span class="mono">sketch.ino</span> and <span class="mono">diagram.json</span> with the files below. Add the other three as new files.</li>
          <li>Press play. The simulated ESP32 joins Wi-Fi and publishes to <span class="mono" id="wkTopic"></span> on broker.hivemq.com.</li>
          <li>${HOSTED ? "Start the PC version of CognIAQ and choose Wokwi / MQTT as the source there." : "Choose Wokwi / MQTT on the left. Turn the potentiometers or click the DHT22 to change the air."}</li>
        </ol>
        <div class="files">${["sketch.ino", "diagram.json", "libraries.txt", "snn_model.h", "cogniaq_core.h"].map((f) => `<a class="btn sm" href="/api/firmware/${f}" download="${f}">${ICON.download}${f}</a>`).join("")}</div>
        <p class="note">The same code runs on a physical ESP32 with MH-Z19B, SDS011, DHT22, MQ-135, SSD1306 and a 2-channel relay. The public broker is open to anyone who knows the topic, so use it for demos only.</p></div></div>
    </div>`;
    el.addEventListener("click", async (ev) => {
      const b = ev.target.closest("[data-src]");
      if (b && !b.disabled) await save({ source: b.dataset.src }, "Source changed", b.querySelector(".t").textContent);
    });
    this.render(el, S);
  },
  render(el, S) {
    const box = $("#source", el), s = S.settings, L = S.link || {};
    $("#wkTopic", el).textContent = s.mqtt_topic;
    if (box.contains(document.activeElement) && document.activeElement.tagName === "INPUT") return;
    const opt = (k, t, d) => `<button class="src ${s.source === k ? "on" : ""}" data-src="${k}" ${HOSTED && k !== "virtual" ? "disabled" : ""} aria-pressed="${s.source === k}"><span class="t">${t}</span><span class="d">${d}</span></button>`;
    const field = (k, label, n) => `<div class="field"><label for="f-${k}">${label}</label><input id="f-${k}" class="input mono" data-k="${k}" ${n ? 'data-num="1"' : ""} data-label="${label}" value="${s[k]}"></div>`;
    box.innerHTML = `
      <div class="source-cards">${opt("virtual", "Virtual ESP32", "Built in, always available")}${opt("mqtt", "Wokwi / MQTT", HOSTED ? "PC version only" : "Wokwi or a Wi-Fi node")}${opt("serial", "USB serial", HOSTED ? "PC version only" : "Real node on a COM port")}</div>
      <p class="small" style="margin:12px 0 0">Status: <b>${L.status || "–"}</b><br><span class="muted">${L.detail || ""}</span></p>
      ${s.source === "mqtt" ? `<div class="fields">${field("mqtt_host", "Broker")}${field("mqtt_port", "Port", 1)}${field("mqtt_topic", "Topic")}</div>` : ""}
      ${s.source === "serial" ? `<div class="fields">${field("serial_port", "COM port")}${field("serial_baud", "Baud", 1)}</div>` : ""}
      <div style="margin-top:8px">${row("Simulation speed", "How fast time passes in the virtual classroom. The node still samples every 2 seconds.", `<select class="input" data-k="sim_speed" data-num="1" data-label="Simulation speed" style="width:90px">${[1, 5, 10, 30, 60].map((v) => `<option ${Number(s.sim_speed) === v ? "selected" : ""} value="${v}">${v}×</option>`).join("")}</select>`)}</div>`;
  },
};

// ---------------------------------------------------------------- about
const about = {
  mount(el, S) {
    const c = S.card || {};
    el.innerHTML = `<div class="grid two-wide">
      <div class="card"><div class="card-h"><h3>About CognIAQ</h3></div><div class="card-b prose">
        <p>CognIAQ is a real-time classroom air-quality system. Five sensor readings on an ESP32 feed a spiking neural network that estimates how likely the air is to hold back concentration. The system then recommends or takes action and checks that the room really improved.</p>
        <dl class="facts rows"><div><dt>Version</dt><dd>${S.version || ""}</dd></div><div><dt>Model</dt><dd>${c.model_id || "–"}</dd></div>
        ${HOSTED ? `<div><dt>Runs in</dt><dd>This browser tab. Every visitor gets their own simulated classroom.</dd></div>`
          : Object.entries(c.team || {}).map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join("")}</dl></div></div>
      <div class="card"><div class="card-h"><h3>What the numbers do and do not say</h3></div><div class="card-b prose">
        <p>The risk level describes the room, not a person. It does not measure anyone's cognition and it is not medical advice.</p>
        <p>The network was trained and tested on simulated classrooms. Its accuracy in a real classroom has not been measured yet.</p>
        <p>With the virtual ESP32 the room itself is simulated. The sensor protocols, the firmware logic and the network are the ones used on the device.</p></div></div>
    </div>`;
  },
  render() {},
};

const TABS = { engine: ["Decision engine", engine], snn: ["SNN model", model], agent: ["Autonomous agent", agent], alerts: ["Alerts and limits", alerts], device: ["Device", device], about: ["About", about] };

async function save(body, title, text) {
  const r = await api("/api/settings", body);
  toast(r.ok ? title : "Not saved", r.ok ? text : r.error, r.ok ? "" : "high");
  return r.ok;
}

function open(S) {
  const want = location.hash.split("/")[2];
  const k = TABS[want] ? want : "engine";
  if (k === tab) return;
  if (sub && sub.unmount) sub.unmount();
  tab = k; sub = TABS[k][1];
  $$(".tabs a", root).forEach((a) => { const on = a.dataset.t === k; a.classList.toggle("on", on); if (on) { a.setAttribute("aria-current", "page"); a.scrollIntoView({ block: "nearest", inline: "nearest" }); } else a.removeAttribute("aria-current"); });
  const old = $("#tabBody", root), box = document.createElement("div");
  box.id = "tabBody";
  old.replaceWith(box);
  sub.mount(box, S);
  if (sub.update) sub.update(S, "all");
}

export default {
  mount(el, S) {
    root = el; tab = null; sub = null;
    el.innerHTML = `<nav class="tabs" aria-label="Settings">${Object.entries(TABS).map(([k, [t]]) => `<a href="#/settings/${k}" data-t="${k}">${t}</a>`).join("")}</nav><div id="tabBody"></div>`;
    el.addEventListener("change", async (ev) => {
      const c = ev.target.closest("[data-k]");
      if (!c) return;
      let v = c.type === "checkbox" ? c.checked : c.value;
      if (c.dataset.num) v = Number(v);
      c.blur();
      const ok = await save({ [c.dataset.k]: v }, "Saved", c.dataset.label);
      if (!ok && sub.render) sub.render($("#tabBody", root), S);
    });
    if (S.ready) open(S);
  },
  route(S) { if (S.ready) open(S); },
  update(S, kind) {
    if (!root) return;
    if (!tab) { open(S); return; }
    if (sub.update) sub.update(S, kind);
    else if (["settings", "all"].includes(kind) || (tab === "device" && kind === "link")) sub.render($("#tabBody", root), S);
  },
  unmount() { if (sub && sub.unmount) sub.unmount(); root = null; tab = null; sub = null; },
};
