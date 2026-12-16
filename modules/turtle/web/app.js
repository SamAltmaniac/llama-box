// Turtle Code: the screens. She builds a program from picture blocks (tap
// to add, or drag; drag out or tap ✖ to take away), presses play, and the
// turtle walks or draws it. The voice explains each level, cheers, and
// gives hints.
//
// game.js decides everything with a right answer (what each block does,
// whether the level is solved, what the hint is). This file only draws,
// animates and speaks what game.js works out.
"use strict";
const T = window.TurtleGame;

// ------------------------------------------------------------------ setup
const $ = (sel, el = document) => el.querySelector(sel);
const screenEl = $("#screen");
const titleEl = $("#title");
const starsEl = $("#stars");
const captionEl = $("#caption");
const SVGNS = "http://www.w3.org/2000/svg";
window.__turtle = {}; // for tests

let CONFIG = { logoWords: true, unlockAll: false, maxRepeat: 12 };
let cleanup = [];
let screenToken = 0;

function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") el.className = v;
    else if (k === "style") el.style.cssText = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (v !== null && v !== undefined && v !== false) el.setAttribute(k, v);
  }
  for (const kid of kids.flat()) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}
function s(tag, attrs = {}, ...kids) {
  const el = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  for (const kid of kids.flat()) if (kid) el.append(kid);
  return el;
}
const later = (fn, ms) => { const t = setTimeout(fn, ms); cleanup.push(() => clearTimeout(t)); return t; };
const pick = (arr) => arr[Math.floor(Math.random() * arr.length)];
const sleep = (ms) => new Promise((r) => later(r, ms));

const COLOUR_HEX = { pink: "#eb64b9", blue: "#40b4c4", mint: "#74dfc4", yellow: "#ffe261", purple: "#b381c5", red: "#ff3e7b" };

// ----------------------------------------------------------------- speech
// Sentences are spoken in the tutor's voice by the server (cached there);
// the browser's own voice is the fallback.
const audioCache = new Map();
let current = null;
let lastSaid = "";
let speechSerial = 0;

function audioFor(text) {
  if (!audioCache.has(text)) {
    const p = fetch("speak?text=" + encodeURIComponent(text))
      .then((r) => (r.ok ? r.blob() : Promise.reject(new Error(r.status))))
      .then((b) => URL.createObjectURL(b));
    p.catch(() => audioCache.delete(text));
    audioCache.set(text, p);
  }
  return audioCache.get(text);
}
const prefetch = (text) => { if (text) audioFor(text).catch(() => {}); };
function hush() {
  speechSerial++;
  if (current) { current.pause(); current = null; }
  if (window.speechSynthesis) speechSynthesis.cancel();
}
function say(text, remember = true) {
  if (!text) return Promise.resolve();
  if (remember) { lastSaid = text; captionEl.textContent = text; }
  hush();
  const serial = speechSerial;
  return audioFor(text).then(
    (url) => new Promise((resolve) => {
      if (serial !== speechSerial) return resolve();
      const a = new Audio(url);
      current = a;
      a.onended = a.onerror = () => resolve();
      a.play().catch(() => resolve());
    }),
    () => new Promise((resolve) => {
      if (serial !== speechSerial || !window.speechSynthesis) return resolve();
      const u = new SpeechSynthesisUtterance(text);
      u.rate = 0.9;
      u.onend = u.onerror = () => resolve();
      speechSynthesis.speak(u);
    })
  );
}
$("#again").addEventListener("click", () => lastSaid && say(lastSaid));

// ----------------------------------------------------------------- sounds
// Little synthesised sounds, so nothing needs downloading.
let actx = null;
function tone(freq, ms, { type = "sine", gain = 0.12, slide = 0, delay = 0 } = {}) {
  try {
    actx = actx || new (window.AudioContext || window.webkitAudioContext)();
    const t0 = actx.currentTime + delay / 1000;
    const o = actx.createOscillator(), g = actx.createGain();
    o.type = type;
    o.frequency.setValueAtTime(freq, t0);
    if (slide) o.frequency.linearRampToValueAtTime(freq + slide, t0 + ms / 1000);
    g.gain.setValueAtTime(gain, t0);
    g.gain.exponentialRampToValueAtTime(0.0001, t0 + ms / 1000);
    o.connect(g).connect(actx.destination);
    o.start(t0); o.stop(t0 + ms / 1000 + 0.02);
  } catch { /* no sound is fine */ }
}
const sfx = {
  add: () => tone(660, 90, { type: "triangle", slide: 220 }),
  remove: () => tone(440, 140, { type: "triangle", slide: -260 }),
  step: () => tone(300, 60, { type: "sine", gain: 0.06 }),
  turn: () => tone(520, 80, { type: "sine", gain: 0.05, slide: 120 }),
  bump: () => tone(120, 260, { type: "square", gain: 0.08, slide: -60 }),
  star: () => { tone(880, 120); tone(1320, 160, { delay: 90 }); },
  win: () => [523, 659, 784, 1047].forEach((f, i) => tone(f, 220, { type: "triangle", delay: i * 110 })),
  nope: () => tone(220, 160, { type: "sawtooth", gain: 0.05 }),
};

// --------------------------------------------------------------- progress
// Kept on llama (progress.json) so it survives a new browser profile, with
// a copy in the browser in case the server can't be reached.
const STORE = "turtle-code-v1";
let PROGRESS = { solved: {}, pictures: [], heard: {} };
async function loadProgress() {
  let local = null;
  try { local = JSON.parse(localStorage.getItem(STORE)); } catch {}
  try {
    const r = await fetch("progress.json", { cache: "no-store" });
    if (r.ok) {
      const server = await r.json();
      PROGRESS = Object.assign({ solved: {}, pictures: [], heard: {} }, server);
      // Anything solved while the server was away is kept too.
      if (local && local.solved) for (const [k, v] of Object.entries(local.solved)) PROGRESS.solved[k] = PROGRESS.solved[k] || v;
      return;
    }
  } catch {}
  if (local) PROGRESS = Object.assign({ solved: {}, pictures: [], heard: {} }, local);
}
function saveProgress() {
  const raw = JSON.stringify(PROGRESS);
  try { localStorage.setItem(STORE, raw); } catch {}
  fetch("progress.json", { method: "PUT", headers: { "Content-Type": "application/json" }, body: raw }).catch(() => {});
}
// One line for the weekly note (modules/learning-note): what she tried.
function logActivity(item, ok, firstTry, prog) {
  const body = { item, ok };
  if (firstTry !== null) body.first_try = firstTry;
  if (prog) body.question = T.unparse(prog);
  fetch("activity", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).catch(() => {});
}
function starCount() {
  return Object.values(PROGRESS.solved).reduce((n, v) => n + (v.gold ? 2 : 1), 0);
}
function showStars() { const n = starCount(); starsEl.textContent = n ? `⭐ ${n}` : ""; }

// ----------------------------------------------------------------- levels
const LEVELS = T.allLevels();
const byWorld = (wid) => LEVELS.filter((l) => l.world === wid);
const worldOf = (wid) => T.WORLDS.find((w) => w.id === wid);
function unlocked(level) {
  if (CONFIG.unlockAll || PROGRESS.solved[level.id]) return true;
  const list = byWorld(level.world);
  const i = list.indexOf(level);
  return i === 0 || !!PROGRESS.solved[list[i - 1].id];
}

// ------------------------------------------------------------------ icons
// Every block is a picture: she doesn't need to read.
function arrowPath(rot) {
  return s("path", { d: "M50 16 L78 46 L60 46 L60 82 L40 82 L40 46 L22 46 Z", fill: "#fff", transform: `rotate(${rot} 50 50)` });
}
function blockIcon(b) {
  const svg = s("svg", { viewBox: "0 0 100 100", class: "icon" });
  switch (b.t) {
    case "move":
      svg.append(arrowPath(b.d * 90));
      break;
    case "fd": {
      svg.append(s("path", { d: "M50 8 L76 36 L60 36 L60 66 L40 66 L40 36 L24 36 Z", fill: "#fff" }));
      const n = b.n, gap = 18, x0 = 50 - ((n - 1) * gap) / 2;
      for (let i = 0; i < n; i++) svg.append(s("circle", { cx: x0 + i * gap, cy: 84, r: 7, fill: "#fff" }));
      break;
    }
    case "hop": {
      svg.append(s("path", { d: "M18 72 Q50 4 82 72", fill: "none", stroke: "#fff", "stroke-width": 8, "stroke-dasharray": "10 9", "stroke-linecap": "round" }));
      svg.append(s("path", { d: "M70 58 L86 78 L64 80 Z", fill: "#fff" }));
      svg.append(s("rect", { x: 10, y: 84, width: 80, height: 6, rx: 3, fill: "#fff", opacity: 0.5 }));
      break;
    }
    case "turn": {
      const frac = b.m / b.k;
      const dir = b.s; // 1 clockwise
      const pie = (r, f) => {
        const a = 2 * Math.PI * f * dir;
        const x = 50 + r * Math.sin(a), y = 50 - r * Math.cos(a);
        return `M50 50 L50 ${50 - r} A${r} ${r} 0 ${f > 0.5 ? 1 : 0} ${dir > 0 ? 1 : 0} ${x.toFixed(2)} ${y.toFixed(2)} Z`;
      };
      svg.append(s("circle", { cx: 50, cy: 50, r: 22, fill: "rgba(255,255,255,0.25)" }));
      svg.append(s("path", { d: frac >= 1 ? "" : pie(22, frac), fill: "#fff" }));
      // An arrow round the outside, as far as the turn goes.
      const f = Math.max(frac, 0.12), R = 38;
      const a = 2 * Math.PI * f * dir;
      const ex = 50 + R * Math.sin(a), ey = 50 - R * Math.cos(a);
      svg.append(s("path", { d: `M50 ${50 - R} A${R} ${R} 0 ${f > 0.5 ? 1 : 0} ${dir > 0 ? 1 : 0} ${ex.toFixed(2)} ${ey.toFixed(2)}`,
        fill: "none", stroke: "#fff", "stroke-width": 8, "stroke-linecap": "round" }));
      // arrowhead pointing along the arc
      const tx = Math.cos(a) * dir, ty = Math.sin(a) * dir; // tangent
      const nx = Math.sin(a), ny = -Math.cos(a);
      const pts = [[ex + tx * 13, ey + ty * 13], [ex + nx * 10 - tx * 3, ey + ny * 10 - ty * 3], [ex - nx * 10 - tx * 3, ey - ny * 10 - ty * 3]];
      svg.append(s("path", { d: "M" + pts.map((p) => p.map((v) => v.toFixed(2)).join(" ")).join(" L") + " Z", fill: "#fff" }));
      break;
    }
    case "colour":
      svg.append(s("path", { d: "M30 80 L30 34 L50 12 L70 34 L70 80 Z", fill: COLOUR_HEX[b.c], stroke: "#fff", "stroke-width": 5, "stroke-linejoin": "round" }));
      svg.append(s("rect", { x: 30, y: 52, width: 40, height: 12, fill: "rgba(0,0,0,0.2)" }));
      break;
    case "repeat":
      svg.append(s("path", { d: "M50 18 A32 32 0 1 1 20 40", fill: "none", stroke: "#27212e", "stroke-width": 9, "stroke-linecap": "round" }));
      svg.append(s("path", { d: "M8 30 L22 52 L34 30 Z", fill: "#27212e" }));
      break;
  }
  return svg;
}

// The turtle, drawn facing up, about one unit across.
function turtleShape(ghost = false) {
  const g = s("g", { class: "turtle" + (ghost ? " ghost" : "") });
  const leg = (x, y) => s("ellipse", { cx: x, cy: y, rx: 0.1, ry: 0.13, class: "skin" });
  g.append(leg(-0.27, -0.18), leg(0.27, -0.18), leg(-0.27, 0.2), leg(0.27, 0.2));
  g.append(s("path", { d: "M0 0.36 L-0.07 0.26 L0.07 0.26 Z", class: "skin" }));
  g.append(s("ellipse", { cx: 0, cy: -0.4, rx: 0.13, ry: 0.15, class: "skin" }));
  g.append(s("circle", { cx: -0.055, cy: -0.45, r: 0.025, class: "eye" }), s("circle", { cx: 0.055, cy: -0.45, r: 0.025, class: "eye" }));
  g.append(s("ellipse", { cx: 0, cy: 0, rx: 0.3, ry: 0.34, class: "shell" }));
  g.append(s("path", { d: "M0 -0.17 L0.13 -0.08 L0.13 0.08 L0 0.17 L-0.13 0.08 L-0.13 -0.08 Z", class: "plate" }));
  for (const [x1, y1, x2, y2] of [[0, -0.17, 0, -0.33], [0.13, -0.08, 0.27, -0.16], [0.13, 0.08, 0.27, 0.16], [0, 0.17, 0, 0.33], [-0.13, 0.08, -0.27, 0.16], [-0.13, -0.08, -0.27, -0.16]]) {
    g.append(s("line", { x1, y1, x2, y2, class: "seam" }));
  }
  return g;
}
function starShape(cx, cy, r) {
  const pts = [];
  for (let i = 0; i < 10; i++) {
    const a = (Math.PI / 5) * i, rr = i % 2 ? r * 0.45 : r;
    pts.push(`${(cx + rr * Math.sin(a)).toFixed(3)},${(cy - rr * Math.cos(a)).toFixed(3)}`);
  }
  return s("polygon", { points: pts.join(" "), class: "star" });
}
function flowerShape(cx, cy) {
  const g = s("g", { class: "flower", transform: `translate(${cx} ${cy})` });
  for (let i = 0; i < 6; i++) {
    const a = (Math.PI / 3) * i;
    g.append(s("circle", { cx: 0.2 * Math.sin(a), cy: -0.2 * Math.cos(a), r: 0.14, class: "petal" }));
  }
  g.append(s("circle", { cx: 0, cy: 0, r: 0.12, class: "middle" }));
  return g;
}
function rockShape(cx, cy) {
  return s("g", { class: "rock" },
    s("path", { d: `M${cx - 0.38} ${cy + 0.3} Q${cx - 0.42} ${cy - 0.2} ${cx - 0.1} ${cy - 0.33} Q${cx + 0.3} ${cy - 0.4} ${cx + 0.4} ${cy + 0.02} Q${cx + 0.44} ${cy + 0.32} ${cx} ${cy + 0.34} Z` }),
    s("ellipse", { cx: cx - 0.12, cy: cy - 0.14, rx: 0.1, ry: 0.05, class: "shine" }));
}

// ------------------------------------------------------------------ board
// Draws a level's world and animates a run on it.
function makeBoard(level, { free = false } = {}) {
  const kind = level.kind;
  const svg = s("svg", { class: "board " + kind, preserveAspectRatio: "xMidYMid meet" });
  const under = s("g"), lines = s("g", { class: "lines" }), marks = s("g"), over = s("g");
  svg.append(under, lines, marks, over);
  const off = kind === "maze" ? 0.5 : 0; // mazes: the turtle stands in cells
  let scale = 1;
  const ghost = turtleShape(true);
  ghost.style.display = "none";
  const turtle = turtleShape();
  let pose = { ...level.map.start };
  const starEls = [];
  let flowerEl = null;

  function setView(minX, minY, w, hh) {
    svg.setAttribute("viewBox", `${minX} ${minY} ${w} ${hh}`);
  }

  if (kind === "maze") {
    const { w, h: hh } = level.map;
    setView(-0.1, -0.1, w + 0.2, hh + 0.2);
    under.append(s("rect", { x: -0.1, y: -0.1, width: w + 0.2, height: hh + 0.2, rx: 0.25, class: "hedge" }));
    for (let y = 0; y < hh; y++) for (let x = 0; x < w; x++) {
      under.append(s("rect", { x: x + 0.03, y: y + 0.03, width: 0.94, height: 0.94, rx: 0.12, class: (x + y) % 2 ? "grass a" : "grass b" }));
    }
    for (const k of level.map.rocks) { const [x, y] = k.split(",").map(Number); under.append(rockShape(x + 0.5, y + 0.5)); }
    level.map.stars.forEach((st) => { const el = starShape(st.x + 0.5, st.y + 0.5, 0.3); starEls.push(el); marks.append(el); });
    if (level.map.goal) { flowerEl = flowerShape(level.map.goal.x + 0.5, level.map.goal.y + 0.5); marks.append(flowerEl); }
  } else if (kind === "draw") {
    const { w, h: hh } = level.map;
    setView(-0.6, -0.6, w + 1.2, hh + 1.2);
    under.append(s("rect", { x: -0.6, y: -0.6, width: w + 1.2, height: hh + 1.2, rx: 0.3, class: "paper" }));
    for (let y = 0; y <= hh; y++) for (let x = 0; x <= w; x++) under.append(s("circle", { cx: x, cy: y, r: 0.06, class: "dot" }));
    for (const sg of level.targetSegs) under.append(s("line", { x1: sg.x1, y1: sg.y1, x2: sg.x2, y2: sg.y2, class: "target" }));
    scale = 0.9;
  } else {
    // Spin shapes and Free Draw: fit the picture.
    const segs = level.targetSegs || [];
    fit(segs, [{ x: 0, y: 0 }]);
    if (!free) for (const sg of segs) under.append(s("line", { x1: sg.x1, y1: sg.y1, x2: sg.x2, y2: sg.y2, class: "target" }));
  }

  function fit(segs, points = []) {
    const xs = [0], ys = [0];
    for (const sg of segs) xs.push(sg.x1, sg.x2), ys.push(sg.y1, sg.y2);
    for (const p of points) xs.push(p.x), ys.push(p.y);
    let minX = Math.min(...xs), maxX = Math.max(...xs), minY = Math.min(...ys), maxY = Math.max(...ys);
    const size = Math.max(maxX - minX, maxY - minY, free ? 8 : 3) + 1.6;
    const cx = (minX + maxX) / 2, cy = (minY + maxY) / 2;
    setView(cx - size / 2, cy - size / 2, size, size);
    scale = Math.max(0.6, size / 9);
    const bg = under.querySelector(".paper") || s("rect", { class: "paper" });
    Object.entries({ x: cx - size / 2 - 50, y: cy - size / 2 - 50, width: size + 100, height: size + 100 }).forEach(([k, v]) => bg.setAttribute(k, v));
    if (!bg.parentNode) under.prepend(bg);
    if (turtle) place(pose);
  }

  over.append(ghost, turtle);
  place(pose);
  function place(p, el = turtle, sc = scale) {
    el.setAttribute("transform", `translate(${p.x + off} ${p.y + off}) rotate(${p.h}) scale(${sc})`);
  }
  place(pose);

  function reset() {
    lines.replaceChildren();
    marks.querySelectorAll(".star").forEach((el) => el.classList.remove("got"));
    if (flowerEl) flowerEl.classList.remove("happy");
    turtle.classList.remove("bonk", "dance");
    ghost.style.display = "none";
    pose = { ...level.map.start };
    place(pose);
  }

  // Tween the turtle (and the line it draws) from one pose to the next.
  function tween(a, ms, line) {
    const from = { ...pose };
    const to = { x: a.x, y: a.y, h: a.h };
    return new Promise((resolve) => {
      const t0 = performance.now();
      const frame = (now) => {
        const p = Math.min(1, (now - t0) / ms);
        const e = p < 0.5 ? 2 * p * p : 1 - Math.pow(-2 * p + 2, 2) / 2;
        const cur = { x: from.x + (to.x - from.x) * e, y: from.y + (to.y - from.y) * e, h: from.h + (to.h - from.h) * e };
        place(cur);
        if (line) { line.setAttribute("x2", cur.x + off); line.setAttribute("y2", cur.y + off); }
        if (p < 1) requestAnimationFrame(frame);
        else { pose = to; resolve(); }
      };
      requestAnimationFrame(frame);
    });
  }

  async function play(run, ms, onAction, alive) {
    for (let i = 0; i < run.actions.length; i++) {
      if (!alive()) return;
      const a = run.actions[i];
      onAction(a, i);
      if (a.kind === "turn") { sfx.turn(); await tween(a, ms * 0.7); }
      else if (a.kind === "colour") { await sleep(ms * 0.4); }
      else if (a.kind === "bump") {
        sfx.bump();
        const rad = (a.h * Math.PI) / 180;
        const nudge = { x: pose.x + 0.25 * Math.sin(rad), y: pose.y - 0.25 * Math.cos(rad), h: a.h };
        const back = { ...pose };
        await tween(nudge, ms * 0.35);
        turtle.classList.add("bonk");
        await tween(back, ms * 0.35);
      } else {
        let line = null;
        if (a.kind === "line" || (kind === "maze" && a.kind === "walk")) {
          line = s("line", { x1: a.fx + off, y1: a.fy + off, x2: a.fx + off, y2: a.fy + off,
            class: kind === "maze" ? "trail" : "ink" + (a.wrong ? " wrong" : ""), stroke: kind === "maze" ? null : COLOUR_HEX[a.colour] });
          lines.append(line);
        }
        if (ms > 120) sfx.step();
        await tween(a, ms, line);
        if (a.star !== undefined) { starEls[a.star].classList.add("got"); sfx.star(); }
        if (a.goal && flowerEl) flowerEl.classList.add("happy");
      }
    }
  }

  // Draw a whole run at once (gallery thumbnails, Free Draw fitting).
  function drawAll(run) {
    reset();
    for (const sg of run.segments) lines.append(s("line", { x1: sg.x1, y1: sg.y1, x2: sg.x2, y2: sg.y2, class: "ink", stroke: COLOUR_HEX[sg.colour] }));
    if (run.actions.length) { const last = run.actions[run.actions.length - 1]; pose = { x: last.x, y: last.y, h: last.h }; place(pose); }
  }

  function showGhost(g) {
    if (!g) { ghost.style.display = "none"; return; }
    ghost.style.display = "";
    place({ x: g.x, y: g.y, h: g.h }, ghost);
  }

  return {
    el: svg, reset, play, drawAll, showGhost, fit,
    dance: () => turtle.classList.add("dance"),
    get pose() { return pose; },
  };
}

// ---------------------------------------------------------------- program
// The program bar: blocks in a row (repeats hold a row of their own).
// Paths: [2] is the third block; [2, "body", 0] the first block inside it.
function listAt(prog, cpath) {
  let list = prog;
  for (let i = 0; i < cpath.length; i += 2) list = list[cpath[i]].body;
  return list;
}

function makeEditor(level, { maxBlocks = null, maxRepeat = 12, onChange, wiggle }) {
  let prog = T.clone(level.startProg || []);
  const undoStack = [];
  let focus = []; // where tapped blocks go: [] or a repeat's path
  let selected = null; // JSON path of a block showing its ✖
  let locked = false;
  const bar = h("div", { class: "program" });

  function snapshot() { undoStack.push(JSON.stringify(prog)); if (undoStack.length > 60) undoStack.shift(); }
  function changed() { render(); onChange && onChange(prog); }

  function blockEl(b, path) {
    const kindClass = b.t === "turn" ? "turn" : b.t;
    if (b.t === "repeat") {
      const body = listEl(b.body, path.concat("body"));
      const count = h("div", { class: "count" },
        h("button", { class: "nudge", "aria-label": "more", onpointerdown: (e) => e.stopPropagation(), onclick: (e) => { e.stopPropagation(); setCount(path, 1); } }, "+"),
        h("div", { class: "num" }, String(b.n)),
        h("button", { class: "nudge", "aria-label": "fewer", onpointerdown: (e) => e.stopPropagation(), onclick: (e) => { e.stopPropagation(); setCount(path, -1); } }, "−"));
      const el = h("div", { class: "block repeat", "data-path": JSON.stringify(path) },
        h("div", { class: "rhead" }, blockIcon(b), count), body, h("div", { class: "rtail" }));
      return el;
    }
    return h("div", { class: "block " + kindClass, "data-path": JSON.stringify(path) }, blockIcon(b));
  }
  function listEl(list, cpath) {
    const isFocus = JSON.stringify(cpath) === JSON.stringify(focus);
    const el = h("div", { class: "list" + (isFocus ? " focus" : ""), "data-cpath": JSON.stringify(cpath) });
    list.forEach((b, i) => el.append(blockEl(b, cpath.concat(i))));
    // Every row ends in a "+": the bright one is where tapped blocks go,
    // and tapping a dim one moves there.
    if (!locked) el.append(h("div", { class: "cursor" + (isFocus ? "" : " dim") }, "+"));
    if (cpath.length === 0 && maxBlocks) {
      const room = maxBlocks - T.countBlocks(prog);
      for (let i = 0; i < room - 1; i++) el.append(h("div", { class: "slot" }));
    }
    return el;
  }
  function render() {
    bar.replaceChildren(listEl(prog, []));
    if (selected) {
      const el = bar.querySelector(`[data-path='${selected}']`);
      if (el) {
        el.classList.add("selected");
        el.append(h("button", { class: "del", "aria-label": "Take away", onpointerdown: (e) => e.stopPropagation(),
          onclick: (e) => { e.stopPropagation(); removeAt(JSON.parse(selected)); } }, "✖"));
      } else selected = null;
    }
  }

  function roomFor(b) {
    if (!maxBlocks) return T.countBlocks(prog) + T.countBlocks([b]) <= 60;
    return T.countBlocks(prog) + T.countBlocks([b]) <= maxBlocks;
  }
  function noRoom() {
    sfx.nope();
    bar.classList.remove("shake"); void bar.offsetWidth; bar.classList.add("shake");
    say(maxBlocks ? "No more room! Can a repeat block help?" : "That's a lot of blocks! Try a repeat.");
  }
  function insert(b, cpath, index) {
    if (locked) return false;
    if (!roomFor(b)) { noRoom(); return false; }
    snapshot();
    const nb = T.clone(b);
    const list = listAt(prog, cpath);
    if (index === undefined || index > list.length) index = list.length;
    list.splice(index, 0, nb);
    selected = null;
    if (nb.t === "repeat") focus = cpath.concat(index, "body");
    sfx.add();
    changed();
    return true;
  }
  function removeAt(path) {
    if (locked) return;
    snapshot();
    const cpath = path.slice(0, -1), i = path[path.length - 1];
    listAt(prog, cpath).splice(i, 1);
    // If the focus was inside what was removed, go back out.
    if (JSON.stringify(focus).startsWith(JSON.stringify(path).slice(0, -1)) && focus.length > cpath.length) focus = cpath;
    selected = null;
    sfx.remove();
    changed();
  }
  function move(from, cpath, index) {
    if (locked) return;
    const fromC = from.slice(0, -1), fi = from[from.length - 1];
    // A repeat can't go inside itself.
    if (JSON.stringify(cpath).startsWith(JSON.stringify(from).slice(0, -1))
        && cpath.length > from.length - 1 && JSON.stringify(cpath.slice(0, from.length)) === JSON.stringify(from)) return;
    snapshot();
    const b = listAt(prog, fromC).splice(fi, 1)[0];
    if (JSON.stringify(fromC) === JSON.stringify(cpath) && fi < index) index--;
    // Paths after the removed block shift; re-find the target container.
    let target;
    try { target = listAt(prog, fixPath(cpath, from)); } catch { target = prog; }
    target.splice(Math.min(index, target.length), 0, b);
    focus = [];
    selected = null;
    sfx.add();
    changed();
  }
  // A container path after removing the block at `removed`.
  function fixPath(cpath, removed) {
    const out = cpath.slice();
    const rc = removed.slice(0, -1), ri = removed[removed.length - 1];
    if (out.length > rc.length && JSON.stringify(out.slice(0, rc.length)) === JSON.stringify(rc) && out[rc.length] > ri) out[rc.length]--;
    return out;
  }
  function setCount(path, d) {
    if (locked) return;
    const b = T.blockAt(prog, path);
    const n = Math.min(maxRepeat, Math.max(2, b.n + d));
    if (n === b.n) { sfx.nope(); return; }
    snapshot();
    b.n = n;
    tone(400 + n * 30, 90, { type: "triangle" });
    say(String(n), false);
    changed();
  }

  // ---- taps and drags
  let drag = null;
  function containerAt(x, y, exclude) {
    const lists = [...bar.querySelectorAll(".list")].filter((el) => !exclude || !exclude.contains(el));
    let best = null;
    for (const el of lists) {
      const r = el.getBoundingClientRect();
      if (x >= r.left - 10 && x <= r.right + 10 && y >= r.top - 10 && y <= r.bottom + 10) best = el; // deepest wins (document order)
    }
    if (!best) {
      const r = bar.getBoundingClientRect();
      if (x >= r.left && x <= r.right && y >= r.top - 20 && y <= r.bottom + 20) best = bar.querySelector(".list");
    }
    return best;
  }
  function indexIn(listElm, x, y, exclude) {
    const kids = [...listElm.children].filter((el) => el.classList.contains("block") && el !== exclude);
    let i = 0;
    for (const el of kids) {
      const r = el.getBoundingClientRect();
      if (y > r.bottom) { i++; continue; }
      if (y >= r.top && x > r.left + r.width / 2) { i++; continue; }
      break;
    }
    return i;
  }
  const marker = h("div", { class: "marker" });

  function startDrag(e, payload, srcEl) {
    const r = srcEl.getBoundingClientRect();
    const ghostEl = srcEl.cloneNode(true);
    ghostEl.classList.add("dragging");
    ghostEl.querySelectorAll(".del").forEach((x) => x.remove());
    ghostEl.style.width = r.width + "px";
    document.body.append(ghostEl);
    drag = { ...payload, ghostEl, dx: e.clientX - r.left, dy: e.clientY - r.top, srcEl };
    if (payload.from) srcEl.classList.add("lifted");
    moveDrag(e);
  }
  function moveDrag(e) {
    const { ghostEl } = drag;
    ghostEl.style.left = e.clientX - drag.dx + "px";
    ghostEl.style.top = e.clientY - drag.dy + "px";
    const c = containerAt(e.clientX, e.clientY, drag.from ? drag.srcEl : null);
    marker.remove();
    drag.target = null;
    ghostEl.classList.toggle("bin", !c && !!drag.from);
    if (c) {
      const i = indexIn(c, e.clientX, e.clientY, drag.srcEl);
      const kids = [...c.children].filter((el) => el.classList.contains("block") && el !== drag.srcEl);
      if (kids[i]) c.insertBefore(marker, kids[i]); else c.insertBefore(marker, c.querySelector(".cursor, .slot"));
      drag.target = { cpath: JSON.parse(c.dataset.cpath), index: i };
    }
  }
  function endDrag() {
    const d = drag;
    drag = null;
    d.ghostEl.remove();
    marker.remove();
    d.srcEl.classList.remove("lifted");
    if (d.template) {
      if (d.target) insert(d.template, d.target.cpath, d.target.index);
    } else if (d.from) {
      if (!d.target) removeAt(d.from);
      else {
        // index counted without the dragged block; convert to with-it
        let idx = d.target.index;
        const sameC = JSON.stringify(d.from.slice(0, -1)) === JSON.stringify(d.target.cpath);
        if (sameC && d.from[d.from.length - 1] < idx) idx++;
        move(d.from, d.target.cpath, idx);
      }
    }
  }

  function press(e, onTap, payloadFn, srcEl) {
    if (locked || e.button > 0) return;
    e.preventDefault();
    const x0 = e.clientX, y0 = e.clientY;
    let dragging = false;
    const mv = (ev) => {
      if (!dragging && Math.hypot(ev.clientX - x0, ev.clientY - y0) > 12) { dragging = true; startDrag(ev, payloadFn(), srcEl); }
      else if (dragging) moveDrag(ev);
    };
    const up = () => {
      window.removeEventListener("pointermove", mv);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", up);
      if (dragging) endDrag(); else onTap();
    };
    window.addEventListener("pointermove", mv);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", up);
  }

  bar.addEventListener("pointerdown", (e) => {
    if (locked) return;
    const blk = e.target.closest(".block");
    if (blk) {
      const path = JSON.parse(blk.dataset.path);
      // A tap on a repeat's own row (not on a block in it) puts the cursor there.
      const inner = e.target.closest(".list");
      if (blk.classList.contains("repeat") && inner && blk.contains(inner)) {
        focus = JSON.parse(inner.dataset.cpath); selected = null; render(); return;
      }
      press(e, () => {
        const b = T.blockAt(prog, path);
        if (b.t === "repeat") focus = path.concat("body");
        selected = JSON.stringify(path);
        say(T.blockWords(b), false);
        render();
      }, () => ({ from: path }), blk);
      return;
    }
    const list = e.target.closest(".list");
    focus = list ? JSON.parse(list.dataset.cpath) : [];
    selected = null;
    render();
  });

  render();
  return {
    el: bar,
    get prog() { return prog; },
    set(p) { snapshot(); prog = T.clone(p); focus = []; selected = null; changed(); },
    tapAdd(b) { insert(b, focus); },
    pressPalette(e, b, el) { press(e, () => insert(b, focus), () => ({ template: b }), el); },
    undo() {
      if (locked || !undoStack.length) { sfx.nope(); return; }
      prog = JSON.parse(undoStack.pop()); focus = []; selected = null; sfx.remove(); changed();
    },
    clear() { if (locked || !prog.length) return; snapshot(); prog = []; focus = []; selected = null; sfx.remove(); changed(); },
    lock(on) { locked = on; bar.classList.toggle("locked", on); selected = null; render(); },
    highlight(path, cls = "running") {
      bar.querySelectorAll("." + cls).forEach((el) => el.classList.remove(cls));
      if (!path) return;
      // Inside a repeat, light the repeat and the block in it.
      for (let i = 1; i <= path.length; i++) {
        if (path[i - 1] === "body") continue;
        const el = bar.querySelector(`[data-path='${JSON.stringify(path.slice(0, i))}']`);
        if (el) el.classList.add(cls);
      }
    },
  };
}

// ----------------------------------------------------------------- screens
function clearScreen() {
  cleanup.forEach((f) => f());
  cleanup = [];
  screenToken++;
  hush();
  screenEl.replaceChildren();
  screenEl.className = "";
  captionEl.textContent = "";
}
function header({ title, back = null, hint = null }) {
  titleEl.replaceChildren(...(Array.isArray(title) ? title : [title]));
  $("#back").style.visibility = back ? "visible" : "hidden";
  $("#back").onclick = back;
  $("#hintBtn").style.visibility = hint ? "visible" : "hidden";
  $("#hintBtn").onclick = hint;
  $("#hintBtn").classList.remove("pulse");
  $("#home").style.visibility = back || hint ? "visible" : "hidden";
}
$("#home").addEventListener("click", () => showHome());

function showHome(first = false) {
  clearScreen();
  header({ title: "🐢 Turtle Code" });
  screenEl.className = "home";
  const tiles = h("div", { class: "tiles" });
  for (const w of T.WORLDS) {
    const list = byWorld(w.id);
    const done = list.filter((l) => PROGRESS.solved[l.id]).length;
    tiles.append(h("button", { class: "tile", style: `--c: var(--${w.colour})`, onclick: () => showWorld(w.id) },
      h("div", { class: "emoji" }, w.emoji), h("div", {}, w.name),
      h("div", { class: "progress" }, list.map((l) => h("span", { class: PROGRESS.solved[l.id] ? "pip on" : "pip" }))),
      done === list.length ? h("div", { class: "done" }, "✔") : null));
  }
  tiles.append(h("button", { class: "tile", style: "--c: var(--red)", onclick: () => showFree() },
    h("div", { class: "emoji" }, T.FREE.emoji), h("div", {}, T.FREE.name),
    h("div", { class: "progress small" }, PROGRESS.pictures.length ? `🖼️ ${PROGRESS.pictures.length}` : "")));
  screenEl.append(tiles);
  showStars();
  const nextUp = LEVELS.find((l) => !PROGRESS.solved[l.id]);
  if (first && !Object.keys(PROGRESS.solved).length) {
    say("Hello! I'm Turtle. I do exactly what the picture blocks tell me. Let's start in the Garden Walk!");
  } else if (nextUp) {
    say(pick(["Pick a world to play!", "Where shall we go today?", "Pick a world. The green one is a good place to start."]));
  } else say("You've finished every world! Try Free Draw and invent your own pictures.");
}

function showWorld(wid) {
  const w = worldOf(wid);
  clearScreen();
  header({ title: `${w.emoji} ${w.name}`, back: () => showHome() });
  screenEl.className = "world";
  const list = byWorld(wid);
  const path = h("div", { class: "levelpath" });
  list.forEach((l, i) => {
    const open = unlocked(l);
    const done = PROGRESS.solved[l.id];
    path.append(h("button", {
      class: "lvl" + (done ? " done" : "") + (open ? "" : " locked") + (open && !done ? " next" : ""),
      style: `--c: var(--${w.colour})`,
      onclick: () => (open ? showLevel(l.id) : (sfx.nope(), say("Finish the one before it first!"))),
    }, open ? String(i + 1) : "🔒", done ? h("span", { class: "badge" }, done.gold ? "🌟" : "⭐") : null));
  });
  screenEl.append(h("div", { class: "worldart" }, w.emoji), path);
  say(w.about + " Tap a number to play.");
}

let lastWorld = null;
function showLevel(id) {
  const level = LEVELS.find((l) => l.id === id);
  const w = worldOf(level.world);
  lastWorld = w.id;
  const list = byWorld(w.id);
  const num = list.indexOf(level) + 1;
  playScreen(level, {
    item: `${w.name} ${num}`,
    title: [`${w.emoji} ${w.name} `, h("span", { class: "lvlnum" }, String(num))],
    back: () => showWorld(w.id),
    maxBlocks: level.maxBlocks || null,
    maxRepeat: CONFIG.maxRepeat,
    onSolved: (prog) => {
      const blocks = T.countBlocks(prog);
      const gold = blocks <= level.par;
      const prev = PROGRESS.solved[level.id];
      PROGRESS.solved[level.id] = { gold: gold || !!(prev && prev.gold), blocks: Math.min(blocks, prev ? prev.blocks : 99), at: new Date().toISOString() };
      saveProgress();
      showStars();
      const next = list[num] || null;
      const lastOfWorld = !next;
      return {
        gold,
        say: `${pick(["Hooray!", "You did it!", "Brilliant!", "Wow, well done!", "Yes! The turtle made it!"])} ${level.learn}`
          + (gold && level.par > 3 ? " And you used the fewest blocks. Super star!" : "")
          + (lastOfWorld && w.explore ? " " + w.explore : ""),
        next: next ? () => showLevel(next.id) : () => showWorld(w.id),
        nextLabel: next ? "▶" : "🏁",
      };
    },
  });
}

function showFree(loadProg = null) {
  const level = T.prepare(T.FREE, { id: "free", solution: "F", intro: "", learn: "" });
  level.target = null;
  level.targetSegs = [];
  playScreen(level, {
    title: `${T.FREE.emoji} ${T.FREE.name}`,
    back: () => showHome(),
    free: true,
    maxRepeat: 36,
    startProg: loadProg,
  });
}

// One screen for every level and for Free Draw.
function playScreen(level, opts) {
  clearScreen();
  const token = screenToken;
  const alive = () => token === screenToken;
  const free = !!opts.free;
  let fails = 0;
  let running = false;

  const board = makeBoard(level, { free });
  const boardBox = h("div", { class: "boardbox" }, board.el);
  const caption = h("div", { class: "logo" });
  const editor = makeEditor(level, {
    maxBlocks: opts.maxBlocks, maxRepeat: opts.maxRepeat,
    onChange: () => {
      board.reset(); board.showGhost(null); editor.highlight(null, "hintme");
      if (free) { refit(); if (caption.classList.contains("on")) caption.textContent = T.logo(editor.prog); }
    },
  });
  if (opts.startProg) editor.set(opts.startProg);

  function refit() {
    const run = T.simulate(level, editor.prog, { ignoreTarget: true });
    board.fit(run.segments, run.actions.map((a) => ({ x: a.x, y: a.y })));
  }

  // Palette
  const palette = h("div", { class: "palette" });
  for (const b of level.palette) {
    const el = h("div", { class: "block " + b.t, "data-tpl": T.unparse([b]) }, blockIcon(b));
    if (b.t === "repeat") el.append(h("div", { class: "num" }, "2"));
    el.addEventListener("pointerdown", (e) => { if (!running) editor.pressPalette(e, b, el); });
    palette.append(el);
  }

  // Buttons
  const playBtn = h("button", { class: "playbtn", "aria-label": "Play", onclick: () => (running ? stop() : run()) }, "▶");
  const undoBtn = h("button", { class: "tool", "aria-label": "Undo", onclick: () => editor.undo() }, "↩️");
  const clearBtn = h("button", { class: "tool", "aria-label": "Clear", onclick: () => editor.clear() }, "🧹");
  const tools = h("div", { class: "tools" }, undoBtn, clearBtn);
  if (free) {
    tools.append(
      h("button", { class: "tool", "aria-label": "Save picture", onclick: savePicture }, "💾"),
      h("button", { class: "tool", "aria-label": "My pictures", onclick: showGallery }, "🖼️"),
      h("button", { class: "tool", "aria-label": "An idea", onclick: idea }, "💡"));
    if (CONFIG.logoWords) tools.append(h("button", { class: "tool", "aria-label": "Logo words", onclick: () => {
      caption.classList.toggle("on");
      caption.textContent = caption.classList.contains("on") ? T.logo(editor.prog) || "(empty)" : "";
    } }, "📜"));
  }

  screenEl.className = "play " + level.kind + (free ? " free" : "");
  screenEl.append(
    h("div", { class: "top" }, boardBox, h("div", { class: "side" }, palette, h("div", { class: "go" }, tools, playBtn))),
    editor.el);
  boardBox.append(caption);

  header({ title: opts.title, back: opts.back, hint: free ? null : giveHint });
  showStars();

  let runId = 0;
  function stop() { runId++; running = false; }

  async function run() {
    if (running) return;
    hush();
    const prog = editor.prog;
    if (!prog.length) { sfx.nope(); say("Add some blocks first! Tap a picture block to put it in the bar."); return; }
    running = true;
    playBtn.textContent = "⏹"; playBtn.classList.add("stop");
    editor.lock(true);
    board.reset(); board.showGhost(null);
    editor.highlight(null, "hintme");
    const result = T.simulate(level, prog, { ignoreTarget: free });
    if (free) refit();
    const n = result.actions.length;
    const ms = Math.max(free ? 40 : 120, Math.min(480, (free ? 9000 : 16000) / Math.max(n, 1)));
    const me = ++runId;
    const going = () => alive() && me === runId;
    await board.play(result, ms, (a) => editor.highlight(a.path), going);
    if (!alive()) return;
    const stopped = !going();
    running = false;
    playBtn.textContent = "▶"; playBtn.classList.remove("stop");
    editor.lock(false);
    editor.highlight(null);
    if (stopped) return;
    window.__turtle.lastOutcome = result.outcome;
    if (opts.item) logActivity(opts.item, result.outcome === "ok", result.outcome === "ok" ? fails === 0 : null, prog);
    if (free) { say(pick(["Lovely!", "What a picture!", "Ooh, I like that!", "Beautiful!"]) + " Press save to keep it.", false); return; }
    if (result.outcome === "ok") return celebrate(prog);
    fails++;
    const h1 = T.hint(level, prog);
    if (h1 && h1.kind === "fix" && h1.path) editor.highlight(h1.path, "hintme");
    const msg = result.outcome === "bump" ? "Bonk! The turtle bumped into something."
      : result.outcome === "wrong" ? "Oops, that line isn't in the picture."
      : level.kind === "maze" ? (result.stars.size < level.map.stars.length && level.map.stars.length ? "Nearly! Don't forget the stars." : "Nearly! The turtle hasn't reached the flower yet.")
      : "Nearly! Some of the picture isn't drawn yet.";
    say(msg + (fails >= 2 ? " Press the light bulb if you'd like a hint." : " Try again!"));
    if (fails >= 2) $("#hintBtn").classList.add("pulse");
  }

  function giveHint() {
    if (running) return;
    $("#hintBtn").classList.remove("pulse");
    const hh = T.hint(level, editor.prog);
    if (!hh) { say("This program already works! Press play."); return; }
    board.reset();
    if (hh.kind === "fix" && hh.path) editor.highlight(hh.path, "hintme");
    // Show the turtle where it got to, and a see-through turtle where it should go next.
    const r = T.simulate(level, editor.prog);
    const upto = hh.kind === "fix" ? r.at : r.actions.length;
    const before = upto > 0 ? r.actions[upto - 1] : null;
    if (level.kind !== "spin" && before) board.drawAll({ segments: r.segments.slice(0, r.actions.slice(0, upto).filter((a) => a.kind === "line").length), actions: r.actions.slice(0, upto) });
    if (hh.ghost) board.showGhost(hh.ghost);
    if (hh.next) {
      const key = T.unparse([hh.next]);
      const el = palette.querySelector(`[data-tpl='${key}']`);
      if (el) { el.classList.remove("wiggle"); void el.offsetWidth; el.classList.add("wiggle"); }
    }
    say(hh.say);
  }

  function celebrate(prog) {
    const res = opts.onSolved(prog);
    sfx.win();
    board.dance();
    confetti();
    const panel = h("div", { class: "win" },
      h("div", { class: "bigstar" }, res.gold ? "🌟" : "⭐"),
      h("div", { class: "row" },
        h("button", { class: "pill ghost", "aria-label": "Play again", onclick: () => { panel.remove(); board.reset(); } }, "🔁"),
        h("button", { class: "pill", "aria-label": "Next", onclick: res.next }, res.nextLabel)));
    screenEl.append(panel);
    say(res.say);
  }

  function savePicture() {
    const prog = editor.prog;
    if (!prog.length) { sfx.nope(); say("Draw something first!"); return; }
    const src = T.unparse(prog);
    if (!PROGRESS.pictures.some((p) => p.prog === src)) {
      PROGRESS.pictures.unshift({ prog: src, at: new Date().toISOString() });
      PROGRESS.pictures = PROGRESS.pictures.slice(0, 60);
      saveProgress();
      logActivity("Free Draw picture", true, null, prog);
    }
    sfx.star();
    say("Saved! You can find it in your pictures.");
  }
  function idea() {
    const [text] = pick(T.FREE.ideas);
    say(text);
  }

  // Intro: a short pause, then the level's instructions.
  prefetch(level.intro); prefetch(level.learn);
  if (!free) later(() => say(level.intro), 250);
  else later(() => say("Free Draw! Use any blocks you like to make a picture. Press the light bulb for an idea."), 250);
  window.__turtle.level = level;
  window.__turtle.editor = editor;
  window.__turtle.run = run;
  window.__turtle.hint = giveHint;
}

function showGallery() {
  clearScreen();
  header({ title: "🖼️ My Pictures", back: () => showFree() });
  screenEl.className = "gallery";
  if (!PROGRESS.pictures.length) {
    screenEl.append(h("div", { class: "empty" }, "🖼️"));
    say("No pictures yet. Draw one in Free Draw and press save!");
    return;
  }
  const grid = h("div", { class: "pics" });
  const level = T.prepare(T.FREE, { id: "free", solution: "F", intro: "", learn: "" });
  level.target = null; level.targetSegs = [];
  for (const p of PROGRESS.pictures) {
    let prog;
    try { prog = T.parse(p.prog); } catch { continue; }
    const b = makeBoard(level, { free: true });
    const run = T.simulate(level, prog, { ignoreTarget: true });
    b.fit(run.segments, run.actions.map((a) => ({ x: a.x, y: a.y })));
    b.drawAll(run);
    grid.append(h("button", { class: "pic", onclick: () => showFree(prog) }, b.el,
      h("span", { class: "x", "aria-label": "Throw away", onclick: (e) => {
        e.stopPropagation();
        if (!e.currentTarget.classList.contains("sure")) { e.currentTarget.classList.add("sure"); say("Tap the bin again to throw it away."); return; }
        PROGRESS.pictures = PROGRESS.pictures.filter((q) => q !== p);
        saveProgress();
        showGallery();
      } }, "🗑️")));
  }
  screenEl.append(grid);
  say("Your pictures! Tap one to open it again.");
}

function confetti() {
  const box = h("div", { class: "confetti" });
  const cols = Object.values(COLOUR_HEX);
  for (let i = 0; i < 70; i++) {
    box.append(h("i", { style: `left:${Math.random() * 100}%;background:${pick(cols)};animation-delay:${Math.random() * 0.6}s;animation-duration:${1.6 + Math.random() * 1.4}s;transform:rotate(${Math.random() * 360}deg)` }));
  }
  document.body.append(box);
  setTimeout(() => box.remove(), 3500);
}

// ------------------------------------------------------------------- start
(async function start() {
  try {
    const r = await fetch("config.json", { cache: "no-store" });
    if (r.ok) CONFIG = Object.assign(CONFIG, await r.json());
  } catch {}
  await loadProgress();
  const q = new URLSearchParams(location.search);
  const startAt = q.get("start");
  if (startAt === "free") showFree();
  else if (startAt && LEVELS.some((l) => l.id === startAt)) showLevel(startAt);
  else if (startAt && T.WORLDS.some((w) => w.id === startAt)) showWorld(startAt);
  else showHome(true);
  window.__turtle.ready = true;
  window.__turtle.show = { home: showHome, world: showWorld, level: showLevel, free: showFree, gallery: showGallery };
})();
