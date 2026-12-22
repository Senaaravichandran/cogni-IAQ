// CognIAQ console: state store, router, shell.
import { $, $$, ICON, LOGO, toast, fmt, PARAMS, PNAME, PUNIT, RISK_CLASS, LABELS, syncClock, esc } from "./util.js";
import { connect, HOSTED } from "./transport.js";
import overview from "./pages/overview.js";
import paramPage from "./pages/param.js";
import environment from "./pages/environment.js";
import lab from "./pages/lab.js";
import history from "./pages/history.js";
import settings from "./pages/settings.js";

export const S = {
  ready: false, tick: null, hw: null, env: null, history: [], events: [], serial: [], settings: {},
  device: {}, link: null, card: {}, agent: null, loop: null, parity: {}, stats: {}, uptime: 0,
  serialPaused: false,
};

const PAGES = { overview: { mod: overview, title: "Overview", icon: ICON.overview } };
["co2", "pm25", "tvoc", "temp", "rh"].forEach((p) => { PAGES[p] = { mod: paramPage(p), title: PNAME[p], icon: ICON[p], param: p }; });
PAGES.environment = { mod: environment, title: "Environment", icon: ICON.environment };
PAGES.lab = { mod: lab, title: "Hardware Lab", icon: ICON.lab };
PAGES.history = { mod: history, title: "History", icon: ICON.history };
PAGES.settings = { mod: settings, title: "Settings", icon: ICON.settings };
const GROUPS = { co2: "Readings", environment: "System" };

let current = null;

function buildChrome() {
  $("#brand").innerHTML = `${LOGO}<div><div class="brand-name">CognIAQ</div><div class="brand-sub">Classroom air quality</div></div>`;
  $("#nav").innerHTML = Object.entries(PAGES).map(([k, p]) =>
    `${GROUPS[k] ? `<div class="nav-h">${GROUPS[k]}</div>` : ""}<a href="#/${k}" data-k="${k}">${p.icon}<span>${p.title}</span>${
      p.param ? `<span class="nv"><b id="nv-${k}">–</b><i id="nd-${k}"></i></span>` : k === "overview" ? '<span class="badge" id="navBadge" hidden></span>' : k === "environment" ? '<span class="nav-env" id="navEnv"></span>' : ""}</a>`).join("");
  const side = $("#side"), btn = $("#menuBtn");
  const menu = (open) => { side.classList.toggle("open", open); $("#scrim").hidden = !open; btn.setAttribute("aria-expanded", open); };
  btn.addEventListener("click", () => menu(!side.classList.contains("open")));
  $("#scrim").addEventListener("click", () => menu(false));
  $("#nav").addEventListener("click", () => menu(false));
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") menu(false); });
}

function route() {
  let k = location.hash.replace("#/", "").split("/")[0] || "overview";
  if (k === "model" || k === "agent") { location.replace(`#/settings/${k === "model" ? "snn" : "agent"}`); return; }
  const key = PAGES[k] ? k : "overview";
  if (current && current.key === key) { if (current.mod.route) current.mod.route(S); return; }
  if (current && current.mod.unmount) current.mod.unmount();
  current = { key, mod: PAGES[key].mod };
  $$(".nav a").forEach((a) => { const on = a.dataset.k === key; a.classList.toggle("on", on); if (on) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); });
  $("#pageTitle").innerHTML = PAGES[key].title;
  document.title = `${$("#pageTitle").textContent} | CognIAQ`;
  const page = $("#page");
  page.innerHTML = "";
  const box = document.createElement("div");       // fresh node per page: old listeners go with it
  page.appendChild(box);
  page.scrollTop = 0;
  current.mod.mount(box, S);
  if (S.ready) current.mod.update(S, "all");
}

function chrome() {
  const L = S.link, t = S.tick;
  if (L) {
    const src = { virtual: "Virtual ESP32", mqtt: "Wokwi / MQTT", serial: "USB serial" }[S.settings.source] || "Device";
    const live = L.status === "online" && L.last_rx && (Date.now() / 1000 - L.last_rx) < 8;
    $("#chipLink").innerHTML = `<span class="dot ${live ? "ok live" : L.status === "error" ? "bad" : "warn"}"></span><span><b>${src}</b> <span class="hide-s">${live ? "live" : L.status}</span></span>`;
  }
  const speed = S.env && S.settings.source === "virtual" ? ` at ${S.env.speed}×` : "";
  const rec = S.settings.source === "virtual" && S.env && S.env.environment;
  $("#navEnv").textContent = rec ? rec.name : "";
  const ch = $("#chipEnv"); ch.hidden = !rec; if (rec) ch.innerHTML = `${ICON.environment}<b>${esc(rec.name)}</b>`;
  $("#chipClock").innerHTML = `<span class="muted">Room time${speed}</span><b class="mono">${t ? t.clock || "--:--" : "--:--"}</b>`;
  const p = S.parity || {};
  $("#chipParity").innerHTML = `<span class="muted">Device = server</span><b class="mono">${p.checked ? Math.round((100 * p.match) / p.checked) + "%" : "–"}</b>`;
  const eng = S.settings.engine === "agent";
  const ce = $("#chipEngine");
  ce.className = `chip ${eng ? "engine-agent" : "engine-snn"}`;
  ce.innerHTML = `${eng ? ICON.bot : ICON.snn}<b>${eng ? "Autonomous agent" : "SNN engine"}</b>`;
  if (t) PARAMS.forEach((q) => {
    $(`#nv-${q}`).textContent = fmt(q, t.r[q]);
    const d = $(`#nd-${q}`), st = t.rule.status[q];
    d.className = RISK_CLASS[st]; d.title = ["Good", "Elevated", "High"][st];
    $(`#nv-${q}`).title = PUNIT[q];
  });
  const inc = S.loop && S.loop.incident, badge = $("#navBadge");
  badge.hidden = !inc;
  if (inc) { badge.textContent = inc.level.toLowerCase(); badge.className = `badge ${RISK_CLASS[LABELS.indexOf(inc.level)]}`; }
  $("#footReadings").textContent = (S.stats.readings || 0).toLocaleString();
  const up = Math.floor(S.uptime);
  $("#footUptime").textContent = `${Math.floor(up / 3600)}:${String(Math.floor((up % 3600) / 60)).padStart(2, "0")}:${String(up % 60).padStart(2, "0")}`;
}

function apply(msg) {
  switch (msg.type) {
    case "hello": {
      const st = msg.state;
      Object.assign(S, {
        tick: st.tick, hw: st.hw, env: st.env, history: st.history || [], events: st.events || [],
        serial: st.serial || [], settings: st.settings, device: st.device || {}, link: st.link,
        card: st.card || {}, agent: st.agent, loop: st.loop, parity: st.parity || {}, stats: st.stats || {},
        uptime: st.uptime || 0, version: st.version, room: st.room, risk_model: st.risk_model,
      });
      $("#footVer").textContent = "v" + st.version;
      $("#roomName").textContent = st.room;
      $("#roomDev").textContent = st.device_id;
      S.ready = true;
      syncClock(S.tick);
      bootDone();
      break;
    }
    case "tick": {
      const t = msg.tick;
      syncClock(t);
      S.tick = t; S.loop = t.loop; S.parity = t.parity; Object.assign(S.device, t.device);
      if (t.agent) S.agent = t.agent;
      if (msg.link) S.link = msg.link;
      S.history.push(t.point);
      if (S.history.length > 1200) S.history.shift();
      break;
    }
    case "hw": S.hw = msg.hw; break;
    case "env": S.env = msg.env; break;
    case "serial":
      S.serial.push(msg.item);
      if (S.serial.length > 700) S.serial.shift();
      break;
    case "event": {
      const e = msg.event;
      S.events.push(e);
      if (S.events.length > 200) S.events.shift();
      const kind = { alert: e.level >= 2 ? "high" : "", verified: "ok", escalation: "high", agent: "" }[e.kind];
      if (kind !== undefined) toast(e.title, e.detail, kind);
      break;
    }
    case "link": S.link = msg.link; S.stats = msg.stats || S.stats; break;
    case "settings": S.settings = msg.settings; break;
    case "device": S.device = msg.device; break;
  }
  if (!S.ready) return;
  chrome();
  if (current) current.mod.update(S, msg.type === "hello" ? "all" : msg.type);
}

// ---------- first-load screen (hosted build only: the Python runtime takes a few seconds)
function boot(text, pct) {
  $("#bootText").textContent = text;
  $("#bootBar").style.width = `${pct}%`;
}
function bootDone() { const b = $("#boot"); if (b) { b.classList.add("gone"); setTimeout(() => b.remove(), 400); } }

buildChrome();
if (HOSTED) boot("Downloading the simulator", 8); else $("#boot").remove();
window.addEventListener("hashchange", route);
let rt; window.addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(() => { if (S.ready && current) current.mod.update(S, "all"); }, 120); });
route();
connect({
  message: (m) => { try { apply(m); } catch (e) { console.error(e); } },
  offline: () => { $("#chipLink").innerHTML = `<span class="dot bad"></span><span>Gateway offline, retrying</span>`; },
  boot,
  fatal: (text) => { const b = $("#boot"); if (b) { b.classList.add("failed"); boot(`The simulator could not start. Please reload the page or use a current version of Chrome, Edge, Firefox or Safari. (${text})`, 100); } },
});
setInterval(() => { if (S.ready) { S.uptime += 1; chrome(); } }, 1000);
