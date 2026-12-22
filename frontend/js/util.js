// Shared helpers: formatting, icons, API, toasts.

export const PARAMS = ["co2", "pm25", "temp", "rh", "tvoc"];
export const LABELS = ["LOW", "MODERATE", "HIGH"];
export const RISK_CLASS = ["low", "mod", "high"];
export const RISK_COLOR = ["#1f8f5f", "#d08a11", "#cf3b2b"];
export const PCOLOR = { co2: "#2747c5", pm25: "#b0532a", temp: "#8a6d1f", rh: "#0d6d76", tvoc: "#6b4bb0" };
export const PNAME = { co2: "CO<sub>2</sub>", pm25: "PM2.5", temp: "Temperature", rh: "Humidity", tvoc: "TVOC" };
export const PNAME_TXT = { co2: "CO2", pm25: "PM2.5", temp: "Temperature", rh: "Humidity", tvoc: "TVOC" };
export const PUNIT = { co2: "ppm", pm25: "µg/m³", temp: "°C", rh: "%RH", tvoc: "ppb" };
export const PDEC = { co2: 0, pm25: 1, temp: 1, rh: 1, tvoc: 0 };
export const SENSOR = { co2: "MH-Z19B · NDIR", pm25: "SDS011 · laser", temp: "DHT22", rh: "DHT22", tvoc: "MQ-135 · MOx" };

export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

export function fmt(p, v) {
  if (v === null || v === undefined || Number.isNaN(v)) return "–";
  return Number(v).toFixed(PDEC[p] ?? 1);
}

export const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

export function riskPill(cls, text) {
  if (cls === null || cls === undefined) return `<span class="pill neutral">–</span>`;
  return `<span class="pill ${RISK_CLASS[cls]}">${text ?? LABELS[cls]}</span>`;
}

let clockShift = 0;      // the room clock moves when a recorded day is replayed
export function syncClock(t) {
  if (!t || !t.clock) return;
  const [h, m] = t.clock.split(":").map(Number);
  clockShift = (h * 60 + m) * 60 - Math.floor((9 * 3600 + 40 * 60 + t.room_t) / 60) * 60;
}

export function roomClock(rt) {
  if (rt === null || rt === undefined) return "–";
  const t = (((Math.floor(9 * 3600 + 40 * 60 + rt) + clockShift) % 86400) + 86400) % 86400;
  const h = String(Math.floor(t / 3600)).padStart(2, "0");
  const m = String(Math.floor((t % 3600) / 60)).padStart(2, "0");
  return `${h}:${m}`;
}

export function ago(ts) {
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 60) return `${Math.floor(s)}s ago`;
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  return `${Math.floor(s / 3600)}h ago`;
}

export function wallTime(ts) {
  const d = new Date(ts * 1000);
  return d.toTimeString().slice(0, 8);
}

export { api } from "./transport.js";

// piecewise-linear severity (0..3); curves come from cogniaq/labeling.py
export function severity([xs, ys], v) {
  if (v <= xs[0]) return ys[0];
  for (let i = 1; i < xs.length; i++) if (v <= xs[i]) return ys[i - 1] + ((ys[i] - ys[i - 1]) * (v - xs[i - 1])) / (xs[i] - xs[i - 1]);
  return ys[ys.length - 1];
}

export function toast(title, body = "", kind = "") {
  let box = $(".toasts");
  if (!box) { box = document.createElement("div"); box.className = "toasts"; document.body.appendChild(box); }
  while (box.childElementCount > 2) box.firstElementChild.remove();
  const t = document.createElement("div");
  t.className = `toast ${kind}`;
  t.setAttribute("role", "status");
  t.innerHTML = `<b>${title}</b>${body}`;
  box.appendChild(t);
  setTimeout(() => { t.style.opacity = "0"; t.style.transition = "opacity .3s"; }, 4200);
  setTimeout(() => t.remove(), 4600);
}

const P = (d) => `<svg viewBox="0 0 24 24" fill="none" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${d}</svg>`;
export const ICON = {
  co2: P('<path d="M3 9h9a3 3 0 1 0-3-3"/><path d="M3 13h14.5a3 3 0 1 1-3 3"/><path d="M3 17h6"/>'),
  pm25: P('<circle cx="7" cy="8" r="2.4"/><circle cx="16" cy="6" r="1.4"/><circle cx="17.5" cy="14" r="2.8"/><circle cx="8.5" cy="17" r="1.6"/><path d="M12 11h.01M12.5 19.5h.01M4 13h.01"/>'),
  tvoc: P('<path d="M9.5 3h5M10.5 3v6L5 18.2A2 2 0 0 0 6.7 21h10.6a2 2 0 0 0 1.7-2.8L13.5 9V3"/><path d="M7.8 14.5h8.4"/>'),
  temp: P('<path d="M14 14.2V5a2.5 2.5 0 0 0-5 0v9.2a4.2 4.2 0 1 0 5 0Z"/><path d="M11.5 9v8M17.5 6H20M17.5 10H20"/>'),
  rh: P('<path d="M12 3.2s6.2 6.6 6.2 11a6.2 6.2 0 0 1-12.4 0c0-4.4 6.2-11 6.2-11Z"/><path d="M9 15a3 3 0 0 0 3 3"/>'),
  overview: P('<rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/><rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/>'),
  model: P('<circle cx="5" cy="6" r="2"/><circle cx="5" cy="18" r="2"/><circle cx="12" cy="12" r="2"/><circle cx="19" cy="7" r="2"/><circle cx="19" cy="17" r="2"/><path d="M7 6.8 10.2 11M7 17.2l3.2-4.2M13.9 11.2 17.1 8M13.9 12.8l3.2 3.2"/>'),
  agent: P('<path d="M12 3v3M12 18v3M3 12h3M18 12h3"/><circle cx="12" cy="12" r="5"/><path d="m10 12 1.5 1.5L14.5 10.5"/>'),
  environment: P('<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c2.6 2.7 3.9 5.7 3.9 9s-1.3 6.3-3.9 9c-2.6-2.7-3.9-5.7-3.9-9S9.4 5.7 12 3Z"/>'),
  env_clean: P('<path d="M12 3 6.5 11H9l-4 6h14l-4-6h2.5L12 3ZM12 17v4"/>'),
  env_normal: P('<path d="M3 21h18M5 21V9h6v12M11 21V4h8v17M8 12.5h.01M8 16h.01M15 8h.01M15 12h.01M15 16h.01"/>'),
  env_rain: P('<path d="M7 14a4 4 0 0 1-.4-8 5.5 5.5 0 0 1 10.6 1.3A3.4 3.4 0 0 1 17 14M8 17l-1 3M12.5 17l-1 3M17 17l-1 3"/>'),
  env_humid: P('<circle cx="8.5" cy="8.5" r="3.2"/><path d="M8.5 2.5v1M2.5 8.5h1M4.3 4.3l.7.7M12.7 4.3l-.7.7M16.5 10.5s3.8 4 3.8 6.6a3.8 3.8 0 0 1-7.6 0c0-2.6 3.8-6.6 3.8-6.6Z"/>'),
  env_heat: P('<circle cx="12" cy="12" r="4"/><path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3M5.3 5.3l2.1 2.1M16.6 16.6l2.1 2.1M5.3 18.7l2.1-2.1M16.6 7.4l2.1-2.1"/>'),
  env_dust: P('<path d="M4 5h16M6 9h13M8 13h9M10 17h5M12 21h1.5"/>'),
  env_smoke: P('<path d="M12 21c-3.6 0-6-2.3-6-5.6C6 11 10.5 9.500 10 4c4.600 2.200 8 6.700 8 11.200 0 3.500-2.400 5.800-6 5.800Z"/><path d="M12 21c-1.600 0-2.700-1.100-2.700-2.700 0-1.900 1.900-2.800 2.200-5 1.900 1.300 3.200 3 3.200 5 0 1.600-1.100 2.700-2.700 2.700Z"/>'),
  env_smog: P('<path d="M7 11a4 4 0 0 1 .3-7.300 5 5 0 0 1 9.300 1.600A3 3 0 0 1 17 11M3 15h12M18 15h3M6 19h13"/>'),
  env_traffic: P('<path d="M4 16v-3l2-5h12l2 5v3ZM4 13h16M7 16v2M17 16v2M7.500 14.500h.01M16.500 14.500h.01"/>'),
  env_fireworks: P('<path d="M12 9V3M12 21v-6M9 12H3M21 12h-6M9.900 9.900 5.600 5.600M18.400 18.400l-4.300-4.300M14.100 9.900l4.300-4.300M5.600 18.400l4.300-4.300"/>'),
  env_fog: P('<path d="M3 7h11M17 7h4M5 11h15M3 15h6M12 15h9M6 19h12"/>'),
  env_cold: P('<path d="M10 14.200V5a2.500 2.500 0 0 0-5 0v9.200a4.200 4.200 0 1 0 5 0ZM17.500 4v10M13.500 6.500l8 5M21.500 6.500l-8 5"/>'),
  env_snow: P('<path d="M12 2.500v19M3.800 7.200l16.400 9.600M20.200 7.200 3.800 16.800M9.500 4 12 6.500 14.500 4M9.500 20l2.500-2.500 2.500 2.500"/>'),
  lab: P('<rect x="6" y="6" width="12" height="12" rx="2"/><rect x="9.5" y="9.5" width="5" height="5" rx="0.8"/><path d="M9 3v3M12 3v3M15 3v3M9 18v3M12 18v3M15 18v3M3 9h3M3 12h3M3 15h3M18 9h3M18 12h3M18 15h3"/>'),
  history: P('<path d="M3 12a9 9 0 1 0 3-6.7"/><path d="M3 4v4h4"/><path d="M12 7v5l3 2"/>'),
  settings: P('<path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/>'),
  snn: P('<path d="M3 12h3l2-6 3 12 2.5-9 2 5H21"/>'),
  bot: P('<rect x="5" y="8" width="14" height="11" rx="3"/><path d="M12 4v4M9 13h.01M15 13h.01M9.5 16.5h5"/>'),
  wind: P('<path d="M3 8h11a3 3 0 1 0-3-3M3 12h15a3 3 0 1 1-3 3M3 16h7"/>'),
  fan: P('<circle cx="12" cy="12" r="1.6"/><path d="M12 10.4c0-3.5 1-6.4 3.4-6.4 2.6 0 2.6 4-3.4 6.4ZM13.6 12c3.5 0 6.4 1 6.4 3.4 0 2.6-4 2.6-6.4-3.4ZM12 13.6c0 3.5-1 6.4-3.4 6.4-2.6 0-2.6-4 3.4-6.4ZM10.4 12C6.9 12 4 11 4 8.6 4 6 8 6 10.4 12Z"/>'),
  filter: P('<rect x="5" y="3" width="14" height="18" rx="2"/><path d="M8 7h8M8 11h8M8 15h8"/>'),
  door: P('<path d="M5 21V4a1 1 0 0 1 1-1h9l4 2v16"/><path d="M3 21h18M12 12h.01"/>'),
  pause: P('<rect x="6" y="5" width="4" height="14" rx="1"/><rect x="14" y="5" width="4" height="14" rx="1"/>'),
  play: P('<path d="M7 5v14l11-7Z"/>'),
  mute: P('<path d="M11 5 6 9H3v6h3l5 4V5Z"/><path d="m16 9 5 5M21 9l-5 5"/>'),
  bell: P('<path d="M6 16V11a6 6 0 1 1 12 0v5l1.5 2h-15Z"/><path d="M10 20a2 2 0 0 0 4 0"/>'),
  download: P('<path d="M12 4v11M7 10l5 5 5-5M5 20h14"/>'),
  reboot: P('<path d="M20 12a8 8 0 1 1-2.3-5.6"/><path d="M20 4v5h-5"/>'),
  check: P('<path d="m5 12 4.5 4.5L19 7"/>'),
  window: P('<rect x="4" y="3" width="16" height="18" rx="1.5"/><path d="M12 3v18M4 12h16"/>'),
  sun: P('<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>'),
  send: P('<path d="M4 12 20 4l-6 16-3-7-7-1Z"/>'),
  trash: P('<path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/>'),
};

export const LOGO = `<svg class="brand-mark" viewBox="0 0 32 32" fill="none">
  <rect x="1" y="1" width="30" height="30" rx="8" fill="#e9edf1"/>
  <path d="M6 18.5h4.2l2.3-7.5 3.2 12 2.6-9.2 1.8 4.7H26" stroke="#101418" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"/>
  <circle cx="26" cy="18.5" r="2.1" fill="#1f8f5f"/>
</svg>`;
