import { downloadCsv, HOSTED } from "../transport.js";
import { $, $$, api, ICON, PARAMS, PNAME, PCOLOR, LABELS, RISK_COLOR, riskPill, wallTime, PNAME_TXT, PUNIT, fmt } from "../util.js";
import { lineChart } from "../charts.js";

let root, minutes = 60, rows = [];
const NMIN = { co2: 400, pm25: 0, temp: 18, rh: 20, tvoc: 0 }, NMAX = { co2: 2500, pm25: 150, temp: 35, rh: 90, tvoc: 1000 };

export default {
  mount(el, S) {
    root = el;
    el.innerHTML = `
    <div class="grid hist-top" id="hstats"></div>
    <div class="card" style="margin-top:14px">
      <div class="card-h"><h3>All readings together</h3><span class="sub">scaled 0 to 1, as the SNN sees them</span>
        <div class="right">
          <div class="seg" id="rng">${[15, 60, 240].map((m) => `<button data-m="${m}" class="${m === minutes ? "on" : ""}">${m < 60 ? m + " min" : m / 60 + " h"}</button>`).join("")}</div>
          <button class="btn sm" id="csv">${ICON.download}Export CSV</button>
        </div></div>
      <div class="card-b">
        <div class="chart-wrap" style="height:300px"><canvas id="hchart"></canvas></div>
        <div class="bandstrip" id="hband"></div>
        <div class="legend" style="margin-top:8px">${PARAMS.map((p) => `<span><i style="background:${PCOLOR[p]}"></i>${PNAME[p]}</span>`).join("")}<span class="muted" id="hcount"></span></div>
      </div>
    </div>
    <div class="grid hist-low">
      <div class="card"><div class="card-h"><h3>Incidents</h3></div>
        <div class="card-b"><table class="t" id="inc"></table></div></div>
      <div class="card"><div class="card-h"><h3>Event log</h3><span class="sub">${HOSTED ? "kept while this tab is open" : "stored in data/cogniaq.db"}</span></div>
        <div class="card-b" style="max-height:420px;overflow:auto"><table class="t" id="evlog"></table></div></div>
    </div>`;
    $$("#rng button", el).forEach((b) => b.addEventListener("click", () => {
      minutes = Number(b.dataset.m);
      $$("#rng button", el).forEach((x) => x.classList.toggle("on", x === b));
      load(S);
    }));
    $("#csv", el).addEventListener("click", () => downloadCsv(minutes));
    load(S);
  },
  update(S, kind) {
    if (!root) return;
    if (kind === "link" || kind === "all") stats(S);
    if (kind === "tick" && S.tick && S.tick.point) {
      rows.push(S.tick.point);
      const cutoff = Date.now() / 1000 - minutes * 60;
      while (rows.length && rows[0].ts < cutoff) rows.shift();
      if (S.tick.seq % 3 === 0) chart();
      incidents(S);
    }
    if (kind === "event") events();
  },
  unmount() { root = null; },
};

async function load(S) {
  rows = await api(`/api/history?minutes=${minutes}`);
  chart(); stats(S); incidents(S); events();
}

function chart() {
  if (!root) return;
  const step = Math.max(1, Math.floor(rows.length / 900));
  const r = rows.filter((_, i) => i % step === 0);
  lineChart($("#hchart", root), {
    series: PARAMS.map((p) => ({ data: r.map((x) => Math.max(0, Math.min(1, (x[p] - NMIN[p]) / (NMAX[p] - NMIN[p])))), color: PCOLOR[p], width: 1.7 })),
    labels: r.map((x) => wallTime(x.ts).slice(0, 5)), yMin: 0, yMax: 1,
    hover: (i) => [wallTime(r[i].ts), ...PARAMS.map((p) => `${PNAME_TXT[p]}  ${fmt(p, r[i][p])} ${PUNIT[p]}`)],
  });
  $("#hband", root).innerHTML = r.map((x) => `<div style="flex:1;background:${x.level === null || x.level === undefined ? "#e7e5df" : RISK_COLOR[x.level]};opacity:${x.level ? 0.9 : 0.5}"></div>`).join("");
  $("#hcount", root).textContent = `${rows.length.toLocaleString()} readings`;
}

function stats(S) {
  if (!root) return;
  const s = S.stats || {};
  const items = [["Readings stored", s.readings], ["Alerts raised", s.alerts], ["Improvements verified", s.verified], ["Escalations", s.escalations]];
  $("#hstats", root).innerHTML = items.map(([k, v]) => `<div class="card kpi"><div class="eyebrow">${k}</div><div class="v">${(v || 0).toLocaleString()}</div></div>`).join("");
}

function incidents(S) {
  const L = S.loop || {};
  const list = [...(L.closed || [])].reverse();
  if (L.incident) list.unshift({ ...L.incident, outcome: "open" });
  $("#inc", root).innerHTML = `<tr><th>#</th><th>Peak</th><th>Main cause</th><th>Actions</th><th>Outcome</th></tr>` +
    (list.length ? list.map((i) => `<tr><td class="mono">${i.id}</td><td>${riskPill(LABELS.indexOf(i.peak))}</td><td>${PNAME[i.dominant]}</td><td class="small">${i.actions.map((a) => a.action).join(", ") || "–"}</td><td><span class="pill ${i.outcome === "resolved" ? "low" : i.outcome === "open" ? "mod" : "neutral"}">${i.outcome}${i.escalated ? " · escalated" : ""}</span></td></tr>`).join("")
      : `<tr><td colspan="5" class="muted">No incidents yet.</td></tr>`);
}

async function events() {
  if (!root) return;
  const ev = await api("/api/events");
  $("#evlog", root).innerHTML = `<tr><th>Time</th><th>Kind</th><th>Event</th><th>Engine</th></tr>` +
    ev.slice(0, 150).map((e) => `<tr><td class="mono small">${wallTime(e.ts)}</td><td><span class="pill ${e.kind === "alert" || e.kind === "escalation" ? "high" : e.kind === "verified" ? "low" : e.kind === "action" || e.kind === "agent" ? "agent" : "neutral"}">${e.kind}</span></td><td><b style="font-weight:500">${e.title}</b><div class="small muted">${e.detail || ""}</div></td><td class="small">${e.engine === "agent" ? "Agent" : "SNN"}</td></tr>`).join("");
}
