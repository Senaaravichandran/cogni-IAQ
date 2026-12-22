// Minimal, dependency-free canvas charts (DPR-aware).

function setup(canvas) {
  const dpr = window.devicePixelRatio || 1;
  const w = canvas.clientWidth, h = canvas.clientHeight;
  if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
  }
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  return { ctx, w, h };
}

function niceRange(min, max, pad = 0.08) {
  if (min === max) { min -= 1; max += 1; }
  const span = max - min;
  min -= span * pad; max += span * pad;
  const step = Math.pow(10, Math.floor(Math.log10((max - min) / 4)));
  const err = ((max - min) / 4) / step;
  const s = step * (err >= 5 ? 10 : err >= 2 ? 5 : err >= 1.5 ? 2 : 1);
  return { min: Math.floor(min / s) * s, max: Math.ceil(max / s) * s, step: s };
}

export function sparkline(canvas, data, color, thr) {
  const { ctx, w, h } = setup(canvas);
  if (!data.length) return;
  let lo = Math.min(...data), hi = Math.max(...data);
  if (thr !== undefined) { lo = Math.min(lo, thr); hi = Math.max(hi, thr); }
  if (hi - lo < 1e-9) { hi += 1; lo -= 1; }
  const pad = 3;
  const X = (i) => (i / Math.max(1, data.length - 1)) * (w - 2) + 1;
  const Y = (v) => h - pad - ((v - lo) / (hi - lo)) * (h - 2 * pad);
  if (thr !== undefined) {
    ctx.strokeStyle = "rgba(207,59,43,0.45)"; ctx.setLineDash([3, 3]); ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(0, Y(thr)); ctx.lineTo(w, Y(thr)); ctx.stroke(); ctx.setLineDash([]);
  }
  const g = ctx.createLinearGradient(0, 0, 0, h);
  g.addColorStop(0, color + "33"); g.addColorStop(1, color + "00");
  ctx.beginPath();
  data.forEach((v, i) => (i ? ctx.lineTo(X(i), Y(v)) : ctx.moveTo(X(i), Y(v))));
  ctx.lineTo(X(data.length - 1), h); ctx.lineTo(X(0), h); ctx.closePath();
  ctx.fillStyle = g; ctx.fill();
  ctx.beginPath();
  data.forEach((v, i) => (i ? ctx.lineTo(X(i), Y(v)) : ctx.moveTo(X(i), Y(v))));
  ctx.strokeStyle = color; ctx.lineWidth = 1.6; ctx.stroke();
  const lx = X(data.length - 1), ly = Y(data[data.length - 1]);
  ctx.fillStyle = color; ctx.beginPath(); ctx.arc(lx - 1, ly, 2.4, 0, 7); ctx.fill();
}

/* opts: { series:[{data, color, width, dash, label, fill}], labels:[...], thresholds:[{y,color,label}],
           yMin, yMax, unit, xTicks: n, marker: index } */
export function lineChart(canvas, opts) {
  const { ctx, w, h } = setup(canvas);
  const L = 48, R = 12, T = 10, B = 24;
  const all = opts.series.flatMap((s) => s.data.filter((v) => v !== null && v !== undefined));
  (opts.thresholds || []).forEach((t) => all.push(t.y));
  if (!all.length) {
    ctx.fillStyle = "#6b727b"; ctx.font = "12px Plex Sans, sans-serif"; ctx.textAlign = "center"; ctx.textBaseline = "middle";
    ctx.fillText(opts.empty || "Waiting for data…", w / 2, h / 2);
    return;
  }
  const fixed = opts.yMin !== undefined && opts.yMax !== undefined;
  const rg = fixed ? { min: opts.yMin, max: opts.yMax, step: (opts.yMax - opts.yMin) / 5 }
    : niceRange(Math.min(...all), Math.max(...all), opts.pad ?? 0.08);
  if (opts.zero && rg.min < 0) rg.min = 0;
  const n = Math.max(...opts.series.map((s) => s.data.length));
  const X = (i) => L + (i / Math.max(1, n - 1)) * (w - L - R);
  const Y = (v) => T + (1 - (v - rg.min) / (rg.max - rg.min)) * (h - T - B);

  ctx.font = "11px Plex Mono, monospace"; ctx.textBaseline = "middle";
  for (let v = rg.min; v <= rg.max + 1e-9; v += rg.step) {
    const y = Y(v);
    ctx.strokeStyle = "#e9ebee"; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(L, y); ctx.lineTo(w - R, y); ctx.stroke();
    ctx.fillStyle = "#6b727b"; ctx.textAlign = "right";
    ctx.fillText(Math.abs(rg.step) < 1 ? v.toFixed(1) : Math.round(v).toString(), L - 8, y);
  }
  if (opts.labels && opts.labels.length) {
    ctx.textAlign = "center"; ctx.textBaseline = "top";
    const ticks = Math.min(opts.xTicks ?? 6, n);
    let prev = null;
    for (let k = 0; k < ticks; k++) {
      const i = ticks === 1 ? 0 : Math.round((k / (ticks - 1)) * (n - 1));
      const text = opts.labels[i];
      if (text === undefined || text === prev) continue;
      prev = text;
      ctx.textAlign = i === n - 1 && n > 1 ? "right" : "center";
      ctx.fillStyle = "#6b727b"; ctx.fillText(text, i === n - 1 && n > 1 ? w - 1 : X(i), h - B + 7);
    }
  }
  (opts.bands || []).forEach((b) => {
    ctx.fillStyle = b.color; ctx.fillRect(L, Y(b.to), w - L - R, Y(b.from) - Y(b.to));
  });
  (opts.thresholds || []).forEach((t) => {
    const y = Y(t.y);
    ctx.strokeStyle = t.color; ctx.lineWidth = 1; ctx.setLineDash([4, 4]);
    ctx.beginPath(); ctx.moveTo(L, y); ctx.lineTo(w - R, y); ctx.stroke(); ctx.setLineDash([]);
  });
  if (opts.marker !== undefined && opts.marker !== null) {
    ctx.strokeStyle = opts.markerColor || "#c7c4bb"; ctx.lineWidth = opts.markerColor ? 1.5 : 1; ctx.setLineDash(opts.markerColor ? [] : [2, 3]);
    ctx.beginPath(); ctx.moveTo(X(opts.marker), T); ctx.lineTo(X(opts.marker), h - B); ctx.stroke(); ctx.setLineDash([]);
  }
  opts.series.forEach((s) => {
    const pts = s.data.map((v, i) => [X(i + (s.offset || 0)), v === null || v === undefined ? null : Y(v)]);
    if (s.fill) {
      const g = ctx.createLinearGradient(0, T, 0, h - B);
      g.addColorStop(0, s.color + "26"); g.addColorStop(1, s.color + "00");
      ctx.beginPath(); let started = false, first = 0, last = 0;
      pts.forEach(([x, y]) => { if (y === null) return; if (!started) { ctx.moveTo(x, y); started = true; first = x; } else ctx.lineTo(x, y); last = x; });
      ctx.lineTo(last, h - B); ctx.lineTo(first, h - B); ctx.closePath(); ctx.fillStyle = g; ctx.fill();
    }
    ctx.beginPath(); let started = false;
    pts.forEach(([x, y]) => { if (y === null) { started = false; return; } if (!started) { ctx.moveTo(x, y); started = true; } else ctx.lineTo(x, y); });
    ctx.strokeStyle = s.color; ctx.lineWidth = s.width || 1.8; ctx.setLineDash(s.dash || []); ctx.stroke(); ctx.setLineDash([]);
  });
  (opts.thresholds || []).forEach((t) => {
    const y = Y(t.y);
    if (t.label) {
      ctx.fillStyle = t.color; ctx.textAlign = "right"; ctx.textBaseline = "bottom";
      ctx.font = "500 10.5px Plex Sans, sans-serif"; ctx.strokeStyle = "#fff"; ctx.lineWidth = 4; ctx.lineJoin = "round"; ctx.strokeText(t.label, w - R - 2, y - 3); ctx.fillText(t.label, w - R - 2, y - 3);
      ctx.font = "11px Plex Mono, monospace";
    }
  });
  ctx.strokeStyle = "#cfd3d8"; ctx.lineWidth = 1;
  ctx.beginPath(); ctx.moveTo(L, h - B + 0.5); ctx.lineTo(w - R, h - B + 0.5); ctx.stroke();
  if (opts.hover) hoverLayer(canvas, opts, { ctx, w, h, L, R, T, B, n, X, Y });
}

// crosshair + value box, drawn on the canvas itself
function hoverLayer(canvas, opts, g) {
  canvas._redraw = () => lineChart(canvas, opts);
  canvas._pick = (x) => Math.max(0, Math.min(g.n - 1, Math.round(((x - g.L) / (g.w - g.L - g.R)) * (g.n - 1))));
  if (!canvas._bound) {
    canvas._bound = true;
    canvas.addEventListener("pointermove", (e) => { canvas._mx = e.offsetX; canvas._redraw(); });
    canvas.addEventListener("pointerleave", () => { canvas._mx = null; canvas._redraw(); });
  }
  if (canvas._mx === null || canvas._mx === undefined) return;
  const i = canvas._pick(canvas._mx), { ctx } = g, x = g.X(i);
  ctx.strokeStyle = "#101418"; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(x, g.T); ctx.lineTo(x, g.h - g.B); ctx.stroke();
  opts.series.forEach((s) => { const v = s.data[i]; if (v === null || v === undefined) return; ctx.fillStyle = s.color; ctx.beginPath(); ctx.arc(x, g.Y(v), 4, 0, 7); ctx.fill(); ctx.strokeStyle = "#fff"; ctx.lineWidth = 1.5; ctx.stroke(); });
  const lines = [].concat(opts.hover(i));
  ctx.font = "500 12px Plex Sans, sans-serif";
  const bw = Math.max(...lines.map((t) => ctx.measureText(t).width)) + 20, bh = lines.length * 17 + 11;
  const bx = x + 12 + bw > g.w ? x - bw - 12 : x + 12;
  ctx.fillStyle = "#101418"; ctx.beginPath(); ctx.roundRect(bx, g.T + 4, bw, bh, 6); ctx.fill();
  ctx.fillStyle = "#fff"; ctx.textAlign = "left"; ctx.textBaseline = "middle";
  lines.forEach((t, k) => ctx.fillText(t, bx + 10, g.T + 18 + k * 17));
}

export function histogram(canvas, data, { colorOf, dec = 0, bins = 18 }) {
  const { ctx, w, h } = setup(canvas);
  if (data.length < 5) { ctx.fillStyle = "#6b727b"; ctx.font = "12px Plex Sans, sans-serif"; ctx.textAlign = "center"; ctx.fillText("Collecting samples", w / 2, h / 2); return; }
  let lo = Math.min(...data), hi = Math.max(...data);
  if (hi - lo < 1e-6) { lo -= 0.5; hi += 0.5; }
  const count = Array(bins).fill(0);
  data.forEach((v) => { count[Math.min(bins - 1, Math.floor(((v - lo) / (hi - lo)) * bins))]++; });
  const top = Math.max(...count), B = 22, cw = w / bins;
  count.forEach((c, i) => {
    const bh = (c / top) * (h - B - 6);
    ctx.fillStyle = colorOf(lo + ((i + 0.5) / bins) * (hi - lo));
    ctx.fillRect(i * cw + 1, h - B - bh, cw - 2, bh);
  });
  ctx.strokeStyle = "#cfd3d8"; ctx.beginPath(); ctx.moveTo(0, h - B + 0.5); ctx.lineTo(w, h - B + 0.5); ctx.stroke();
  ctx.fillStyle = "#6b727b"; ctx.font = "11px Plex Mono, monospace"; ctx.textBaseline = "top";
  [[0, "left", lo], [w / 2, "center", (lo + hi) / 2], [w, "right", hi]].forEach(([x, al, v]) => { ctx.textAlign = al; ctx.fillText(v.toFixed(dec), x, h - B + 7); });
}

// severity curve with the current reading marked
export function curveChart(canvas, { xs, ys, range, x, y, color, colors, unit, dec = 0 }) {
  const { ctx, w, h } = setup(canvas);
  const L = 26, R = 8, T = 10, B = 22, [lo, hi] = range;
  const X = (v) => L + ((v - lo) / (hi - lo)) * (w - L - R), Y = (v) => T + (1 - v / 3) * (h - T - B);
  ["rgba(31,143,95,0.10)", "rgba(208,138,17,0.12)", "rgba(207,59,43,0.11)"].forEach((c, i) => { ctx.fillStyle = c; ctx.fillRect(L, Y(i + 1), w - L - R, Y(i) - Y(i + 1)); });
  const at = (v) => { if (v <= xs[0]) return ys[0]; for (let i = 1; i < xs.length; i++) if (v <= xs[i]) return ys[i - 1] + ((ys[i] - ys[i - 1]) * (v - xs[i - 1])) / (xs[i] - xs[i - 1]); return ys[ys.length - 1]; };
  ctx.beginPath();
  for (let i = 0; i <= 120; i++) { const v = lo + (i / 120) * (hi - lo); if (i) ctx.lineTo(X(v), Y(at(v))); else ctx.moveTo(X(v), Y(at(v))); }
  ctx.strokeStyle = color; ctx.lineWidth = 2.2; ctx.stroke();
  ctx.fillStyle = "#6b727b"; ctx.font = "11px Plex Mono, monospace"; ctx.textAlign = "right"; ctx.textBaseline = "middle";
  [0, 1, 2, 3].forEach((v) => ctx.fillText(v, L - 8, Y(v)));
  ctx.textBaseline = "top"; ctx.textAlign = "left"; ctx.fillText(lo, L, h - B + 7); ctx.textAlign = "right"; ctx.fillText(`${hi} ${unit}`, w - R, h - B + 7);
  const cx = X(Math.max(lo, Math.min(hi, x))), cy = Y(y);
  ctx.setLineDash([3, 3]); ctx.strokeStyle = "#101418"; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(cx, h - B); ctx.lineTo(cx, cy); ctx.lineTo(L, cy); ctx.stroke(); ctx.setLineDash([]);
  ctx.fillStyle = colors[y >= 2 ? 2 : y >= 1 ? 1 : 0]; ctx.beginPath(); ctx.arc(cx, cy, 6, 0, 7); ctx.fill(); ctx.strokeStyle = "#fff"; ctx.lineWidth = 2; ctx.stroke();
}

// green -> amber -> red for severity 0..3
export function severityColor(v) {
  const stops = [[0, [226, 240, 232]], [0.6, [158, 208, 178]], [1, [240, 200, 96]], [2, [214, 84, 56]], [3, [134, 22, 22]]];
  for (let i = 1; i < stops.length; i++) if (v <= stops[i][0]) { const [a, ca] = stops[i - 1], [b, cb] = stops[i], f = (v - a) / (b - a); return `rgb(${ca.map((c, k) => Math.round(c + f * (cb[k] - c))).join(",")})`; }
  return "rgb(134,22,22)";
}

// rows = readings, columns = time; hover(r, c) -> text
export function timeMap(canvas, rows, hover) {
  const { ctx, w, h } = setup(canvas);
  if (!rows.length || !rows[0].length) return;
  const n = rows[0].length, cw = w / n, gap = 3, rh = (h - gap * (rows.length - 1)) / rows.length;
  rows.forEach((row, r) => row.forEach((v, c) => { ctx.fillStyle = severityColor(v); ctx.fillRect(c * cw, r * (rh + gap), cw + 0.6, rh); }));
  canvas._map = { n, cw, rh, gap, hover, rows: rows.length, redraw: () => timeMap(canvas, rows, hover) };
  if (!canvas._bound) {
    canvas._bound = true;
    canvas.addEventListener("pointermove", (e) => { canvas._p = [e.offsetX, e.offsetY]; canvas._map.redraw(); });
    canvas.addEventListener("pointerleave", () => { canvas._p = null; canvas._map.redraw(); });
  }
  if (!canvas._p) return;
  const c = Math.max(0, Math.min(n - 1, Math.floor(canvas._p[0] / cw))), r = Math.max(0, Math.min(rows.length - 1, Math.floor(canvas._p[1] / (rh + gap))));
  ctx.strokeStyle = "#101418"; ctx.lineWidth = 1.5; ctx.strokeRect(c * cw, r * (rh + gap), Math.max(cw, 3), rh);
  ctx.font = "500 12px Plex Sans, sans-serif"; const text = hover(r, c), bw = ctx.measureText(text).width + 20;
  const x = Math.min(w - bw - 2, Math.max(2, c * cw - bw / 2)), y = r * (rh + gap) + (r ? -30 : rh + 4);
  ctx.fillStyle = "#101418"; ctx.beginPath(); ctx.roundRect(x, y, bw, 26, 6); ctx.fill();
  ctx.fillStyle = "#fff"; ctx.textAlign = "left"; ctx.textBaseline = "middle"; ctx.fillText(text, x + 10, y + 13.5);
}

// matrix[t][j] spikes (0/1) or values 0..1 ; drawn time on x, neuron on y
export function raster(canvas, matrix, color, opts = {}) {
  const { ctx, w, h } = setup(canvas);
  if (!matrix || !matrix.length) return;
  const T = matrix.length, N = matrix[0].length;
  const cw = w / T, ch = h / N;
  ctx.fillStyle = opts.bg || "#f6f5f1"; ctx.fillRect(0, 0, w, h);
  for (let t = 0; t < T; t++) {
    for (let j = 0; j < N; j++) {
      const v = matrix[t][j];
      if (!v) continue;
      ctx.globalAlpha = opts.analog ? Math.max(0.08, Math.min(1, v)) : 1;
      ctx.fillStyle = color;
      const gx = Math.max(1, cw * 0.12), gy = Math.max(0.5, ch * 0.14);
      ctx.fillRect(t * cw + gx, j * ch + gy, cw - 2 * gx, ch - 2 * gy);
    }
  }
  ctx.globalAlpha = 1;
  ctx.strokeStyle = "rgba(0,0,0,0.05)";
  for (let t = 1; t < T; t++) { ctx.beginPath(); ctx.moveTo(t * cw, 0); ctx.lineTo(t * cw, h); ctx.stroke(); }
}

// value heatmap; rows x cols; colorFn(v) -> css color
export function heatmap(canvas, matrix, colorFn, opts = {}) {
  const { ctx, w, h } = setup(canvas);
  if (!matrix || !matrix.length) return;
  const R = matrix.length, C = matrix[0].length;
  const cw = w / C, ch = h / R;
  for (let r = 0; r < R; r++) {
    for (let c = 0; c < C; c++) {
      ctx.fillStyle = colorFn(matrix[r][c], r, c);
      ctx.fillRect(c * cw + 0.5, r * ch + 0.5, cw - 1, ch - 1);
      if (opts.text) {
        ctx.fillStyle = opts.textColor ? opts.textColor(matrix[r][c]) : "#111";
        ctx.font = "11px Plex Mono, monospace"; ctx.textAlign = "center"; ctx.textBaseline = "middle";
        ctx.fillText(opts.text(matrix[r][c], r, c), c * cw + cw / 2, r * ch + ch / 2);
      }
    }
  }
}

export function divergent(v, scale = 1) {
  const x = Math.max(-1, Math.min(1, v / scale));
  if (x >= 0) return `rgba(39,71,197,${0.06 + 0.9 * x})`;
  return `rgba(207,59,43,${0.06 + 0.9 * -x})`;
}

export function oled(canvas, b64) {
  const W = 128, H = 64;
  const dpr = window.devicePixelRatio || 1;
  const cw = canvas.clientWidth, chh = canvas.clientHeight;
  canvas.width = Math.round(cw * dpr); canvas.height = Math.round(chh * dpr);
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.fillStyle = "#04070b"; ctx.fillRect(0, 0, cw, chh);
  if (!b64) return;
  const bin = atob(b64);
  const sx = cw / W, sy = chh / H;
  ctx.fillStyle = "#9fe4ff";
  ctx.shadowColor = "rgba(120,210,255,0.55)"; ctx.shadowBlur = 2;
  for (let page = 0; page < 8; page++) {
    for (let x = 0; x < W; x++) {
      const b = bin.charCodeAt(page * W + x);
      if (!b) continue;
      for (let bit = 0; bit < 8; bit++) {
        if (b & (1 << bit)) ctx.fillRect(x * sx, (page * 8 + bit) * sy, sx * 0.86, sy * 0.86);
      }
    }
  }
  ctx.shadowBlur = 0;
}
