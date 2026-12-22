// Environment: put the classroom into a real, recorded day and show where the record comes from.
import { $, $$, api, toast, ICON, PARAMS, PNAME, PUNIT, RISK_COLOR, RISK_CLASS, fmt, esc } from "../util.js";
import { lineChart } from "../charts.js";
import { scene } from "../scene.js";

const SERIES = {
  pm25: { name: "PM2.5", unit: "µg/m³", color: "#b0532a", dec: 0 },
  temp: { name: "Temperature", unit: "°C", color: "#8a6d1f", dec: 1 },
  rh: { name: "Humidity", unit: "%RH", color: "#0d6d76", dec: 0 },
  vis: { name: "Visibility", unit: "km", color: "#38414a", dec: 1 },
};
const GROUPS = ["Everyday", "Weather", "Polluted"];
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

let root = null, cat = null, sel = null, series = "pm25", stop = null, cmpKey = "", busy = false, loading = false, pending = null;

const day = (iso) => { const [y, m, d] = iso.split("-").map(Number); return `${d} ${MONTHS[m - 1]} ${y}`; };
const hhmm = (min) => { const t = Math.floor(((min % 1440) + 1440) % 1440); return `${String(Math.floor(t / 60)).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`; };
const level = (pm) => (pm >= 55 ? 2 : pm >= 35 ? 1 : 0);
const link = (url, text) => `<a href="${esc(url)}" target="_blank" rel="noopener">${esc(text)}</a>`;
const item = (id) => cat.items.find((x) => x.id === id);
const active = (S) => (S.settings.source === "virtual" && S.env && S.env.environment ? S.env.environment.id : null);

async function post(body) {
  const r = await api("/api/sim", body);
  if (!r.ok) toast("Not possible", r.error);
  return r.ok;
}

async function choose(id, S) {
  if (busy) return;
  sel = id; cmpKey = "";
  detail(S);
  if (S.settings.source !== "virtual") return;
  busy = true; pending = id; live(S);
  try { await post({ environment: id }); } finally { busy = false; setTimeout(() => { pending = null; }, 5000); }
}

function picker(S) {
  const on = active(S);
  $("#envPick", root).innerHTML = GROUPS.map((g) => `<div class="env-group"><h4>${g}</h4><div class="env-tiles">${cat.items.filter((x) => x.group === g).map((x) =>
    `<button class="env-tile ${x.id === sel ? "on" : ""}" data-id="${x.id}" aria-pressed="${x.id === sel}">${ICON[`env_${x.id}`]}<span><b>${esc(x.name)}</b><small>${esc(x.place.split(",")[0])}</small></span>
      <span class="env-pm" title="Average PM2.5 of the recorded day"><i style="background:${RISK_COLOR[level(x.mean)]}"></i>${Math.round(x.mean)}</span>${x.id === on ? '<em>running</em>' : ""}</button>`).join("")}</div></div>`).join("");
}

function detail(S) {
  picker(S);
  const x = item(sel);
  $("#envName", root).textContent = x.name;
  $("#envWhere", root).textContent = `${x.place}, ${day(x.date)}`;
  $("#envAir", root).textContent = x.air;
  $("#envFacts", root).innerHTML = [
    ["Average PM2.5", x.mean.toFixed(0), "µg/m³"], ["Highest hour", x.peak.toFixed(0), `µg/m³ at ${hhmm(x.peak_hour * 60 + x.minute)}`],
    ["Against the WHO guideline", x.who < 1 ? x.who.toFixed(1) : Math.round(x.who * 10) / 10, "times 15 µg/m³"],
    ["Temperature", `${Math.round(Math.min(...x.temp))} to ${Math.round(Math.max(...x.temp))}`, "°C"],
    ["Humidity", `${Math.round(Math.min(...x.rh))} to ${Math.round(Math.max(...x.rh))}`, "%RH"],
    ["Lowest visibility", Math.min(...x.vis) < 0.1 ? "0" : Math.min(...x.vis) >= 16 ? "16+" : Math.min(...x.vis).toFixed(1), "km"],
  ].map(([k, v, u]) => `<div><dt>${k}</dt><dd>${v} <small>${u}</small></dd></div>`).join("");
  $("#envAdvice", root).innerHTML = x.advice.map((a) => `<li>${esc(a)}</li>`).join("");
  $("#envWhy", root).textContent = x.why;
  $("#envResearch", root).innerHTML = x.research.map((r) => `<li>${link(r.url, r.title)}<span class="by">${esc(r.by)}</span><span>${esc(r.finding)}</span></li>`).join("");
  provenance(x);
  live(S); chart(S); compare(S);
}

function provenance(x) {
  const own = {
    0: [["Station", `${x.site} (AirNow id ${x.site_id})`], ["Run by", x.agency]],
    1: [["Station", `${x.airport} (${x.station})`]],
  };
  const raw = {
    0: `<details><summary>Open the 24 original files</summary><div class="env-hours">${x.pm_urls.map((u, i) => link(u, hhmm(i * 60 + x.minute))).join("")}</div>
        <p class="note">Each file covers the whole network for one hour. Search it for <b class="mono">${esc(x.site_id)}</b> and the line with PM2.5. File names use UTC, the times above are local.</p></details>`,
    1: `<p class="env-raw">${link(x.weather_url, "Open the original airport reports of this day")}</p>`,
  };
  $("#envSources", root).innerHTML = cat.sources.map((s, i) => `<article class="env-src">
    <div class="env-src-h"><span class="pill ${i < 2 ? "low" : i === 2 ? "neutral" : "mod"}">${["Measured", "Measured", "Fixed value", "Estimated"][i]}</span><h4>${esc(s.what)}</h4></div>
    <p><b>${esc(s.name)}</b>, ${esc(s.by)}</p>
    ${own[i] ? `<dl>${own[i].map(([k, v]) => `<div><dt>${k}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>` : i === 3 ? `<dl><div><dt>Used here</dt><dd>${x.tvoc} ppb</dd></div></dl>` : ""}
    <p>${esc(s.how)}</p>${raw[i] || ""}<p class="env-raw">${link(s.url, s.label)}</p></article>`).join("");
  const notes = [...cat.notes];
  if (x.filled.length) notes.push(`One or more hours were missing at the station (${x.filled.map((i) => hhmm(i * 60 + x.minute)).join(", ")}). They are filled with the average of the hour before and after.`);
  $("#envNotes", root).innerHTML = notes.map((n) => `<li>${esc(n)}</li>`).join("");
}

// current conditions: outdoor record beside the simulated room
function now(S) {
  const run = active(S) === sel, x = item(sel);
  if (run) return { ...S.env.environment, run };
  const min = x.start * 60, i = Math.max(0, Math.min(23, Math.round((min - x.minute) / 60)));
  return { run, minute: min, pm25: x.pm25[i], temp: x.temp[i], rh: x.rh[i], wind: x.wind[i], vis: x.vis[i], wx: x.wx[i], wx_text: x.wx_text[i] };
}

function live(S) {
  const n = now(S), virtual = S.settings.source === "virtual", x = item(sel);
  const st = $("#envState", root);
  st.textContent = n.run ? "Running in the classroom" : virtual ? "Starting" : "Record only. To run it, choose the virtual ESP32 in Settings";
  st.className = `pill ${n.run ? "low" : "neutral"}`;
  st.hidden = !n.run && virtual && pending !== sel;
  $("#envRun", root).hidden = !st.hidden;
  $("#envOff", root).hidden = !active(S);
  $("#envClock", root).textContent = hhmm(n.minute);
  $("#envWx", root).textContent = `${n.wx_text ? n.wx_text[0].toUpperCase() + n.wx_text.slice(1) : "No rain, fog or haze reported"}, wind ${Math.round(n.wind)} km/h, visibility ${n.vis >= 16 ? "16 km or more" : n.vis < 0.1 ? "under 100 m" : n.vis < 1 ? `${Math.round(n.vis * 10) * 100} m` : `${n.vis.toFixed(1)} km`}`;
  if (stop) stop.set({ id: sel, vis: n.vis, wx: n.wx, wind: n.wind, minute: n.minute, pm: n.pm25 });
  const t = n.run ? S.tick : null, o = n.run ? S.env.outdoor : { co2: 420, tvoc: x.tvoc, pm25: n.pm25, temp: n.temp, rh: n.rh };
  $("#envLive", root).innerHTML = `<tr><th></th><th class="num">Outside</th><th class="num">In the classroom</th><th></th></tr>` + ["pm25", "co2", "temp", "rh", "tvoc"].map((p) => {
    const s = t ? t.rule.status[p] : null;
    return `<tr><td><a href="#/${p}">${PNAME[p]}</a></td><td class="num">${fmt(p, o[p])}${p === "tvoc" ? "<small> est.</small>" : ""}</td><td class="num"><b>${t ? fmt(p, t.r[p]) : "–"}</b> <small>${PUNIT[p]}</small></td>
      <td>${s === null ? "" : `<span class="pill ${RISK_CLASS[s]}">${["Good", "Elevated", "High"][s]}</span>`}</td></tr>`;
  }).join("");
  const i = n.run ? S.env.inputs : null;
  $("#envCtl", root).hidden = !i;
  if (i) {
    const out = (S.tick && S.tick.out) || {};
    const v = { window: i.window > 0, purifier: !!out.purifier, fan: !!out.fan, heater: i.heater, ac: i.ac };
    $$("[data-ctl]", root).forEach((b) => { const on = v[b.dataset.ctl]; b.classList.toggle("on", on); b.setAttribute("aria-pressed", on); $("small", b).textContent = b.dataset.ctl === "window" ? (on ? `${Math.round(i.window * 100)}% open` : "closed") : on ? "on" : "off"; });
    $("#envPeople", root).textContent = `${i.occupants} students, ${S.env.ach} air changes per hour`;
  }
  const sl = $("#envHour", root);
  sl.disabled = !n.run;
  if (document.activeElement !== sl || !sl.matches(":active")) sl.value = n.minute / 60;
  $("#envHourV", root).textContent = hhmm(sl.value * 60);
}

function chart(S) {
  const x = item(sel), c = SERIES[series], n = now(S), d = x[series];
  const pos = Math.max(0, Math.min(23, (n.minute - x.minute) / 60));
  $$("#envSeg button", root).forEach((b) => b.classList.toggle("on", b.dataset.s === series));
  $("#envChartT", root).textContent = `${c.name} on ${day(x.date)}`;
  const R = S.settings.rules || {}, th = [];
  $("#envChartS", root).textContent = `recorded outdoors, local time${series === "pm25" && R.pm25 ? `. Dashed lines: WHO guideline ${cat.who}${Math.max(...d) > 30 ? `, our high limit ${R.pm25.high}` : ""}` : ""}`;
  if (series === "pm25") th.push({ y: cat.who, color: "#1f8f5f", label: `WHO guideline ${cat.who}` });
  if (series === "pm25" && Math.max(...d) > 30 && R.pm25) th.push({ y: R.pm25.high, color: RISK_COLOR[2], label: Math.max(...d) < 250 ? `high from ${R.pm25.high}` : "" });
  if (series === "pm25" && Math.max(...d) >= 250) th[0].label = "";
  lineChart($("#envChart", root), {
    series: [{ data: d, color: c.color, width: 2.2, fill: true }], labels: d.map((_, i) => (i % (root.clientWidth < 600 ? 6 : 3) ? undefined : hhmm(i * 60 + x.minute))), thresholds: th, xTicks: 24, marker: pos, markerColor: "#101418", zero: series !== "temp",
    hover: (i) => `${hhmm(i * 60 + x.minute)}   ${d[i].toFixed(c.dec)} ${c.unit}${x.wx_text[i] ? `   ${x.wx_text[i]}` : ""}`,
  });
}

async function compare(S) {
  const n = now(S), hour = Math.floor(n.minute / 60), key = `${sel}@${hour}`;
  if (key === cmpKey) return;
  cmpKey = key;
  const r = await api(`/api/environment_compare?id=${sel}&hour=${hour}`);
  if (!root || key !== cmpKey || !r.ok) return;
  const low = (p) => Math.min(...r.choices.map((c) => Math.round(c.end[p])));
  const lp = low("pm25"), lc = low("co2");
  $("#envCmpT", root).textContent = `The same lesson, five ways, from ${String(hour).padStart(2, "0")}:00`;
  $("#envCmp", root).innerHTML = `<thead><tr><th>After ${r.minutes} minutes</th>${PARAMS.map((p) => `<th class="num">${PNAME[p]}</th>`).join("")}</tr></thead><tbody>${r.choices.map((c) => `<tr><td>${esc(c.label)}</td>${PARAMS.map((p) =>
    `<td class="num"><span class="cell ${RISK_CLASS[c.status[p]]}">${fmt(p === "pm25" ? "co2" : p, c.end[p])}</span>${(p === "pm25" && Math.round(c.end.pm25) === lp) || (p === "co2" && Math.round(c.end.co2) === lc) ? '<small class="lowest">lowest</small>' : ""}</td>`).join("")}</tr>`).join("")}</tbody>`;
  $("#envVerdict", root).textContent = r.verdict;
}

function csv() {
  const x = item(sel);
  const rows = [["local_time", "pm25_ugm3", "temp_c", "rh_pct", "wind_kmh", "visibility_km", "weather_code", "pm25_source_file"],
    ...x.pm25.map((v, i) => [`${x.date} ${hhmm(i * 60 + x.minute)}`, v, x.temp[i], x.rh[i], x.wind[i], x.vis[i], x.wx[i], x.pm_urls[i]])];
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([rows.map((r) => r.join(",")).join("\r\n")], { type: "text/csv" }));
  a.download = `environment_${x.id}_${x.date}.csv`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

function build(S) {
  root.innerHTML = `
  <p class="env-intro">Pick an environment. The classroom moves into a real day that was measured in that kind of air, and every page of the app follows it. The number on each tile is the average PM2.5 of that day outdoors, in µg/m³.</p>
  <div id="envPick"></div>
  <section class="env-hero">
    <canvas id="envScene" role="img" aria-label="View from the classroom window, drawn from the recorded weather"></canvas>
    <div class="env-hero-t"><span class="pill neutral" id="envState"></span><button class="btn sm" id="envRun" hidden>Run this day in the classroom</button><h2 id="envName"></h2><p id="envWhere"></p></div>
    <div class="env-hero-b"><b class="mono" id="envClock"></b><span id="envWx"></span></div>
  </section>
  <div class="grid env-two">
    <section class="card"><div class="card-h"><h3>Outside and inside, right now</h3><div class="right"><button class="btn sm" id="envOff" hidden>Back to the usual day</button></div></div>
      <div class="card-b"><table class="t env-live" id="envLive"></table>
        <div id="envCtl" hidden><div class="env-ctl">
          ${[["window", "window", "Windows"], ["purifier", "filter", "Purifier"], ["fan", "fan", "Exhaust fan"], ["heater", "sun", "Heater"], ["ac", "wind", "AC"]].map(([k, ic, l]) => `<button class="btn" data-ctl="${k}">${ICON[ic]}<span>${l}<small></small></span></button>`).join("")}
        </div><p class="note" id="envPeople"></p></div></div></section>
    <section class="card"><div class="card-h"><h3>What this air is like</h3></div><div class="card-b"><p class="env-air" id="envAir"></p><dl class="facts two" id="envFacts"></dl><h4 class="env-do">What to do</h4><ul class="env-list" id="envAdvice"></ul></div></section>
  </div>
  <section class="card env-gap"><div class="card-h"><h3 id="envChartT"></h3><span class="sub" id="envChartS"></span>
      <div class="right"><div class="seg" id="envSeg">${Object.entries(SERIES).map(([k, s]) => `<button data-s="${k}">${s.name}</button>`).join("")}</div></div></div>
    <div class="card-b"><div class="chart-wrap"><canvas id="envChart"></canvas></div>
      <label class="env-time"><span>Move to another time of the day</span><input type="range" id="envHour" min="0" max="23.75" step="0.25"><b class="mono" id="envHourV"></b></label></div></section>
  <section class="card env-gap"><div class="card-h"><h3 id="envCmpT">The same lesson, five ways</h3></div><div class="card-b"><div class="env-scroll"><table class="t env-cmp" id="envCmp"></table></div><p class="env-verdict" id="envVerdict"></p>
      <p class="note">Calculated with the classroom model and the recorded outdoor air, 36 students unless stated.</p></div></section>
  <section class="card env-gap"><div class="card-h"><h3>Where the data comes from</h3><div class="right"><button class="btn sm" id="envCsv">${ICON.download}Download this day (CSV)</button></div></div>
    <div class="card-b"><p class="env-why"><b>Why this day.</b> <span id="envWhy"></span></p><div class="env-srcs" id="envSources"></div></div></section>
  <div class="grid env-two">
    <section class="card"><div class="card-h"><h3>Research behind it</h3></div><div class="card-b"><ul class="env-research" id="envResearch"></ul></div></section>
    <section class="card"><div class="card-h"><h3>Good to know</h3></div><div class="card-b"><ul class="env-list" id="envNotes"></ul></div></section>
  </div>`;
  $("#envPick", root).addEventListener("click", (e) => { const b = e.target.closest("[data-id]"); if (b) { const id = b.dataset.id; choose(id, S); const again = $(`[data-id="${id}"]`, root); if (again) again.focus({ preventScroll: true }); } });
  $("#envSeg", root).addEventListener("click", (e) => { const b = e.target.closest("[data-s]"); if (b) { series = b.dataset.s; chart(S); } });
  $("#envRun", root).addEventListener("click", () => choose(sel, S));
  $("#envOff", root).addEventListener("click", async () => { if (await post({ environment: "off" })) toast("Usual day", "The classroom is back to its normal weather."); });
  $("#envHour", root).addEventListener("input", (e) => { $("#envHourV", root).textContent = hhmm(e.target.value * 60); });
  $("#envHour", root).addEventListener("change", (e) => { post({ hour: Number(e.target.value) }); e.target.blur(); });
  $("#envCsv", root).addEventListener("click", csv);
  $(".env-ctl", root).addEventListener("click", async (e) => {
    const b = e.target.closest("[data-ctl]"); if (!b) return;
    const k = b.dataset.ctl, on = !b.classList.contains("on");
    if (k === "purifier" || k === "fan") await api("/api/relay", { ch: k, on });
    else if (k === "window") await api("/api/action", { action: on ? "open_windows" : "close_windows" });
    else await post({ [k]: on });
    toast("Classroom updated", `${b.querySelector("span").firstChild.textContent}: ${k === "window" ? (on ? "open" : "closed") : on ? "on" : "off"}. The readings follow in a few seconds.`);
  });
  stop = scene($("#envScene", root));
}

// the first load waits for the gateway: on the live site it starts a few seconds after the page
async function load(S) {
  if (loading) return;
  loading = true;
  try { const r = await api("/api/environments"); if (r.items) cat = r; } catch { /* shown below */ }
  loading = false;
  if (!root) return;
  if (cat) open(S); else root.innerHTML = `<p>The recorded days could not be loaded. Please reload the page.</p>`;
}

function open(S) {
  sel = active(S) || sel || "clean";
  build(S);
  detail(S);
}

export default {
  mount(el, S) {
    root = el; cmpKey = "";
    el.innerHTML = `<p class="muted">Loading the recorded days.</p>`;
    if (S.ready) { if (cat) open(S); else load(S); }
  },
  update(S, kind) {
    if (!root) return;
    if (!cat) { load(S); return; }
    if (!$("#envPick", root)) { open(S); return; }
    if (kind === "all") { const a = active(S); if (a && !busy) sel = a; detail(S); return; }
    if (kind === "env") {
      const a = active(S);
      if (this._a !== a) { this._a = a; picker(S); }
      live(S); chart(S); compare(S);
    } else if (kind === "tick") live(S);
    else if (kind === "settings") detail(S);
  },
  unmount() { if (stop) stop.end(); stop = null; root = null; this._a = undefined; },
};
