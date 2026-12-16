// Letters & Sounds for a young child who is starting to read:
//   ✏️ Write   trace each letter with the tablet pen while hearing its sound
//   👂 Sounds  hear a sound and find its letter; what does 🐍 start with?
//   🧩 Build   make a word from letter tiles (s-a-t, sat!)
//   📖 Read    sound out a word and find its picture; spot tricky words
//
// Everything with a right answer is decided by this code and data.js: which
// letter, how it's written, which word, whether she got it. No language
// model is involved. The server only speaks: sentences through the tutor's
// Kokoro voice, and letter sounds cut from slow words (or a grown-up's
// recording, from the grown-ups page).
"use strict";

const { LETTERS, HOW_TO_WRITE, SOUNDS, SETS, WORDS, TRICKY } = window.PHONICS;
const SOUND = Object.fromEntries(SOUNDS.map((s) => [s.id, s]));
const wordSet = (w) => Math.max(...w.sounds.map((id) => SOUND[id].set));

// ------------------------------------------------------------------ setup
const $ = (sel, el = document) => el.querySelector(sel);
const screenEl = $("#screen");
const titleEl = $("#title");
const starsEl = $("#stars");
const SVGNS = "http://www.w3.org/2000/svg";
window.__letters = {}; // hooks for the browser test

let CONFIG = { startSet: 1, recorded: [] };
let cleanup = [];
let screenToken = 0;
const alive = (tok) => tok === screenToken;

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
function s(tag, attrs = {}) {
  const el = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  return el;
}
const pick = (arr) => arr[Math.floor(Math.random() * arr.length)];
const shuffle = (arr) => {
  const a = arr.slice();
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a;
};
const later = (fn, ms) => { const t = setTimeout(fn, ms); cleanup.push(() => clearTimeout(t)); return t; };
const wait = (ms) => new Promise((r) => later(r, ms));

// ----------------------------------------------------------------- speech
// say(): a sentence in the tutor's voice. sound(): one letter sound.
// speak([...]): a mix, in order, e.g. ["Listen.", {sound: "s"}, "like sun."]
const audioCache = new Map();
let current = null;
let lastSaid = null;
let speechSerial = 0;
let soundVersion = Date.now(); // bumped when a grown-up records a sound

function fetchAudio(url) {
  if (!audioCache.has(url)) {
    const p = fetch(url)
      .then((r) => (r.ok ? r.blob() : Promise.reject(new Error(r.status))))
      .then((b) => URL.createObjectURL(b));
    p.catch(() => audioCache.delete(url));
    audioCache.set(url, p);
  }
  return audioCache.get(url);
}
const sentenceUrl = (text) => "speak?text=" + encodeURIComponent(text);
const soundUrl = (id) => `sound/${id}?v=${soundVersion}`;
const prefetch = (parts) => {
  for (const p of [].concat(parts)) {
    if (typeof p === "string") fetchAudio(sentenceUrl(p)).catch(() => {});
    else if (p && p.sound) fetchAudio(soundUrl(p.sound)).catch(() => {});
  }
};

function hush() {
  speechSerial++;
  if (current) { current.pause(); current = null; }
  if (window.speechSynthesis) speechSynthesis.cancel();
}

function playUrl(url, serial, fallbackText) {
  return fetchAudio(url).then(
    (src) => new Promise((resolve) => {
      if (serial !== speechSerial) return resolve();
      const a = new Audio(src);
      current = a;
      a.onended = a.onerror = () => resolve();
      a.play().catch(() => resolve());
    }),
    () => new Promise((resolve) => {
      // The server can't speak: the browser's own voice, for sentences only
      // (it would say a letter's name, not its sound).
      if (serial !== speechSerial || !fallbackText || !window.speechSynthesis) return resolve();
      const u = new SpeechSynthesisUtterance(fallbackText);
      u.rate = 0.9;
      u.onend = u.onerror = () => resolve();
      speechSynthesis.speak(u);
    })
  );
}

async function speak(parts, remember = true) {
  parts = [].concat(parts).filter(Boolean);
  if (remember) lastSaid = parts;
  hush();
  const serial = speechSerial;
  prefetch(parts);
  for (const p of parts) {
    if (serial !== speechSerial) return;
    if (typeof p === "string") await playUrl(sentenceUrl(p), serial, p);
    else if (p.sound) await playUrl(soundUrl(p.sound), serial, null);
    else if (p.pause) await new Promise((r) => setTimeout(r, p.pause));
  }
}
const say = (text, remember) => speak([text], remember);
const sound = (id, remember = false) => speak([{ sound: id }], remember);
// "s ... a ... t": the sounds of a word, one after another.
const soundTalk = (ids, gap = 250) => ids.flatMap((id, i) => (i ? [{ pause: gap }, { sound: id }] : [{ sound: id }]));
$("#again").addEventListener("click", () => lastSaid && speak(lastSaid));

// A little "ding" for a right answer, made here (no audio file needed).
let actx = null;
function chime(good = true) {
  try {
    actx = actx || new AudioContext();
    const notes = good ? [660, 880] : [330];
    notes.forEach((f, i) => {
      const o = actx.createOscillator();
      const g = actx.createGain();
      o.frequency.value = f;
      o.type = "sine";
      const t = actx.currentTime + i * 0.12;
      g.gain.setValueAtTime(0.0001, t);
      g.gain.exponentialRampToValueAtTime(0.18, t + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, t + 0.35);
      o.connect(g).connect(actx.destination);
      o.start(t);
      o.stop(t + 0.4);
    });
  } catch (e) { /* no sound is fine */ }
}

const PRAISE = ["Well done!", "Brilliant!", "Yes!", "Super!", "Great job!", "You did it!", "Fantastic!"];
const praise = () => pick(PRAISE);

// --------------------------------------------------------------- progress
// Kept on llama (/progress), so it follows her from browser to browser,
// with a copy in this browser in case the box is away.
let PROG = { sounds: {}, words: {}, days: {}, knownSets: 0 };
let saveTimer = null;

function soundProg(id) {
  return (PROG.sounds[id] = PROG.sounds[id] || { stars: 0, writes: 0, right: 0, wrong: 0 });
}
function today() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}
function logDay(kind, n = 1) {
  const d = (PROG.days[today()] = PROG.days[today()] || {});
  d[kind] = (d[kind] || 0) + n;
}
function save() {
  try { localStorage.setItem("letters-progress", JSON.stringify(PROG)); } catch (e) { /* private mode */ }
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => {
    fetch("progress", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(PROG) })
      .catch(() => {});
  }, 800);
}
async function loadProgress() {
  let local = null;
  try { local = JSON.parse(localStorage.getItem("letters-progress") || "null"); } catch (e) { /* ignore */ }
  let remote = null;
  try {
    const r = await fetch("progress");
    if (r.ok) remote = await r.json();
  } catch (e) { /* offline */ }
  const best = [remote, local].filter((p) => p && p.sounds).sort((a, b) => (b.updated || 0) - (a.updated || 0))[0];
  if (best) PROG = Object.assign({ sounds: {}, words: {}, days: {}, knownSets: 0 }, best);
}
function touch() { PROG.updated = Date.now(); save(); showStars(); }

function totalStars() {
  return Object.values(PROG.sounds).reduce((a, p) => a + (p.stars || 0), 0) + (PROG.gameStars || 0);
}
function showStars() { const n = totalStars(); starsEl.textContent = n ? `⭐ ${n}` : ""; }

// Sounds she has met: written on the Write page, or in a set the grown-ups
// say she knows already (or the starting set from settings).
function met(id) {
  const p = PROG.sounds[id];
  return (p && p.stars > 0) || SOUND[id].set <= Math.max(PROG.knownSets || 0, CONFIG.startSet || 1);
}
function learningSet() {
  let set = Math.max(PROG.knownSets || 0, CONFIG.startSet || 1);
  for (const x of SOUNDS) if (met(x.id)) set = Math.max(set, x.set);
  return set;
}
// Sounds for games: everything met, never fewer than the first two sets.
function gameSounds() {
  const set = Math.max(2, learningSet());
  return SOUNDS.filter((x) => x.set <= set && (met(x.id) || x.set <= 2));
}
function gameWords() {
  const ok = new Set(gameSounds().map((x) => x.id));
  let words = WORDS.filter((w) => w.sounds.every((id) => ok.has(id)));
  if (words.length < 6) words = WORDS.filter((w) => wordSet(w) <= Math.max(3, learningSet()));
  return words;
}
// Pick, favouring things she found hard or hasn't seen much.
function weighted(items, weightOf) {
  const ws = items.map(weightOf);
  let r = Math.random() * ws.reduce((a, b) => a + b, 0);
  for (let i = 0; i < items.length; i++) if ((r -= ws[i]) <= 0) return items[i];
  return items[items.length - 1];
}
const soundWeight = (x) => { const p = PROG.sounds[x.id] || {}; return 1 + 2 * (p.wrong || 0) / (1 + (p.right || 0)) + (x.set === learningSet() ? 1 : 0); };
const wordWeight = (w) => { const p = PROG.words[w.word] || {}; return 1 + 2 * (p.wrong || 0) / (1 + (p.right || 0)) + ((p.right || 0) === 0 ? 1 : 0); };

// The next letter to write: the first in teaching order without a star.
function nextToWrite() {
  return SOUNDS.find((x) => !(PROG.sounds[x.id] && PROG.sounds[x.id].stars >= 3)) || SOUNDS[0];
}

// --------------------------------------------------------------- screens
function go(fn, ...args) {
  screenToken++;
  hush();
  cleanup.forEach((f) => f());
  cleanup = [];
  screenEl.replaceChildren();
  screenEl.className = "";
  window.scrollTo(0, 0);
  return fn(screenToken, ...args);
}
$("#home").addEventListener("click", () => go(home));

function confetti() {
  const box = h("div", { class: "confetti" });
  for (let i = 0; i < 26; i++) {
    box.append(h("span", { style: `left:${Math.random() * 100}%;animation-delay:${Math.random() * 0.6}s;font-size:${36 + Math.random() * 40}px` },
      pick(["⭐", "🌟", "✨", "🎉", "💖", "🎈"])));
  }
  document.body.append(box);
  setTimeout(() => box.remove(), 3200); // not cancelled by leaving the screen
}

// A letter as a big word piece: "s", or "sh" for two letters, one sound.
function graphemeEl(id, cls = "") {
  return h("span", { class: "gph " + cls }, SOUND[id].g);
}
// The key word with its sound's letters coloured: sun, du(ck), r(ai)n.
function keyWordEl(x) {
  const w = x.key;
  const i = x.end ? w.length - x.g.length : x.mid ? w.indexOf(x.g) : 0;
  return h("span", { class: "keyword" }, w.slice(0, i), h("b", {}, w.slice(i, i + x.g.length)), w.slice(i + x.g.length));
}
const where = (x) => (x.end ? "at the end of" : x.mid ? "in the middle of" : "at the start of");

// ------------------------------------------------------------------ home
function home(tok) {
  titleEl.textContent = "Letters & Sounds";
  const next = nextToWrite();
  const tile = (emoji, label, colour, fn) =>
    h("button", { class: "tile", style: `--c:${colour}`, onclick: fn }, h("div", { class: "emoji" }, emoji), label);
  screenEl.append(
    h("div", { class: "tiles" },
      tile("✏️", "Write", "var(--pink)", () => go(writeMenu)),
      tile("👂", "Sounds", "var(--blue)", () => go(soundGame)),
      tile("🧩", "Build", "var(--mint)", () => go(buildGame)),
      tile("📖", "Read", "var(--yellow)", () => go(readGame))),
    h("button", { class: "pill next-letter", onclick: () => go(writeLetter, next.id) },
      "Next letter: ", h("span", { class: "gph" }, next.g)),
    h("button", { class: "lock", id: "lock", "aria-label": "Grown-ups" }, "🔒"));
  grownupLock($("#lock"));
  later(() => alive(tok) && say("What shall we do? Write letters, play with sounds, build words, or read words?"), 300);
}

// ------------------------------------------------------------ ✏️ write
function writeMenu(tok) {
  titleEl.textContent = "✏️ Write";
  const next = nextToWrite();
  const sets = h("div", { class: "sets" });
  for (const [set, list] of Object.entries(SETS)) {
    sets.append(h("div", { class: "set" },
      list.split(" ").map((id) => {
        const p = PROG.sounds[id] || {};
        return h("button", { class: "letterbtn" + (id === next.id ? " glow" : "") + (p.stars ? " done" : ""), onclick: () => go(writeLetter, id) },
          h("span", { class: "gph" }, SOUND[id].g),
          h("small", {}, "⭐".repeat(Math.min(3, p.stars || 0)) || "·"));
      })));
  }
  screenEl.append(sets);
  later(() => alive(tok) && say(`Pick a letter to write. The shiny one is next.`), 300);
}

// The writing pad: the four lines, and the letters of a sound side by side.
const GAP = 16;
function makePad(id) {
  const chars = SOUND[id].g.split("");
  let x = 0;
  const letters = chars.map((ch) => {
    const l = { ch, x, ...LETTERS[ch] };
    x += l.w + GAP;
    return l;
  });
  const width = x - GAP;
  const pad = 22;
  const vb = [-pad, -14, width + 2 * pad, 178];
  const svg = s("svg", { class: "pad", viewBox: vb.join(" ") });
  const lines = s("g", { class: "lines" });
  for (const [y, cls] of [[0, "top"], [50, "mid"], [100, "base"], [150, "tail"]]) {
    lines.append(s("line", { x1: vb[0], x2: vb[0] + vb[2], y1: y, y2: y, class: cls }));
  }
  svg.append(lines);
  const guide = s("g", { class: "guide" });
  const marks = s("g", { class: "marks" });
  const ink = s("g", { class: "ink" });
  svg.append(guide, ink, marks);
  return { svg, letters, guide, marks, ink, width };
}
const pathD = (pts, dx) => pts.map(([x, y], i) => `${i ? "L" : "M"}${(x + dx).toFixed(1)} ${(y).toFixed(1)}`).join(" ");

// Arrowheads along a stroke, showing which way to go.
function arrows(pts, dx, every = 38) {
  const g = s("g", { class: "arrows" });
  let acc = every * 0.55;
  for (let i = 1; i < pts.length; i++) {
    const [x0, y0] = pts[i - 1];
    const [x1, y1] = pts[i];
    const d = Math.hypot(x1 - x0, y1 - y0);
    acc += d;
    if (acc >= every && i < pts.length - 1) {
      acc = 0;
      const a = (Math.atan2(y1 - y0, x1 - x0) * 180) / Math.PI;
      g.append(s("path", { d: "M-5 -5 L4 0 L-5 5", transform: `translate(${x1 + dx} ${y1}) rotate(${a})` }));
    }
  }
  return g;
}

// Draw the guide for one stroke: grey path, arrows, green start, star end.
function showGuide(pad, letter, stroke, level) {
  pad.guide.replaceChildren();
  pad.marks.replaceChildren();
  // Strokes already written stay; the rest of the letter is shown faintly.
  for (const l of pad.letters) for (const st of l.strokes) {
    if (st.length === 1) pad.guide.append(s("circle", { cx: st[0][0] + l.x, cy: st[0][1], r: 4.5, class: "faint dot" }));
    else if (level < 3) pad.guide.append(s("path", { d: pathD(st, l.x), class: level === 1 ? "track" : "faint" }));
  }
  const dx = letter.x;
  if (stroke.length > 1) {
    if (level < 3) pad.guide.append(s("path", { d: pathD(stroke, dx), class: level === 1 ? "track now" : "faint now" }));
    if (level === 1) pad.guide.append(arrows(stroke, dx));
    const [ex, ey] = stroke[stroke.length - 1];
    pad.marks.append(s("text", { x: ex + dx, y: ey, class: "endstar" }, ));
    pad.marks.lastChild.textContent = "⭐";
  }
  const [sx, sy] = stroke[0];
  pad.marks.append(s("circle", { cx: sx + dx, cy: sy, r: stroke.length === 1 ? 7 : 8, class: "start" }));
}

// Animate a pencil along strokes (the "watch me" part).
function animateStrokes(pad, list, tok, msPerUnit = 9) {
  return new Promise((resolve) => {
    const demo = s("g", { class: "demo" });
    pad.ink.append(demo);
    let i = 0;
    const nextStroke = () => {
      if (!alive(tok)) return resolve();
      if (i >= list.length) { later(() => { demo.remove(); resolve(); }, 500); return; }
      const { stroke, dx } = list[i++];
      if (stroke.length === 1) {
        demo.append(s("circle", { cx: stroke[0][0] + dx, cy: stroke[0][1], r: 5, class: "demo-dot" }));
        later(nextStroke, 400);
        return;
      }
      const path = s("path", { d: pathD(stroke, dx), class: "demo-line" });
      demo.append(path);
      const len = path.getTotalLength ? path.getTotalLength() : 200;
      path.style.strokeDasharray = `${len}`;
      path.style.strokeDashoffset = `${len}`;
      const pen = s("text", { class: "pencil" });
      pen.textContent = "✏️";
      demo.append(pen);
      const dur = Math.max(700, len * msPerUnit);
      const t0 = performance.now();
      const step = (now) => {
        if (!alive(tok)) return resolve();
        const t = Math.min(1, (now - t0) / dur);
        path.style.strokeDashoffset = `${len * (1 - t)}`;
        const p = path.getPointAtLength(len * t);
        pen.setAttribute("x", p.x);
        pen.setAttribute("y", p.y);
        if (t < 1) requestAnimationFrame(step);
        else { pen.remove(); later(nextStroke, 250); }
      };
      requestAnimationFrame(step);
    };
    nextStroke();
  });
}

// Her pen on the pad. Resolves with the stroke in letter units (of `letter`).
function captureStroke(pad, letter, tok) {
  return new Promise((resolve) => {
    const svg = pad.svg;
    let pts = null;
    let path = null;
    let segs = null;
    const toLocal = (e) => {
      const m = svg.getScreenCTM().inverse();
      const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(m);
      return [p.x - letter.x, p.y];
    };
    const width = (e) => (e.pointerType === "pen" && e.pressure > 0 ? 3.5 + e.pressure * 6 : 6);
    const down = (e) => {
      if (!alive(tok) || (e.pointerType === "mouse" && e.button !== 0)) return;
      e.preventDefault();
      svg.setPointerCapture(e.pointerId);
      pts = [toLocal(e)];
      segs = s("g", { class: "her" });
      pad.ink.append(segs);
      path = { last: pts[0] };
      segs.append(s("circle", { cx: pts[0][0] + letter.x, cy: pts[0][1], r: width(e) / 2 }));
    };
    const move = (e) => {
      if (!pts) return;
      const evs = e.getCoalescedEvents ? e.getCoalescedEvents() : [e];
      for (const ev of evs.length ? evs : [e]) {
        const p = toLocal(ev);
        const [lx, ly] = path.last;
        if (Math.hypot(p[0] - lx, p[1] - ly) < 0.8) continue;
        segs.append(s("line", { x1: lx + letter.x, y1: ly, x2: p[0] + letter.x, y2: p[1], "stroke-width": width(ev) }));
        pts.push(p);
        path.last = p;
      }
    };
    const up = () => {
      if (!pts) return;
      const done = pts;
      const g = segs;
      pts = null;
      svg.removeEventListener("pointerdown", down);
      svg.removeEventListener("pointermove", move);
      svg.removeEventListener("pointerup", up);
      svg.removeEventListener("pointercancel", up);
      resolve({ pts: done, el: g });
    };
    svg.addEventListener("pointerdown", down);
    svg.addEventListener("pointermove", move);
    svg.addEventListener("pointerup", up);
    svg.addEventListener("pointercancel", up);
    cleanup.push(() => { svg.removeEventListener("pointerdown", down); svg.removeEventListener("pointermove", move); });
  });
}

const HINTS = {
  start: "Start at the green dot.",
  backwards: "Nearly! Try going the other way. Follow the arrows.",
  short: "Keep going, all the way to the star.",
  wobbly: "Try to stay on the grey line.",
  end: "Stop when you get to the star.",
  dot: "Put the dot on the green spot.",
};

async function writeLetter(tok, id) {
  const x = SOUND[id];
  titleEl.replaceChildren("✏️ ", h("span", { class: "gph" }, x.g));
  const pad = makePad(id);
  const msg = h("div", { class: "feedback" });
  const roundStars = h("div", { class: "roundstars" }, "☆☆☆");
  const card = h("div", { class: "keycard" },
    h("div", { class: "big-emoji" }, x.pic),
    keyWordEl(x),
    h("button", { class: "pill", style: "--c:var(--blue)", onclick: () => speak([{ sound: id }, `${where(x)} ${x.key}.`]) }, "🔈 ", h("span", { class: "gph" }, x.g)),
    roundStars);
  const watch = h("button", { class: "pill ghost", style: "--c:var(--pink)" }, "👀 Watch again");
  screenEl.append(h("div", { class: "stage" }, card, h("div", { class: "col padcol" }, pad.svg, msg, watch)));
  window.__letters.pad = pad;
  window.__letters.state = "intro";

  const allStrokes = () => pad.letters.flatMap((l) => l.strokes.map((stroke) => ({ stroke, dx: l.x })));
  const demo = async () => {
    window.__letters.state = "demo";
    pad.guide.replaceChildren();
    pad.marks.replaceChildren();
    for (const l of pad.letters) for (const st of l.strokes) {
      if (st.length > 1) pad.guide.append(s("path", { d: pathD(st, l.x), class: "faint" }));
    }
    const tellHow = x.g.length > 1
      ? [`Two letters that make one sound.`, ...pad.letters.map((l) => HOW_TO_WRITE[l.ch])]
      : [HOW_TO_WRITE[x.g]];
    const talk = speak(tellHow);
    await animateStrokes(pad, allStrokes(), tok);
    await talk;
  };
  let demoRunning = null;
  watch.addEventListener("click", async () => {
    if (demoRunning) return;
    demoRunning = demo();
    await demoRunning;
    demoRunning = null;
  });

  const intro = ["Listen.", { sound: id }, `${x.g.length > 1 ? "These letters say" : "This letter says"}`, { sound: id }, `${where(x)} ${x.key}.`, "Watch me write it."];
  prefetch([...intro, ...Object.values(HINTS)]);
  await speak(intro);
  if (!alive(tok)) return;
  demoRunning = demo();
  await demoRunning;
  demoRunning = null;
  if (!alive(tok)) return;

  const LEVELS = [
    { level: 1, say: "Your turn! Start at the green dot, and follow the arrows.", tol: 15 },
    { level: 2, say: "Again! This time the line is fainter.", tol: 15 },
    { level: 3, say: "Now on your own. Start at the green dot.", tol: 18 },
  ];
  const prog = soundProg(id);
  let got = 0;
  for (const L of LEVELS) {
    pad.ink.replaceChildren();
    msg.textContent = "";
    msg.className = "feedback";
    say(L.say);
    for (const letter of pad.letters) {
      for (const stroke of letter.strokes) {
        let tries = 0;
        for (;;) {
          while (demoRunning) await demoRunning;
          if (!alive(tok)) return;
          showGuide(pad, letter, stroke, L.level);
          window.__letters.state = "waiting";
          window.__letters.expect = { stroke, dx: letter.x, ch: letter.ch };
          const { pts, el } = await captureStroke(pad, letter, tok);
          if (!alive(tok)) return;
          if (demoRunning) { el.remove(); continue; }
          // A tap on a line letter is not an attempt; ignore it quietly.
          if (stroke.length > 1 && pts.length < 3) { el.remove(); continue; }
          const r = TRACE.check(stroke, pts, L.tol);
          window.__letters.last = r;
          if (r.ok) {
            el.classList.add("good");
            msg.textContent = "";
            chime(true);
            break;
          }
          tries++;
          el.classList.add("bad");
          later(() => el.remove(), 700);
          msg.textContent = HINTS[r.reason];
          msg.className = "feedback try";
          if (tries === 3 && stroke.length > 1) {
            await speak([HINTS[r.reason], "Watch."]);
            await animateStrokes(pad, [{ stroke, dx: letter.x }], tok, 12);
          } else if (tries >= 5) {
            // Five goes is plenty: count it and move on, kindly.
            const ok = s("path", { d: pathD(stroke, letter.x), class: "her good shown" });
            pad.ink.append(ok);
            say("Good trying! Let's keep going.");
            await wait(900);
            break;
          } else {
            say(HINTS[r.reason]);
          }
        }
      }
    }
    if (!alive(tok)) return;
    got++;
    roundStars.textContent = "⭐".repeat(got) + "☆".repeat(3 - got);
    prog.writes = (prog.writes || 0) + 1;
    if (got > (prog.stars || 0)) prog.stars = got;
    logDay("letters");
    touch();
    pad.guide.replaceChildren();
    pad.marks.replaceChildren();
    msg.textContent = praise();
    msg.className = "feedback good";
    await speak([praise(), { sound: id }]);
    await wait(500);
  }
  if (!alive(tok)) return;
  window.__letters.state = "done";
  confetti();
  const nxt = SOUNDS[(SOUNDS.indexOf(x) + 1) % SOUNDS.length];
  screenEl.append(h("div", { class: "row endrow" },
    h("button", { class: "pill", style: "--c:var(--mint)", onclick: () => go(writeLetter, id) }, "🔁 Again"),
    h("button", { class: "pill", style: "--c:var(--pink)", onclick: () => go(writeLetter, nxt.id) }, "Next: ", h("span", { class: "gph" }, nxt.g)),
    h("button", { class: "pill ghost", style: "--c:var(--blue)", onclick: () => go(home) }, "🏠 Home")));
  say(`You wrote it three times! Three stars!`);
}

// ------------------------------------------------------------ games
// A game is a few questions in a row; each right answer at the first go
// earns part of a star.
async function playRounds(tok, name, count, ask) {
  let firstGo = 0;
  const dots = h("div", { class: "dots" }, Array.from({ length: count }, () => h("span", {}, "○")));
  for (let i = 0; i < count; i++) {
    if (!alive(tok)) return;
    screenEl.replaceChildren(dots);
    const clean = await ask(tok, i);
    if (!alive(tok)) return;
    if (clean) firstGo++;
    dots.children[i].textContent = clean ? "⭐" : "●";
    await wait(900);
  }
  if (!alive(tok)) return;
  const earned = firstGo >= count - 1 ? 2 : 1;
  PROG.gameStars = (PROG.gameStars || 0) + earned;
  touch();
  confetti();
  screenEl.replaceChildren(
    dots,
    h("div", { class: "prompt" }, `${praise()} ${"⭐".repeat(earned)}`),
    h("div", { class: "row" },
      h("button", { class: "pill", style: "--c:var(--mint)", onclick: () => go(name) }, "🔁 Play again"),
      h("button", { class: "pill ghost", style: "--c:var(--blue)", onclick: () => go(home) }, "🏠 Home")));
  say(`${praise()} You got ${earned === 2 ? "two stars" : "a star"}!`);
}

// Big buttons; resolves when the right one is pressed. Returns whether it
// was right first time. onWrong(choice) can say something helpful.
function choose(container, choices, isRight, render, onWrong, onRight) {
  return new Promise((resolve) => {
    let wrongs = 0;
    const btns = choices.map((c) => {
      const b = h("button", { class: "choice" }, render(c));
      b.addEventListener("click", async () => {
        if (b.classList.contains("wrong") || container.dataset.done) return;
        if (isRight(c)) {
          container.dataset.done = "1";
          b.classList.add("right");
          chime(true);
          await onRight(c, wrongs === 0);
          resolve(wrongs === 0);
        } else {
          wrongs++;
          b.classList.add("wrong");
          chime(false);
          onWrong(c, wrongs);
        }
      });
      return b;
    });
    container.append(...btns);
  });
}

function recordSound(id, right) {
  const p = soundProg(id);
  if (right) p.right = (p.right || 0) + 1;
  else p.wrong = (p.wrong || 0) + 1;
}
function recordWord(word, right) {
  const p = (PROG.words[word] = PROG.words[word] || { right: 0, wrong: 0 });
  if (right) p.right++;
  else p.wrong++;
}

// ------------------------------------------------------------ 👂 sounds
function soundGame(tok) {
  titleEl.textContent = "👂 Sounds";
  const pool = gameSounds();
  const firstSounds = pool.filter((x) => !x.end && !x.mid);
  const used = new Set();
  return playRounds(tok, soundGame, 6, async (tok2, i) => {
    // Sounds that are spelled differently but say the same (c, k, ck; s, ss)
    // never appear together as choices.
    const same = (a, b) => soundTwin(a.id) === soundTwin(b.id);
    let target;
    let tries = 0;
    do { target = weighted(pool, soundWeight); } while (used.has(target.id) && ++tries < 20);
    used.add(target.id);
    const others = shuffle(pool.filter((x) => !same(x, target))).filter((x, k, arr) => arr.findIndex((y) => same(x, y)) === k);
    const choices = shuffle([target, ...others.slice(0, pool.length > 8 ? 3 : 2)]);
    const box = h("div", { class: "row" });

    // Odd rounds: a picture, "what sound does it start with?"
    const pictureRound = i % 2 === 1 && firstSounds.some((x) => x.id === target.id);
    let ask;
    if (pictureRound) {
      // A word starting with the sound: its key word, or any game word.
      const words = [{ word: target.key, pic: target.pic }, ...WORDS.filter((w) => w.sounds[0] === target.id && wordSet(w) <= learningSet())];
      const w = pick(words);
      ask = [`What sound does ${w.word} start with?`];
      screenEl.append(h("div", { class: "stage column" },
        h("button", { class: "big-emoji pic", onclick: () => say(w.word) }, w.pic),
        h("div", { class: "prompt" }, "What sound does it start with?"),
        box));
    } else {
      ask = ["Which letter says", { sound: target.id }, "?"];
      screenEl.append(h("div", { class: "stage column" },
        h("button", { class: "round huge", onclick: () => sound(target.id) }, "🔈"),
        h("div", { class: "prompt" }, "Which letter makes this sound?"),
        box));
    }
    speak(ask);
    return choose(box, choices, (c) => same(c, target), (c) => graphemeEl(c.id, "inchoice"),
      (c, n) => {
        recordSound(target.id, false);
        speak([`That one says`, { sound: c.id }, n >= 2 ? "Listen again." : "Try again.", ...(pictureRound ? [] : [{ sound: target.id }])]);
        if (n >= 2) for (const b of box.children) if (same(choices[[...box.children].indexOf(b)], target)) b.classList.add("hint");
      },
      async (c, first) => {
        if (first) recordSound(target.id, true);
        logDay("sounds");
        await speak([praise(), { sound: target.id }, `${where(target)} ${target.key}.`]);
      });
  });
}
function soundTwin(id) {
  return { k: "c", ck: "c", ss: "s", ff: "f", ll: "l", zz: "z" }[id] || id;
}

// ------------------------------------------------------------ 🧩 build
function buildGame(tok) {
  titleEl.textContent = "🧩 Build";
  const words = gameWords();
  const pool = gameSounds();
  const used = new Set();
  return playRounds(tok, buildGame, 5, async (tok2) => {
    let w;
    let tries = 0;
    do { w = weighted(words, wordWeight); } while (used.has(w.word) && ++tries < 30);
    used.add(w.word);
    const extra = shuffle(pool.filter((x) => !w.sounds.some((id) => soundTwin(id) === soundTwin(x.id)))).slice(0, w.sounds.length > 3 ? 2 : 3);
    const tiles = shuffle([...w.sounds.map((id) => SOUND[id]), ...extra]);
    const slots = w.sounds.map((id) => h("div", { class: "slot" + (SOUND[id].g.length > 1 ? " wide" : "") }));
    const tileRow = h("div", { class: "row tiles-row" });
    const msg = h("div", { class: "feedback" });
    screenEl.append(h("div", { class: "stage column" },
      h("button", { class: "big-emoji pic", onclick: () => say(w.word) }, w.pic),
      h("div", { class: "row slots" }, slots),
      tileRow, msg,
      h("button", { class: "pill ghost", style: "--c:var(--blue)", onclick: () => speak(soundTalk(w.sounds, 400)) }, "👂 Sound it out")));
    window.__letters.word = w;
    await speak([`Let's build ${w.word}.`, `${w.word}.`]);
    if (!alive(tok)) return false;
    return new Promise((resolve) => {
      let at = 0;
      let mistakes = 0;
      let missesHere = 0;
      tiles.forEach((t) => {
        const b = h("button", { class: "tile-letter" }, graphemeEl(t.id));
        b.addEventListener("click", async () => {
          if (at >= w.sounds.length || b.disabled) return;
          const want = w.sounds[at];
          if (t.id === want) {
            b.disabled = true;
            b.classList.add("used");
            slots[at].replaceChildren(graphemeEl(t.id));
            slots[at].classList.add("filled");
            at++;
            missesHere = 0;
            for (const x of tileRow.children) x.classList.remove("hint");
            sound(t.id);
            if (at === w.sounds.length) {
              chime(true);
              recordWord(w.word, mistakes === 0);
              logDay("words");
              msg.textContent = `${w.word}!`;
              msg.className = "feedback good";
              await speak([...soundTalk(w.sounds), { pause: 150 }, `${w.word}!`, praise()]);
              resolve(mistakes === 0);
            }
          } else {
            mistakes++;
            missesHere++;
            b.classList.add("shake");
            later(() => b.classList.remove("shake"), 500);
            // Say which sound we need next, by sounding out the word so far.
            const sofar = w.sounds.slice(0, at + 1);
            await speak([`That says`, { sound: t.id }, `. We need`, ...soundTalk(sofar.slice(-1)), `. ${w.word}.`]);
            if (missesHere >= 2) {
              for (const x of tileRow.children) {
                if (x.textContent === SOUND[want].g && !x.disabled) { x.classList.add("hint"); break; }
              }
            }
          }
        });
        tileRow.append(b);
      });
    });
  });
}

// ------------------------------------------------------------ 📖 read
function readGame(tok) {
  titleEl.textContent = "📖 Read";
  const words = gameWords();
  const tricky = TRICKY.filter((t) => t.set <= Math.max(2, learningSet()));
  const used = new Set();
  return playRounds(tok, readGame, 6, async (tok2, i) => {
    // Every third question: hear a word, find it written (tricky words too).
    if (i % 3 === 2 && tricky.length >= 1) return findWord(tok, words, tricky, used);
    let w;
    let tries = 0;
    do { w = weighted(words, wordWeight); } while (used.has(w.word) && ++tries < 30);
    used.add(w.word);
    const others = shuffle(words.filter((o) => o.pic !== w.pic && o.word !== w.word)).slice(0, 2);
    const choices = shuffle([w, ...others]);

    // The word, with a sound button under each sound: a dot under one
    // letter, a line under two or three letters that make one sound.
    const wordEl = h("div", { class: "readword" }, w.sounds.map((id) =>
      h("button", { class: "sbtn", onclick: () => sound(id) },
        h("span", { class: "gph" }, SOUND[id].g),
        h("span", { class: SOUND[id].g.length > 1 ? "bar" : "dotmark" }))));
    const box = h("div", { class: "row" });
    const sayAll = async () => {
      const btns = [...wordEl.children];
      for (let k = 0; k < w.sounds.length; k++) {
        if (!alive(tok)) return;
        btns.forEach((b, j) => b.classList.toggle("lit", j === k));
        await sound(w.sounds[k]);
        await wait(200);
      }
      btns.forEach((b) => b.classList.remove("lit"));
    };
    screenEl.append(h("div", { class: "stage column" },
      wordEl,
      h("button", { class: "pill ghost", style: "--c:var(--yellow)", onclick: sayAll }, "👂 Sound it out"),
      h("div", { class: "prompt small" }, "Which picture is it?"),
      box));
    window.__letters.word = w;
    await say("Sound out the word. Then find its picture.");
    if (!alive(tok)) return false;
    return choose(box, choices, (c) => c.word === w.word, (c) => h("span", { class: "pic-choice" }, c.pic),
      (c) => { recordWord(w.word, false); say(`That's ${c.word}. Try sounding it out again.`); },
      async (c, first) => {
        if (first) recordWord(w.word, true);
        logDay("words");
        await sayAll();
        await speak([`${w.word}!`, praise()]);
      });
  });
}

async function findWord(tok, words, tricky, used) {
  const isTricky = Math.random() < 0.5;
  const pool = isTricky ? tricky : words;
  let target;
  let tries = 0;
  do { target = pick(pool); } while (used.has(target.word) && ++tries < 30);
  used.add(target.word);
  // Choices look alike where possible: same first letter or same length.
  const all = [...tricky, ...words].filter((o) => o.word.toLowerCase() !== target.word.toLowerCase());
  const alike = all.filter((o) => o.word[0] === target.word[0] || o.word.length === target.word.length);
  const others = shuffle(alike.length >= 2 ? alike : all).slice(0, 2);
  const choices = shuffle([target, ...others]);
  const box = h("div", { class: "row" });
  screenEl.append(h("div", { class: "stage column" },
    h("button", { class: "round huge", onclick: () => say(target.word) }, "🔈"),
    h("div", { class: "prompt" }, "Find the word you hear."),
    box));
  window.__letters.word = target;
  const intro = isTricky ? [`This one is a tricky word. We can't sound it all out, we just know it.`, `Find the word: ${target.word}.`] : [`Find the word: ${target.word}.`];
  speak(intro);
  return choose(box, choices, (c) => c.word === target.word, (c) => h("span", { class: "wordchoice" }, c.word),
    (c) => { recordWord(target.word, false); say(`That says ${c.word}. Find ${target.word}.`); },
    async (c, first) => {
      if (first) recordWord(target.word, true);
      logDay("words");
      await speak([`${target.word}!`, praise()]);
    });
}

// ------------------------------------------------------------ grown-ups
// Behind a hold-the-lock and a sum a five-year-old won't know.
function grownupLock(btn) {
  let t = null;
  const start = (e) => {
    e.preventDefault();
    btn.classList.add("holding");
    t = setTimeout(() => { btn.classList.remove("holding"); go(grownupGate); }, 2000);
  };
  const stop = () => { clearTimeout(t); btn.classList.remove("holding"); };
  btn.addEventListener("pointerdown", start);
  btn.addEventListener("pointerup", stop);
  btn.addEventListener("pointerleave", stop);
  btn.addEventListener("click", () => say("This button is for grown-ups."));
  cleanup.push(stop);
}

function grownupGate(tok) {
  titleEl.textContent = "🔒 Grown-ups";
  const a = 6 + Math.floor(Math.random() * 4);
  const b = 6 + Math.floor(Math.random() * 4);
  let typed = "";
  const shown = h("div", { class: "digital" }, "?");
  const keys = h("div", { class: "keypad" });
  for (const k of ["1", "2", "3", "4", "5", "6", "7", "8", "9", "⌫", "0", "OK"]) {
    keys.append(h("button", { class: "key", onclick: () => {
      if (k === "⌫") typed = typed.slice(0, -1);
      else if (k === "OK") {
        if (+typed === a * b) go(grownups);
        else { typed = ""; shown.classList.add("shake"); later(() => shown.classList.remove("shake"), 500); }
      } else if (typed.length < 3) typed += k;
      shown.textContent = typed || "?";
    } }, k));
  }
  screenEl.append(h("div", { class: "stage column" },
    h("div", { class: "prompt" }, `For grown-ups: what is ${a} × ${b}?`), shown, keys));
}

async function grownups(tok) {
  titleEl.textContent = "Grown-ups";
  screenEl.className = "scroll";
  try {
    const r = await fetch("config.json");
    if (r.ok) CONFIG = Object.assign(CONFIG, await r.json());
  } catch (e) { /* keep what we have */ }
  if (!alive(tok)) return;
  const recorded = new Set(CONFIG.recorded || []);

  // Which sets she already knows (from school): unlocks them in the games.
  const known = h("div", { class: "row wrap" },
    Array.from({ length: 11 }, (_, n) => h("button", {
      class: "chip" + ((PROG.knownSets || 0) === n ? " on" : ""),
      onclick: () => { PROG.knownSets = n; touch(); go(grownups); },
    }, n ? `${n}: ${SETS[n]}` : "none")));

  const days = Object.entries(PROG.days || {}).sort().slice(-14).reverse();
  const daysTable = h("table", { class: "gtable" },
    h("tr", {}, h("th", {}, "Day"), h("th", {}, "Letters written"), h("th", {}, "Sound questions"), h("th", {}, "Words")),
    days.map(([d, v]) => h("tr", {}, h("td", {}, d), h("td", {}, v.letters || 0), h("td", {}, v.sounds || 0), h("td", {}, v.words || 0))));

  const rows = SOUNDS.map((x) => {
    const p = PROG.sounds[x.id] || {};
    const status = h("span", { class: "src" }, recorded.has(x.id) ? "your voice" : "Kokoro");
    const playBtn = (label, from) => h("button", { class: "mini", onclick: () => {
      hush();
      const a = new Audio(`sound/${x.id}?v=${Date.now()}${from ? "&from=kokoro" : ""}`);
      current = a;
      a.play().catch(() => {});
    } }, label);
    const rec = h("button", { class: "mini rec" }, "🎙️ Record");
    rec.addEventListener("click", () => recordFor(x, rec, status, recorded));
    const del = h("button", { class: "mini", onclick: async () => {
      await fetch(`recording/${x.id}`, { method: "DELETE" });
      recorded.delete(x.id);
      status.textContent = "Kokoro";
      soundVersion = Date.now();
    } }, "↩︎ Kokoro");
    return h("tr", {},
      h("td", {}, h("span", { class: "gph" }, x.g)),
      h("td", {}, `${x.pic} ${x.key}`),
      h("td", {}, "⭐".repeat(Math.min(3, p.stars || 0))),
      h("td", {}, `${p.right || 0} / ${(p.right || 0) + (p.wrong || 0)}`),
      h("td", {}, status),
      h("td", { class: "btns" }, playBtn("▶ Play", false), playBtn("▶ Kokoro", true), rec, del));
  });

  const hard = Object.entries(PROG.words || {}).filter(([, v]) => v.wrong > v.right).map(([w]) => w);
  screenEl.append(h("div", { class: "grown" },
    h("h2", {}, "Sets she already knows"),
    h("p", { class: "sub" }, "Sounds in these sets count as learned: the games use them straight away. Letters she writes on the Write page are added as she goes."),
    known,
    h("h2", {}, "Lately"),
    days.length ? daysTable : h("p", { class: "sub" }, "Nothing yet."),
    hard.length ? h("p", {}, "Words she's finding tricky: ", h("b", {}, hard.join(", "))) : null,
    h("h2", {}, "Letter sounds"),
    h("p", { class: "sub" }, "Each sound is cut out of a word said slowly by the tutor's voice. Listen to them once. If one sounds wrong (\"suh\" instead of \"sss\"), record it in your own voice: say just the sound, short and clear, as a teacher would. Your recording is used from then on."),
    h("button", { class: "pill", style: "--c:var(--blue)", onclick: () => playAll(tok) }, "▶ Play all sounds in order"),
    h("table", { class: "gtable sounds" },
      h("tr", {}, h("th", {}, ""), h("th", {}, "Key word"), h("th", {}, "Writing"), h("th", {}, "Sounds right"), h("th", {}, "Voice"), h("th", {}, "")),
      rows),
    h("h2", {}, "Start again"),
    h("button", { class: "pill ghost", style: "--c:var(--red)", onclick: () => {
      if (confirm("Clear all her letters, stars and practice?")) {
        PROG = { sounds: {}, words: {}, days: {}, knownSets: PROG.knownSets || 0 };
        touch();
        go(home);
      }
    } }, "Clear her progress")));
}

async function playAll(tok) {
  for (const x of SOUNDS) {
    if (!alive(tok)) return;
    await speak([`${x.g.split("").join(" ")}.`, { sound: x.id }], false);
    await wait(300);
  }
}

// Record a grown-up saying one sound; trim the silence, save as WAV.
let recording = null;
async function recordFor(x, btn, status, recorded) {
  if (recording) { recording.stop(); return; }
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: true } });
  } catch (e) {
    alert("The microphone isn't available here.");
    return;
  }
  const chunks = [];
  const mr = new MediaRecorder(stream);
  recording = mr;
  btn.textContent = "⏹ Stop";
  btn.classList.add("on");
  mr.ondataavailable = (e) => chunks.push(e.data);
  mr.onstop = async () => {
    recording = null;
    stream.getTracks().forEach((t) => t.stop());
    btn.textContent = "🎙️ Record";
    btn.classList.remove("on");
    try {
      const buf = await new Blob(chunks).arrayBuffer();
      actx = actx || new AudioContext();
      const audio = await actx.decodeAudioData(buf);
      const wav = toWav(trimSilence(audio.getChannelData(0), audio.sampleRate), audio.sampleRate);
      new Audio(URL.createObjectURL(new Blob([wav], { type: "audio/wav" }))).play().catch(() => {});
      const r = await fetch(`recording/${x.id}`, { method: "PUT", headers: { "Content-Type": "audio/wav" }, body: wav });
      if (!r.ok) throw new Error(await r.text());
      recorded.add(x.id);
      status.textContent = "your voice";
      soundVersion = Date.now();
    } catch (e) {
      alert("Couldn't save that recording: " + e.message);
    }
  };
  mr.start();
  later(() => mr.state === "recording" && mr.stop(), 4000); // a sound is short
}

function trimSilence(data, rate) {
  let peak = 0;
  for (const v of data) peak = Math.max(peak, Math.abs(v));
  const thr = Math.max(0.02, peak * 0.08);
  const win = Math.floor(rate * 0.01);
  let a = 0;
  let b = data.length;
  const loud = (i) => { let m = 0; for (let k = i; k < Math.min(data.length, i + win); k++) m = Math.max(m, Math.abs(data[k])); return m > thr; };
  while (a < data.length && !loud(a)) a += win;
  while (b > a && !loud(Math.max(a, b - win))) b -= win;
  a = Math.max(0, a - Math.floor(rate * 0.04));
  b = Math.min(data.length, b + Math.floor(rate * 0.06));
  const out = data.slice(a, b);
  const gain = peak > 0 ? 0.85 / peak : 1;
  const fade = Math.min(Math.floor(rate * 0.01), Math.floor(out.length / 4));
  for (let i = 0; i < out.length; i++) {
    let g = gain;
    if (i < fade) g *= i / fade;
    if (i >= out.length - fade) g *= (out.length - 1 - i) / fade;
    out[i] *= g;
  }
  return out;
}

function toWav(samples, rate) {
  const buf = new ArrayBuffer(44 + samples.length * 2);
  const v = new DataView(buf);
  const str = (o, t) => { for (let i = 0; i < t.length; i++) v.setUint8(o + i, t.charCodeAt(i)); };
  str(0, "RIFF"); v.setUint32(4, 36 + samples.length * 2, true); str(8, "WAVE");
  str(12, "fmt "); v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
  v.setUint32(24, rate, true); v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
  str(36, "data"); v.setUint32(40, samples.length * 2, true);
  for (let i = 0; i < samples.length; i++) v.setInt16(44 + i * 2, Math.max(-1, Math.min(1, samples[i])) * 0x7fff, true);
  return buf;
}

// ------------------------------------------------------------------ start
(async () => {
  try {
    const r = await fetch("config.json");
    if (r.ok) CONFIG = Object.assign(CONFIG, await r.json());
  } catch (e) { /* defaults */ }
  await loadProgress();
  showStars();
  const q = new URLSearchParams(location.search);
  const start = { write: writeMenu, sounds: soundGame, build: buildGame, read: readGame }[q.get("start")];
  const letter = q.get("letter");
  if (letter && SOUND[letter]) go(writeLetter, letter);
  else go(start || home);
})();
window.__letters.go = (name, ...a) => void go({ home, writeMenu, writeLetter, soundGame, buildGame, readGame, grownups }[name], ...a);
window.__letters.progress = () => PROG;
