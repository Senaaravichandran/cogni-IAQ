import { $, $$, api, toast, ICON, PARAMS, PNAME, PUNIT, fmt, LABELS } from "../util.js";
import { oled } from "../charts.js";

let root, filter = { log: true, json: false }, lastSerialLen = 0, flowTimer = null;

const hexBytes = (s) => (s || "").split(" ").filter(Boolean).map((h) => parseInt(h, 16));
function decMhz(s) {
  const b = hexBytes(s); if (b.length !== 9) return ["–", false];
  const cs = ((0xff - (b.slice(1, 8).reduce((a, c) => a + c, 0) & 0xff)) + 1) & 0xff;
  return [`CO₂ = ${b[2] * 256 + b[3]} ppm, T≈${b[4] - 40} °C`, cs === b[8]];
}
function decSds(s) {
  const b = hexBytes(s); if (b.length !== 10) return ["–", false];
  const cs = b.slice(2, 8).reduce((a, c) => a + c, 0) & 0xff;
  return [`PM2.5 = ${((b[2] | (b[3] << 8)) / 10).toFixed(1)}, PM10 = ${((b[4] | (b[5] << 8)) / 10).toFixed(1)} µg/m³`, cs === b[8]];
}
function decDht(s) {
  const b = hexBytes(s); if (b.length !== 5) return ["–", false];
  const cs = (b[0] + b[1] + b[2] + b[3]) & 0xff;
  const raw = (b[2] << 8) | b[3];
  const t = ((raw & 0x7fff) / 10) * (raw & 0x8000 ? -1 : 1);
  return [`RH = ${(((b[0] << 8) | b[1]) / 10).toFixed(1)} %, T = ${t.toFixed(1)} °C`, cs === b[4]];
}

function boardSVG() {
  // ESP32-DevKitC V4 drawn with USB at the top; both headers in their real pin order.
  const L = ["15", "2", "0", "4", "16", "17", "5", "18", "19", "GND", "21", "RX0", "TX0", "22", "23", "GND"];
  const R = ["13", "GND", "12", "14", "27", "26", "25", "33", "32", "35", "34", "VN", "VP", "EN", "3V3"];
  const USED = { 15: "#7ad1a0", 4: "#4a86c4", 5: "#5aa9e6", 16: "#e8b04a", 17: "#e08a3c", 21: "#5fd4d0", 22: "#3fb3b0",
    14: "#9aa3ad", 27: "#c3cad2", 26: "#d6a04a", 25: "#d65a4a", 34: "#c38cf0" };
  const py = (i) => 80 + i * 28;
  const pin = (n, i, x, tx, anchor) => `<rect x="${x - 5}" y="${py(i) - 5}" width="10" height="10" rx="1.5" fill="${USED[n] || "#6f5f35"}"/>
    <text x="${tx}" y="${py(i) + 4}" font-size="11" fill="${USED[n] ? "#dfe5ec" : "#626a75"}" text-anchor="${anchor}">${n}</text>`;
  const pins = L.map((n, i) => pin(n, i, 380, 392, "start")).join("") + R.map((n, i) => pin(n, i, 580, 568, "end")).join("");
  const yL = (n) => py(L.indexOf(n)), yR = (n) => py(R.indexOf(n));
  const cap = (x, y, name, bus) => `<text x="${x}" y="${y}" font-size="13" fill="#e6ebf1" class="cap">${name}</text><text x="${x + name.length * 7.9 + 8}" y="${y}" font-size="10.5" fill="#7b8490">${bus}</text>`;
  return `
  <svg class="board-svg" viewBox="0 0 960 560" id="board" role="img" aria-label="Wiring of the CognIAQ node: sensors on the left, outputs on the right">
    <defs>
      <pattern id="grid" width="20" height="20" patternUnits="userSpaceOnUse"><circle cx="1" cy="1" r="0.8" fill="#1f242b"/></pattern>
      <filter id="glow" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="4" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
    </defs>
    <rect x="0" y="0" width="960" height="560" fill="url(#grid)"/>

    <!-- wires: every one ends on the GPIO the firmware uses -->
    <path id="w-dht" class="wire" stroke="${USED[15]}" d="M250 ${yL("15")} H380"/>
    <path id="w-sds2" class="wire" stroke="${USED[4]}" d="M250 ${yL("4")} H380"/>
    <path id="w-sds" class="wire" stroke="${USED[5]}" d="M250 206 H300 V${yL("5")} H380"/>
    <path id="w-mhz" class="wire" stroke="${USED[16]}" d="M250 284 H330 V${yL("16")} H380"/>
    <path id="w-mhz2" class="wire" stroke="${USED[17]}" d="M250 308 H350 V${yL("17")} H380"/>
    <path id="w-sda" class="wire" stroke="${USED[21]}" d="M250 416 H320 V${yL("21")} H380"/>
    <path id="w-scl" class="wire" stroke="${USED[22]}" d="M250 ${yL("22")} H380"/>
    <path id="w-pur" class="wire" stroke="${USED[14]}" d="M580 ${yR("14")} H620 V84 H690"/>
    <path id="w-fan" class="wire" stroke="${USED[27]}" d="M580 ${yR("27")} H644 V112 H690"/>
    <path id="w-buz" class="wire" stroke="${USED[26]}" d="M580 ${yR("26")} H664 V232 H716"/>
    <path id="w-led" class="wire" stroke="${USED[25]}" d="M580 ${yR("25")} H644 V300 H722"/>
    <path id="w-mq" class="wire" stroke="${USED[34]}" d="M580 ${yR("34")} H644 V424 H690"/>

    <!-- ESP32-DevKitC V4 -->
    <rect x="380" y="34" width="200" height="500" rx="10" fill="#1b2026" stroke="#39424d"/>
    <rect x="456" y="24" width="48" height="30" rx="4" fill="#aeb5bc"/><text x="480" y="43" font-size="10" fill="#20252b" text-anchor="middle">USB</text>
    <rect x="428" y="66" width="22" height="18" rx="3" fill="#2d343d"/><circle cx="439" cy="75" r="5" fill="#808994"/><text x="439" y="98" font-size="9" fill="#7b8490" text-anchor="middle">BOOT</text>
    <rect x="510" y="66" width="22" height="18" rx="3" fill="#2d343d"/><circle cx="521" cy="75" r="5" fill="#808994"/><text x="521" y="98" font-size="9" fill="#7b8490" text-anchor="middle">EN</text>
    <rect x="456" y="112" width="48" height="36" rx="3" fill="#0f1216" stroke="#2d343d"/><text x="480" y="134" font-size="9" fill="#7b8490" text-anchor="middle">CP2102</text>
    <circle cx="456" cy="180" r="4" fill="#e0453a"/><text x="465" y="184" font-size="10" fill="#8b949f">PWR</text>
    <circle id="esp-act" cx="456" cy="200" r="4" fill="#3a4048"/><text x="465" y="204" font-size="10" fill="#8b949f">DATA</text>
    <text x="480" y="244" font-size="11.5" fill="#aab3bd" text-anchor="middle" font-weight="500">ESP32-DevKitC</text>
    <text x="480" y="260" font-size="10" fill="#7b8490" text-anchor="middle">LIF-SNN on board</text>
    <rect x="426" y="286" width="108" height="236" rx="4" fill="#262c34"/>
    <rect x="432" y="292" width="96" height="152" rx="3" fill="#a2a9b0" stroke="#c9cfd5"/>
    <text x="480" y="352" font-size="10.5" fill="#23282e" text-anchor="middle" font-weight="500">ESP32-WROOM</text>
    <text x="480" y="368" font-size="10" fill="#3d434a" text-anchor="middle">240 MHz</text>
    <text x="480" y="383" font-size="10" fill="#3d434a" text-anchor="middle">4 MB flash</text>
    <path d="M438 510 V462 h12 v36 h12 v-36 h12 v36 h12 v-36 h12 v36 h12 v-36 h12 v48" stroke="#c9a24a" stroke-width="2" fill="none"/>
    ${pins}

    <!-- DHT22 -->
    ${cap(30, 44, "DHT22", "1-wire")}
    <text x="30" y="66" font-size="13" fill="${USED[15]}" id="lbl-dht">–</text><text x="30" y="84" font-size="13" fill="${USED[15]}" id="lbl-rh"></text>
    <rect x="174" y="32" width="76" height="82" rx="5" fill="#e6e8eb"/>
    ${Array.from({ length: 5 }, (_, r) => Array.from({ length: 4 }, (_, c) => `<rect x="${183 + c * 15}" y="${42 + r * 12}" width="11" height="7" rx="1" fill="#bfc4cb"/>`).join("")).join("")}

    <!-- SDS011 -->
    ${cap(30, 142, "SDS011", "UART1 9600 8N1")}
    <rect x="30" y="152" width="220" height="70" rx="5" fill="#22436a" stroke="#3a66a0"/>
    <circle id="sds-fan" cx="70" cy="187" r="25" fill="#162c47" stroke="#4a7bb8"/>
    <path id="sds-blades" d="M70 166 L74 184 L91 187 L74 191 L70 208 L66 191 L49 187 L66 184 Z" fill="#86aedd" style="transform-origin:70px 187px"/>
    <text x="108" y="182" font-size="13" fill="#fff" id="lbl-pm">–</text><text x="108" y="201" font-size="11.5" fill="#a9c1de" id="lbl-pm10"></text>

    <!-- MH-Z19B -->
    ${cap(30, 250, "MH-Z19B", "UART2 9600 8N1")}
    <rect x="30" y="260" width="220" height="68" rx="5" fill="#1f4d3a" stroke="#2f6b52"/>
    <rect x="42" y="271" width="122" height="46" rx="3" fill="#cfa84e"/>
    <text x="103" y="299" font-size="14" fill="#2b2410" text-anchor="middle" font-weight="500" id="lbl-co2">– ppm</text>
    <text x="242" y="288" font-size="10" fill="#9ccfb6" text-anchor="end">TX</text><text x="242" y="312" font-size="10" fill="#9ccfb6" text-anchor="end">RX</text>

    <!-- SSD1306 OLED -->
    ${cap(30, 362, "SSD1306", "128×64 I²C 0x3C")}
    <rect x="30" y="372" width="220" height="144" rx="6" fill="#1d3554" stroke="#32557f"/>
    <rect x="40" y="384" width="184" height="104" rx="3" fill="#000"/>
    <foreignObject x="44" y="388" width="176" height="96"><canvas xmlns="http://www.w3.org/1999/xhtml" id="oledCv" style="width:176px;height:88px;margin-top:4px;display:block"></canvas></foreignObject>
    <text x="246" y="420" font-size="9" fill="#9fb8d6" text-anchor="end">SDA</text><text x="246" y="448" font-size="9" fill="#9fb8d6" text-anchor="end">SCL</text>

    <!-- relay module -->
    ${cap(690, 44, "2-channel relay", "GPIO27 / GPIO14")}
    <rect x="690" y="54" width="240" height="124" rx="6" fill="#1b4476" stroke="#2d6bb4"/>
    <rect x="722" y="66" width="92" height="62" rx="3" fill="#2c78d0"/><text x="768" y="101" font-size="10.5" fill="#eaf3ff" text-anchor="middle">SRD-05VDC</text>
    <rect x="826" y="66" width="92" height="62" rx="3" fill="#2c78d0"/><text x="872" y="101" font-size="10.5" fill="#eaf3ff" text-anchor="middle">SRD-05VDC</text>
    <text x="695" y="88" font-size="9" fill="#a9c1de">IN2</text><text x="695" y="116" font-size="9" fill="#a9c1de">IN1</text>
    <circle id="rl1" cx="730" cy="152" r="5.5" fill="#1a2f1f"/><text x="742" y="156" font-size="11.5" fill="#e0ebf8">Exhaust fan</text>
    <circle id="rl2" cx="836" cy="152" r="5.5" fill="#1a2f1f"/><text x="848" y="156" font-size="11.5" fill="#e0ebf8">Purifier</text>

    <!-- buzzer + LED -->
    <circle id="buz" cx="738" cy="232" r="22" fill="#0b0d10" stroke="#454d57" stroke-width="1.5"/><circle cx="738" cy="232" r="5" fill="#454d57"/>
    <g id="buzwaves" opacity="0"><path d="M768 216 q10 16 0 32" stroke="#e8b04a" fill="none" stroke-width="2.5"/><path d="M778 208 q15 24 0 48" stroke="#e8b04a" fill="none" stroke-width="2" opacity="0.6"/></g>
    ${cap(800, 230, "Buzzer", "")}<text x="800" y="246" font-size="10.5" fill="#7b8490">LEDC 2.7 kHz, GPIO26</text>
    <circle id="led" cx="738" cy="300" r="16" fill="#4a1d1a" stroke="#7a2e28"/>
    ${cap(800, 298, "Alert LED", "")}<text x="800" y="314" font-size="10.5" fill="#7b8490">220 Ω, GPIO25</text>

    <!-- MQ-135 -->
    ${cap(690, 368, "MQ-135", "ADC1_CH6, 10k/20k divider")}
    <rect x="690" y="378" width="240" height="92" rx="5" fill="#22436a" stroke="#36608f"/>
    <text x="696" y="428" font-size="9" fill="#a9c1de">AO</text>
    <circle cx="752" cy="424" r="34" fill="#8f969d"/><circle cx="752" cy="424" r="25" fill="#7c838a" stroke="#62696f" stroke-dasharray="3 2"/>
    <text x="804" y="420" font-size="14" fill="#fff" id="lbl-mq">–</text><text x="804" y="440" font-size="11" fill="#a9c1de" id="lbl-adc"></text>

    <text x="930" y="540" font-size="10" fill="#59616c" text-anchor="end">signal wiring only, 5 V and GND rails not drawn</text>
  </svg>`;
}

export default {
  mount(el, S) {
    root = el;
    lastSerialLen = 0;
    el.innerHTML = `
    <div class="grid lab-top">
      <div class="card instrument">
        <div class="card-h"><h3>Node schematic</h3><span class="sub" id="schSub">ESP32 node, live from the device stream</span>
          <div class="right"><span class="pill neutral" id="srcPill" style="background:#1f2329;border-color:#343a43;color:#d7dce3"></span></div></div>
        <div class="board-wrap">${boardSVG()}</div>
      </div>
      <div class="card instrument" style="display:flex;flex-direction:column">
        <div class="card-h"><h3>Serial monitor</h3>          <div class="right">
            <button class="btn sm dark ${filter.log ? "on" : ""}" data-f="log">Logs</button>
            <button class="btn sm dark ${filter.json ? "on" : ""}" data-f="json">JSON</button>
            <button class="btn sm dark" id="serPause" title="Pause">${ICON.pause}</button>
            <button class="btn sm dark" id="serClear" title="Clear">${ICON.trash}</button>
          </div></div>
        <div class="serial scroll" id="serial" style="margin-top:10px"></div>
        <div class="serial-bar">
          <span class="mono" style="color:#6b727d">&gt;</span>
          <input class="input" id="serIn" placeholder="try: ping, relay fan on" autocomplete="off">
          <button class="btn sm dark" id="serSend">${ICON.send}</button>
        </div>
      </div>
    </div>

    <div class="grid lab-row">
      <div class="card">
        <div class="card-h"><h3>Hardware source</h3><span class="sub">the same firmware protocol from three places</span>
          <div class="right"><a class="btn sm" href="#/settings/device">Change source</a></div></div>
        <div class="card-b">
          <div class="source-cards" id="srcCards"></div>
          <div class="small muted" id="linkInfo" style="margin-top:10px"></div>
        </div>
      </div>
      <div class="card">
        <div class="card-h"><h3>Firmware</h3><span class="sub" id="fwSub"></span>
          <div class="right"><button class="btn sm" id="btnPing">Ping</button><button class="btn sm" id="btnReboot">${ICON.reboot}Reboot</button></div></div>
        <div class="card-b"><div class="fw-grid" id="fwGrid" style="grid-template-columns:repeat(4,1fr)"></div></div>
      </div>
    </div>

    <div class="grid lab-mid" style="margin-top:14px">
      <div class="card">
        <div class="card-h"><h3>Classroom</h3><span class="sub" id="worldSub">simulated classroom the sensors are measuring</span>
          <div class="right"><button class="btn sm" id="btnPause">${ICON.pause}Pause</button></div></div>
        <div class="card-b world" id="world"></div>
      </div>
      <div class="card">
        <div class="card-h"><h3>Scenarios & events</h3><span class="sub">drive the demo</span></div>
        <div class="card-b">
          <div class="scen" id="scen"></div>
          <div class="hr"></div>
          <div class="eyebrow" style="margin-bottom:6px">Inject an event</div>
          <div style="display:flex;gap:6px;flex-wrap:wrap">
            <button class="btn sm" data-ev="chalk">Board dusting (PM)</button>
            <button class="btn sm" data-ev="cleaning">Cleaning spray (VOC)</button>
            <button class="btn sm" data-ev="marker">Solvent markers</button>
          </div>
          <div class="hr"></div>
          <div class="eyebrow" style="margin-bottom:6px">Simulation speed (room time per wall second)</div>
          <div class="seg" id="speedSeg">${[1, 5, 10, 30, 60].map((s) => `<button data-s="${s}">${s}×</button>`).join("")}</div>
          <div class="tiny muted" style="margin-top:8px">The node still samples every 2 s of wall time, exactly like the firmware; speed only accelerates the classroom physics so a 50-minute lecture can be shown in a few minutes.</div>
        </div>
      </div>
    </div>
    <div class="card instrument" style="margin-top:14px">
      <div class="card-h"><h3>Bus analyzer</h3><span class="sub">raw frames decoded in the browser, checksum verified</span></div>
      <div class="card-b bus-grid">
        <table class="bus-table" id="bus"></table>
        <div class="pins" id="pins"></div>
      </div>
    </div>`;

    $$("[data-f]", el).forEach((b) => b.addEventListener("click", () => { filter[b.dataset.f] = !filter[b.dataset.f]; b.classList.toggle("on"); lastSerialLen = 0; serial(S, true); }));
    $("#serPause", el).addEventListener("click", (e) => { S.serialPaused = !S.serialPaused; e.currentTarget.classList.toggle("on", S.serialPaused); });
    $("#serClear", el).addEventListener("click", () => { S.serial.length = 0; lastSerialLen = 0; $("#serial", el).innerHTML = ""; });
    const send = async () => {
      const v = $("#serIn", el).value.trim().toLowerCase();
      if (!v) return;
      $("#serIn", el).value = "";
      const m = v.split(/\s+/);
      S.serial.push({ ts: Date.now() / 1000, line: `> ${v}`, kind: "log" });
      if (m[0] === "reboot" || m[0] === "ping") await api("/api/device", { cmd: m[0] });
      else if (m[0] === "relay" && (m[1] === "fan" || m[1] === "purifier")) await api("/api/relay", { ch: m[1], on: m[2] === "on" });
      else if (m[0] === "mute") await api("/api/mute", { on: m[1] !== "off" });
      else S.serial.push({ ts: Date.now() / 1000, line: `# unknown command: ${v}`, kind: "log" });
      serial(S, true);
    };
    $("#serSend", el).addEventListener("click", send);
    $("#serIn", el).addEventListener("keydown", (e) => { if (e.key === "Enter") send(); });
    $("#btnPing", el).addEventListener("click", () => api("/api/device", { cmd: "ping" }));
    $("#btnReboot", el).addEventListener("click", () => { api("/api/device", { cmd: "reboot" }); toast("Reboot sent", "The node will replay its boot log and refill the 10-sample window."); });
    $("#btnPause", el).addEventListener("click", (e) => {
      const paused = e.currentTarget.dataset.p === "1";
      api("/api/sim", { pause: !paused });
      e.currentTarget.dataset.p = paused ? "0" : "1";
      e.currentTarget.innerHTML = paused ? `${ICON.pause}Pause` : `${ICON.play}Resume`;
    });
    el.addEventListener("click", async (e) => {
      const ev = e.target.closest("[data-ev]");
      if (ev) { const r = await api("/api/sim", { event: ev.dataset.ev }); if (r.ok) toast("Event injected", ev.textContent); else toast("Not available", r.error); }
      const sc = e.target.closest("[data-sc]");
      if (sc) { const r = await api("/api/sim", { scenario: sc.dataset.sc }); if (r.ok) toast("Scenario applied", sc.querySelector("b").textContent); else toast("Not available", r.error); }
      const sp = e.target.closest("#speedSeg button");
      if (sp) { await api("/api/sim", { speed: Number(sp.dataset.s) }); }
    });
    el.addEventListener("change", (e) => {
      const c = e.target.closest("[data-env]");
      if (!c) return;
      const k = c.dataset.env;
      const v = c.type === "checkbox" ? c.checked : Number(c.value);
      api("/api/sim", { [k]: k === "door" ? (v ? 1 : 0) : v });
    });
    el.addEventListener("input", (e) => {
      const c = e.target.closest("input[type=range][data-env]");
      if (c) { const out = c.closest(".world-row").querySelector(".v"); out.textContent = c.dataset.env === "window" ? `${Math.round(c.value * 100)}%` : c.value; }
    });
  },

  update(S, kind) {
    if (!root) return;
    if (kind === "serial" || kind === "all") serial(S, kind === "all");
    if (kind === "hw" || kind === "all") hw(S);
    if (kind === "env" || kind === "all") world(S);
    if (kind === "tick" || kind === "all" || kind === "link" || kind === "settings" || kind === "device") meta(S);
  },
  unmount() { root = null; if (flowTimer) clearTimeout(flowTimer); },
};

function lineClass(it) {
  if (it.kind === "json") return "json";
  const l = it.line;
  if (l.startsWith("W ")) return "w";
  if (l.startsWith("E ")) return "e";
  if (l.startsWith("# ") || l.startsWith("> ")) return "sim";
  if (l.includes(" snn:")) return "snn";
  if (!/^[IWE] \(/.test(l)) return "rom";
  return "";
}
const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;");

function serial(S, full) {
  if (S.serialPaused && !full) return;
  const box = $("#serial", root);
  const items = S.serial.filter((it) => (it.kind === "json" ? filter.json : filter.log));
  const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 40;
  if (full || items.length < lastSerialLen) {
    box.innerHTML = items.slice(-400).map((it) => `<div class="ln ${lineClass(it)}">${esc(it.line)}</div>`).join("");
  } else {
    const fresh = items.slice(lastSerialLen);
    box.insertAdjacentHTML("beforeend", fresh.map((it) => `<div class="ln ${lineClass(it)}">${esc(it.line)}</div>`).join(""));
    while (box.childElementCount > 450) box.firstElementChild.remove();
  }
  lastSerialLen = items.length;
  if (atBottom || full) box.scrollTop = box.scrollHeight;
}

function hw(S) {
  const h = S.hw;
  if (!h) return;
  oled($("#oledCv", root), h.oled);
  const t = S.tick;
  const out = (t && t.out) || {};
  const led = $("#led", root);
  led.setAttribute("fill", out.led ? "#ff5a45" : "#4a1d1a");
  led.setAttribute("filter", out.led ? "url(#glow)" : "");
  $("#buzwaves", root).setAttribute("opacity", out.buzzer ? "1" : "0");
  $("#rl1", root).setAttribute("fill", out.fan ? "#4dff88" : "#1a2f1f");
  $("#rl2", root).setAttribute("fill", out.purifier ? "#4dff88" : "#1a2f1f");
  $("#w-led", root).style.opacity = out.led ? 1 : 0.35;
  $("#w-buz", root).style.opacity = out.buzzer ? 1 : 0.35;
  $("#w-fan", root).style.opacity = out.fan ? 1 : 0.35;
  $("#w-pur", root).style.opacity = out.purifier ? 1 : 0.35;
  ["w-mhz", "w-mhz2", "w-sds", "w-sds2", "w-dht", "w-mq", "w-sda", "w-scl"].forEach((id) => $("#" + id, root).classList.add("flow"));
  const act = $("#esp-act", root); act.setAttribute("fill", "#46d4ff");
  if (flowTimer) clearTimeout(flowTimer);
  flowTimer = setTimeout(() => {
    if (!root) return;
    ["w-mhz", "w-mhz2", "w-sds", "w-sds2", "w-dht", "w-mq", "w-sda", "w-scl"].forEach((id) => $("#" + id, root).classList.remove("flow"));
    act.setAttribute("fill", "#3a4048");
  }, 900);
  const blades = $("#sds-blades", root);
  blades.style.transition = "transform 1.9s linear"; blades.style.transform = `rotate(${(h.seq * 220) % 360000}deg)`;
  if (t) {
    $("#lbl-co2", root).textContent = `${fmt("co2", t.r.co2)} ppm`;
    $("#lbl-pm", root).textContent = `${fmt("pm25", t.r.pm25)} µg/m³`;
    $("#lbl-pm10", root).textContent = `PM2.5, PM10 ${h.pm10 ?? "–"}`;
    $("#lbl-dht", root).textContent = `${fmt("temp", t.r.temp)} °C`;
    $("#lbl-rh", root).textContent = `${fmt("rh", t.r.rh)} %RH`;
    $("#lbl-mq", root).textContent = `${fmt("tvoc", t.r.tvoc)} ppb`;
    $("#lbl-adc", root).textContent = `ADC ${h.adc.gpio34}, ${h.adc.mv} mV`;
  }
  const [m, mok] = decMhz(h.bus.mhz19_rx), [s, sok] = decSds(h.bus.sds011), [d, dok] = decDht(h.bus.dht22);
  const ck = (ok) => `<td class="${ok ? "ok" : ""}">${ok ? "✓ checksum" : "✗"}</td>`;
  const row = (bus, frame, dec, ok, alt) => frame
    ? `<tr><td>${bus}</td><td class="hex">${frame}</td><td>${dec}</td>${ok === null ? "<td></td>" : ck(ok)}</tr>`
    : `<tr><td>${bus}</td><td class="hex">–</td><td class="muted">${alt}</td><td></td></tr>`;
  const standIn = S.settings.source === "mqtt" ? "potentiometer stand-in (Wokwi)" : "no raw frame";
  $("#bus", root).innerHTML = `<tr><th>Bus</th><th>Frame</th><th>Decoded</th><th></th></tr>
    ${row("UART2 →", h.bus.mhz19_tx, "read CO₂ (0x86)", null, standIn)}
    ${row("UART2 ←", h.bus.mhz19_rx, m, mok, standIn)}
    ${row("UART1 ←", h.bus.sds011, s, sok, standIn)}
    ${row("1-Wire", h.bus.dht22, d, dok, "decoded by the DHT library")}
    <tr><td>ADC1_CH6</td><td class="hex">${h.adc.gpio34.toString(16).toUpperCase().padStart(3, "0")}</td><td>${h.adc.gpio34} / 4095 · ${h.adc.mv} mV</td><td></td></tr>
    <tr><td>I²C 0x3C</td><td class="hex">${h.bus.i2c}</td><td>OLED framebuffer flush</td><td></td></tr>`;
  const P = [["16", "MH-Z19B RX"], ["17", "MH-Z19B TX"], ["5", "SDS011 RX"], ["4", "SDS011 TX"], ["15", "DHT22"], ["34", "MQ-135 AO"],
             ["21", "I²C SDA"], ["22", "I²C SCL"], ["25", "LED"], ["26", "Buzzer"], ["27", "Relay fan"], ["14", "Relay purifier"]];
  $("#pins", root).innerHTML = P.map(([g, f]) => {
    const v = h.pins[g];
    const hi = g === "34" ? true : !!v;
    const st = g === "34" ? `adc ${v}` : ["25", "26", "27", "14"].includes(g) ? (v ? "HIGH" : "LOW") : "bus";
    return `<div class="pin ${hi && g !== "34" && ["25", "26", "27", "14"].includes(g) ? "hi" : ""}"><div class="g">GPIO${g}</div><div class="f">${f}</div><div class="s">${st}</div></div>`;
  }).join("");
}

function world(S) {
  const e = S.env;
  const box = $("#world", root);
  const virtual = S.settings.source === "virtual";
  if (!virtual) {
    box.innerHTML = `<div class="standby">${ICON.lab.replace("<svg", '<svg style="width:20px;height:20px;stroke:#777a81"')}<div><b>Physical environment.</b> <span class="muted">With Wokwi or a real ESP32 the room is real (or the Wokwi sliders and DHT22 controls). Use those to change conditions.</span></div></div>`;
    $("#scen", root).innerHTML = `<div class="muted small">Scenarios are available for the virtual node.</div>`;
    return;
  }
  if (!e) return;
  const t = S.tick;
  const i = e.inputs;
  const focused = document.activeElement && document.activeElement.closest && document.activeElement.closest("#world");
  const tm = PARAMS.map((p) => {
    const tv = e.true[p], mv = t ? t.r[p] : null;
    const err = mv === null ? null : mv - tv;
    return `<div class="tmc"><div class="k">${PNAME[p]}</div><div class="a">${fmt(p, tv)}</div><div class="b">sensor ${fmt(p, mv)} (${err === null ? "–" : (err >= 0 ? "+" : "") + err.toFixed(p === "co2" || p === "tvoc" ? 0 : 1)})</div></div>`;
  }).join("");
  if (!focused) {
    box.innerHTML = `
      <div class="eyebrow">True room state vs sensor reading</div>
      <div class="tm-grid">${tm}</div>
      <div class="world-row"><span>Occupants</span><input type="range" min="0" max="70" step="1" value="${i.occupants}" data-env="occupants"><span class="v">${i.occupants}</span></div>
      <div class="world-row"><span>Windows open</span><input type="range" min="0" max="1" step="0.25" value="${i.window}" data-env="window"><span class="v">${Math.round(i.window * 100)}%</span></div>
      <div class="world-row"><span>Outdoor PM2.5</span>${e.environment ? `<a href="#/environment">recorded: ${e.environment.name}</a>` : `<input type="range" min="5" max="160" step="1" value="${Math.round(e.outdoor.pm25)}" data-env="outdoor_pm">`}<span class="v">${Math.round(e.outdoor.pm25)}</span></div>
      <div style="display:flex;gap:18px;align-items:center;flex-wrap:wrap">
        <label style="display:flex;gap:8px;align-items:center" class="small"><span class="toggle"><input type="checkbox" data-env="door" ${i.door > 0 ? "checked" : ""}><span></span></span>Door open</label>
        <label style="display:flex;gap:8px;align-items:center" class="small"><span class="toggle"><input type="checkbox" data-env="ac" ${i.ac ? "checked" : ""}><span></span></span>Split AC</label>
        <label style="display:flex;gap:8px;align-items:center" class="small"><span class="toggle"><input type="checkbox" data-env="heater" ${i.heater ? "checked" : ""}><span></span></span>Heater</label>
        <span class="small muted">Air changes: <b class="mono">${e.ach}</b>/h · activity: ${i.activity}${e.events.length ? " · event: " + e.events.join(", ") : ""}</span>
      </div>`;
  } else {
    const g = box.querySelector(".tm-grid"); if (g) g.innerHTML = tm;
  }
  $("#worldSub", root).textContent = `simulated 200 m³ room the sensors measure`;
  const sc = $("#scen", root);
  if (!sc.childElementCount && e.scenarios) {
    sc.innerHTML = Object.entries(e.scenarios).map(([k, v]) => `<button class="btn" data-sc="${k}"><span><b>${v}</b></span></button>`).join("");
  }
  $$("#speedSeg button", root).forEach((b) => b.classList.toggle("on", Number(b.dataset.s) === e.speed));
}

function meta(S) {
  const src = S.settings.source;
  const names = { virtual: ["Virtual ESP32 twin", "software-in-the-loop node, classroom physics + sensor protocols"], mqtt: ["Wokwi ESP32 (MQTT)", "real firmware in the free Wokwi simulator, via public broker"], serial: ["Physical ESP32 (USB)", "the real node on a COM port"] };
  $("#srcCards", root).innerHTML = Object.entries(names).map(([k, [t, d]]) => `<div class="src ${k === src ? "on" : ""}"><div class="t">${t}</div><div class="d">${d}</div></div>`).join("");
  const L = S.link;
  if (L) $("#linkInfo", root).innerHTML = `<span class="mono">${L.detail || ""}</span> · status <b>${L.status}</b> · rx ${L.rx} lines · tx ${L.tx} commands`;
  $("#srcPill", root).textContent = names[src][0];
  const d = S.device || {}, h = S.hw || {}, t = S.tick;
  $("#fwSub", root).textContent = d.dev ? `${d.dev}` : "";
  const up = d.ms ? Math.floor(d.ms / 1000) : 0;
  $("#fwGrid", root).innerHTML = [
    ["Firmware", d.fw ? "v" + d.fw : "–"], ["SNN model", (d.model || (S.card && S.card.model_id) || "–").replace("snn-", "")],
    ["Uptime", `${Math.floor(up / 60)}m ${up % 60}s`], ["Free heap", d.heap ? `${(d.heap / 1024).toFixed(1)} KB` : "–"],
    ["Wi-Fi RSSI", d.rssi ? `${d.rssi} dBm` : "–"], ["Sample interval", `${d.interval || 2} s`],
    ["SNN inference", h.snn_us ? `${h.snn_us} µs${src === "virtual" ? " (est.)" : ""}` : t && t.device_snn ? `${t.device_snn.us} µs` : "–"], ["Window", t ? `${t.buf}/10 · #${t.seq}` : "–"],
  ].map(([k, v]) => `<div><div class="k">${k}</div><div class="v">${v}</div></div>`).join("");
}
