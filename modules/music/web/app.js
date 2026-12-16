// Music Time for a young child: a piano with coloured keys, and games for
// listening, copying tunes, keeping a beat and playing songs.
//
// Everything with a right answer is decided by this code: it makes each
// tune and rhythm, plays it, and checks what she played. No language model
// is involved. All sound is made here with Web Audio (no samples, no delay
// from the network); the server only turns the sentences written here into
// speech in the tutor's voice (/speak).
//
// She can't read yet, so every game is driven by voice, pictures and
// colours: each key has a colour, a picture and the laptop letter to press.
"use strict";

// ------------------------------------------------------------------ setup
const $ = (sel, el = document) => el.querySelector(sel);
const screenEl = $("#screen");
const titleEl = $("#title");
const starsEl = $("#stars");
const T = window.__music = {}; // for tests

let CONFIG = { noteNames: "none", blackKeys: true, volume: 0.8 };
let cleanup = []; // timers and listeners of the current screen
let screenToken = 0; // changes on every screen change; late callbacks check it
let keyHandler = null; // the current screen's keyboard handler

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
function rich(text) {
  return text.split(/\*\*(.+?)\*\*/).map((part, i) => (i % 2 ? h("b", {}, part) : part));
}
const plain = (text) => text.replace(/\*\*/g, "");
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
const sleep = (ms) => new Promise((r) => later(r, ms));
const NUMBERS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
  "eleven", "twelve"];
const num = (n) => NUMBERS[n] || String(n);

// ----------------------------------------------------------------- speech
// Sentences are spoken in the tutor's voice by the server; the browser's
// own voice is the fallback if the server can't speak.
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
const prefetch = (...texts) => texts.forEach((t) => audioFor(plain(t)).catch(() => {}));

let pending = []; // resolvers of sentences still playing
function hush() {
  speechSerial++;
  if (current) { current.pause(); current = null; }
  // A sentence cut short still counts as finished, so nothing waits forever.
  pending.forEach((r) => r());
  pending = [];
  if (window.speechSynthesis) speechSynthesis.cancel();
}

// Resolves when finished (or stopped).
function say(text, remember = true) {
  text = plain(text);
  T.lastSaid = text;
  if (remember) lastSaid = text;
  hush();
  const serial = speechSerial;
  return audioFor(text).then(
    (url) => new Promise((resolve) => {
      if (serial !== speechSerial) return resolve();
      pending.push(resolve);
      const a = new Audio(url);
      current = a;
      a.onended = a.onerror = () => resolve();
      a.play().catch(() => resolve());
      // Never let a stuck audio file stall a game: give up well after the
      // sentence should have finished.
      setTimeout(resolve, 4000 + text.length * 120);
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

// Hovering a big button says what it is, for a child who can't read it.
function talkHover(el, text) {
  let t = null;
  el.addEventListener("pointerenter", () => { t = setTimeout(() => say(text, false), 450); });
  el.addEventListener("pointerleave", () => clearTimeout(t));
  el.addEventListener("pointerdown", () => clearTimeout(t));
  prefetch(text);
  return el;
}

// ------------------------------------------------------------------ notes
// Eight white keys, middle C up to the next C, in rainbow order (the usual
// colours of children's bells and boomwhackers). Each has a picture, so a
// hint can say "the yellow lemon", and a laptop key on the home row.
const NOTES = [
  { midi: 60, colour: "#ff5a6e", pic: "🍎", hint: "the red apple", key: "a", letter: "C", sol: "do" },
  { midi: 62, colour: "#ff9a3c", pic: "🍊", hint: "the orange", key: "s", letter: "D", sol: "re" },
  { midi: 64, colour: "#ffe261", pic: "🍋", hint: "the yellow lemon", key: "d", letter: "E", sol: "mi" },
  { midi: 65, colour: "#7ddc6a", pic: "🐸", hint: "the green frog", key: "f", letter: "F", sol: "fa" },
  { midi: 67, colour: "#40c4d4", pic: "🐳", hint: "the blue whale", key: "g", letter: "G", sol: "so" },
  { midi: 69, colour: "#9d86ff", pic: "🍇", hint: "the purple grapes", key: "h", letter: "A", sol: "la" },
  { midi: 71, colour: "#f07ccb", pic: "🌸", hint: "the pink flower", key: "j", letter: "B", sol: "ti" },
  { midi: 72, colour: "#ff5a6e", pic: "🍓", hint: "the red strawberry", key: "k", letter: "C", sol: "do" },
];
// Black keys sit after these white keys, on the row above (W E, T Y U).
const BLACKS = [
  { after: 0, midi: 61, key: "w" }, { after: 1, midi: 63, key: "e" },
  { after: 3, midi: 66, key: "t" }, { after: 4, midi: 68, key: "y" }, { after: 5, midi: 70, key: "u" },
];
const KEY_TO_WHITE = {};
NOTES.forEach((n, i) => { KEY_TO_WHITE[n.key] = i; KEY_TO_WHITE[String(i + 1)] = i; });
const KEY_TO_BLACK = {};
BLACKS.forEach((b, i) => { KEY_TO_BLACK[b.key] = i; });

// ------------------------------------------------------------------ sound
let ctx = null;
let master = null;
function audio() {
  if (!ctx) {
    ctx = new AudioContext({ latencyHint: "interactive" });
    const comp = ctx.createDynamicsCompressor();
    comp.threshold.value = -14;
    comp.ratio.value = 4;
    master = ctx.createGain();
    master.gain.value = 0.6 * (CONFIG.volume ?? 0.8);
    master.connect(comp).connect(ctx.destination);
  }
  if (ctx.state === "suspended") ctx.resume();
  return ctx;
}
// Browsers may hold sound back until the first touch or key.
for (const ev of ["pointerdown", "keydown"]) window.addEventListener(ev, () => audio(), { capture: true });

const freq = (midi) => 440 * 2 ** ((midi - 69) / 12);

// Each instrument is a few sine/triangle/square partials with an envelope:
// cheap enough for the laptop's old CPU, and no samples to download.
const INSTRUMENTS = {
  piano: { emoji: "🎹", name: "piano", held: true, attack: 0.004, decay: 1.4, release: 0.25,
    partials: [[1, 1, "triangle"], [2, 0.4, "sine"], [3, 0.15, "sine"], [4, 0.06, "sine"]], cutoff: 5000 },
  xylophone: { emoji: "🪵", name: "xylophone", held: false, attack: 0.002, decay: 0.35, release: 0.2,
    partials: [[1, 1, "sine"], [4, 0.35, "sine"], [9.8, 0.08, "sine"]], octave: 12 },
  bells: { emoji: "🔔", name: "bells", held: false, attack: 0.002, decay: 2.2, release: 0.6,
    partials: [[1, 1, "sine"], [2.76, 0.45, "sine"], [5.4, 0.22, "sine"], [8.93, 0.1, "sine"]], octave: 12 },
  robot: { emoji: "🤖", name: "robot", held: true, attack: 0.01, decay: 30, release: 0.12,
    partials: [[1, 0.5, "square"], [1.006, 0.35, "sawtooth"]], cutoff: 1800, vibrato: 6 },
};
let instrument = "piano";
try { instrument = INSTRUMENTS[localStorage.getItem("music-instrument")] ? localStorage.getItem("music-instrument") : "piano"; } catch {}

// Starts a note; returns a voice with stop(). `when` is in audio time.
function noteOn(midi, inst = instrument, when = 0, vel = 1) {
  const c = audio();
  const I = INSTRUMENTS[inst];
  const t = Math.max(c.currentTime, when);
  const out = c.createGain();
  const peak = 0.3 * vel;
  out.gain.setValueAtTime(0, t);
  out.gain.linearRampToValueAtTime(peak, t + I.attack);
  out.gain.setTargetAtTime(0, t + I.attack, I.decay / 4);
  let last = out;
  if (I.cutoff) {
    const f = c.createBiquadFilter();
    f.type = "lowpass";
    f.frequency.value = I.cutoff;
    out.connect(f);
    last = f;
  }
  last.connect(master);
  const f0 = freq(midi + (I.octave || 0));
  const oscs = I.partials.map(([ratio, amp, type]) => {
    const o = c.createOscillator();
    o.type = type;
    o.frequency.value = f0 * ratio;
    const g = c.createGain();
    g.gain.value = amp / (ratio > 1 ? 1 + Math.log2(ratio) * 0.3 : 1);
    o.connect(g).connect(out);
    o.start(t);
    return o;
  });
  if (I.vibrato) {
    const lfo = c.createOscillator();
    const depth = c.createGain();
    lfo.frequency.value = I.vibrato;
    depth.gain.value = f0 * 0.01;
    lfo.connect(depth);
    oscs.forEach((o) => depth.connect(o.frequency));
    lfo.start(t);
    oscs.push(lfo);
  }
  const natural = t + I.attack + I.decay * 2.5;
  oscs.forEach((o) => o.stop(natural));
  let stopped = false;
  return {
    stop(at = 0) {
      if (stopped || !I.held) return;
      stopped = true;
      const s = Math.max(c.currentTime, at);
      // The decay already running carries on until s; the release then
      // starts from wherever it has got to.
      out.gain.cancelScheduledValues(s);
      out.gain.setTargetAtTime(0, s, I.release / 3);
      oscs.forEach((o) => { try { o.stop(s + I.release * 2); } catch {} });
    },
  };
}

// A short note at a set time (tunes, demos).
function playNote(midi, when, dur, inst = instrument, vel = 1) {
  const t = Math.max(audio().currentTime, when);
  const v = noteOn(midi, inst, t, vel);
  v.stop(t + dur * 0.9);
}

// A soft drum (a pitch-dropping tom with a little noise).
let noiseBuf = null;
function drum(when = 0, accent = 1) {
  const c = audio();
  const t = Math.max(c.currentTime, when);
  const o = c.createOscillator();
  const g = c.createGain();
  o.frequency.setValueAtTime(190, t);
  o.frequency.exponentialRampToValueAtTime(70, t + 0.18);
  g.gain.setValueAtTime(0.9 * accent, t);
  g.gain.exponentialRampToValueAtTime(0.001, t + 0.35);
  o.connect(g).connect(master);
  o.start(t);
  o.stop(t + 0.4);
  if (!noiseBuf) {
    noiseBuf = c.createBuffer(1, c.sampleRate * 0.1, c.sampleRate);
    const d = noiseBuf.getChannelData(0);
    for (let i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1;
  }
  const n = c.createBufferSource();
  n.buffer = noiseBuf;
  const ng = c.createGain();
  const bp = c.createBiquadFilter();
  bp.type = "bandpass";
  bp.frequency.value = 1800;
  ng.gain.setValueAtTime(0.25 * accent, t);
  ng.gain.exponentialRampToValueAtTime(0.001, t + 0.06);
  n.connect(bp).connect(ng).connect(master);
  n.start(t);
}
// A wood-block tick for counting in.
function tick(when = 0) {
  const c = audio();
  const t = Math.max(c.currentTime, when);
  const o = c.createOscillator();
  const g = c.createGain();
  o.frequency.value = 1250;
  g.gain.setValueAtTime(0.35, t);
  g.gain.exponentialRampToValueAtTime(0.001, t + 0.07);
  o.connect(g).connect(master);
  o.start(t);
  o.stop(t + 0.1);
}
function jingle() {
  const t = audio().currentTime + 0.03;
  [60, 64, 67, 72].forEach((m, i) => playNote(m + 12, t + i * 0.1, i === 3 ? 0.6 : 0.12, "bells", 0.7));
}

// Audio time -> page time (performance.now) for lights and tap checks.
function audioToPerf(at) {
  const c = audio();
  return performance.now() + (at - c.currentTime + (c.outputLatency || c.baseLatency || 0)) * 1000;
}
function atAudio(at, fn) { later(fn, Math.max(0, audioToPerf(at) - performance.now())); }

// ------------------------------------------------------------------ stars
const STORE = "music-stars";
function loadStars() {
  try { return JSON.parse(localStorage.getItem(STORE)) || {}; } catch { return {}; }
}
function addStar(id, n = 1) {
  const st = loadStars();
  st[id] = (st[id] || 0) + n;
  try { localStorage.setItem(STORE, JSON.stringify(st)); } catch {}
  showStars();
}
const totalStars = () => Object.values(loadStars()).reduce((a, b) => a + b, 0);
function showStars() { const n = totalStars(); starsEl.textContent = n ? `⭐ ${n}` : ""; }
const starsFor = (prefix) => Object.entries(loadStars())
  .filter(([k]) => k === prefix || k.startsWith(prefix + ":")).reduce((a, [, v]) => a + v, 0);

// Remembers which games she has met, so the long "how to play" is said once.
function firstTime(id) {
  const k = "music-seen-" + id;
  try { if (localStorage.getItem(k)) return false; localStorage.setItem(k, "1"); } catch {}
  return true;
}

// --------------------------------------------------------------- screens
function setScreen(title, ...kids) {
  cleanup.forEach((f) => f());
  cleanup = [];
  keyHandler = null;
  screenToken++;
  hush();
  titleEl.textContent = title;
  screenEl.replaceChildren(...kids);
  T.screen = title;
  return screenToken;
}
const alive = (tok) => tok === screenToken;

window.addEventListener("keydown", (e) => {
  if (e.ctrlKey || e.altKey || e.metaKey) return;
  // Stop Firefox's quick-find (' and /) and friends from opening in the kiosk.
  if (e.key.length === 1 || e.key === "Enter" || e.key === "Backspace") e.preventDefault();
  if (e.repeat || !keyHandler) return;
  keyHandler(e.key.toLowerCase(), true, e);
});
window.addEventListener("keyup", (e) => {
  if (keyHandler) keyHandler(e.key.toLowerCase(), false, e);
});

// The keyboard on screen: eight coloured keys, plus black keys if wanted.
// onNote(i, down, black) is called for her presses (laptop key or tap).
function keyboard({ black = false, onNote }) {
  const W = 132, G = 10, PAD = 6;
  const label = (n) => (CONFIG.noteNames === "letters" ? n.letter : CONFIG.noteNames === "solfege" ? n.sol : "");
  const whites = NOTES.map((n, i) => h("button", { class: "key", style: `--k:${n.colour}`, "aria-label": n.hint },
    h("div", { class: "pic" }, n.pic), h("div", { class: "nm" }, label(n)), h("div", { class: "cap" }, n.key)));
  const blacks = black && CONFIG.blackKeys !== false
    ? BLACKS.map((b) => h("button", {
      class: "black", "aria-label": "black key",
      style: `left:${PAD + (b.after + 1) * W + b.after * G + G / 2 - 42}px`,
    }, h("div", { class: "cap" }, b.key)))
    : [];
  const el = h("div", { class: blacks.length ? "kb" : "kb game" }, whites, blacks);
  const held = new Map(); // "w3" / "b1" -> true while down
  let allowed = null; // null = all white keys

  function press(i, isBlack, down) {
    const id = (isBlack ? "b" : "w") + i;
    const keyEl = isBlack ? blacks[i] : whites[i];
    if (!keyEl) return;
    if (down) {
      if (held.has(id)) return;
      if (!isBlack && allowed && !allowed.has(i)) return;
      held.set(id, true);
      keyEl.classList.add("down");
      if (!isBlack) floaty(i);
    } else {
      if (!held.has(id)) return;
      held.delete(id);
      keyEl.classList.remove("down");
    }
    onNote(i, down, isBlack);
  }
  whites.forEach((k, i) => {
    k.addEventListener("pointerdown", (e) => { k.setPointerCapture?.(e.pointerId); press(i, false, true); });
    k.addEventListener("pointerup", () => press(i, false, false));
    k.addEventListener("pointercancel", () => press(i, false, false));
    k.addEventListener("lostpointercapture", () => press(i, false, false));
  });
  blacks.forEach((k, i) => {
    k.addEventListener("pointerdown", (e) => { e.stopPropagation(); k.setPointerCapture?.(e.pointerId); press(i, true, true); });
    k.addEventListener("pointerup", () => press(i, true, false));
    k.addEventListener("lostpointercapture", () => press(i, true, false));
  });
  function floaty(i) {
    const f = h("div", { class: "floaty", style: `left:${PAD + i * (W + G) + 34}px;top:-20px;color:${NOTES[i].colour}` },
      pick(["♪", "♫", "♩", "♬"]));
    el.append(f);
    setTimeout(() => f.remove(), 1500);
  }
  return {
    el,
    // For screens: true if this key belongs to the keyboard (and was handled).
    key(k, down) {
      if (k in KEY_TO_WHITE) { press(KEY_TO_WHITE[k], false, down); return true; }
      if (blacks.length && k in KEY_TO_BLACK) { press(KEY_TO_BLACK[k], true, down); return true; }
      return false;
    },
    releaseAll() { for (const id of [...held.keys()]) press(+id.slice(1), id[0] === "b", false); },
    light(i, on = true) { whites[i].classList.toggle("down", on); },
    flash(i, ms = 300) { whites[i].classList.add("down"); floaty(i); setTimeout(() => whites[i].classList.remove("down"), ms); },
    glow(i) { whites.forEach((k, j) => k.classList.toggle("glow", j === i)); },
    mark(i, cls, ms = 450) { whites[i].classList.add(cls); setTimeout(() => whites[i].classList.remove(cls), ms); },
    allow(set) {
      allowed = set ? new Set(set) : null;
      whites.forEach((k, j) => k.classList.toggle("off", !!allowed && !allowed.has(j)));
    },
    blackEl: (i) => blacks[i],
    whiteEl: (i) => whites[i],
  };
}

// Plays a list of [noteIndex, beats] on the keyboard with lights; resolves
// when done. onStep(k) is called as note k sounds.
function playOnKeys(kb, notes, { beat = 0.5, inst = instrument, onStep } = {}) {
  const tok = screenToken;
  const c = audio();
  let t = c.currentTime + 0.15;
  notes.forEach(([i, beats], k) => {
    const dur = beats * beat;
    playNote(NOTES[i].midi, t, Math.min(dur, 1.2), inst);
    atAudio(t, () => { if (alive(tok)) { kb.light(i, true); onStep && onStep(k); } });
    atAudio(t + Math.min(dur * 0.85, 0.5), () => alive(tok) && kb.light(i, false));
    t += dur;
  });
  return new Promise((resolve) => atAudio(t, resolve));
}

// --------------------------------------------------------- facts & ideas
// Little true things about music, one at the end of each game.
const FACTS = [
  "Big things make low sounds, and little things make high sounds. That's why an elephant sounds low and a tiny bird sounds high!",
  "Our keys go up like a rainbow: red, orange, yellow, green, blue, purple, pink. Each one sounds a little higher.",
  "Notes have names, like people do! Do, re, mi, fa, so, la, ti, and back to do.",
  "Your heart has a beat, just like music. Put your hand on your chest and feel it go ba-bump, ba-bump.",
  "When you hum, your throat wobbles very fast. Put your fingers on your neck and hum. Can you feel it buzz?",
  "A drum makes its sound when its skin wobbles very fast. That wobble is called a vibration.",
  "Twinkle Twinkle Little Star and Baa Baa Black Sheep use the very same tune. Try singing one to the other!",
  "The lyrebird is an Australian bird that can copy nearly any sound it hears, even a camera click!",
  "When you copy a sound, that's called an echo. Shout hello in a big empty room and you might hear one!",
  "Some music is fast and makes us want to jump. Some is slow and makes us feel sleepy.",
  "A real piano has eighty-eight keys! When you press one, a little hammer inside hits a string.",
  "Music can be loud or soft. Loud is called forte, and soft is called piano. That's where the piano got its name!",
];
let factBag = [];
function fact() {
  if (!factBag.length) factBag = shuffle(FACTS);
  return factBag.pop();
}

// ------------------------------------------------------------------ games
const GAMES = [
  { id: "piano", emoji: "🎹", name: "Piano", colour: "var(--pink)", say: "Piano. Play anything you like!", open: () => pianoScreen() },
  { id: "copy", emoji: "🦜", name: "Copy me", colour: "var(--mint)", say: "Copy me. Listen to a tune, then play it back.", open: () => levelScreen("copy") },
  { id: "beat", emoji: "🥁", name: "Drum beat", colour: "var(--yellow)", say: "Drum beat. Tap the drum along with me.", open: () => levelScreen("beat") },
  { id: "updown", emoji: "🐦", name: "Up or down", colour: "var(--blue)", say: "Up or down. Listen: does the music go up high, or down low?", open: () => levelScreen("updown") },
  { id: "songs", emoji: "⭐", name: "Songs", colour: "var(--purple)", say: "Songs. Follow the lights and play a real song.", open: () => songsScreen() },
];
const game = (id) => GAMES.find((g) => g.id === id);

const LEVELS = {
  copy: [
    { emoji: "🐣", name: "Three keys", sub: "short tunes", keys: [0, 2, 4], lengths: [2, 2, 3, 3, 3], beat: 0.6 },
    { emoji: "🐥", name: "Five keys", sub: "longer tunes", keys: [0, 1, 2, 3, 4], lengths: [3, 3, 4, 4, 4], beat: 0.55 },
    { emoji: "🦅", name: "All the keys", sub: "the longest tunes", keys: [0, 1, 2, 3, 4, 5, 6, 7], lengths: [3, 4, 4, 5, 5], beat: 0.5 },
  ],
  beat: [
    { emoji: "💓", name: "Keep the beat", sub: "tap with the drum" },
    { emoji: "🥁", name: "Copy the drum", sub: "long and short beats" },
    { emoji: "🐇", name: "Quick beats", sub: "ti-ti, the fast ones" },
  ],
  updown: [
    { emoji: "🐘", name: "Big jumps", sub: "very high or very low", gaps: [5, 6, 7] },
    { emoji: "🦒", name: "Smaller jumps", sub: "a bit trickier", gaps: [2, 3, 4] },
    { emoji: "🐜", name: "Tiny steps", sub: "next-door notes", gaps: [1] },
  ],
};
const ROUND = 5;

// ------------------------------------------------------------------- home
function homeScreen() {
  const tok = setScreen("Music Time 🎵");
  const tiles = GAMES.map((g) => talkHover(h("button", { class: "tile", style: `--c:${g.colour}`, onclick: () => g.open() },
    h("div", { class: "emoji" }, g.emoji), g.name,
    h("div", { class: "got" }, g.id === "piano" ? "" : starsFor(g.id) ? `⭐ ${starsFor(g.id)}` : "")), g.say));
  screenEl.append(h("div", { class: "tiles" }, tiles));
  // The home row plays notes here too, just for fun.
  keyHandler = (k, down) => {
    if (down && k in KEY_TO_WHITE) playNote(NOTES[KEY_TO_WHITE[k]].midi, 0, 0.4);
  };
  later(() => alive(tok) && say("Music time! Pick a game. Touch a picture to hear its name."), 300);
}

function levelScreen(id) {
  const g = game(id);
  setScreen(`${g.emoji} ${g.name}`);
  const st = loadStars();
  const tiles = LEVELS[id].map((lv, n) => talkHover(
    h("button", { class: "tile", style: `--c:${g.colour}`, onclick: () => startGame(id, n) },
      h("div", { class: "emoji" }, lv.emoji), lv.name, h("small", {}, lv.sub),
      h("div", { class: "got" }, st[`${id}:${n}`] ? `⭐ ${st[`${id}:${n}`]}` : "")),
    `${lv.name}. ${lv.sub}.`));
  screenEl.append(h("div", { class: "levels" }, tiles));
  const easiest = { copy: "baby bird", beat: "heart", updown: "elephant" }[id];
  say(`${g.say} Pick a level. The ${easiest} is the easiest.`);
}

function startGame(id, n) {
  if (id === "copy") copyGame(n);
  else if (id === "beat") beatGame(n);
  else if (id === "updown") upDownGame(n);
}

// The end of a round: stars, a fact, and ideas for what to try next.
const NEXT_IDEAS = {
  copy: ["songs", "piano", "updown"],
  beat: ["songs", "copy", "piano"],
  updown: ["copy", "piano", "songs"],
  songs: ["copy", "beat", "piano"],
};
const OFF_SCREEN = {
  copy: "Here's one for later: hum a tune to a grown-up and see if they can copy you!",
  beat: "Here's one for later: put on a song you like and clap along to its beat.",
  updown: "Here's one for later: make your voice go up high like a bird, then down low like an elephant.",
  songs: "Here's one for later: sing the song you just played, and clap along as you sing.",
};
function endScreen(id, got, total, again, title) {
  const tok = setScreen(title || `${game(id).emoji} ${game(id).name}`);
  const word = id === "songs" ? "You played the whole song! Here's a star." : got === total ? `Wow, all ${num(total)} stars!` : got >= total - 2 && got > 0 ? `Great playing! You got ${num(got)} stars!`
    : got > 0 ? `Good try! You got ${got === 1 ? "one star" : num(got) + " stars"}. Practice makes it easier.`
    : "Good try! That one is tricky. Let's practise it again soon.";
  const f = fact();
  const ideas = NEXT_IDEAS[id].map(game);
  const ideaSay = `What next? You could try ${ideas[0].name}, ${ideas[1].name}, or ${ideas[2].name}.`;
  screenEl.append(
    h("div", { class: "big-emoji pop" }, got === total ? "🏆" : got > 0 ? "🌟" : "🌈"),
    h("div", { class: "prompt" }, word),
    h("div", { class: "sub" }, "🎵 " + f),
    h("div", { class: "row" },
      h("button", { class: "pill", style: "--c:var(--mint)", onclick: again }, "🔁 Again"),
      h("button", { class: "pill ghost", style: "--c:var(--purple)", onclick: () => (LEVELS[id] ? levelScreen(id) : songsScreen()) }, "🪜 Levels")),
    h("div", { class: "row" }, ideas.map((g) => talkHover(
      h("button", { class: "tile small", style: `--c:${g.colour}`, onclick: () => g.open() }, h("div", { class: "emoji" }, g.emoji), g.name), g.say))),
  );
  if (got === total) jingle();
  (async () => {
    await say(word);
    if (!alive(tok)) return;
    await say(`Did you know? ${f}`);
    if (!alive(tok)) return;
    await say(ideaSay);
    if (!alive(tok)) return;
    await say(OFF_SCREEN[id]);
    lastSaid = `${word} ${ideaSay}`;
  })();
  T.end = { id, got, total };
}

// ------------------------------------------------------------------ piano
const IDEAS = [
  "Try playing every key from the red apple to the red strawberry. Hear the music climb up, like walking up stairs!",
  "Now go back down, from the strawberry to the apple. Down, down, down the stairs!",
  "Try the bells. Press the bell button, then play. Bells ring for a long time.",
  "Press the apple, the lemon and the whale all together. That's called a chord. It sounds happy!",
  "Try the robot, and hold a key down. The robot keeps singing until you let go!",
  "Press the red circle to record your own song. Then press play to hear it back.",
  "The black keys sound a bit mysterious. Try them with the W, E, T, Y and U keys.",
  "Play one key very quickly, again and again. Then play it slowly. Fast music feels busy, and slow music feels calm.",
  "Can you play Hot Cross Buns? It goes lemon, orange, apple. Lemon, orange, apple!",
];
function pianoScreen() {
  const tok = setScreen("🎹 Piano");
  const voices = new Map(); // "w3" -> voice
  let rec = null; // { t0, events } while recording
  let myTune = null;
  try { myTune = JSON.parse(localStorage.getItem("music-mytune")); } catch {}
  let idle = 0;
  let ideaN = 0;

  const kb = keyboard({
    black: true,
    onNote(i, down, isBlack) {
      const id = (isBlack ? "b" : "w") + i;
      const midi = isBlack ? BLACKS[i].midi : NOTES[i].midi;
      if (down) {
        hush();
        idle = 0;
        voices.get(id)?.stop();
        voices.set(id, noteOn(midi));
        if (rec) rec.events.push([Math.round(performance.now() - rec.t0), midi, 1]);
      } else {
        voices.get(id)?.stop();
        voices.delete(id);
        if (rec) rec.events.push([Math.round(performance.now() - rec.t0), midi, 0]);
      }
    },
  });
  keyHandler = (k, down) => kb.key(k, down);

  const instButtons = Object.entries(INSTRUMENTS).map(([id, I]) => talkHover(h("button", {
    class: "round" + (id === instrument ? " on" : ""), "aria-label": I.name,
    onclick: () => {
      instrument = id;
      try { localStorage.setItem("music-instrument", id); } catch {}
      instButtons.forEach((b) => b.classList.toggle("on", b.getAttribute("aria-label") === I.name));
      const t = audio().currentTime + 0.05;
      [0, 2, 4].forEach((n, k) => playNote(NOTES[n].midi, t + k * 0.12, 0.3));
    },
  }, I.emoji), `The ${I.name}.`));
  const recBtn = h("button", { class: "round", "aria-label": "record", onclick: toggleRec }, "🔴");
  const playBtn = h("button", { class: "round", "aria-label": "play my song", onclick: playMine }, "▶️");
  const recLabel = h("div", { class: "rec" });
  talkHover(recBtn, "Record your own song.");
  talkHover(playBtn, "Play your song.");
  const updatePlay = () => { playBtn.disabled = !myTune || !myTune.length; playBtn.style.opacity = playBtn.disabled ? 0.4 : 1; };
  updatePlay();

  function toggleRec() {
    if (rec) {
      const events = rec.events;
      rec = null;
      recBtn.textContent = "🔴";
      recBtn.classList.remove("on");
      recLabel.textContent = "";
      if (events.some((e) => e[2])) {
        myTune = events;
        try { localStorage.setItem("music-mytune", JSON.stringify(myTune)); } catch {}
        updatePlay();
        say("Saved! Press the green play button to hear your song.");
      } else say("Nothing was played, so there's nothing to save. Try again!");
      return;
    }
    say("Recording! Play your song, then press the square to stop.").then(() => {
      if (!alive(tok)) return;
      rec = { t0: performance.now(), events: [] };
      recBtn.textContent = "⏹️";
      recBtn.classList.add("on");
      recLabel.textContent = "● REC";
      later(() => { if (rec) toggleRec(); }, 90000);
    });
  }
  function playMine() {
    if (!myTune) return;
    hush();
    const c = audio();
    const t0 = c.currentTime + 0.1;
    const live = new Map();
    for (const [ms, midi, on] of myTune) {
      const at = t0 + ms / 1000;
      const w = NOTES.findIndex((n) => n.midi === midi);
      if (on) {
        live.set(midi, noteOn(midi, instrument, at));
        if (w >= 0) atAudio(at, () => alive(tok) && kb.light(w, true));
      } else {
        live.get(midi)?.stop(at);
        if (w >= 0) atAudio(at, () => alive(tok) && kb.light(w, false));
      }
    }
    // A note still held when recording stopped ends with the recording.
    const end = t0 + (myTune.length ? myTune[myTune.length - 1][0] / 1000 : 0) + 0.5;
    live.forEach((v) => v.stop(end));
  }

  screenEl.append(
    h("div", { class: "tools" }, instButtons, h("div", { class: "sep" }), recBtn, playBtn, recLabel),
    kb.el,
    h("div", { class: "sub" }, "Press A S D F G H J K, or tap the colours. Black keys: W E T Y U."),
  );
  T.kb = kb;

  const intro = firstTime("piano")
    ? "This is your piano! Press the letter keys, or tap the colours. Try the red apple. Now try the strawberry. Which one sounds higher?"
    : pick(["Let's make music!", "Play me something!", "The piano is ready!"]);
  later(() => alive(tok) && say(intro), 300);
  prefetch(...IDEAS);
  // A new idea when she pauses for a while (examples of things to try).
  const iv = setInterval(() => {
    if (!alive(tok)) return;
    idle += 1;
    if (idle === 20 && !rec && ideaN < IDEAS.length) say(IDEAS[ideaN++]);
    if (idle > 20) idle = 0;
  }, 1000);
  cleanup.push(() => { clearInterval(iv); kb.releaseAll(); if (rec) rec = null; });
}

// --------------------------------------------------------------- copy me
// Tunes that move by steps and small jumps sound like music, and are
// easier to remember than random notes.
function makeTune(keys, len) {
  for (;;) {
    let p = Math.floor(Math.random() * keys.length);
    const tune = [p];
    while (tune.length < len) {
      const step = pick([-2, -1, -1, 1, 1, 2, 0]);
      p = Math.max(0, Math.min(keys.length - 1, p + step));
      tune.push(p);
    }
    const notes = tune.map((q) => keys[q]);
    // Not the same note three times in a row, and not one note only.
    if (new Set(notes).size > 1 && !notes.some((n, k) => k > 1 && n === notes[k - 1] && n === notes[k - 2])) return notes;
  }
}

function copyGame(level) {
  const lv = LEVELS.copy[level];
  const g = game("copy");
  const tok = setScreen(`${g.emoji} Copy me`);
  const tunes = lv.lengths.map((n) => makeTune(lv.keys, n));
  let k = 0; // tune number
  let got = 0;
  let pos = 0; // her place in the tune
  let misses = 0;
  let mode = "wait"; // "wait" | "copy" | "follow"

  const prompt = h("div", { class: "prompt" });
  const feedback = h("div", { class: "feedback" });
  const progress = h("div", { class: "progress" }, tunes.map(() => h("span", { class: "dot" }, "⭐")));
  const hear = h("button", { class: "pill ghost", style: "--c:var(--mint)", onclick: () => mode !== "wait" && play(true) }, "👂 Hear it again");
  talkHover(hear, "Hear it again.");
  const kb = keyboard({ onNote: (i, down) => down && pressed(i) });
  kb.allow(lv.keys);
  keyHandler = (key, down) => kb.key(key, down);
  screenEl.append(progress, prompt, kb.el, h("div", { class: "row" }, hear), feedback);
  const ask = (text) => { prompt.replaceChildren(...rich(text)); return say(text); };

  async function play(again = false) {
    mode = "wait";
    kb.glow(-1);
    pos = 0;
    await ask(again ? "Listen again…" : "**Listen**… 👂");
    if (!alive(tok)) return;
    await playOnKeys(kb, tunes[k].map((i) => [i, 1]), { beat: lv.beat });
    if (!alive(tok)) return;
    mode = "copy";
    T.copy = { tune: tunes[k], get mode() { return mode; } };
    prompt.replaceChildren(...rich("**Your turn!** 🦜"));
    say("Your turn!");
  }
  function pressed(i) {
    if (mode === "wait") { playNote(NOTES[i].midi, 0, 0.3, instrument, 0.5); return; }
    hush();
    playNote(NOTES[i].midi, 0, 0.45);
    const want = tunes[k][pos];
    if (i === want) {
      kb.mark(i, "right", 300);
      pos++;
      if (mode === "follow") kb.glow(tunes[k][pos] ?? -1);
      if (pos === tunes[k].length) done(mode === "copy");
      return;
    }
    kb.mark(i, "wrong", 500);
    if (mode === "follow") return; // the glowing key is the hint
    misses++;
    mode = "wait";
    const where = pos === 0 ? "at the start" : "next";
    if (misses === 1) {
      feedback.className = "feedback try";
      const text = `That was ${NOTES[i].hint}. My tune had ${NOTES[want].hint} ${where}. Let's listen again.`;
      feedback.textContent = text;
      later(() => say(text).then(() => alive(tok) && play(true)), 350);
    } else {
      feedback.className = "feedback try";
      const text = "Let's play it together. Follow the shining key!";
      feedback.textContent = text;
      later(() => say(text).then(() => {
        if (!alive(tok)) return;
        mode = "follow";
        pos = 0;
        T.copy = { tune: tunes[k], get mode() { return mode; } };
        kb.glow(tunes[k][0]);
        prompt.replaceChildren(...rich("Follow the **shining** key ✨"));
      }), 350);
    }
  }
  function done(star) {
    mode = "wait";
    kb.glow(-1);
    if (star) {
      got++;
      addStar(`copy:${level}`);
      progress.children[k].classList.add("done");
      jingle();
    }
    feedback.className = "feedback good";
    const text = star ? pick(["You copied it! ⭐", "Just like me! ⭐", "Perfect echo! ⭐", "Brilliant listening! ⭐"])
      : "You did it together! Now you know that tune.";
    feedback.textContent = text;
    say(text).then(() => {
      if (!alive(tok)) return;
      k++;
      misses = 0;
      feedback.textContent = "";
      if (k >= tunes.length) endScreen("copy", got, tunes.length, () => copyGame(level));
      else {
        if (tunes[k].length > tunes[k - 1].length) say("This one is a bit longer.").then(() => alive(tok) && play());
        else play();
      }
    });
  }
  T.copyGame = { tunes, press: pressed };
  prefetch("Your turn!", "Listen again…", "**Listen**… 👂");
  const intro = firstTime("copy")
    ? `I'll play a little tune, and you copy me, like an echo. Watch the keys light up, and listen. Then press the same keys in the same order.`
    : "Listen carefully, then copy me!";
  later(async () => { await ask(intro); if (alive(tok)) play(); }, 300);
}

// --------------------------------------------------------------- drum beat
// Patterns are lists of note lengths in beats: 1 = ta, 2 = ta-a (long),
// 0.5 = ti (a pair of quick ones), "r" = shh (a quiet beat, no tap).
const PATTERNS = [
  null,
  [[1, 1, 1, 1], [1, 1, 2], [2, 1, 1], [1, 2, 1], [1, "r", 1, 1], [2, 2], [1, 1, "r", 1], [1, 1, 1, "r"]],
  [[1, 0.5, 0.5, 1, 1], [0.5, 0.5, 0.5, 0.5, 1, 1], [1, 1, 0.5, 0.5, 1], [0.5, 0.5, 1, 0.5, 0.5, 1],
    [1, 0.5, 0.5, 2], [0.5, 0.5, 1, 1, "r"]],
];
const onsetsOf = (pat) => {
  const out = [];
  let t = 0;
  for (const d of pat) {
    if (d !== "r") out.push(t);
    t += d === "r" ? 1 : d;
  }
  return out;
};

// Her taps (seconds) against a pattern, at whatever speed she taps.
// Returns { ok, kind, index }. Exported for tests.
function checkRhythm(pat, taps) {
  const want = onsetsOf(pat);
  if (taps.length !== want.length) return { ok: false, kind: taps.length > want.length ? "more" : "fewer" };
  const t0 = taps[0];
  const span = want[want.length - 1];
  const beat = span > 0 ? (taps[taps.length - 1] - t0) / span : 0.6;
  if (beat < 0.25 || beat > 1.5) return { ok: false, kind: beat < 0.25 ? "rushed" : "slow" };
  for (let k = 1; k < want.length; k++) {
    const err = Math.abs(taps[k] - t0 - want[k] * beat);
    if (err > 0.3 * beat) return { ok: false, kind: "timing", index: k };
  }
  return { ok: true };
}
T.checkRhythm = checkRhythm;

function patternView(pat) {
  // One shape per note, in reading order; pairs of ti are joined by a bar.
  const items = [];
  const shapes = [];
  for (let k = 0; k < pat.length; k++) {
    const d = pat[k];
    if (d === 0.5 && pat[k + 1] === 0.5) {
      const a = h("div", { class: "beat short" });
      const b = h("div", { class: "beat short" });
      items.push(h("div", { class: "pair" }, a, b));
      shapes.push(a, b);
      k++;
    } else {
      const el = d === "r" ? h("div", { class: "beat rest" }, "🤫") : h("div", { class: "beat" + (d === 2 ? " long" : "") });
      items.push(el);
      shapes.push(el);
    }
  }
  return { el: h("div", { class: "beats" }, items), shapes };
}

function beatGame(level) {
  const g = game("beat");
  const tok = setScreen(`${g.emoji} ${LEVELS.beat[level].name}`);
  const prompt = h("div", { class: "prompt" });
  const feedback = h("div", { class: "feedback" });
  const progress = h("div", { class: "progress" }, Array.from({ length: ROUND }, () => h("span", { class: "dot" }, "⭐")));
  const drumEl = h("button", { class: "drum off", "aria-label": "drum" }, "🥁");
  const patBox = h("div", { class: "beats" });
  const hear = h("button", { class: "pill ghost", style: "--c:var(--yellow)", onclick: () => listening && level > 0 && show(true) }, "👂 Hear it again");
  screenEl.append(progress, prompt, patBox, drumEl, h("div", { class: "row" }, level > 0 ? hear : null), feedback);
  const ask = (text) => { prompt.replaceChildren(...rich(text)); return say(text); };

  let k = 0;
  let got = 0;
  let misses = 0;
  let listening = false; // her turn
  let taps = [];
  let onTap = null;
  let tapTimer = null;
  const pats = level > 0 ? shuffle(PATTERNS[level]).slice(0, ROUND) : null;
  const tempos = [92, 84, 100, 108, 76]; // keep the beat: some slower, some faster
  let view = null;

  function hit(e) {
    if (e) e.preventDefault();
    drum(0, 0.8);
    drumEl.classList.add("hit");
    setTimeout(() => drumEl.classList.remove("hit"), 110);
    if (onTap) onTap(performance.now());
  }
  drumEl.addEventListener("pointerdown", hit);
  keyHandler = (key, down) => { if (down && key !== "shift") hit(); };

  // ---- Keep the beat: tap along with eight drum beats.
  async function steady(again) {
    const bpm = tempos[k];
    const beat = 60 / bpm;
    const speed = bpm >= 100 ? "This one is faster!" : bpm <= 80 ? "This one is slow and sleepy." : "";
    await ask(again ? "Let's try that one again. Listen for the drum, and tap at the same time." : `${speed} Listen to the four clicks, then tap along with the drum! 🥁`.trim());
    if (!alive(tok)) return;
    const c = audio();
    const t0 = c.currentTime + 0.3;
    const expected = [];
    patBox.replaceChildren(...Array.from({ length: 8 }, () => h("div", { class: "beat short" })));
    for (let b = 0; b < 4; b++) {
      tick(t0 + b * beat);
      atAudio(t0 + b * beat, () => { drumEl.classList.add("tick"); setTimeout(() => drumEl.classList.remove("tick"), 120); });
    }
    for (let b = 0; b < 8; b++) {
      const at = t0 + (4 + b) * beat;
      drum(at, b % 4 === 0 ? 1 : 0.7);
      expected.push(audioToPerf(at));
      atAudio(at, () => { if (!alive(tok)) return; patBox.children[b].classList.add("lit"); drumEl.classList.add("tick"); setTimeout(() => drumEl.classList.remove("tick"), 120); });
    }
    drumEl.classList.remove("off");
    taps = [];
    onTap = (t) => taps.push(t);
    listening = true;
    atAudio(t0 + 12.5 * beat, () => {
      if (!alive(tok)) return;
      onTap = null;
      listening = false;
      drumEl.classList.add("off");
      // Each beat counts once, for a tap within 0.22 s of it.
      const used = new Set();
      let hits = 0;
      let early = 0;
      let late = 0;
      for (const e of expected) {
        let best = -1;
        let bestErr = 1e9;
        taps.forEach((t, n) => { const err = Math.abs(t - e); if (!used.has(n) && err < bestErr) { best = n; bestErr = err; } });
        if (best >= 0 && bestErr <= 220) {
          used.add(best);
          hits++;
          if (taps[best] < e - 60) early++;
          if (taps[best] > e + 60) late++;
        }
      }
      T.beat = { hits, taps: taps.length };
      patBox.querySelectorAll(".beat").forEach((el) => el.classList.remove("lit"));
      if (hits >= 6) return win(`You kept the beat! ${hits === 8 ? "Every single one!" : ""}`.trim());
      let hint;
      if (taps.length === 0) hint = "I didn't hear any taps. Tap the drum, or press the space bar, when the drum plays.";
      else if (taps.length > 10) hint = "Lots of taps! Try one tap for each drum beat, nice and steady, like walking.";
      else if (early > late + 1) hint = "You were a little quick. Wait for each drum beat, then tap with it.";
      else if (late > early + 1) hint = "Nearly! Try to tap at the very same time as the drum, not after it.";
      else hint = "Nearly! Listen for the drum, and tap right along with it, like marching.";
      miss(hint, () => steady(true));
    });
  }

  // ---- Copy the drum: hear a pattern, then tap it back.
  async function show(again) {
    listening = false;
    onTap = null;
    drumEl.classList.add("off");
    const pat = pats[k];
    view = patternView(pat);
    patBox.replaceChildren(view.el);
    await ask(again ? "Listen again, and watch the shapes." : "**Listen** to the drum… 👂");
    if (!alive(tok)) return;
    const c = audio();
    const beat = 0.6;
    let t = c.currentTime + 0.2;
    let s = 0;
    for (const d of pat) {
      const el = view.shapes[s++];
      if (d !== "r") drum(t);
      atAudio(t, () => { if (alive(tok)) { el.classList.add("lit"); setTimeout(() => el.classList.remove("lit"), d === 2 ? 900 : 300); } });
      t += (d === "r" ? 1 : d) * beat;
    }
    await new Promise((r) => atAudio(t, r));
    if (!alive(tok)) return;
    yourTurn(pat);
  }
  function yourTurn(pat) {
    prompt.replaceChildren(...rich("**Your turn!** Tap the drum or the space bar 🥁"));
    say("Your turn!");
    drumEl.classList.remove("off");
    taps = [];
    listening = true;
    const want = onsetsOf(pat).length;
    const tapShapes = view.shapes.filter((el, n) => pat[n] !== "r");
    T.beat = { pattern: pat };
    const finish = () => {
      clearTimeout(tapTimer);
      onTap = null;
      listening = false;
      drumEl.classList.add("off");
      const r = checkRhythm(pat, taps.map((x) => x / 1000));
      T.beat.result = r;
      view.shapes.forEach((el) => el.classList.remove("hit"));
      if (r.ok) return win(pick(["That's the rhythm! ⭐", "Just like the drum! ⭐", "Great drumming! ⭐"]));
      let hint;
      if (r.kind === "more") hint = `You tapped ${num(taps.length)} times, but the drum played ${num(want)}. Let's count them together.`;
      else if (r.kind === "fewer") hint = `The drum played ${num(want)} times, and I heard ${num(taps.length)}. Listen again and count them.`;
      else if (r.kind === "rushed") hint = "Whoa, super speedy! Try it a bit slower, like the drum.";
      else if (r.kind === "slow") hint = "Nice and slow! Try it a little faster, like the drum.";
      else {
        // Name the kind of note where her timing slipped.
        let p = -1; // where in the pattern her r.index-th tap belongs
        for (let seen = -1; seen < r.index; ) if (pat[++p] !== "r") seen++;
        const prev = pat[p - 1];
        if (prev === "r") hint = "Nearly! Remember the shh: there's a quiet beat where we wait and don't tap.";
        else if (prev === 2) hint = "Nearly! The long one waits for two beats. Ta-a. Hold it before you tap again.";
        else if (prev === 0.5) hint = "Nearly! The little joined ones are quick, ti-ti, two taps in one beat.";
        else hint = "Nearly! Listen to the drum again: some beats are quick and some wait longer.";
      }
      miss(hint, () => show(true));
    };
    onTap = (t) => {
      taps.push(t);
      const el = tapShapes[taps.length - 1];
      if (el) el.classList.add("hit");
      clearTimeout(tapTimer);
      // Done once she has tapped them all (a short wait catches an extra
      // tap), or when she stops for a while.
      if (taps.length >= want) tapTimer = setTimeout(() => alive(tok) && finish(), 700);
      else tapTimer = setTimeout(() => alive(tok) && finish(), 2500);
    };
    // A nudge if she hasn't started.
    tapTimer = setTimeout(() => { if (alive(tok) && listening && !taps.length) say("Tap the big drum, or press the space bar!"); }, 9000);
    cleanup.push(() => clearTimeout(tapTimer));
  }

  function win(text) {
    got++;
    addStar(`beat:${level}`);
    progress.children[k].classList.add("done");
    jingle();
    feedback.className = "feedback good";
    feedback.textContent = text;
    say(text).then(next);
  }
  function miss(hint, retry) {
    misses++;
    feedback.className = "feedback try";
    if (misses >= 2) {
      const text = level === 0 ? hint + " Let's try a new one." : hint + " Here it is one more time, then we'll try a new one.";
      feedback.textContent = text;
      say(text).then(async () => {
        if (!alive(tok)) return;
        if (level > 0) { await showOnly(); }
        next();
      });
      return;
    }
    feedback.textContent = hint;
    say(hint).then(() => alive(tok) && retry());
  }
  async function showOnly() {
    const pat = pats[k];
    const c = audio();
    let t = c.currentTime + 0.2;
    let s = 0;
    for (const d of pat) {
      const el = view.shapes[s++];
      if (d !== "r") drum(t);
      atAudio(t, () => { if (alive(tok)) { el.classList.add("lit"); setTimeout(() => el.classList.remove("lit"), 300); } });
      t += (d === "r" ? 1 : d) * 0.6;
    }
    await new Promise((r) => atAudio(t + 0.3, r));
  }
  function next() {
    if (!alive(tok)) return;
    k++;
    misses = 0;
    feedback.textContent = "";
    if (k >= ROUND) endScreen("beat", got, ROUND, () => beatGame(level));
    else if (level === 0) steady();
    else show();
  }

  T.beatGame = { hit };
  const intros = [
    "Music has a beat, like a heart or like marching feet. Listen to four clicks, then tap the drum at the same time as my drum. You can press the space bar too.",
    "I'll play a little drum pattern. Big circles are ta, one beat. Long ones are ta-a, they wait two beats. The shh face means a quiet beat. Then you tap it back!",
    "These little joined circles are ti-ti, two quick taps in one beat. Like this: ta, ti-ti, ta. Listen, then tap it back!",
  ];
  const intro = firstTime("beat" + level) ? intros[level] : pick(["Get ready to drum!", "Drums ready? Here we go!"]);
  later(async () => { await ask(intro); if (alive(tok)) (level === 0 ? steady() : show()); }, 300);
}

// --------------------------------------------------------------- up or down
function upDownGame(level) {
  const lv = LEVELS.updown[level];
  const g = game("updown");
  const tok = setScreen(`${g.emoji} Up or down`);
  const prompt = h("div", { class: "prompt" });
  const feedback = h("div", { class: "feedback" });
  const progress = h("div", { class: "progress" }, Array.from({ length: ROUND }, () => h("span", { class: "dot" }, "⭐")));
  // A ladder of the eight notes: higher notes are taller, to see pitch.
  const steps = NOTES.map((n, i) => h("div", { class: "step", style: `height:${60 + i * 26}px;--c:${n.colour}` }));
  const ladder = h("div", { class: "ladder" }, steps);
  const upBtn = h("button", { class: "choice", onclick: () => answer("up") }, h("div", { class: "emoji" }, "🐦"), "⬆️ Up");
  const downBtn = h("button", { class: "choice", onclick: () => answer("down") }, h("div", { class: "emoji" }, "🐘"), "⬇️ Down");
  upBtn.disabled = downBtn.disabled = true; // until the first notes have played
  talkHover(upBtn, "Up, high like a bird.");
  talkHover(downBtn, "Down, low like an elephant.");
  const hear = h("button", { class: "pill ghost", style: "--c:var(--blue)", onclick: () => ready && play() }, "👂 Hear it again");
  screenEl.append(progress, prompt, h("div", { class: "row nowrap" }, upBtn, ladder, downBtn), h("div", { class: "row" }, hear), feedback);
  const ask = (text) => { prompt.replaceChildren(...rich(text)); return say(text); };

  // Five questions: a fair mix of up and down.
  const dirs = shuffle(["up", "up", "down", "down", pick(["up", "down"])]);
  const pairs = dirs.map((d) => {
    const gap = pick(lv.gaps);
    const lo = Math.floor(Math.random() * (8 - gap));
    return d === "up" ? [lo, lo + gap] : [lo + gap, lo];
  });
  let k = 0;
  let got = 0;
  let misses = 0;
  let ready = false;
  T.updown = { pairs };

  // showSteps: light the ladder too (after an answer, as an example); the
  // buttons then stay off until the next question asks.
  async function play(showSteps = false) {
    ready = false;
    upBtn.disabled = downBtn.disabled = true;
    const [a, b] = pairs[k];
    const c = audio();
    const t = c.currentTime + 0.15;
    playNote(NOTES[a].midi, t, 0.7, "piano");
    playNote(NOTES[b].midi, t + 0.9, 0.9, "piano");
    if (showSteps) {
      atAudio(t, () => alive(tok) && steps[a].classList.add("lit"));
      atAudio(t + 0.9, () => alive(tok) && steps[b].classList.add("lit"));
    }
    await new Promise((r) => atAudio(t + 1.9, r));
    if (!alive(tok)) return;
    if (showSteps) { steps.forEach((s) => s.classList.remove("lit")); return; }
    ready = true;
    upBtn.disabled = downBtn.disabled = false;
  }
  async function question() {
    feedback.textContent = "";
    upBtn.className = downBtn.className = "choice";
    await ask(k === 0 ? "Listen to two notes. Did the music go **up** like a bird, or **down** like an elephant?" : pick(["Up or down? 👂", "Listen… up or down?", "Here's another one. Up or down?"]));
    if (alive(tok)) play();
  }
  async function answer(d) {
    if (!ready) return;
    ready = false;
    hush();
    const want = dirs[k];
    const btn = d === "up" ? upBtn : downBtn;
    if (d === want) {
      btn.classList.add("right");
      got += misses === 0 ? 1 : 0;
      if (misses === 0) { addStar(`updown:${level}`); progress.children[k].classList.add("done"); jingle(); }
      feedback.className = "feedback good";
      const text = want === "up" ? "Yes! It went up, up, up, like a bird flying." : "Yes! It went down, down, like an elephant stomping.";
      feedback.textContent = text;
      await say(text);
      if (!alive(tok)) return;
      // Show it on the ladder: an example of high and low you can see.
      await play(true);
      if (!alive(tok)) return;
      k++;
      misses = 0;
      if (k >= ROUND) endScreen("updown", got, ROUND, () => upDownGame(level));
      else question();
      return;
    }
    btn.classList.add("wrong");
    misses++;
    feedback.className = "feedback try";
    const text = misses === 1
      ? "Hmm, listen again. Watch the steps: a taller step is a higher note."
      : `It went ${want}! See the steps go ${want}? Let's hear it once more.`;
    feedback.textContent = text;
    await say(text);
    if (!alive(tok)) return;
    await play(true);
    if (!alive(tok)) return;
    if (misses >= 2) {
      k++;
      misses = 0;
      if (k >= ROUND) endScreen("updown", got, ROUND, () => upDownGame(level));
      else question();
    } else {
      upBtn.className = downBtn.className = "choice";
      ready = true;
      upBtn.disabled = downBtn.disabled = false;
    }
  }
  T.updownGame = { answer, dirs };
  const intro = firstTime("updown")
    ? "Some notes are high, like a little bird: tweet tweet! Some notes are low, like a big elephant. Watch: here's a low note, and a high one."
    : "";
  later(async () => {
    if (intro) {
      await ask(intro);
      if (!alive(tok)) return;
      const t = audio().currentTime + 0.1;
      playNote(NOTES[0].midi, t, 0.8, "piano");
      playNote(NOTES[7].midi, t + 1, 0.8, "piano");
      atAudio(t, () => alive(tok) && steps[0].classList.add("lit"));
      atAudio(t + 1, () => alive(tok) && steps[7].classList.add("lit"));
      await sleep(2300);
      steps.forEach((s) => s.classList.remove("lit"));
      if (!alive(tok)) return;
    }
    question();
  }, 300);
}

// ------------------------------------------------------------------ songs
// Old public-domain songs that fit our eight keys (C to C). Each note is
// [key, beats, word]; a "|" word starts a new line. Keys: 0 C (apple),
// 1 D, 2 E, 3 F, 4 G, 5 A, 6 B, 7 high C (strawberry).
const n = (keys, beats, words) => {
  const ks = keys.split(" ").map(Number);
  const bs = beats.split(" ").map(Number);
  const ws = words.split(" ");
  if (ks.length !== bs.length || ks.length !== ws.length) throw new Error("song line mismatch: " + words);
  return ks.map((k, i) => [k, bs[i], ws[i]]);
};
const SONGS = [
  { id: "hotcross", emoji: "🍞", name: "Hot Cross Buns", tempo: 0.55, lines: [
    n("2 1 0", "1 1 2", "Hot cross buns"),
    n("2 1 0", "1 1 2", "Hot cross buns"),
    n("0 0 0 0 1 1 1 1", "0.5 0.5 0.5 0.5 0.5 0.5 0.5 0.5", "One a pen- ny, two a pen- ny,"),
    n("2 1 0", "1 1 2", "Hot cross buns!"),
  ] },
  { id: "mary", emoji: "🐑", name: "Mary Had a Little Lamb", tempo: 0.45, lines: [
    n("2 1 0 1 2 2 2", "1 1 1 1 1 1 2", "Ma- ry had a lit- tle lamb,"),
    n("1 1 1 2 4 4", "1 1 2 1 1 2", "lit- tle lamb, lit- tle lamb,"),
    n("2 1 0 1 2 2 2 2", "1 1 1 1 1 1 1 1", "Ma- ry had a lit- tle lamb, its"),
    n("1 1 2 1 0", "1 1 1 1 4", "fleece was white as snow."),
  ] },
  { id: "twinkle", emoji: "⭐", name: "Twinkle Twinkle", tempo: 0.45, lines: [
    n("0 0 4 4 5 5 4", "1 1 1 1 1 1 2", "Twin- kle, twin- kle, lit- tle star,"),
    n("3 3 2 2 1 1 0", "1 1 1 1 1 1 2", "how I won- der what you are!"),
    n("4 4 3 3 2 2 1", "1 1 1 1 1 1 2", "Up a- bove the world so high,"),
    n("4 4 3 3 2 2 1", "1 1 1 1 1 1 2", "like a dia- mond in the sky."),
    n("0 0 4 4 5 5 4", "1 1 1 1 1 1 2", "Twin- kle, twin- kle, lit- tle star,"),
    n("3 3 2 2 1 1 0", "1 1 1 1 1 1 2", "how I won- der what you are!"),
  ] },
  { id: "row", emoji: "🚣", name: "Row Your Boat", tempo: 0.4, lines: [
    n("0 0 0 1 2", "1.5 1.5 1 0.5 1.5", "Row, row, row your boat"),
    n("2 1 2 3 4", "1 0.5 1 0.5 3", "gent- ly down the stream."),
    n("7 7 7 4 4 4 2 2 2 0 0 0", "0.5 0.5 0.5 0.5 0.5 0.5 0.5 0.5 0.5 0.5 0.5 0.5", "Mer- ri- ly, mer- ri- ly, mer- ri- ly, mer- ri- ly,"),
    n("4 3 2 1 0", "1 0.5 1 0.5 3", "life is but a dream."),
  ] },
  { id: "macdonald", emoji: "🐄", name: "Old MacDonald", tempo: 0.42, lines: [
    n("0 0 0 4 5 5 4", "1 1 1 1 1 1 2", "Old Mac- Don- ald had a farm,"),
    n("2 2 1 1 0", "1 1 1 1 2", "E- I- E- I- O!"),
    n("4 0 0 0 4 5 5 4", "1 1 1 1 1 1 1 2", "And on his farm he had a cow,"),
    n("2 2 1 1 0", "1 1 1 1 2", "E- I- E- I- O!"),
  ] },
  { id: "london", emoji: "🌉", name: "London Bridge", tempo: 0.42, lines: [
    n("4 5 4 3 2 3 4", "1.5 0.5 1 1 1 1 2", "Lon- don Bridge is fall- ing down,"),
    n("1 2 3", "1 1 2", "fall- ing down,"),
    n("2 3 4", "1 1 2", "fall- ing down."),
    n("4 5 4 3 2 3 4", "1.5 0.5 1 1 1 1 2", "Lon- don Bridge is fall- ing down,"),
    n("1 4 2 0", "2 2 1 3", "my fair la- dy."),
  ] },
  { id: "jingle", emoji: "🔔", name: "Jingle Bells", tempo: 0.36, lines: [
    n("2 2 2", "1 1 2", "Jin- gle bells,"),
    n("2 2 2", "1 1 2", "jin- gle bells,"),
    n("2 4 0 1 2", "1 1 1.5 0.5 4", "jin- gle all the way!"),
    n("3 3 3 3 3 2 2 2 2", "1 1 1.5 0.5 1 1 1 0.5 0.5", "Oh, what fun it is to ride in a"),
    n("2 1 1 2 1 4", "1 1 1 1 2 2", "one- horse o- pen sleigh, hey!"),
  ] },
  { id: "joy", emoji: "🎉", name: "Ode to Joy", tempo: 0.45, lines: [
    n("2 2 3 4 4 3 2 1", "1 1 1 1 1 1 1 1", "La la la la la la la la"),
    n("0 0 1 2 2 1 1", "1 1 1 1 1.5 0.5 2", "la la la la la la la,"),
    n("2 2 3 4 4 3 2 1", "1 1 1 1 1 1 1 1", "la la la la la la la la"),
    n("0 0 1 2 1 0 0", "1 1 1 1 1.5 0.5 2", "la la la la la la la!"),
  ] },
];
T.SONGS = SONGS;

function songsScreen() {
  const g = game("songs");
  setScreen(`${g.emoji} Songs`);
  const st = loadStars();
  const tiles = SONGS.map((s) => talkHover(h("button", { class: "tile small", style: `--c:${g.colour}`, onclick: () => songScreen(s) },
    h("div", { class: "emoji" }, s.emoji), s.name, h("div", { class: "got" }, st[`songs:${s.id}`] ? `⭐ ${st[`songs:${s.id}`]}` : "")), s.name));
  screenEl.append(h("div", { class: "songs" }, tiles));
  say("Pick a song! Touch a picture to hear its name.");
}

function songScreen(song) {
  const tok = setScreen(`${song.emoji} ${song.name}`);
  const notes = song.lines.flat();
  const lineStarts = [];
  let c0 = 0;
  for (const l of song.lines) { lineStarts.push(c0); c0 += l.length; }
  const wordEls = notes.map(([, , w]) => h("span", {}, w.replace(/-$/, "")));
  // Joined syllables (Twin-kle) sit together; a new line every song line.
  const lyricsEl = h("div", { class: "lyrics" });
  const lineEl = (li) => {
    const start = lineStarts[li];
    const ws = song.lines[li].map((nt, j) => {
      const el = wordEls[start + j];
      const joined = nt[2].endsWith("-");
      return [el, joined ? "-" : " "];
    });
    return ws.flat();
  };
  let shownLine = -1;
  function showLine(li) {
    if (li === shownLine) return;
    shownLine = li;
    lyricsEl.replaceChildren(...lineEl(li), ...(song.lines[li + 1] ? [h("br"), ...lineEl(li + 1)] : []));
  }
  const lineOf = (k) => { let li = 0; while (li + 1 < lineStarts.length && lineStarts[li + 1] <= k) li++; return li; };

  let pos = 0;
  let wrong = 0;
  let busy = false;
  const kb = keyboard({ onNote: (i, down) => down && pressed(i) });
  keyHandler = (key, down) => kb.key(key, down);
  const listenBtn = h("button", { class: "pill ghost", style: "--c:var(--purple)", onclick: () => !busy && listen() }, "👂 Listen to the song");
  talkHover(listenBtn, "Listen to the song.");
  const restartBtn = h("button", { class: "pill ghost", style: "--c:var(--mint)", onclick: () => !busy && restart() }, "⏮️ Start again");
  talkHover(restartBtn, "Start again.");
  const prompt = h("div", { class: "sub" }, "Press the shining key ✨");
  screenEl.append(lyricsEl, kb.el, h("div", { class: "row" }, listenBtn, restartBtn), prompt);

  function mark(k) {
    wordEls.forEach((el, j) => { el.className = j < k ? "done" : j === k ? "now" : ""; });
    if (k < notes.length) showLine(lineOf(k));
  }
  function restart() {
    pos = 0;
    wrong = 0;
    mark(0);
    kb.glow(notes[0][0]);
  }
  async function listen(text = "Listen, and watch the keys.") {
    busy = true;
    kb.glow(-1);
    await say(text);
    if (!alive(tok)) return;
    await playOnKeys(kb, notes, { beat: song.tempo, onStep: (k) => mark(k) });
    if (!alive(tok)) return;
    busy = false;
  }
  function pressed(i) {
    if (busy) { playNote(NOTES[i].midi, 0, 0.3, instrument, 0.4); return; }
    hush();
    const [want, beats] = notes[pos];
    playNote(NOTES[i].midi, 0, Math.min(0.9, Math.max(0.35, beats * song.tempo)));
    if (i !== want) {
      kb.mark(i, "wrong", 350);
      wrong++;
      if (wrong === 3) { say(`Look for ${NOTES[want].hint}. It's the ${NOTES[want].key.toUpperCase()} key.`); wrong = 0; }
      return;
    }
    wrong = 0;
    pos++;
    mark(pos);
    if (pos < notes.length) { kb.glow(notes[pos][0]); return; }
    // Finished: a star, then hear the whole thing at the right speed.
    kb.glow(-1);
    const first = !loadStars()[`songs:${song.id}`];
    addStar(`songs:${song.id}`);
    jingle();
    busy = true;
    (async () => {
      await sleep(900);
      if (!alive(tok)) return;
      await listen(`You played ${song.name}! ${first ? "That's a new song for you! " : ""}Now listen to how it sounds all together.`);
      if (!alive(tok)) return;
      endScreen("songs", 1, 1, () => songScreen(song), `${song.emoji} ${song.name}`);
    })();
  }
  T.song = { notes, press: pressed, get pos() { return pos; } };
  const intro = firstTime("songs")
    ? `Let's play ${song.name}! One key will shine. Press it, and the song moves on. Take your time. You can listen to the whole song first with the ear button.`
    : `Let's play ${song.name}! Follow the shining key.`;
  restart();
  later(() => alive(tok) && say(intro), 300);
}

// ------------------------------------------------------------------- start
$("#home").addEventListener("click", () => homeScreen());
showStars();
fetch("config.json")
  .then((r) => (r.ok ? r.json() : {}))
  .catch(() => ({}))
  .then((cfg) => {
    CONFIG = { ...CONFIG, ...cfg };
    const start = new URLSearchParams(location.search).get("start");
    const g = start && game(start);
    if (g) g.open();
    else homeScreen();
  });
