// Runs the CognIAQ Python gateway and the virtual ESP32 in a Web Worker.
import { loadPyodide } from "/py/pyodide.mjs";

const stage = (text, pct) => postMessage({ kind: "boot", text, pct });
const push = (data) => postMessage({ kind: "push", data });
const save = (data) => postMessage({ kind: "save", data });

let start;
const saved = new Promise((resolve) => { start = resolve; });

const ready = (async () => {
  const settings = await saved;
  stage("Starting the Python runtime", 20);
  const [py, zip] = await Promise.all([
    loadPyodide({ indexURL: "/py/" }),
    fetch("/py/cogniaq.zip").then((r) => { if (!r.ok) throw new Error(`cogniaq.zip: ${r.status}`); return r.arrayBuffer(); }),
  ]);
  stage("Loading the spiking network", 70);
  py.unpackArchive(zip, "zip");
  const mod = py.pyimport("browser");
  stage("Booting the virtual ESP32", 90);
  await mod.start(settings, push, save);
  return mod;
})();

ready.catch((e) => postMessage({ kind: "fatal", text: String(e && e.message ? e.message : e) }));

onmessage = async ({ data }) => {
  if (data.kind === "start") { start(data.settings); return; }
  try {
    const mod = await ready;
    const out = await mod.call(data.path, JSON.stringify(data.query), JSON.stringify(data.body));
    postMessage({ kind: "reply", id: data.id, data: out });
  } catch (e) {
    postMessage({ kind: "reply", id: data.id, error: String(e && e.message ? e.message : e) });
  }
};
