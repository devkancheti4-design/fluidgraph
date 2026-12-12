"""page.py - the map as one web page: no internet, no library, nothing loaded from anywhere"""

import html
import json
from collections import Counter, defaultdict

MOST_LINKS, MOST_DEFS = 150_000, 60_000             # beyond this, the page keeps files and leaves definitions out


def page(p, g, name):
    c = p.counts()
    areas = g.areas()
    at = g.area_of()
    ids, files = {}, []
    for i, path, lines, intent, test in p.db.execute("SELECT id, path, lines, intent, test FROM files ORDER BY path"):
        ids[i] = len(files)
        files.append([path, lines or 0, at.get(path, -1), intent or "", int(bool(test))])
    pairs = Counter()
    for a, b, n in p.db.execute("SELECT l.file, d.file, COUNT(*) FROM links l JOIN defs d ON d.id=l.dst WHERE l.level=2 AND l.file<>d.file GROUP BY 1,2"):
        pairs[(ids[a], ids[b])] += n
    for a, b in p.db.execute("SELECT file, target FROM imports WHERE file<>target"):
        pairs[(ids[a], ids[b])] += 1
    defs, links, number = [], [], {}
    full = c["sure"] <= MOST_LINKS and c["defs"] <= MOST_DEFS
    if full:
        for i, f, nm, qual, kind, line in p.db.execute("SELECT id, file, name, qual, kind, line FROM defs WHERE kind<>'const' OR id IN "
                                                       "(SELECT dst FROM links WHERE level=2) ORDER BY file, line"):
            number[i] = len(defs)
            defs.append([ids[f], qual, line, kind])
        seen = defaultdict(int)
        for src, f, dst, line in p.db.execute("SELECT src, file, dst, MIN(line) FROM links WHERE level=2 GROUP BY src, file, dst"):
            if dst in number:
                links.append([number.get(src, -1), ids[f], number[dst], line])
                seen[dst] += 1
    hubs = [[n.qual, n.path, n.line, a, b] for n, a, b in g.hubs(25)]
    data = dict(name=name, files=files, areas=[[a["name"], a["lines"]] for a in areas], pairs=[[a, b, n] for (a, b), n in pairs.items()], defs=defs,
                links=links, hubs=hubs, full=full)
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    stats = "".join(f'<div class="stat"><b>{v:,}</b><span>{k}</span></div>' for k, v in (
        ("files", c["files"]), ("lines", c["lines"]), ("definitions", c["defs"]), ("links", c["sure"]), ("areas", len(areas))))
    return PAGE.replace("@@NAME@@", html.escape(name)).replace("@@STATS@@", stats).replace("@@DATA@@", blob)


PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:">
<title>@@NAME@@ code map</title>
<style>
:root { color-scheme: light; --page:#f9f9f9; --card:#ffffff; --ink:#191919; --soft:#666666; --line:#e7e7e7; --edge:#c2c2c2; --in:#f47230; --out:#257de0;
  --area:#f1f1f0; --r0:#b6d5f8; --r1:#84b9f3; --r2:#519ced; --r3:#2370cd; --r4:#0f4a96; --test:#cfcfcf; --inktext:#b4480f; --outtext:#1b64be; }
@media (prefers-color-scheme: dark) { :root { color-scheme: dark; --page:#0b0b0b; --card:#191919; --ink:#efefef; --soft:#9c9c9c; --line:#303030; --edge:#474747;
  --in:#e76624; --out:#338ced; --area:#202020; --r0:#0e3d7e; --r1:#1757ac; --r2:#257de0; --r3:#6aabf1; --r4:#cce3fd; --test:#4a4a4a; --inktext:#f0915f; --outtext:#6aabf1; } }
* { box-sizing: border-box; }
body { margin:0; background:var(--page); color:var(--ink); font:14px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif; }
main { max-width:1500px; margin:0 auto; padding:24px 20px 60px; }
h1 { font-size:26px; line-height:1.2; margin:0 0 14px; font-weight:650; letter-spacing:-.01em; }
h2 { font-size:17px; margin:36px 0 10px; font-weight:620; }
.stats { display:flex; flex-wrap:wrap; gap:10px 34px; margin-bottom:18px; }
.stat b { display:block; font-size:22px; font-weight:620; line-height:1.15; }
.stat span { color:var(--soft); font-size:13px; }
.bar { display:flex; flex-wrap:wrap; gap:10px 18px; align-items:center; margin-bottom:10px; }
.find { position:relative; flex:1 1 280px; max-width:440px; }
input[type=search] { width:100%; font:inherit; color:var(--ink); background:var(--card); border:1px solid var(--edge); border-radius:8px; padding:8px 12px; }
input[type=search]:focus-visible, button:focus-visible, canvas:focus-visible { outline:2px solid var(--out); outline-offset:1px; }
.list { position:absolute; z-index:5; left:0; right:0; top:calc(100% + 4px); background:var(--card); border:1px solid var(--edge); border-radius:8px; overflow:auto;
  max-height:320px; box-shadow:0 8px 28px rgba(0,0,0,.16); }
.list button { display:block; width:100%; text-align:left; border:0; background:none; color:inherit; font:inherit; padding:7px 12px; cursor:pointer; }
.list button:hover, .list button.on { background:var(--area); }
.list small, .soft { color:var(--soft); }
.key { display:flex; flex-wrap:wrap; gap:6px 16px; color:var(--soft); font-size:13px; align-items:center; }
.key i { display:inline-block; width:10px; height:10px; border-radius:50%; margin-right:5px; vertical-align:-1px; }
.ramp { display:inline-flex; gap:2px; margin:0 6px; vertical-align:-1px; } .ramp i { margin:0; }
.view { display:grid; grid-template-columns:minmax(0,1fr) 360px; gap:14px; }
.stage { position:relative; background:var(--card); border:1px solid var(--line); border-radius:12px; overflow:hidden; height:min(74vh,780px); min-height:420px; }
canvas { display:block; width:100%; height:100%; cursor:grab; touch-action:none; }
.zoom { position:absolute; right:10px; bottom:10px; display:flex; gap:6px; }
.zoom button, .back { font:inherit; border:1px solid var(--edge); background:var(--card); color:var(--ink); border-radius:8px; padding:4px 11px; cursor:pointer; }
.panel { background:var(--card); border:1px solid var(--line); border-radius:12px; padding:14px 16px; height:min(74vh,780px); min-height:420px; overflow:auto; }
.panel h3 { font-size:15px; margin:0 0 4px; overflow-wrap:anywhere; } .panel h4 { font-size:13px; margin:16px 0 4px; color:var(--soft); font-weight:600; }
.panel ul { list-style:none; margin:0; padding:0; } .panel li { padding:0; }
.panel li button { display:flex; gap:8px; width:100%; text-align:left; border:0; background:none; color:inherit; font:inherit; padding:4px 6px; margin:0 -6px; border-radius:6px;
  cursor:pointer; overflow-wrap:anywhere; }
.panel li button:hover { background:var(--area); } .panel li span:first-child { flex:1; min-width:0; } .panel li span:last-child { color:var(--soft); white-space:nowrap; font-variant-numeric:tabular-nums; }
.tip { position:absolute; pointer-events:none; background:var(--card); border:1px solid var(--edge); border-radius:8px; padding:7px 10px; max-width:340px; font-size:13px;
  box-shadow:0 6px 20px rgba(0,0,0,.16); overflow-wrap:anywhere; } .tip b { display:block; }
.wide { overflow-x:auto; } table { border-collapse:collapse; width:100%; background:var(--card); border:1px solid var(--line); border-radius:12px; }
th,td { text-align:left; padding:7px 12px; border-bottom:1px solid var(--line); font-size:13px; vertical-align:top; } th { color:var(--soft); font-weight:600; }
td.n, th.n { text-align:right; font-variant-numeric:tabular-nums; white-space:nowrap; } tr:last-child td { border-bottom:0; }
code { font:12.5px ui-monospace,SFMono-Regular,Menlo,Consolas,monospace; }
[hidden] { display:none !important; }
@media (max-width:900px) { .view { grid-template-columns:minmax(0,1fr); } .stage { height:62vh; } .panel { height:auto; min-height:0; max-height:70vh; } }
@media print { .bar,.zoom,.panel { display:none; } .view { display:block; } }
</style>
</head>
<body>
<main>
<h1>@@NAME@@</h1>
<div class="stats">@@STATS@@</div>
<div class="bar">
  <div class="find"><input type="search" id="q" placeholder="Find a file or a definition" aria-label="Find a file or a definition" autocomplete="off"><div class="list" id="hits" hidden></div></div>
  <div class="key" id="key"></div>
</div>
<div class="view">
  <div class="stage" id="stage"><canvas id="map" tabindex="0" role="img" aria-label="Map of the code: every dot is a file, every circle an area of files that work together"></canvas>
    <div class="tip" id="tip" hidden></div>
    <div class="zoom"><button id="zin" aria-label="Closer">+</button><button id="zout" aria-label="Further">&minus;</button><button id="zfit">Fit</button></div></div>
  <aside class="panel" id="panel" aria-live="polite"></aside>
</div>
<h2>Most used definitions</h2><div class="wide"><table id="hubs"></table></div>
<h2>Areas</h2><div class="wide"><table id="areas"></table></div>
</main>
<script type="application/json" id="data">@@DATA@@</script>
<script>
"use strict";
(function () {
const D = JSON.parse(document.getElementById("data").textContent), $ = id => document.getElementById(id);
const F = D.files.map((f, i) => ({ i, path: f[0], lines: f[1], area: f[2], doc: f[3], test: f[4], in: [], out: [], defs: [], uses: 0 }));
D.pairs.forEach(([a, b, n]) => { F[a].out.push([b, n]); F[b].in.push([a, n]); F[b].uses += n; });
const T = D.defs.map((d, i) => ({ i, f: d[0], name: d[1], line: d[2], kind: d[3], in: [], out: [] }));
T.forEach(t => F[t.f].defs.push(t));
D.links.forEach(([s, f, d, ln]) => { T[d].in.push([s, f, ln]); if (s >= 0) T[s].out.push([d, ln]); });
const num = n => n.toLocaleString("en"), many = (n, w) => num(n) + " " + w + (n === 1 ? "" : "s"), base = p => p.slice(p.lastIndexOf("/") + 1);
function el(tag, text, cls) { const e = document.createElement(tag); if (text != null) e.textContent = text; if (cls) e.className = cls; return e; }

// ---- where everything sits: each area a circle, its files in it, the biggest in the middle
const GOLD = Math.PI * (3 - Math.sqrt(5)), top = Math.max(1, ...F.map(f => f.lines));
F.forEach(f => f.r = 3 + 13 * Math.sqrt(f.lines / top));
const groups = new Map();
F.forEach(f => { const k = f.area < 0 ? -1 : f.area; if (!groups.has(k)) groups.set(k, []); groups.get(k).push(f); });
let A = [...groups.entries()].map(([k, fs]) => {
  fs.sort((x, y) => y.r - x.r);
  let sum = 0, out = 0;
  fs.forEach((f, j) => { const a = (f.r + 1.6) * (f.r + 1.6); const d = j ? Math.sqrt((sum + a / 2) * 1.32) : 0; sum += a; f.dx = d * Math.cos(j * GOLD); f.dy = d * Math.sin(j * GOLD); out = Math.max(out, d + f.r); });
  return { k, name: k < 0 ? "other files" : D.areas[k][0], fs, r: out + 9, x: 0, y: 0 };
}).sort((a, b) => b.r - a.r);
const placed = [], GAP = 16, rank = c => (c.x / 1.5) ** 2 + c.y ** 2;
A.forEach(c => {
  let best = null;
  const free = q => placed.every(p => Math.hypot(p.x - q.x, p.y - q.y) >= p.r + c.r + GAP - 1e-6);
  if (!placed.length) best = { x: 0, y: 0 };
  else if (placed.length > 130) { const l = placed[placed.length - 1]; for (let t = 0; t < 4000 && !best; t++) { const q = { x: 14 * Math.sqrt(t) * 1.5 * Math.cos(t * GOLD), y: 14 * Math.sqrt(t) * Math.sin(t * GOLD) }; if (free(q)) best = q; } best = best || { x: l.x + l.r + c.r + GAP, y: l.y }; }
  else placed.forEach((p, i) => {
    for (let k = 0; k < 24; k++) { const t = k * Math.PI / 12, q = { x: p.x + (p.r + c.r + GAP) * Math.cos(t), y: p.y + (p.r + c.r + GAP) * Math.sin(t) }; if ((!best || rank(q) < rank(best)) && free(q)) best = q; }
    for (let j = i + 1; j < placed.length; j++) {
      const o = placed[j], a = p.r + c.r + GAP, b = o.r + c.r + GAP, d = Math.hypot(o.x - p.x, o.y - p.y);
      if (d > a + b || !d) continue;
      const m = (a * a - b * b + d * d) / (2 * d), h2 = a * a - m * m; if (h2 < 0) continue;
      const h = Math.sqrt(h2), ux = (o.x - p.x) / d, uy = (o.y - p.y) / d;
      for (const s of [1, -1]) { const q = { x: p.x + m * ux - s * h * uy, y: p.y + m * uy + s * h * ux }; if ((!best || rank(q) < rank(best)) && free(q)) best = q; }
    }
  });
  c.x = best.x; c.y = best.y; placed.push(c);
  c.fs.forEach(f => { f.x = c.x + f.dx; f.y = c.y + f.dy; });
});
const uses = F.filter(f => f.uses && !f.test).map(f => f.uses).sort((a, b) => a - b), cutAt = q => uses.length ? uses[Math.min(uses.length - 1, Math.floor(uses.length * q))] : 1;
const steps = [1, cutAt(.4), cutAt(.75), cutAt(.93)], shade = f => f.uses < steps[0] ? 0 : f.uses < steps[1] ? 1 : f.uses < steps[2] ? 2 : f.uses < steps[3] ? 3 : 4;
F.forEach(f => f.shade = shade(f));

// ---- drawing
const cv = $("map"), cx = cv.getContext("2d"), tip = $("tip"); let W = 0, H = 0, z = 1, ox = 0, oy = 0, sel = null, hov = null, still = true, css = {};
function colours() { const s = getComputedStyle(document.documentElement); for (const k of ["card", "ink", "soft", "line", "edge", "in", "out", "area", "r0", "r1", "r2", "r3", "r4", "test"]) css[k] = s.getPropertyValue("--" + k).trim(); draw(); }
function fit() {
  let a = 1e9, b = 1e9, c = -1e9, d = -1e9; A.forEach(q => { a = Math.min(a, q.x - q.r); b = Math.min(b, q.y - q.r - 16); c = Math.max(c, q.x + q.r); d = Math.max(d, q.y + q.r); });
  if (!A.length) return; still = true; z = Math.min((W - 30) / (c - a), (H - 30) / (d - b), 3); ox = W / 2 - z * (a + c) / 2; oy = H / 2 - z * (b + d) / 2; draw();
}
function size(first) { const r = $("stage").getBoundingClientRect(), k = devicePixelRatio || 1; W = r.width; H = r.height; cv.width = W * k; cv.height = H * k; cx.setTransform(k, 0, 0, k, 0, 0); first || still ? fit() : draw(); }
const X = v => v * z + ox, Y = v => v * z + oy;
function arc(a, b, colour, w) { const mx = (a.x + b.x) / 2 + (b.y - a.y) * .14, my = (a.y + b.y) / 2 - (b.x - a.x) * .14; cx.strokeStyle = colour; cx.lineWidth = w; cx.beginPath(); cx.moveTo(X(a.x), Y(a.y)); cx.quadraticCurveTo(X(mx), Y(my), X(b.x), Y(b.y)); cx.stroke(); }
function draw() {
  if (!W || !css.card) return;
  cx.fillStyle = css.card; cx.fillRect(0, 0, W, H);
  A.forEach(a => { cx.fillStyle = css.area; cx.beginPath(); cx.arc(X(a.x), Y(a.y), a.r * z, 0, 7); cx.fill(); });
  const lit = sel ? new Set([sel.i, ...sel.in.map(x => x[0]), ...sel.out.map(x => x[0])]) : null;
  F.forEach(f => {
    const r = Math.max(1.2, f.r * z), x = X(f.x), y = Y(f.y); if (x < -r || y < -r || x > W + r || y > H + r) return;
    cx.globalAlpha = lit && !lit.has(f.i) ? .22 : 1; cx.fillStyle = f.test ? css.test : css["r" + f.shade]; cx.beginPath(); cx.arc(x, y, r, 0, 7); cx.fill();
  });
  cx.globalAlpha = 1;
  if (sel) {
    cx.globalAlpha = .8;
    sel.out.forEach(([b, n]) => arc(sel, F[b], css.out, Math.min(4, 1 + Math.log2(1 + n) / 2)));
    sel.in.forEach(([a, n]) => arc(F[a], sel, css.in, Math.min(4, 1 + Math.log2(1 + n) / 2)));
    cx.globalAlpha = 1;
  }
  for (const f of [hov, sel]) if (f) { cx.strokeStyle = css.ink; cx.lineWidth = 2; cx.beginPath(); cx.arc(X(f.x), Y(f.y), Math.max(4, f.r * z + 1.5), 0, 7); cx.stroke(); }
  const boxes = [], room = (x, y, w, h) => { if (boxes.some(b => x < b[0] + b[2] && b[0] < x + w && y < b[1] + b[3] && b[1] < y + h)) return false; boxes.push([x, y, w, h]); return true; };
  cx.textAlign = "center"; cx.lineJoin = "round";
  const label = (text, x, y, font, colour) => { cx.font = font; const w = cx.measureText(text).width; x = Math.max(w / 2 + 6, Math.min(W - w / 2 - 6, x)); if (!room(x - w / 2 - 3, y - 13, w + 6, 17)) return; cx.strokeStyle = css.card; cx.lineWidth = 4; cx.strokeText(text, x, y); cx.fillStyle = colour; cx.fillText(text, x, y); };
  const ui = "system-ui,-apple-system,'Segoe UI',sans-serif";
  if (sel) label(base(sel.path), X(sel.x), Y(sel.y) - Math.max(5, sel.r * z) - 7, "600 13px " + ui, css.ink);
  A.forEach(a => { if (a.r * z > 36 && X(a.x) + a.r * z > 0 && X(a.x) - a.r * z < W && Y(a.y) + a.r * z > 0 && Y(a.y) - a.r * z < H) label(a.name, X(a.x), Y(a.y) - a.r * z - 4, "600 12.5px " + ui, css.ink); });
  if (z > .9) F.slice().sort((a, b) => b.uses - a.uses).forEach(f => { if ((f.r * z > 15 || (z > 2.2 && f.r * z > 8)) && (!lit || lit.has(f.i))) { const x = X(f.x), y = Y(f.y) + f.r * z + 13; if (x > 0 && y > 0 && x < W && y < H) label(base(f.path), x, y, "11.5px " + ui, css.soft); } });
}

// ---- what is under the pointer
function near(x, y) { let best = null, d = 1e9; for (const f of F) { const e = Math.hypot(X(f.x) - x, Y(f.y) - y) - Math.max(1.2, f.r * z); if (e < d) { d = e; best = f; } } return d < 12 ? best : null; }
let drag = null, moved = false; const fingers = new Map();
const spot = e => { const r = cv.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
cv.addEventListener("pointerdown", e => { cv.setPointerCapture(e.pointerId); fingers.set(e.pointerId, spot(e)); drag = spot(e); moved = false; });
cv.addEventListener("pointermove", e => {
  const [x, y] = spot(e);
  if (fingers.has(e.pointerId)) {
    const old = fingers.get(e.pointerId);
    if (fingers.size === 2) { const o = [...fingers.entries()].find(v => v[0] !== e.pointerId)[1], a = Math.hypot(old[0] - o[0], old[1] - o[1]), b = Math.hypot(x - o[0], y - o[1]); if (a > 0) zoom(b / a, (x + o[0]) / 2, (y + o[1]) / 2); moved = true; }
    else { if (Math.hypot(x - drag[0], y - drag[1]) > 4) moved = true; if (moved) { still = false; ox += x - old[0]; oy += y - old[1]; cv.style.cursor = "grabbing"; tip.hidden = true; draw(); } }
    fingers.set(e.pointerId, [x, y]); return;
  }
  const f = near(x, y); if (f !== hov) { hov = f; draw(); } cv.style.cursor = f ? "pointer" : "grab"; show(f, x, y);
});
function show(f, x, y) {
  if (!f) { tip.hidden = true; return; }
  tip.replaceChildren(el("b", f.path)); if (f.doc) tip.append(el("div", f.doc)); tip.append(el("div", `${many(f.lines, "line")}, used ${many(f.uses, "time")} by ${many(f.in.length, "file")}, uses ${many(f.out.length, "file")}`, "soft"));
  tip.hidden = false; const w = tip.offsetWidth, h = tip.offsetHeight; tip.style.left = Math.max(6, Math.min(W - w - 6, x + 14)) + "px"; tip.style.top = (y + h + 22 > H ? Math.max(6, y - h - 12) : y + 16) + "px";
}
const up = e => { if (!fingers.delete(e.pointerId)) return; cv.style.cursor = "grab"; if (!moved && e.type === "pointerup") { const f = near(...spot(e)); f ? pick(f) : pick(null); } };
cv.addEventListener("pointerup", up); cv.addEventListener("pointercancel", up); cv.addEventListener("pointerleave", () => { if (hov) { hov = null; draw(); } tip.hidden = true; });
function zoom(k, x, y) { still = false; const n = Math.max(.02, Math.min(30, z * k)); k = n / z; ox = x - (x - ox) * k; oy = y - (y - oy) * k; z = n; draw(); }
cv.addEventListener("wheel", e => { e.preventDefault(); const [x, y] = spot(e); zoom(Math.exp(-e.deltaY * (e.ctrlKey ? .01 : .0016)), x, y); }, { passive: false });
cv.addEventListener("keydown", e => { const m = { ArrowLeft: [60, 0], ArrowRight: [-60, 0], ArrowUp: [0, 60], ArrowDown: [0, -60] }[e.key]; if (m) { ox += m[0]; oy += m[1]; draw(); e.preventDefault(); } else if (e.key === "+" || e.key === "=") zoom(1.3, W / 2, H / 2); else if (e.key === "-") zoom(1 / 1.3, W / 2, H / 2); else if (e.key === "0") fit(); else if (e.key === "Escape") pick(null); });
$("zin").onclick = () => zoom(1.4, W / 2, H / 2); $("zout").onclick = () => zoom(1 / 1.4, W / 2, H / 2); $("zfit").onclick = fit;

// ---- the panel
const panel = $("panel");
function rows(title, items, most) {
  if (!items.length) return; panel.append(el("h4", title)); const ul = el("ul"); panel.append(ul);
  const put = list => list.forEach(([a, b, go]) => { const li = el("li"), bt = el("button"); bt.append(el("span", a), el("span", b)); bt.onclick = go; li.append(bt); ul.append(li); });
  put(items.slice(0, most)); if (items.length > most) { const li = el("li"), bt = el("button"); bt.append(el("span", `${num(items.length - most)} more`), el("span", "")); bt.onclick = () => { li.remove(); put(items.slice(most)); }; li.append(bt); ul.append(li); }
}
function look(f) { const s = Math.max(z, 1.1); if (X(f.x) < 40 || X(f.x) > W - 40 || Y(f.y) < 40 || Y(f.y) > H - 40 || f.r * z < 2) { still = false; z = s; ox = W / 2 - f.x * z; oy = H / 2 - f.y * z; } }
function pick(f, t) {
  sel = f; panel.replaceChildren(); panel.scrollTop = 0;
  if (!f) { panel.append(el("h3", "Every dot is a file"), el("p", "Files that work together share a circle. A bigger dot is a longer file, a stronger blue one more code leans on. Choose a dot to see what it uses and what uses it.", "soft"));
    rows("Most used files", F.filter(x => !x.test && x.uses).sort((a, b) => b.uses - a.uses).slice(0, 14).map(x => [x.path, num(x.uses), () => { look(x); pick(x); }]), 14); draw(); return; }
  if (t) {
    const b = el("button", "Back to the file", "back"); b.onclick = () => pick(f); panel.append(b); const h = el("h3", t.name); h.style.marginTop = "12px"; panel.append(h, el("div", `${t.kind}, ${f.path}:${t.line}`, "soft"));
    const go = x => () => { look(F[x.f]); pick(F[x.f], x); };
    rows(`Used in ${many(t.in.length, "place")}`, t.in.map(([s, ff, ln]) => s >= 0 ? [T[s].name, base(F[ff].path) + ":" + ln, go(T[s])] : [F[ff].path, ":" + ln, () => { look(F[ff]); pick(F[ff]); }]), 40);
    rows(`Uses ${num(t.out.length)}`, t.out.map(([d, ln]) => [T[d].name, base(F[T[d].f].path) + ":" + T[d].line, go(T[d])]), 40);
    if (!t.in.length && !t.out.length) panel.append(el("p", "No certain use of it here, and it uses nothing here for certain.", "soft"));
  } else {
    panel.append(el("h3", f.path)); if (f.doc) panel.append(el("div", f.doc)); panel.append(el("div", many(f.lines, "line"), "soft"));
    const to = list => list.slice().sort((a, b) => b[1] - a[1]).map(([i, n]) => [F[i].path, num(n), () => { look(F[i]); pick(F[i]); }]);
    rows(`Used by ${many(f.in.length, "file")} (orange)`, to(f.in), 10); rows(`Uses ${many(f.out.length, "file")} (blue)`, to(f.out), 10);
    rows("Defines", f.defs.slice().sort((a, b) => b.in.length - a.in.length || a.line - b.line).map(x => [x.name, x.in.length ? "used " + num(x.in.length) : "line " + x.line, () => pick(f, x)]), 60);
    if (!D.full) panel.append(el("p", "This codebase is too big for its definitions to fit on the page. `fluidgraph outline` lists them.", "soft"));
  }
  draw();
}

// ---- finding
const q = $("q"), hits = $("hits"); let found = [], on = 0;
q.addEventListener("input", () => {
  const w = q.value.trim().toLowerCase(); found = [];
  if (w) { const s = n => { n = n.toLowerCase(); const b = n.slice(n.lastIndexOf(".") + 1); return n === w || b === w ? 0 : b.startsWith(w) || n.startsWith(w) ? 1 : 2; };
    found = F.filter(f => f.path.toLowerCase().includes(w)).map(f => [s(base(f.path)), f.path, "file", f, null]).concat(T.filter(t => t.name.toLowerCase().includes(w)).map(t => [s(t.name), t.name, F[t.f].path + ":" + t.line, F[t.f], t])).sort((a, b) => a[0] - b[0] || a[1].length - b[1].length).slice(0, 30); }
  hits.replaceChildren(...found.map((r, k) => { const b = el("button"); b.append(el("div", r[1]), el("small", r[2])); b.onclick = () => take(k); return b; })); hits.hidden = !found.length; mark(0);
});
function mark(k) { on = k; [...hits.children].forEach((b, j) => b.className = j === k ? "on" : ""); if (hits.children[k]) hits.children[k].scrollIntoView({ block: "nearest" }); }
function take(k) { const r = found[k]; if (!r) return; hits.hidden = true; look(r[3]); pick(r[3], r[4]); }
q.addEventListener("keydown", e => { if (e.key === "ArrowDown") { mark(Math.min(found.length - 1, on + 1)); e.preventDefault(); } else if (e.key === "ArrowUp") { mark(Math.max(0, on - 1)); e.preventDefault(); } else if (e.key === "Enter") take(on); else if (e.key === "Escape") hits.hidden = true; });
document.addEventListener("click", e => { if (!e.target.closest(".find")) hits.hidden = true; });

// ---- key and tables
const key = $("key"), k1 = el("span"), ramp = el("span", null, "ramp"); for (let i = 0; i < 5; i++) { const d = el("i"); d.style.background = `var(--r${i})`; ramp.append(d); } k1.append("used little", ramp, "used a lot");
const dot = (c, t) => { const s = el("span"), d = el("i"); d.style.background = `var(--${c})`; s.append(d, t); return s; }; key.append(k1, dot("test", "tests"), dot("in", "uses the chosen file"), dot("out", "the chosen file uses"));
function table(id, head, body) { const t = $(id), tr = el("tr"); head.forEach(([h, n]) => { const th = el("th", h, n ? "n" : ""); th.scope = "col"; tr.append(th); }); const th = el("thead"), tb = el("tbody"); th.append(tr); body.forEach(r => { const x = el("tr"); r.forEach((v, i) => { const td = el("td", null, head[i][1] ? "n" : ""); if (head[i][2]) td.append(el("code", v)); else td.textContent = v; x.append(td); }); tb.append(x); }); t.append(th, tb); }
table("hubs", [["Definition", 0, 1], ["Where", 0, 1], ["Places that use it", 1], ["Files", 1]], D.hubs.map(h => [h[0], h[1] + ":" + h[2], num(h[3]), num(h[4])]));
table("areas", [["Area", 0], ["Files", 1], ["Lines", 1], ["Longest files", 0]], A.map(a => [a.name, num(a.fs.length), num(a.fs.reduce((s, f) => s + f.lines, 0)), a.fs.slice(0, 3).map(f => base(f.path)).join(", ")]));
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", colours);
new ResizeObserver(() => size(false)).observe($("stage"));
size(true); colours(); fit(); pick(null);
})();
</script>
</body>
</html>
"""
