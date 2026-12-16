// Keyboard & Mouse Games for a young child who is only starting to read.
//
// Nine short games that build the pointer and keyboard skills everything
// else on her laptop relies on: moving the pointer, clicking, dragging and
// two-finger scrolling on the trackpad; finding letters, the big keys
// (space, return, delete), the arrow keys, and typing a word.
//
// Everything is decided and checked by this code; no language model is
// involved. The server only turns the sentences written here into speech in
// the tutor's voice (/speak) and keeps her progress (/progress).
//
// Speech note: Kokoro reads a capital letter as its name ("Find B."), except
// at the start of a sentence, where "A" is read as the word "a". So letter
// names never start a sentence here, and Z is written "zed" (Australia).
"use strict";

// ------------------------------------------------------------------ setup
const $ = (sel, el = document) => el.querySelector(sel);
const screenEl = $("#screen");
const titleEl = $("#title");
const starsEl = $("#stars");
const dotsEl = $("#dots");
window.__games = {}; // hooks for tests

let CONFIG = { tutorUrl: "/", tutorModel: "tutor", words: [], roundLength: {} };
let PROGRESS = { games: {}, keys: {}, days: {} };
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
const pick = (arr) => arr[Math.floor(Math.random() * arr.length)];
const rand = (a, b) => a + Math.random() * (b - a);
const shuffle = (arr) => {
  const a = arr.slice();
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a;
};
const later = (fn, ms) => { const t = setTimeout(fn, ms); cleanup.push(() => clearTimeout(t)); return t; };
const every = (fn, ms) => { const t = setInterval(fn, ms); cleanup.push(() => clearInterval(t)); return t; };
const listen = (el, ev, fn, opts) => { el.addEventListener(ev, fn, opts); cleanup.push(() => el.removeEventListener(ev, fn, opts)); };
function frames(fn) { // fn(dtSeconds) every frame until the screen changes
  let last = performance.now(), id;
  const tick = (now) => { fn(Math.min(0.05, (now - last) / 1000)); last = now; id = requestAnimationFrame(tick); };
  id = requestAnimationFrame(tick);
  cleanup.push(() => cancelAnimationFrame(id));
}
function clearScreen() {
  cleanup.forEach((f) => f());
  cleanup = [];
  screenToken++;
  hush();
  screenEl.replaceChildren();
  dotsEl.replaceChildren();
}

// ----------------------------------------------------------------- speech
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
const prefetch = (...texts) => texts.flat().forEach((t) => audioFor(t).catch(() => {}));
function hush() {
  speechSerial++;
  if (current) { current.pause(); current = null; }
  if (window.speechSynthesis) speechSynthesis.cancel();
}
// Resolves when finished (or stopped).
function say(text, remember = true) {
  if (remember) lastSaid = text;
  hush();
  const serial = speechSerial;
  window.__games.lastSpoken = text;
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
// Little made-up sounds (no files): pop, chime, bump, fanfare.
let actx = null;
function ac() {
  if (!actx) { try { actx = new AudioContext(); } catch { return null; } }
  if (actx.state === "suspended") actx.resume();
  return actx;
}
function tone(freq, at, dur, type = "sine", vol = 0.18, slide = 0) {
  const c = ac(); if (!c) return;
  const o = c.createOscillator(), g = c.createGain();
  o.type = type;
  o.frequency.setValueAtTime(freq, c.currentTime + at);
  if (slide) o.frequency.exponentialRampToValueAtTime(freq * slide, c.currentTime + at + dur);
  g.gain.setValueAtTime(vol, c.currentTime + at);
  g.gain.exponentialRampToValueAtTime(0.001, c.currentTime + at + dur);
  o.connect(g).connect(c.destination);
  o.start(c.currentTime + at); o.stop(c.currentTime + at + dur + 0.02);
}
const sfx = {
  pop: () => tone(rand(500, 800), 0, 0.12, "sine", 0.25, 2.5),
  chime: () => { tone(880, 0, 0.25); tone(1320, 0.09, 0.35); },
  bump: () => tone(140, 0, 0.18, "triangle", 0.2, 0.7),
  click: () => tone(1200, 0, 0.04, "square", 0.05),
  munch: () => { tone(220, 0, 0.08, "square", 0.06); tone(200, 0.12, 0.08, "square", 0.06); tone(240, 0.24, 0.08, "square", 0.06); },
  whoosh: () => tone(300, 0, 0.5, "sawtooth", 0.05, 4),
  fanfare: () => [523, 659, 784, 1047].forEach((f, i) => tone(f, i * 0.12, 0.4, "triangle", 0.15)),
};
function sparks(x, y, emoji = "✨", n = 7) {
  for (let i = 0; i < n; i++) {
    const a = (i / n) * Math.PI * 2;
    const el = h("div", { class: "spark", style: `left:${x - 20}px;top:${y - 20}px;--dx:${Math.cos(a) * 110}px;--dy:${Math.sin(a) * 110}px` }, emoji);
    screenEl.append(el);
    setTimeout(() => el.remove(), 900);
  }
}
function centre(el) {
  const r = el.getBoundingClientRect(), s = screenEl.getBoundingClientRect();
  return [r.left + r.width / 2 - s.left, r.top + r.height / 2 - s.top];
}
function animate(el, cls) {
  el.classList.remove(cls);
  void el.offsetWidth; // restart the animation
  el.classList.add(cls);
}

// ------------------------------------------------------------------ words
// Never put one of these at the start of a sentence (see top).
const letterName = (l) => (l.toLowerCase() === "z" ? "zed" : l.toUpperCase());
const LETTER_WORDS = {
  a: ["apple", "🍎"], b: ["ball", "⚽"], c: ["cat", "🐱"], d: ["dog", "🐶"], e: ["egg", "🥚"], f: ["fish", "🐟"],
  g: ["grapes", "🍇"], h: ["hat", "👒"], i: ["insect", "🐛"], j: ["jellyfish", "🪼"], k: ["kite", "🪁"], l: ["lion", "🦁"],
  m: ["moon", "🌙"], n: ["nose", "👃"], o: ["octopus", "🐙"], p: ["pig", "🐷"], q: ["queen", "👸"], r: ["rabbit", "🐰"],
  s: ["sun", "☀️"], t: ["tree", "🌳"], u: ["umbrella", "☂️"], v: ["van", "🚐"], w: ["whale", "🐳"], x: ["fox", "🦊"],
  y: ["yo-yo", "🪀"], z: ["zebra", "🦓"],
};
const NUMBER_WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"];
function letterExample(l) {
  if (/[0-9]/.test(l)) return `Find ${NUMBER_WORDS[+l]}.`;
  const [w] = LETTER_WORDS[l];
  if (l === "x") return `Find X. Fox ends with X.`;
  return `Find ${letterName(l)}. ${letterName(l)} is for ${w}.`;
}
const keyWord = (k) => (/^[a-z]$/.test(k) ? letterName(k) : /^[0-9]$/.test(k) ? NUMBER_WORDS[+k] : k);
const PRAISE = ["Yes!", "Well done!", "You found it!", "Brilliant!", "Great job!", "Super!"];
const praise = () => pick(PRAISE);

// ------------------------------------------------------- the Mac keyboard
// The 2012 MacBook Pro's US keyboard, as she sees it: letter keys show
// capitals; the big keys say "delete" and "return".
const KB_ROWS = [
  [["`", "~"], "1", "2", "3", "4", "5", "6", "7", "8", "9", "0", ["-", "–"], ["=", "+"], ["delete", "delete", 1.5, "right"]],
  [["tab", "tab", 1.5], "q", "w", "e", "r", "t", "y", "u", "i", "o", "p", ["[", "["], ["]", "]"], ["\\", "\\"]],
  [["caps", "caps lock", 1.8], "a", "s", "d", "f", "g", "h", "j", "k", "l", [";", ";"], ["'", "'"], ["return", "return", 1.8, "right"]],
  [["shift", "shift", 2.3], "z", "x", "c", "v", "b", "n", "m", [",", ","], [".", "."], ["/", "/"], ["shiftr", "shift", 2.3, "right"]],
];
const BOTTOM = [["fn", "fn"], ["ctrl", "control"], ["alt", "option"], ["cmd", "command", 1.25], ["space", "", 5.2], ["cmdr", "command", 1.25], ["altr", "option"]];

// Keyboard element; .glow(k), .press(k), .oops(k). `only` dims other keys.
function keyboard(unit = 58, only = null) {
  const keys = new Map();
  const mk = (spec) => {
    let [id, label, w, align] = typeof spec === "string" ? [spec, /[a-z]/.test(spec) ? spec.toUpperCase() : spec, 1] : spec;
    const small = label.length > 1;
    const el = h("div", { class: "k" + (small ? " small" : "") + (align === "right" ? " right" : ""), style: `--w:${w || 1}` }, label);
    if (only && !only.includes(id)) el.classList.add("ghost");
    keys.set(id, el);
    return el;
  };
  const kb = h("div", { class: "kbd", style: `--u:${unit}px` });
  for (const row of KB_ROWS) kb.append(h("div", { class: "krow" }, row.map(mk)));
  const arrows = h("div", { class: "arrows" },
    ...[["up", "▲"], ["left", "◀"], ["down", "▼"], ["right", "▶"]].map(([id, l]) => { const el = mk([id, l]); el.classList.add("a-" + id); return el; }));
  kb.append(h("div", { class: "krow" }, BOTTOM.map(mk), arrows));
  const kick = (k, cls, ms) => { const el = keys.get(k); if (!el) return; animate(el, cls); later(() => el.classList.remove(cls), ms); };
  kb.glow = (k, on = true) => { for (const el of keys.values()) el.classList.remove("glow"); if (on && k && keys.get(k)) keys.get(k).classList.add("glow"); };
  kb.press = (k) => kick(k, "down", 180);
  kb.oops = (k) => kick(k, "oops", 700);
  return kb;
}

// Key name from an event: "a".."z", "0".."9", "space", "return", "delete",
// "left"/"right"/"up"/"down"; null for anything else.
function keyOf(e) {
  const special = { " ": "space", Enter: "return", Backspace: "delete", Delete: "delete",
    ArrowLeft: "left", ArrowRight: "right", ArrowUp: "up", ArrowDown: "down" };
  if (special[e.key]) return special[e.key];
  if (e.key && e.key.length === 1 && /[a-z0-9]/i.test(e.key)) return e.key.toLowerCase();
  return null;
}
// Keyboard games own every key (no scrolling, no Firefox quick-find).
function onKeys(fn) {
  listen(window, "keydown", (e) => {
    if (e.ctrlKey || e.altKey || e.metaKey) return;
    e.preventDefault();
    if (e.repeat) return;
    const k = keyOf(e);
    if (k) fn(k, e);
  });
}

// ------------------------------------------------------------------ games
// level: start at her saved level; `levels`: how many. `facts`: true, short,
// child-friendly; each pairs with a question she can ask the tutor.
const GAMES = [
  { id: "bubbles", group: "pointer", emoji: "🫧", name: "Bubbles", levels: 3, goal: 10, next: "balloons",
    intro: "Move your finger on the trackpad. Touch the bubbles with the arrow to pop them. No clicking!",
    facts: [["Bubbles are round because the soapy skin pulls in tight, all the same on every side.", "Why are bubbles round?"],
      ["The colours on a bubble come from light bouncing off its thin soapy skin.", "Why do bubbles have rainbow colours?"]] },
  { id: "balloons", group: "pointer", emoji: "🎈", name: "Balloons", levels: 3, goal: 10, next: "feed",
    intro: "Put the arrow on a balloon, then press down on the trackpad to click. Pop!",
    facts: [["Balloons that float are filled with helium, a gas that is lighter than air.", "Why do some balloons float?"],
      ["Balloons can be made from rubber, which comes from the sap of a rubber tree.", "How do they make rubber?"]] },
  { id: "feed", group: "pointer", emoji: "🥕", name: "Feed the animals", levels: 3, goal: 6, next: "sea",
    intro: "Press and hold on the food, slide it to the hungry animal, then let go.",
    facts: [["Koalas eat gum leaves, and they sleep up to twenty hours a day.", "Why do koalas sleep so much?"],
      ["Bees drink nectar from flowers and turn it into honey.", "How do bees make honey?"],
      ["Rabbits like carrots, but mostly they munch grass and hay.", "What do rabbits eat?"]] },
  { id: "sea", group: "pointer", emoji: "🐙", name: "Under the sea", levels: 3, goal: 4, next: "find",
    intro: "Put two fingers on the trackpad and slide them to go down into the sea.",
    facts: [["An octopus has eight arms and three hearts.", "Why does an octopus have three hearts?"],
      ["Deep down in the sea it is very dark, because sunlight cannot reach that far.", "Why is the deep sea dark?"],
      ["Whales are not fish. They breathe air, so they swim up to the top to take a breath.", "How do whales breathe?"]] },
  { id: "find", group: "keys", emoji: "🔤", name: "Find the letter", levels: 4, goal: 8, next: "rain",
    intro: "Look at the letter, and find the key with the same letter. Press it!",
    facts: [["There are twenty-six letters in the alphabet, and they make every word in this game.", "Can you sing the alphabet song with me?"],
      ["The letters on a keyboard are mixed up on purpose. The first ones say Q, W, E, R, T, Y.", "Why are the letters on a keyboard mixed up?"]] },
  { id: "rain", group: "keys", emoji: "🔠", name: "Letter bubbles", levels: 3, goal: 10, next: "words",
    intro: "Letters are floating up in bubbles. Press the letter on the keyboard to pop its bubble.",
    facts: [["Every word is made of letters, like a train is made of carriages.", "Which words start with the first letter of my name?"]] },
  { id: "bigkeys", group: "keys", emoji: "🚀", name: "Big keys", levels: 3, goal: 8, next: "arrows",
    intro: "Some keys have special jobs. Let's learn space, return and delete.",
    facts: [["The space bar is the longest key. It makes a gap between words.", "Why do we put spaces between words?"],
      ["Rockets push hot gas down very fast, and that pushes the rocket up.", "How do rockets fly?"]] },
  { id: "arrows", group: "keys", emoji: "🐶", name: "Puppy walk", levels: 3, goal: 5, next: "words",
    intro: "Use the arrow keys to walk the puppy to its bone.",
    facts: [["Dogs smell thousands of times better than people. Their noses find things we can't see.", "How do dogs smell so well?"],
      ["Left and right: your left hand makes an L shape with its thumb and finger.", "Can you help me remember left and right?"]] },
  { id: "words", group: "keys", emoji: "✏️", name: "Type a word", levels: 3, goal: 5, next: "find",
    intro: "Look at the picture. Type its word, one letter at a time.",
    facts: [["Short words like cat and sun have three letters, and three sounds.", "Can you tell me some more three-letter words?"],
      ["People wrote with pens and pencils for thousands of years before keyboards were made.", "Who made the first keyboard?"]] },
];
const GAME = Object.fromEntries(GAMES.map((g) => [g.id, g]));

function levelOf(id) {
  const g = PROGRESS.games[id];
  return Math.min(GAME[id].levels, Math.max(1, (g && g.level) || 1));
}
function totalStars() {
  return Object.values(PROGRESS.games).reduce((n, g) => n + (g.stars || 0), 0);
}
function showStars() { starsEl.textContent = "⭐ " + totalStars(); }

// --------------------------------------------------------------- home page
function home() {
  clearScreen();
  document.body.className = "home";
  titleEl.textContent = "";
  const tile = (g) => {
    const lv = levelOf(g.id);
    const played = PROGRESS.games[g.id];
    const el = h("button", { class: "tile" + (played ? "" : " new"), "data-game": g.id, "aria-label": g.name,
      onclick: () => play(g.id) },
    h("div", { class: "big" }, g.emoji), h("div", {}, g.name),
    h("div", { class: "lv" }, "●".repeat(lv) + "○".repeat(g.levels - lv)));
    // Hovering says the game's name: she can't read the label yet.
    let t = null;
    el.addEventListener("pointerenter", () => { t = setTimeout(() => say(g.name + "!"), 450); });
    el.addEventListener("pointerleave", () => clearTimeout(t));
    cleanup.push(() => clearTimeout(t));
    return el;
  };
  screenEl.append(h("div", { class: "home-grid" },
    h("div", { class: "row" }, h("div", { class: "row-label", title: "Trackpad" }, "👆"), GAMES.filter((g) => g.group === "pointer").map(tile)),
    h("div", { class: "row" }, h("div", { class: "row-label", title: "Keyboard" }, "⌨️"), GAMES.filter((g) => g.group === "keys").slice(0, 3).map(tile)),
    h("div", { class: "row" }, h("div", { class: "row-label" }, ""), GAMES.filter((g) => g.group === "keys").slice(3).map(tile))));
  showStars();
  prefetch(GAMES.map((g) => g.name + "!"));
}
$("#home").addEventListener("click", home);

// ----------------------------------------------------------------- a round
// Each game's start(ctx) sets up the stage and calls ctx.hit()/ctx.miss().
// The round ends after `goal` hits: stars, a fact, and three things to do
// next (play on, a related game, ask the tutor).
function play(id, level = levelOf(id)) {
  clearScreen();
  const g = GAME[id];
  document.body.className = "game " + id;
  titleEl.textContent = g.emoji + " " + g.name;
  const goal = CONFIG.roundLength[id] || g.goal;
  for (let i = 0; i < goal; i++) dotsEl.append(h("span"));
  // Keyboard games are laid out on a fixed 1400x740 board, scaled to fit
  // the window; trackpad games use the whole window as it is.
  let stage = h("div", { class: "stage" });
  screenEl.append(stage);
  if (g.group === "keys") {
    const outer = stage;
    stage = h("div", { class: "fit" });
    outer.append(stage);
    const fit = () => {
      const k = Math.min(outer.clientWidth / 1400, outer.clientHeight / 740);
      stage.style.transform = `translate(-50%, -50%) scale(${k})`;
    };
    fit();
    listen(window, "resize", fit);
  }
  const token = screenToken;
  const started = Date.now();
  let hits = 0, misses = 0, over = false;
  const keys = {}; // key -> [hits, misses], for the parent's tricky-keys list
  let idleTimer = null, idleFn = null;
  const ctx = {
    level, stage, goal, token,
    alive: () => token === screenToken && !over,
    say, later, every, listen, frames,
    hit(key) {
      if (!ctx.alive()) return false;
      hits++;
      if (key) (keys[key] = keys[key] || [0, 0])[0]++;
      const dot = dotsEl.children[hits - 1];
      if (dot) dot.classList.add("on");
      ctx.poke();
      if (hits >= goal) { over = true; later(() => finish(), 900); return true; }
      return false;
    },
    miss(key) {
      if (!ctx.alive()) return;
      misses++;
      if (key) (keys[key] = keys[key] || [0, 0])[1]++;
      ctx.poke();
    },
    // A right key that doesn't finish a step (a letter inside a word).
    good(key) {
      if (!ctx.alive()) return;
      if (key) (keys[key] = keys[key] || [0, 0])[0]++;
      ctx.poke();
    },
    // When she does nothing for a while, fn() helps (repeats, shows a hint).
    idle(fn, ms = 9000) { idleFn = fn; ctx.idleMs = ms; ctx.poke(); },
    poke() {
      clearTimeout(idleTimer);
      if (idleFn && ctx.alive()) idleTimer = setTimeout(() => { if (ctx.alive()) { idleFn(); ctx.poke(); } }, ctx.idleMs);
    },
  };
  cleanup.push(() => clearTimeout(idleTimer));
  window.__games.ctx = ctx;

  function finish() {
    // Stars: 3 for a tidy round, fewer for many slips; never zero.
    const stars = misses <= goal / 4 ? 3 : misses <= goal ? 2 : 1;
    const up = stars === 3 && level < g.levels;
    const nextLevel = up ? level + 1 : level;
    const round = { game: id, level, next: nextLevel, stars, hits, misses, keys,
      seconds: Math.min(3600, Math.round((Date.now() - started) / 1000)) };
    const pg = PROGRESS.games[id] = PROGRESS.games[id] || { level: 1, stars: 0, rounds: 0 };
    pg.level = nextLevel; pg.stars += stars; pg.rounds++;
    fetch("progress", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(round) })
      .then((r) => (r.ok ? r.json() : null)).then((p) => { if (p) { PROGRESS = p; showStars(); } }).catch(() => {});
    window.__games.lastRound = round;
    done(g, level, stars, up);
  }
  g.start(ctx);
}

function done(g, level, stars, up) {
  clearScreen();
  showStars();
  sfx.fanfare();
  const [fact, question] = pick(g.facts);
  const other = GAME[g.next];
  const tutorHref = CONFIG.tutorUrl + "?model=" + encodeURIComponent(CONFIG.tutorModel) + "&q=" + encodeURIComponent(question);
  const choice = (emoji, label, spoken, onclick, extra = {}) => {
    const el = h(extra.href ? "a" : "button", { class: "choice", onclick, ...extra }, h("div", { class: "big" }, emoji), label);
    if (extra.href) el.style.cssText = "text-decoration:none;color:inherit";
    let t = null;
    el.addEventListener("pointerenter", () => { t = setTimeout(() => say(spoken), 400); });
    el.addEventListener("pointerleave", () => clearTimeout(t));
    return el;
  };
  const playOn = up
    ? choice("⬆️", "Harder!", "Try a harder one!", () => play(g.id, level + 1))
    : choice("🔁", "Again", "Play again!", () => play(g.id, level));
  screenEl.append(h("div", { class: "done-screen" },
    h("div", { class: "done-stars" }, [1, 2, 3].map((i) => h("span", { class: i <= stars ? "" : "dim" }, "⭐"))),
    h("div", { class: "fact" }, "💡 " + fact),
    h("div", { class: "choices" },
      playOn,
      choice(other.emoji, other.name, other.name + "!", () => play(other.id)),
      choice("🦉", "Ask: " + question, "Ask your tutor: " + question, null, { href: tutorHref, "data-tutor": "1" }))));
  const cheer = stars === 3 ? "Wow, three stars!" : stars === 2 ? "Two stars! Good work." : "You did it! One star.";
  const levelUp = up ? " Next time it gets a little harder." : "";
  say(`${cheer}${levelUp} Did you know? ${fact} You could ask your tutor: ${question}`);
}

// ======================================================= trackpad games
const COLOURS = [["red", "#ff5d73"], ["blue", "#4fa3ff"], ["green", "#4cc38a"], ["yellow", "#ffcf3f"],
  ["orange", "#ff9a3c"], ["purple", "#a77bff"], ["pink", "#ff8fc7"]];

// --- Bubbles: just move the pointer (the very first skill).
GAME.bubbles.start = (ctx) => {
  const { stage, level } = ctx;
  const size = [0, 190, 140, 100][level];
  const speed = [0, 18, 35, 60][level];
  const count = [0, 3, 4, 5][level];
  const bubbles = [];
  const W = () => stage.clientWidth, H = () => stage.clientHeight;
  function spawn() {
    const b = h("div", { class: "bubble", style: `width:${size}px;height:${size}px;--c:${pick(COLOURS)[1]}88` });
    const o = { el: b, x: rand(0, W() - size), y: rand(0, H() - size), vx: rand(-1, 1) * speed, vy: rand(-1, 1) * speed };
    b.style.transform = `translate(${o.x}px,${o.y}px)`;
    b.addEventListener("pointerenter", () => popIt(o));
    stage.append(b);
    bubbles.push(o);
  }
  function popIt(o) {
    if (!bubbles.includes(o) || !ctx.alive()) return;
    bubbles.splice(bubbles.indexOf(o), 1);
    sfx.pop();
    o.el.style.left = o.el.style.top = "0";
    o.el.classList.add("pop");
    setTimeout(() => o.el.remove(), 400);
    const last = ctx.hit();
    if (!last) later(spawn, 500);
  }
  for (let i = 0; i < count; i++) spawn();
  ctx.frames((dt) => {
    for (const o of bubbles) {
      o.x += o.vx * dt; o.y += o.vy * dt;
      if (o.x < 0 || o.x > W() - size) o.vx *= -1;
      if (o.y < 0 || o.y > H() - size) o.vy *= -1;
      o.x = Math.max(0, Math.min(W() - size, o.x)); o.y = Math.max(0, Math.min(H() - size, o.y));
      o.el.style.transform = `translate(${o.x}px,${o.y}px)`;
    }
  });
  ctx.say(GAME.bubbles.intro);
  ctx.idle(() => ctx.say("Slide one finger on the trackpad. The arrow moves too! Touch a bubble."));
  window.__games.targets = () => bubbles.map((o) => o.el);
};

// --- Balloons: click.
GAME.balloons.start = (ctx) => {
  const { stage, level } = ctx;
  const size = [0, 150, 115, 90][level];
  const speed = [0, 45, 70, 100][level];
  const balloons = [];
  let saidColours = 0;
  function spawn() {
    const [name, c] = pick(COLOURS);
    const el = h("div", { class: "balloon", style: `--c:${c}` },
      h("div", { class: "skin", style: `width:${size}px;height:${size * 1.2}px` }), h("div", { class: "knot" }), h("div", { class: "string" }));
    const o = { el, name, x: rand(20, stage.clientWidth - size - 20), y: stage.clientHeight + 10, sway: rand(0, 6) };
    el.addEventListener("pointerdown", (e) => { e.stopPropagation(); popIt(o); });
    stage.append(el);
    balloons.push(o);
  }
  function popIt(o) {
    if (!balloons.includes(o) || !ctx.alive()) return;
    balloons.splice(balloons.indexOf(o), 1);
    sfx.pop();
    const [x, y] = centre(o.el);
    sparks(x, y - 40, "✨");
    o.el.remove();
    const last = ctx.hit();
    // Level 1 names the colour: learning by example, a few times a round.
    if (!last && level === 1 && saidColours++ < 4) ctx.say(`A ${o.name} balloon!`);
  }
  listen(stage, "pointerdown", () => { if (ctx.alive()) { sfx.bump(); } });
  spawn();
  let gap = 0;
  ctx.frames((dt) => {
    gap -= dt;
    if (gap <= 0 && balloons.length < [0, 2, 3, 4][level]) { spawn(); gap = [0, 2.2, 1.6, 1.1][level]; }
    for (const o of balloons.slice()) {
      o.y -= speed * dt; o.sway += dt * 1.5;
      o.el.style.transform = `translate(${o.x + Math.sin(o.sway) * 14}px,${o.y}px)`;
      if (o.y < -size * 2) { // floated away: no fuss, another comes
        o.el.remove(); balloons.splice(balloons.indexOf(o), 1);
      }
    }
  });
  ctx.say(GAME.balloons.intro);
  ctx.idle(() => ctx.say("Move the arrow onto a balloon, then push the trackpad down until it clicks."));
  window.__games.targets = () => balloons.map((o) => o.el);
};

// --- Feed the animals: drag and drop. Food stays where she lets go, so on
// a trackpad she can lift her finger and carry on from there.
const MEALS = [
  ["🐰", "🥕", "rabbit", "Yum! Rabbits like carrots."],
  ["🐵", "🍌", "monkey", "Yum! Monkeys love bananas."],
  ["🐨", "🍃", "koala", "Yum! Koalas eat gum leaves."],
  ["🐝", "🌻", "bee", "Yum! Bees drink nectar from flowers."],
  ["🐼", "🎋", "panda", "Yum! Pandas eat bamboo."],
  ["🐮", "🌿", "cow", "Yum! Cows eat grass."],
  ["🐔", "🌽", "chicken", "Yum! Chickens peck corn."],
  ["🐿️", "🌰", "squirrel", "Yum! Squirrels love nuts."],
];
GAME.feed.start = (ctx) => {
  const { stage, level } = ctx;
  const n = level; // animals (and foods) at a time
  let animals = [], foods = [];
  prefetch(MEALS.map((m) => m[3]), MEALS.map((m) => `That's not for the ${m[2]}.`));
  function setUp() {
    stage.replaceChildren();
    const meals = shuffle(MEALS).slice(0, n);
    const H = stage.clientHeight;
    animals = meals.map((m, i) => {
      const el = h("div", { class: "animal", style: `top:${(H / n) * i + (H / n - 200) / 2}px` }, m[0]);
      stage.append(el);
      return { el, meal: m };
    });
    foods = shuffle(meals).map((m, i) => {
      const el = h("div", { class: "food" }, m[1]);
      const o = { el, meal: m, x: rand(40, stage.clientWidth * 0.3), y: (H / n) * i + (H / n - 140) / 2 };
      place(o);
      stage.append(el);
      grab(o);
      return o;
    });
    if (level === 1) hand(foods[0]);
  }
  function place(o) { o.el.style.left = o.x + "px"; o.el.style.top = o.y + "px"; }
  function hand(o) {
    const el = h("div", { class: "hint-hand", style: `left:${o.x + 90}px;top:${o.y + 90}px` }, "👆");
    stage.append(el);
    later(() => el.remove(), 3500);
  }
  function under(x, y) {
    return animals.find((a) => { const r = a.el.getBoundingClientRect(); return x > r.left - 30 && x < r.right + 30 && y > r.top - 30 && y < r.bottom + 30; });
  }
  function grab(o) {
    let dx = 0, dy = 0, held = false;
    o.el.addEventListener("pointerdown", (e) => {
      if (!ctx.alive()) return;
      held = true; o.el.setPointerCapture(e.pointerId);
      dx = e.clientX - o.x; dy = e.clientY - o.y;
      o.el.classList.add("held"); sfx.click(); ctx.poke();
    });
    o.el.addEventListener("pointermove", (e) => {
      if (!held) return;
      o.x = e.clientX - dx; o.y = e.clientY - dy; place(o);
      animals.forEach((a) => a.el.classList.toggle("hover", a === under(e.clientX, e.clientY)));
    });
    const drop = (e) => {
      if (!held) return;
      held = false; o.el.classList.remove("held");
      animals.forEach((a) => a.el.classList.remove("hover"));
      const a = under(e.clientX, e.clientY);
      if (!a) return; // stays where she let go
      if (a.meal === o.meal) eat(o, a);
      else {
        animate(a.el, "wiggle"); sfx.bump();
        ctx.say(`That's not for the ${a.meal[2]}.`);
        ctx.miss();
        o.x -= 160; place(o);
      }
    };
    o.el.addEventListener("pointerup", drop);
    o.el.addEventListener("pointercancel", drop);
  }
  function eat(o, a) {
    o.el.remove();
    foods.splice(foods.indexOf(o), 1);
    sfx.munch(); animate(a.el, "bounce");
    const [x, y] = centre(a.el);
    sparks(x, y, "💛", 6);
    const last = ctx.hit();
    ctx.say(a.meal[3]);
    if (!last && !foods.length) later(setUp, 1600);
  }
  setUp();
  ctx.say(GAME.feed.intro);
  ctx.idle(() => { ctx.say("Press down on the food and keep holding. Slide it to the animal. Then let go."); if (foods[0]) hand(foods[0]); }, 11000);
  window.__games.feed = () => ({ foods: foods.map((o) => ({ el: o.el, animal: animals.find((a) => a.meal === o.meal).el })) });
};

// --- Under the sea: two-finger scrolling (the tutor's chat needs it), then
// click what she was asked to find.
const SEA = [
  ["🐙", "octopus"], ["🦀", "crab"], ["🐢", "turtle"], ["🐳", "whale"], ["🐡", "pufferfish"],
  ["🦑", "squid"], ["🪼", "jellyfish"], ["🐬", "dolphin"], ["🦞", "lobster"], ["🐠", "fish"], ["🦭", "seal"],
];
GAME.sea.start = (ctx) => {
  const { stage, level } = ctx;
  const screens = [0, 2.5, 4, 6][level];
  const sea = h("div", { class: "sea" });
  const inner = h("div", { class: "sea-inner" });
  sea.append(inner);
  stage.append(sea);
  const wanted = h("div", { class: "wanted" });
  const hint = h("div", { class: "scroll-hint" }, "✌️");
  stage.append(wanted, hint);
  let target = null, goingUp = false, things = [];
  prefetch(SEA.map(([, n]) => `Find the ${n}!`), SEA.map(([, n]) => `You found the ${n}!`), "Now scroll back up to the boat.", "You're back at the boat!");

  function build() {
    const H = stage.clientHeight, W = stage.clientWidth;
    inner.style.height = H * screens + "px";
    inner.replaceChildren(h("div", { style: "position:absolute;left:46%;top:150px;font-size:110px", "data-boat": 1 }, "⛵"),
      h("div", { class: "wave" }, "🌊".repeat(60)));
    const pool = shuffle(SEA);
    target = pool[0];
    // The one she's looking for is deep (at least one screen down); others
    // are scattered as distractions.
    const ty = rand(H * Math.max(1.2, screens - 1.6), H * screens - 220);
    const put = (s, y) => {
      const el = h("div", { class: "thing", "data-name": s[1], style: `left:${rand(5, 85)}%;top:${y}px` }, s[0]);
      el.addEventListener("click", () => tap(el, s));
      inner.append(el);
      things.push(el);
      return el;
    };
    things = [];
    put(target, ty);
    const others = pool.slice(1, 2 + level * 2);
    others.forEach((s) => {
      let y; do { y = rand(320, H * screens - 160); } while (Math.abs(y - ty) < 180);
      put(s, y);
    });
    for (let i = 0; i < screens * 4; i++) inner.append(h("div", { style: `position:absolute;left:${rand(0, 95)}%;top:${rand(330, H * screens)}px;font-size:${rand(16, 34)}px;opacity:.6;pointer-events:none` }, "○"));
    wanted.replaceChildren(h("small", {}, "Find"), target[0]);
    sea.scrollTop = 0;
    goingUp = false;
    hint.classList.remove("up");
    hint.style.display = "";
    ctx.say(`Find the ${target[1]}!`);
  }
  function tap(el, s) {
    if (!ctx.alive() || goingUp) return;
    if (s !== target) { animate(el, "wiggle"); sfx.bump(); ctx.say(`That's a ${s[1]}. Find the ${target[1]}!`); ctx.miss(); return; }
    animate(el, "bounce"); sfx.chime();
    const [x, y] = centre(el); sparks(x, y, "🫧", 8);
    const last = ctx.hit();
    if (last) { ctx.say(`You found the ${s[1]}!`); return; }
    goingUp = true;
    hint.classList.add("up");
    wanted.replaceChildren(h("small", {}, "Back to"), "⛵");
    ctx.say(`You found the ${s[1]}! Now scroll back up to the boat.`);
  }
  listen(sea, "scroll", () => {
    ctx.poke();
    if (sea.scrollTop > 60 && !goingUp) hint.style.display = "none";
    if (goingUp && sea.scrollTop < 40) {
      goingUp = false;
      sfx.chime();
      ctx.say("You're back at the boat!").then(() => { if (ctx.alive()) build(); });
    }
  });
  build();
  ctx.say(GAME.sea.intro).then(() => ctx.alive() && ctx.say(`Find the ${target[1]}!`));
  ctx.idle(() => {
    hint.style.display = "";
    // Which way the fingers go depends on the laptop's scrolling setting.
    const nat = CONFIG.naturalScrolling;
    const fingers = goingUp ? (nat ? "down" : "up") : (nat ? "up" : "down");
    ctx.say(`Put two fingers on the trackpad and slide them ${fingers}, to go ${goingUp ? "up" : "down"}.` + (goingUp ? "" : ` Look for the ${target[1]}.`));
  }, 12000);
  window.__games.sea = () => ({ sea, target: target && things.find((t) => t.dataset.name === target[1]), goingUp });
};

// ======================================================= keyboard games
function kbArea(stage, unit, only) {
  const kb = keyboard(unit, only);
  stage.append(h("div", { class: "kb-area" }, kb));
  return kb;
}

// --- Find the letter.
// 1: capitals from an easy few, the key glows soon. 2: all capitals.
// 3: small letters (the keys show capitals: small b is on the B key).
// 4: small letters and numbers.
GAME.find.start = (ctx) => {
  const { stage, level } = ctx;
  const kb = kbArea(stage, 58);
  const pool = level === 1 ? shuffle("abcdefghijklmnoprstuw".split("")).slice(0, 8)
    : level === 4 ? "abcdefghijklmnopqrstuvwxyz0123456789".split("") : "abcdefghijklmnopqrstuvwxyz".split("");
  const showSmall = level >= 3;
  const hintAfter = [0, 1500, 5000, 5000, 6000][level];
  const card = h("div", { class: "card" });
  stage.append(card);
  let want = null, hintT = null, recent = [], tries = 0;
  prefetch(pool.map(letterExample));

  function next() {
    do { want = pick(pool); } while (recent.includes(want) && pool.length > 4);
    recent = [want, ...recent].slice(0, 3);
    tries = 0;
    const isNum = /[0-9]/.test(want);
    const ex = LETTER_WORDS[want];
    card.replaceChildren(...[
      h("div", { class: "letter" }, showSmall ? want : want.toUpperCase()),
      ex ? h("div", { class: "pic" }, ex[1]) : null,
      showSmall && !isNum ? h("div", { class: "pair" }, want.toUpperCase() + " " + want) : null,
      isNum ? h("div", { class: "pair" }, "●".repeat(+want) || "○") : null].filter(Boolean));
    animate(card, "bounce");
    kb.glow(null);
    clearTimeout(hintT);
    hintT = later(() => kb.glow(want), hintAfter);
    let line = letterExample(want);
    if (showSmall && !isNum && Math.random() < 0.3) line += ` Small ${letterName(want)} is on the big ${letterName(want)} key.`;
    ctx.say(line);
  }
  onKeys((k) => {
    if (!ctx.alive()) return;
    kb.press(k);
    if (k === want) {
      sfx.chime();
      const [x, y] = centre(card); sparks(x, y, "⭐");
      kb.glow(null);
      const last = ctx.hit(k);
      if (!last) { ctx.say(praise(), false); later(next, 1100); }
    } else if (/^[a-z0-9]$/.test(k)) {
      kb.oops(k); sfx.bump();
      tries++;
      ctx.miss(want);
      ctx.say(`That's ${keyWord(k)}. Look for ${keyWord(want)}.`, false);
      if (tries >= 2) kb.glow(want); // after two slips, show her
    }
  });
  next();
  ctx.idle(() => { kb.glow(want); ctx.say(letterExample(want) + " It's shining on the keyboard."); }, 10000);
  window.__games.want = () => want;
};

// --- Letter bubbles: letters float up; press one to pop it.
GAME.rain.start = (ctx) => {
  const { stage, level } = ctx;
  const kb = kbArea(stage, 46);
  const at = [0, 1, 2, 3][level];
  const speed = [0, 30, 40, 50][level];
  const small = level === 3;
  const letters = "abcdefghijklmnopqrstuvwxyz".split("");
  const live = [];
  const floor = () => stage.clientHeight - kb.offsetHeight - 30;
  function spawn() {
    let l; do { l = pick(letters); } while (live.some((o) => o.l === l));
    const size = 130;
    const el = h("div", { class: "bubble", style: `width:${size}px;height:${size}px;font-size:76px;font-weight:bold;--c:${pick(COLOURS)[1]}66` }, small ? l : l.toUpperCase());
    const o = { el, l, x: rand(30, stage.clientWidth - size - 30), y: floor() - size, sway: rand(0, 6) };
    stage.append(el);
    live.push(o);
    if (level === 1) { kb.glow(l); ctx.say(`Press ${letterName(l)}!`, false); }
  }
  onKeys((k) => {
    if (!ctx.alive()) return;
    kb.press(k);
    // the lowest bubble with that letter
    const o = live.filter((b) => b.l === k).sort((a, b) => b.y - a.y)[0];
    if (o) {
      live.splice(live.indexOf(o), 1);
      sfx.pop();
      const [x, y] = centre(o.el); sparks(x, y, "✨", 6);
      o.el.classList.add("pop"); setTimeout(() => o.el.remove(), 400);
      kb.glow(null);
      ctx.hit(k);
      if (level === 1 && ctx.alive()) ctx.say(praise(), false);
    } else if (/^[a-z]$/.test(k)) {
      kb.oops(k); sfx.bump();
      ctx.miss(live[0] && live[0].l);
    }
  });
  let gap = 0.5;
  ctx.frames((dt) => {
    if (!ctx.alive()) return;
    gap -= dt;
    if (gap <= 0 && live.length < at) { spawn(); gap = 1.5; }
    for (const o of live.slice()) {
      o.y -= speed * dt; o.sway += dt;
      o.el.style.transform = `translate(${o.x + Math.sin(o.sway) * 20}px,${o.y}px)`;
      if (o.y < -140) { // floated off: it comes back from the bottom
        o.y = floor() - 130;
        if (level > 1) kb.glow(o.l); // and the keyboard helps this time
      }
    }
  });
  ctx.say(GAME.rain.intro);
  ctx.idle(() => { const o = live[0]; if (o) { kb.glow(o.l); ctx.say(`Look, ${letterName(o.l)} is shining. Press ${letterName(o.l)}!`); } }, 9000);
  window.__games.live = () => live.map((o) => o.l);
};

// --- Big keys: space, return, delete; what each one does.
const BIG = {
  space: { actor: "🚀", ask: "Press the space bar, the long key at the bottom. Make the rocket fly!",
    done: "Whoosh! The space bar makes a gap between words." },
  return: { actor: "🚂", ask: "Press return, the big key on the right. Off goes the train!",
    done: "Choo choo! Return sends your message to the tutor." },
  delete: { actor: "🐛", ask: "Press delete, at the top on the right. The caterpillar eats a leaf!",
    done: "Munch! Delete takes away the last letter you typed." },
};
GAME.bigkeys.start = (ctx) => {
  const { stage, level } = ctx;
  const kb = kbArea(stage, 54, level === 1 ? ["space", "return", "delete"] : null);
  const scene = h("div", { class: "bigkey-scene" });
  stage.append(scene);
  let want = null, times = 1, count = 0, order = [];
  prefetch(Object.values(BIG).flatMap((b) => [b.ask, b.done]));
  const N = ["", "once", "two times", "three times"];
  function next() {
    if (!order.length) order = shuffle(Object.keys(BIG));
    want = order.pop();
    times = level === 3 ? 1 + Math.floor(Math.random() * 3) : 1;
    count = 0;
    const b = BIG[want];
    const actor = h("div", { class: "actor" }, b.actor);
    const extra = want === "delete" ? h("div", { class: "counter" }, "🍃".repeat(times)) : times > 1 ? h("div", { class: "counter" }, "○".repeat(times)) : null;
    scene.replaceChildren(...[actor, extra].filter(Boolean));
    scene.actor = actor; scene.extra = extra;
    // 1: the key shines; 2: it shines if she waits; 3: only after a slip.
    const w = want;
    kb.glow(level === 1 ? want : null);
    if (level === 2) later(() => { if (want === w) kb.glow(w); }, 5000);
    ctx.say(times > 1 ? `${b.ask.split(".")[0]}, ${N[times]}!` : b.ask);
  }
  function act() {
    const a = scene.actor;
    if (want === "space") { a.style.transform = `translateY(-${60 + count * 50}px) rotate(-10deg)`; sfx.whoosh(); }
    if (want === "return") { a.style.transform = `translateX(${120 * count}px)`; sfx.chime(); }
    if (want === "delete") { const l = scene.extra; if (l) l.textContent = "🍃".repeat(Math.max(0, times - count)); animate(a, "bounce"); sfx.munch(); }
    if (scene.extra && want !== "delete") scene.extra.textContent = "●".repeat(count) + "○".repeat(times - count);
  }
  onKeys((k) => {
    if (!ctx.alive()) return;
    kb.press(k);
    if (k === want) {
      count++;
      act();
      if (count < times) return;
      kb.glow(null);
      const last = ctx.hit(k);
      ctx.say(BIG[want].done, false);
      if (!last) later(next, 2600);
      want = null;
    } else if (want) {
      kb.oops(k); sfx.bump(); ctx.miss(want);
      ctx.say(`That's ${keyWord(k)}. ${BIG[want].ask}`, false);
      kb.glow(want);
    }
  });
  next();
  ctx.idle(() => { if (want) { kb.glow(want); ctx.say(BIG[want].ask); } }, 9000);
  window.__games.want = () => want;
};

// --- Puppy walk: arrow keys on a grid. 1: straight line, 2: around a
// corner, 3: with bushes in the way. Every step says its direction.
GAME.arrows.start = (ctx) => {
  const { stage, level } = ctx;
  const C = 9, R = 5;
  const kb = kbArea(stage, 46, ["left", "right", "up", "down"]);
  const grid = h("div", { class: "grid", style: `grid-template-columns:repeat(${C}, 76px)` });
  stage.append(grid);
  const cells = [];
  for (let i = 0; i < C * R; i++) { const c = h("div", { class: "cell" }); cells.push(c); grid.append(c); }
  let pup, bone, bushes = new Set();
  const at = (x, y) => cells[y * C + x];
  const key = (x, y) => x + "," + y;
  const dirs = { left: [-1, 0], right: [1, 0], up: [0, -1], down: [0, 1] };
  prefetch("Left!", "Right!", "Up!", "Down!", "Bump! A bush.", "Bump! The edge.", "Woof! The puppy found the bone!");
  function reachable() { // is there a path from pup to bone?
    const seen = new Set([key(...pup)]), q = [pup];
    while (q.length) {
      const [x, y] = q.shift();
      if (x === bone[0] && y === bone[1]) return true;
      for (const [dx, dy] of Object.values(dirs)) {
        const nx = x + dx, ny = y + dy, k = key(nx, ny);
        if (nx >= 0 && ny >= 0 && nx < C && ny < R && !seen.has(k) && !bushes.has(k)) { seen.add(k); q.push([nx, ny]); }
      }
    }
    return false;
  }
  function setUp() {
    bushes = new Set();
    if (level === 1) {
      const y = Math.floor(rand(0, R));
      const left = Math.random() < 0.5;
      pup = [left ? 1 : C - 2, y]; bone = [left ? C - 2 : 1, y];
      if (Math.random() < 0.4) { const x = Math.floor(rand(0, C)); pup = [x, 0]; bone = [x, R - 1]; }
    } else {
      do {
        pup = [Math.floor(rand(0, C)), Math.floor(rand(0, R))];
        bone = [Math.floor(rand(0, C)), Math.floor(rand(0, R))];
      } while (pup[0] === bone[0] || pup[1] === bone[1] || Math.abs(pup[0] - bone[0]) + Math.abs(pup[1] - bone[1]) < 4);
      if (level === 3) {
        do {
          bushes = new Set();
          for (let i = 0; i < 8; i++) bushes.add(key(Math.floor(rand(0, C)), Math.floor(rand(0, R))));
          bushes.delete(key(...pup)); bushes.delete(key(...bone));
        } while (!reachable());
      }
    }
    draw();
  }
  function draw() {
    cells.forEach((c) => { c.textContent = ""; c.classList.remove("paw"); });
    bushes.forEach((k) => { const [x, y] = k.split(",").map(Number); at(x, y).textContent = "🌳"; });
    at(...bone).textContent = "🦴";
    at(...pup).textContent = "🐶";
    kb.glow(level === 1 ? way() : null);
  }
  onKeys((k) => {
    if (!ctx.alive() || !dirs[k]) return;
    kb.press(k);
    const [dx, dy] = dirs[k];
    const nx = pup[0] + dx, ny = pup[1] + dy;
    if (nx < 0 || ny < 0 || nx >= C || ny >= R || bushes.has(key(nx, ny))) {
      animate(at(...pup), "wiggle"); sfx.bump();
      ctx.say(bushes.has(key(nx, ny)) ? "Bump! A bush." : "Bump! The edge.", false);
      ctx.miss(k);
      return;
    }
    at(...pup).textContent = ""; at(...pup).classList.add("paw");
    pup = [nx, ny];
    at(...pup).textContent = "🐶"; at(...pup).classList.remove("paw");
    sfx.click();
    if (nx === bone[0] && ny === bone[1]) {
      sfx.chime(); animate(at(...pup), "bounce");
      const [x, y] = centre(at(...pup)); sparks(x, y, "🐾", 6);
      kb.glow(null);
      const last = ctx.hit(k);
      ctx.say("Woof! The puppy found the bone!", false);
      if (!last) later(setUp, 1800);
    } else {
      ctx.say(k[0].toUpperCase() + k.slice(1) + "!", false);
      if (level === 1) kb.glow(way()); // keep pointing the right way
    }
  });
  const way = () => (pup[0] < bone[0] ? "right" : pup[0] > bone[0] ? "left" : pup[1] < bone[1] ? "down" : "up");
  setUp();
  ctx.say(GAME.arrows.intro);
  ctx.idle(() => {
    const d = way();
    kb.glow(d);
    ctx.say(`The bone is ${d === "up" ? "up" : d === "down" ? "down" : "to the " + d}. Press the ${d} arrow.`);
  }, 9000);
  window.__games.puppy = () => ({ pup, bone, bushes: [...bushes] });
};

// --- Type a word: picture, then its letters. 1: three-letter words, the
// next key glows. 2: three or four letters, glow only if stuck. 3: slips
// are typed like real typing, so she fixes them with delete, then presses
// return to send the word.
const WORDS3 = [["cat", "🐱"], ["dog", "🐶"], ["sun", "☀️"], ["bus", "🚌"], ["hat", "👒"], ["pig", "🐷"], ["cup", "☕"],
  ["bed", "🛏️"], ["egg", "🥚"], ["fox", "🦊"], ["bee", "🐝"], ["cow", "🐮"], ["owl", "🦉"], ["ant", "🐜"], ["van", "🚐"], ["box", "📦"]];
const WORDS4 = [["fish", "🐟"], ["frog", "🐸"], ["duck", "🦆"], ["star", "⭐"], ["moon", "🌙"], ["cake", "🎂"], ["ship", "🚢"],
  ["tree", "🌳"], ["bear", "🐻"], ["lion", "🦁"], ["kite", "🪁"], ["milk", "🥛"], ["sock", "🧦"], ["boat", "⛵"], ["bird", "🐦"]];
GAME.words.start = (ctx) => {
  const { stage, level } = ctx;
  const kb = kbArea(stage, 54);
  const own = CONFIG.words.map((w) => [w.word, w.emoji, w.say]);
  const pool = level === 1 ? WORDS3 : WORDS3.concat(WORDS4);
  const box = h("div", { class: "word" });
  stage.append(box);
  let word, emoji, spoken, pos, typed, hintT, recent = [];
  const spell = (w) => w.split("").map(letterName).join(", ");
  prefetch(pool.map(([w]) => `Type ${w}.`), pool.map(([w]) => `${spell(w)}. ${w}!`));
  function next() {
    // Her own words (her name...) come up now and then, from level 2.
    const mine = level >= 2 && own.length && Math.random() < 0.3;
    let w; do { w = mine ? pick(own) : pick(pool); } while (recent.includes(w[0]) && !mine);
    [word, emoji, spoken] = [w[0], w[1], w[2] || w[0]];
    recent = [word, ...recent].slice(0, 4);
    pos = 0; typed = [];
    render();
    ctx.say(`Type ${spoken}.`);
    hintSoon();
  }
  function hintSoon() {
    clearTimeout(hintT);
    kb.glow(null);
    const want = pos < word.length ? word[pos] : "return";
    if (level === 1) kb.glow(want);
    else hintT = later(() => kb.glow(typed.length > pos ? "delete" : want), 6000);
  }
  function render() {
    const tiles = word.split("").map((l, i) => {
      const t = typed[i];
      const cls = t === undefined ? (i === pos ? "t now" : "t") : t === l && i < pos ? "t done" : "t bad";
      return h("div", { class: cls }, t === undefined ? l : t);
    });
    // extra wrong letters (level 3) show after the word
    for (let i = word.length; i < typed.length; i++) tiles.push(h("div", { class: "t bad" }, typed[i]));
    if (level === 3 && pos === word.length && typed.length === word.length) tiles.push(h("div", { class: "t ret now" }, "⏎"));
    box.replaceChildren(h("div", { class: "pic" }, emoji), h("div", { class: "tiles" }, tiles));
  }
  function complete() {
    kb.glow(null);
    sfx.chime();
    const [x, y] = centre(box); sparks(x, y, "⭐", 9);
    const last = ctx.hit();
    ctx.say(`${spell(word)}. ${spoken}!`, false);
    if (!last) later(next, 2600);
    word = null;
  }
  onKeys((k) => {
    if (!ctx.alive() || !word) return;
    kb.press(k);
    if (level === 3) { // real typing: slips stay until deleted
      if (k === "delete") { if (typed.length) { typed.pop(); pos = Math.min(pos, typed.length); sfx.munch(); } }
      else if (k === "return") {
        if (pos === word.length && typed.length === word.length) return complete();
        sfx.bump(); ctx.say("Not yet! Finish the word first.", false);
      } else if (/^[a-z]$/.test(k)) {
        typed.push(k);
        if (typed.length - 1 === pos && k === word[pos]) { pos++; record(k, true); sfx.click(); }
        else { record(word[Math.min(pos, word.length - 1)], false); sfx.bump(); ctx.say("Oops! Press delete to rub it out.", false); kb.glow("delete"); }
        if (pos === word.length && typed.length === word.length) ctx.say("Now press return to send it!", false);
      }
      render(); hintSoon();
      if (typed.length > pos) kb.glow("delete");
      else if (pos === word.length) kb.glow("return");
      return;
    }
    if (!/^[a-z]$/.test(k)) return;
    if (k === word[pos]) {
      typed[pos] = k; pos++; record(k, true); sfx.click();
      render();
      if (pos === word.length) complete(); else hintSoon();
    } else {
      record(word[pos], false); kb.oops(k); sfx.bump();
      ctx.say(`That's ${letterName(k)}. Look for ${letterName(word[pos])}.`, false);
      if (level > 1) kb.glow(word[pos]);
    }
  });
  // Letters count towards her tricky-keys list; the round counts words.
  const record = (l, ok) => (ok ? ctx.good(l) : ctx.miss(l));
  next();
  ctx.idle(() => { if (word) { ctx.say(`Type ${spoken}.`); kb.glow(pos < word.length ? word[pos] : "return"); } }, 10000);
  window.__games.word = () => ({ word, pos, typed: typed && typed.slice() });
};

// ------------------------------------------------------------------ start
Promise.all([
  fetch("config.json").then((r) => r.json()).then((c) => { CONFIG = { ...CONFIG, ...c }; }).catch(() => {}),
  fetch("progress.json").then((r) => r.json()).then((p) => { PROGRESS = p; }).catch(() => {}),
]).then(() => {
  const q = new URLSearchParams(location.search);
  const g = q.get("game");
  if (g && GAME[g]) play(g, Math.min(GAME[g].levels, Math.max(1, +q.get("level") || levelOf(g))));
  else home();
  window.__games.ready = true;
});
window.__games.play = (id, level) => play(id, level);
window.__games.home = () => home();
