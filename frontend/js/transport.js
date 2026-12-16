// Talks to the gateway: over HTTP/WebSocket on a PC, or to a Web Worker on the hosted site.
// tools/build_web.py sets data-mode="hosted" on <html>.

export const HOSTED = document.documentElement.dataset.mode === "hosted";

let worker = null, nextId = 0;
const waiting = new Map();

function split(path) {
  const u = new URL(path, location.href);
  return [u.pathname, Object.fromEntries(u.searchParams)];
}

function ask(path, body) {
  const [p, query] = split(path);
  return new Promise((resolve, reject) => {
    const id = ++nextId;
    waiting.set(id, { resolve, reject });
    worker.postMessage({ id, path: p, query, body: body || {} });
  });
}

// returns the JSON reply (or text for CSV)
export async function api(path, body) {
  if (HOSTED) return ask(path, body);
  const opt = body === undefined ? {} : { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) };
  const r = await fetch(path, opt);
  return (r.headers.get("content-type") || "").includes("json") ? r.json() : r.text();
}

export async function downloadCsv(minutes) {
  const text = await api(`/api/export.csv?minutes=${minutes}`);
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([text], { type: "text/csv" }));
  a.download = "cogniaq_readings.csv";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

// handlers: message(obj), offline(), boot(text, pct), fatal(text)
export function connect(handlers) {
  if (HOSTED) return connectWorker(handlers);
  let retry = 0;
  const open = () => {
    const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
    ws.onopen = () => { retry = 0; };
    ws.onmessage = (ev) => handlers.message(JSON.parse(ev.data));
    ws.onclose = () => { handlers.offline(); setTimeout(open, Math.min(5000, 600 * ++retry)); };
  };
  open();
}

const KEY = "cogniaq.settings";
function connectWorker(handlers) {
  worker = new Worker("/worker.js", { type: "module" });
  worker.onerror = (e) => handlers.fatal(e.message || "The simulator could not start");
  worker.onmessage = ({ data }) => {
    if (data.kind === "push") handlers.message(JSON.parse(data.data));
    else if (data.kind === "boot") handlers.boot(data.text, data.pct);
    else if (data.kind === "fatal") handlers.fatal(data.text);
    else if (data.kind === "save") { try { localStorage.setItem(KEY, data.data); } catch { /* private mode */ } }
    else if (data.kind === "reply") {
      const w = waiting.get(data.id);
      waiting.delete(data.id);
      if (data.error) w.reject(new Error(data.error)); else w.resolve(JSON.parse(data.data)[1]);
    }
  };
  let saved = "{}";
  try { saved = localStorage.getItem(KEY) || "{}"; } catch { /* private mode */ }
  worker.postMessage({ kind: "start", settings: saved });
}
