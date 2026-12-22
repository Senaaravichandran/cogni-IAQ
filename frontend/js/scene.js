// The view from the classroom window. Haze follows the recorded visibility, rain, snow, fog, sand and
// smoke follow the recorded weather code, and daylight follows the recorded hour.

const SKY = {   // top, horizon, haze colour
  clean: ["#3f8fd0", "#cfe8f5", "#dfeef5"], normal: ["#7fa9c4", "#e6dfcc", "#ded8c6"], rain: ["#56646f", "#93a0a8", "#9aa5ac"],
  humid: ["#8fb0bd", "#e9e6d3", "#dfe0d2"], heat: ["#7fb1cf", "#f6dca2", "#efd6a0"], dust: ["#c98a3c", "#e3ad5f", "#d99f52"],
  smoke: ["#b5703a", "#dd9a55", "#c98a4e"], smog: ["#8d8a7c", "#b9b19a", "#aca58f"], traffic: ["#97a0a2", "#cfc4ab", "#c0b69f"],
  fireworks: ["#6d86ad", "#e8c9a6", "#b9aaa2"], fog: ["#b9c1c5", "#d8dcdd", "#d3d8d9"], cold: ["#7ea6cc", "#e2e6ea", "#cfd4d8"], snow: ["#8d9ba8", "#d5dce2", "#dbe1e6"],
};
const NATURE = ["clean"];

function rnd(seed) { let s = seed; return () => ((s = (s * 16807) % 2147483647) - 1) / 2147483646; }
const mix = (a, b, t) => { const p = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16)); const x = p(a), y = p(b); return `rgb(${x.map((v, i) => Math.round(v + (y[i] - v) * t)).join(",")})`; };

// 0 = full day, 1 = night
function night(min) {
  const h = (min / 60) % 24;
  if (h >= 7 && h <= 17) return 0;
  if (h > 17 && h < 19.5) return (h - 17) / 2.5;
  if (h > 5 && h < 7) return (7 - h) / 2;
  return 1;
}

function layer(ctx, w, h, base, seed, color, nature, lit, dark) {
  const r = rnd(seed);
  ctx.fillStyle = color;
  if (nature) {
    ctx.beginPath(); ctx.moveTo(0, h);
    const a = r() * 6, amp = h * 0.07;
    for (let x = 0; x <= w; x += 6) ctx.lineTo(x, base - Math.sin(x / (w / 5) + a) * amp - Math.sin(x / (w / 13) + a * 2) * amp * 0.35 - Math.abs(Math.sin(x / 7 + a)) * 5);
    ctx.lineTo(w, h); ctx.fill();
    return;
  }
  for (let x = -10; x < w;) {
    const bw = 26 + r() * 54, bh = h * (0.08 + r() * 0.26), y = base - bh;
    ctx.fillStyle = color; ctx.fillRect(x, y, bw, h - y);
    if (r() > 0.7) ctx.fillRect(x + bw * 0.45, y - 14, 3, 14);
    if (lit) {
      for (let wy = y + 9; wy < h - 12; wy += 13) for (let wx = x + 7; wx < x + bw - 8; wx += 11) {
        const on = r() < 0.42;
        ctx.fillStyle = dark > 0.4 && on ? `rgba(255,214,130,${0.75 * dark})` : "rgba(255,255,255,0.10)";
        ctx.fillRect(wx, wy, 5, 6);
      }
    }
    x += bw + (r() > 0.6 ? 8 + r() * 14 : 1);
  }
}

export function scene(canvas) {
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  let c = null, raf = 0, last = 0, bg = null, key = "", parts = [], bursts = [];
  const ctx = canvas.getContext("2d");

  function kind() {
    const x = c.wx || "";
    if (/SN/.test(x)) return ["snow", /\+/.test(x) ? 260 : 120];
    if (/RA|DZ/.test(x)) return ["rain", /\+/.test(x) ? 260 : 110];
    if (/DU|SA/.test(x) || c.id === "dust") return ["dust", 170];
    if (c.pm >= 150 && !/FG/.test(x)) return ["ash", Math.min(150, 40 + c.pm / 6)];
    return ["none", 0];
  }

  function paint(w, h) {      // the parts that do not move
    const dpr = window.devicePixelRatio || 1;
    bg = document.createElement("canvas"); bg.width = w * dpr; bg.height = h * dpr;
    const g = bg.getContext("2d"); g.scale(dpr, dpr);
    const s = SKY[c.id] || SKY.normal, n = night(c.minute), nature = NATURE.includes(c.id);
    const top = mix(s[0], "#0b1220", n * 0.9), hor = mix(s[1], "#232a3a", n * 0.86), haze = mix(s[2], "#2a2f3a", n * 0.8);
    const sky = g.createLinearGradient(0, 0, 0, h * 0.85); sky.addColorStop(0, top); sky.addColorStop(1, hor);
    g.fillStyle = sky; g.fillRect(0, 0, w, h);
    const clear = Math.max(0, Math.min(1, Math.log10(Math.max(0.05, c.vis) / 0.05) / 2.5));     // 50 m -> 0, 16 km -> 1
    const wet = /RA|SN|FG|DZ/.test(c.wx || "");
    if (n < 0.5 && !wet) {
      const sx = w * 0.76, sy = h * 0.27, sr = h * 0.055, thick = c.pm > 150;
      const gl = g.createRadialGradient(sx, sy, 0, sx, sy, sr * 6); gl.addColorStop(0, thick ? "rgba(255,150,80,.55)" : "rgba(255,246,214,.85)"); gl.addColorStop(1, "rgba(255,240,200,0)");
      g.fillStyle = gl; g.fillRect(0, 0, w, h);
      g.fillStyle = thick ? "#ff9d5c" : "#fff7dc"; g.beginPath(); g.arc(sx, sy, sr, 0, 7); g.fill();
    }
    const veil = (a) => { g.globalAlpha = Math.max(0, Math.min(0.97, a)); g.fillStyle = haze; g.fillRect(0, 0, w, h); g.globalAlpha = 1; };
    const dark = mix("#2c3a45", "#0a0e14", n), green = mix("#274b3d", "#0a120f", n), ink = nature ? green : dark;
    // the farther the layer, the more of it the measured visibility takes away
    layer(g, w, h, h * 0.70, 77, mix("#8fa2ad", "#1c2430", n), nature, false, n); veil((1 - clear) * 0.95 + 0.10);
    layer(g, w, h, h * 0.80, 31, mix(nature ? "#4d7565" : "#5f717d", "#141a23", n), nature, !nature, n); veil((1 - clear) * 0.92);
    layer(g, w, h, h * 0.95, 13, ink, nature, !nature, n); veil((1 - clear) ** 2 * 0.86);
    if (/SN/.test(c.wx || "") || c.id === "snow" || c.id === "cold") { g.fillStyle = mix("#eef3f7", "#6d7889", n * 0.8); g.fillRect(0, h * 0.965, w, h); }
  }

  function frame(t) {
    raf = 0;
    if (!c || !canvas.isConnected) return;
    const w = canvas.clientWidth, h = canvas.clientHeight, dpr = window.devicePixelRatio || 1;
    if (!w || !h) return;
    const k = `${c.id}|${c.vis}|${c.wx}|${Math.floor(c.minute / 5)}|${w}x${h}|${dpr}|${Math.round(c.pm / 25)}`;
    const [type, count] = kind();
    if (k !== key) {
      key = k;
      canvas.width = w * dpr; canvas.height = h * dpr;
      paint(w, h);
      const r = rnd(5);
      parts = Array.from({ length: Math.round(count * Math.min(1, w / 900)) }, () => ({ x: r() * w, y: r() * h, z: 0.4 + r() * 0.6, p: r() * 6 }));
    }
    const dt = Math.min(0.05, (t - last) / 1000 || 0); last = t;
    ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.drawImage(bg, 0, 0); ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const wind = Math.min(60, c.wind) / 60;
    if (type === "rain") {
      ctx.strokeStyle = "rgba(226,236,243,.5)"; ctx.lineWidth = 1; ctx.beginPath();
      parts.forEach((p) => { p.y += dt * 760 * p.z; p.x += dt * 260 * wind; if (p.y > h) { p.y = -20; p.x = (p.x + 137) % w; } if (p.x > w) p.x -= w; ctx.moveTo(p.x, p.y); ctx.lineTo(p.x + 6 * wind, p.y + 17 * p.z); });
      ctx.stroke();
    } else if (type === "snow") {
      ctx.fillStyle = "rgba(255,255,255,.92)";
      parts.forEach((p) => { p.y += dt * 62 * p.z; p.x += dt * (150 * wind + 14 * Math.sin(t / 900 + p.p)); if (p.y > h) p.y = -4; if (p.x > w) p.x -= w; ctx.beginPath(); ctx.arc(p.x, p.y, 1 + 1.9 * p.z, 0, 7); ctx.fill(); });
    } else if (type === "dust") {
      ctx.fillStyle = "rgba(122,72,20,.5)";
      parts.forEach((p) => { p.x += dt * (120 + 260 * wind) * p.z; p.y += dt * 10 * Math.sin(t / 500 + p.p); if (p.x > w) { p.x = -6; } ctx.fillRect(p.x, p.y, 3.2 * p.z, 1.6 * p.z); });
    } else if (type === "ash") {
      ctx.fillStyle = "rgba(60,48,40,.36)";
      parts.forEach((p) => { p.x += dt * (8 + 50 * wind) * p.z; p.y -= dt * 5 * p.z * Math.sin(t / 1600 + p.p); if (p.x > w) p.x = -4; ctx.beginPath(); ctx.arc(p.x, p.y, 1.5 * p.z, 0, 7); ctx.fill(); });
    }
    if (c.id === "fireworks" && night(c.minute) > 0.3 && c.pm > 60 && !still) {
      if (bursts.length < 4 && Math.random() < dt * 1.4) bursts.push({ x: w * (0.3 + Math.random() * 0.62), y: h * (0.12 + Math.random() * 0.3), a: 0, c: ["#ffd36b", "#ff7a6b", "#8fd3ff", "#b7f0a0"][Math.floor(Math.random() * 4)] });
      bursts.forEach((b) => {
        b.a += dt; const r = 74 * (1 - Math.exp(-2.6 * b.a)); ctx.strokeStyle = b.c; ctx.globalAlpha = Math.max(0, 1 - b.a / 1.5); ctx.lineWidth = 1.8; ctx.beginPath();
        for (let i = 0; i < 18; i++) { const q = (i / 18) * 6.283; ctx.moveTo(b.x + Math.cos(q) * r * 0.6, b.y + Math.sin(q) * r * 0.6 + b.a * 8); ctx.lineTo(b.x + Math.cos(q) * r, b.y + Math.sin(q) * r + b.a * 12); }
        ctx.stroke(); ctx.globalAlpha = 1;
      });
      bursts = bursts.filter((b) => b.a < 1.5);
    }
    if (!still && (type !== "none" || c.id === "fireworks")) raf = requestAnimationFrame(frame);
  }
  const kick = () => { if (!raf) raf = requestAnimationFrame(frame); };
  const ro = new ResizeObserver(kick); ro.observe(canvas);
  return { set(v) { c = v; kick(); }, end() { ro.disconnect(); if (raf) cancelAnimationFrame(raf); c = null; } };
}
