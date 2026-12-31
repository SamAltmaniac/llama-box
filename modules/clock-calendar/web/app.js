// Clock & Calendar for a young child: a live analog clock, today's calendar
// page, and lessons with games for reading both.
//
// Everything that has a right answer is decided by this code: it picks the
// time or the date, draws it, works out the words, and checks her answer.
// No language model is involved, so nothing here can be confidently wrong.
// The server only turns the sentences written here into speech (/speak).
"use strict";

// ------------------------------------------------------------------ setup
const $ = (sel, el = document) => el.querySelector(sel);
const screenEl = $("#screen");
const titleEl = $("#title");
const starsEl = $("#stars");
const SVGNS = "http://www.w3.org/2000/svg";
window.__clockCalendar = {};

let CONFIG = { hemisphere: "south", weekStartsOn: "monday", events: [] };
let cleanup = []; // timers and listeners of the current screen
let screenToken = 0; // changes on every screen change; late callbacks check it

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
// Text with **bold** parts, safely.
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
const every = (fn, ms) => { const t = setInterval(fn, ms); cleanup.push(() => clearInterval(t)); return t; };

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
const prefetch = (text) => { audioFor(plain(text)).catch(() => {}); };

function hush() {
  speechSerial++;
  if (current) { current.pause(); current = null; }
  if (window.speechSynthesis) speechSynthesis.cancel();
}

// Resolves when finished (or stopped).
function say(text, remember = true) {
  text = plain(text);
  if (remember) lastSaid = text;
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

// ------------------------------------------------------------------ words
const ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
  "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"];
const TENS = ["", "", "twenty", "thirty", "forty", "fifty"];
function numberWord(n) {
  if (n < 20) return ONES[n];
  return TENS[Math.floor(n / 10)] + (n % 10 ? "-" + ONES[n % 10] : "");
}
const ORD_ONES = ["", "first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth",
  "tenth", "eleventh", "twelfth", "thirteenth", "fourteenth", "fifteenth", "sixteenth", "seventeenth",
  "eighteenth", "nineteenth"];
function ordinalWord(n) {
  if (n < 20) return ORD_ONES[n];
  if (n % 10 === 0) return TENS[n / 10].replace(/y$/, "ieth");
  return TENS[Math.floor(n / 10)] + "-" + ORD_ONES[n % 10];
}
function ordinal(n) {
  const suf = n % 10 === 1 && n !== 11 ? "st" : n % 10 === 2 && n !== 12 ? "nd" : n % 10 === 3 && n !== 13 ? "rd" : "th";
  return n + suf;
}
const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
  "September", "October", "November", "December"];

const hour12 = (hh) => hh % 12 || 12;

// Time as she would say it. digits=true: "half past 3" (for labels);
// false: "half past three" (for speech).
function timeWords(hh, m, digits = false) {
  const n = (x) => (digits ? String(x) : numberWord(x));
  const hr = hour12(hh);
  const next = hour12(hh + 1);
  if (m === 0) return `${n(hr)} o'clock`;
  if (m === 15) return `quarter past ${n(hr)}`;
  if (m === 30) return `half past ${n(hr)}`;
  if (m === 45) return `quarter to ${n(next)}`;
  const mins = (x) => (x % 5 === 0 ? n(x) : `${n(x)} ${x === 1 ? "minute" : "minutes"}`);
  return m < 30 ? `${mins(m)} past ${n(hr)}` : `${mins(60 - m)} to ${n(next)}`;
}
const digitalTime = (hh, m) => `${hour12(hh)}:${String(m).padStart(2, "0")}`;

function dayPart(hh) {
  if (hh >= 5 && hh < 12) return { word: "in the morning", emoji: "🌅" };
  if (hh >= 12 && hh < 17) return { word: "in the afternoon", emoji: "☀️" };
  if (hh >= 17 && hh < 20) return { word: "in the evening", emoji: "🌇" };
  return { word: "at night", emoji: "🌙" };
}

// ------------------------------------------------------------------ dates
// Date-only arithmetic in local time, safe across daylight saving changes.
const ymd = (d) => ({ y: d.getFullYear(), mo: d.getMonth(), d: d.getDate(), dow: d.getDay() });
const mkDate = (y, mo, d) => new Date(y, mo, d, 12);
const addDays = (date, n) => mkDate(date.getFullYear(), date.getMonth(), date.getDate() + n);
const dayNumber = (date) => Math.round(Date.UTC(date.getFullYear(), date.getMonth(), date.getDate()) / 86400000);
const daysBetween = (a, b) => dayNumber(b) - dayNumber(a);
const daysInMonth = (y, mo) => new Date(y, mo + 1, 0).getDate();
const today = () => { const n = new Date(); return mkDate(n.getFullYear(), n.getMonth(), n.getDate()); };
const sameDay = (a, b) => dayNumber(a) === dayNumber(b);
const weekStart = () => (CONFIG.weekStartsOn === "sunday" ? 0 : 1);
const weekOrder = () => [0, 1, 2, 3, 4, 5, 6].map((i) => (i + weekStart()) % 7);
const isWeekend = (dow) => dow === 0 || dow === 6;

const SEASON_EMOJI = { summer: "☀️", autumn: "🍂", winter: "🧣", spring: "🌸" };
function season(mo) {
  const north = ["winter", "winter", "spring", "spring", "spring", "summer", "summer", "summer",
    "autumn", "autumn", "autumn", "winter"];
  const flip = { winter: "summer", summer: "winter", spring: "autumn", autumn: "spring" };
  const name = CONFIG.hemisphere === "north" ? north[mo] : flip[north[mo]];
  return { name, emoji: SEASON_EMOJI[name] };
}
// In order, e.g. summer (south): December, January, February.
function seasonMonths(name) {
  const first = [...Array(12).keys()].find((mo) => season(mo).name === name && season((mo + 11) % 12).name !== name);
  return [0, 1, 2].map((i) => MONTHS[(first + i) % 12]);
}

function eventsOn(date) {
  return CONFIG.events.filter((e) => e.month === date.getMonth() + 1 && e.day === date.getDate());
}
// The next few special days from today (inclusive), soonest first.
function upcomingEvents(count = 2) {
  const t = today();
  const out = [];
  for (const e of CONFIG.events) {
    let d = mkDate(t.getFullYear(), e.month - 1, e.day);
    if (d.getMonth() !== e.month - 1) continue; // e.g. 30 February
    if (dayNumber(d) < dayNumber(t)) d = mkDate(t.getFullYear() + 1, e.month - 1, e.day);
    out.push({ ...e, date: d, sleeps: daysBetween(t, d) });
  }
  return out.sort((a, b) => a.sleeps - b.sleeps).slice(0, count);
}
const sleepsWords = (n) => (n === 1 ? "one sleep" : `${numberWord(n)} sleeps`);
const dateWords = (date) =>
  `${DAYS[date.getDay()]}, the ${ordinalWord(date.getDate())} of ${MONTHS[date.getMonth()]}`;

// ------------------------------------------------------------------ stars
const STORE = "clock-calendar-v1";
function loadStars() {
  try { return JSON.parse(localStorage.getItem(STORE)) || {}; } catch { return {}; }
}
function addStar(levelId) {
  const st = loadStars();
  st[levelId] = (st[levelId] || 0) + 1;
  try { localStorage.setItem(STORE, JSON.stringify(st)); } catch {}
  showStars();
}
function totalStars() { return Object.values(loadStars()).reduce((a, b) => a + b, 0); }
function showStars() { const n = totalStars(); starsEl.textContent = n ? `⭐ ${n}` : ""; }

// ------------------------------------------------------------------ clock
// An analog clock drawn in SVG.
//   clock.set(hh, m, sec)       show a time (sec = null hides the second hand)
//   clock.animateTo(hh, m)      turn the hands forward like a real clock
//   clock.glow("hour"|"minute"|null), clock.litNumbers([..]), clock.minuteRing(bool)
//   clock.interactive(onChange) let her move the hands (returns a controller)
function makeClock({ big = false, ring = false } = {}) {
  const svg = s("svg", { viewBox: "-110 -110 220 220", class: "clock" + (big ? " big" : "") });
  svg.append(s("circle", { cx: 0, cy: 0, r: 104, class: "face" }));
  for (let i = 0; i < 60; i++) {
    const a = (i * 6 * Math.PI) / 180;
    const five = i % 5 === 0;
    const r1 = five ? 86 : 90;
    svg.append(s("line", {
      x1: r1 * Math.sin(a), y1: -r1 * Math.cos(a), x2: 96 * Math.sin(a), y2: -96 * Math.cos(a),
      class: "tick" + (five ? " five" : ""),
    }));
  }
  const ringG = s("g", { visibility: ring ? "visible" : "hidden" });
  const nums = [];
  for (let n = 1; n <= 12; n++) {
    const a = (n * 30 * Math.PI) / 180;
    const lit = s("circle", { cx: 72 * Math.sin(a), cy: -72 * Math.cos(a), r: 13, class: "numlit", visibility: "hidden" });
    const t = s("text", { x: 72 * Math.sin(a), y: -72 * Math.cos(a) + 1, class: "num" });
    t.textContent = n;
    const m = s("text", { x: 101 * Math.sin(a), y: -101 * Math.cos(a), class: "mnum" });
    m.textContent = n === 12 ? "0" : n * 5;
    ringG.append(m);
    svg.append(lit, t);
    nums.push(lit);
  }
  svg.append(ringG);
  const glowH = s("line", { class: "glow", "stroke-width": 16, visibility: "hidden" });
  const glowM = s("line", { class: "glow", "stroke-width": 13, visibility: "hidden" });
  const hourH = s("line", { x1: 0, y1: 8, x2: 0, y2: -48, class: "hour" });
  const minH = s("line", { x1: 0, y1: 10, x2: 0, y2: -80, class: "minute" });
  const secH = s("line", { x1: 0, y1: 14, x2: 0, y2: -88, class: "second", visibility: "hidden" });
  svg.append(glowH, glowM, hourH, minH, secH, s("circle", { cx: 0, cy: 0, r: 6, class: "hub" }));
  for (const [g, hand] of [[glowH, hourH], [glowM, minH]]) {
    for (const k of ["x1", "y1", "x2", "y2"]) g.setAttribute(k, hand.getAttribute(k));
  }

  const state = { hh: 0, m: 0 };
  let anim = null;
  const rot = (el, deg) => el.setAttribute("transform", `rotate(${deg})`);
  function draw(totalMinutes, sec) {
    const tm = ((totalMinutes % 720) + 720) % 720;
    const hourDeg = tm / 2; // 360 degrees per 720 minutes
    const minDeg = (tm % 60) * 6 + (sec || 0) / 10;
    rot(hourH, hourDeg); rot(glowH, hourDeg);
    rot(minH, minDeg); rot(glowM, minDeg);
    if (sec === null || sec === undefined) secH.setAttribute("visibility", "hidden");
    else { secH.setAttribute("visibility", "visible"); rot(secH, sec * 6); }
  }
  const api = {
    el: svg,
    get time() { return { ...state }; },
    set(hh, m, sec = null) {
      if (anim) cancelAnimationFrame(anim);
      state.hh = hh; state.m = m;
      draw(hh * 60 + m + (sec ? sec / 60 : 0), sec);
    },
    // Turn forward (never backwards) to hh:m over about ms milliseconds.
    animateTo(hh, m, ms = 1600) {
      if (anim) cancelAnimationFrame(anim);
      const from = (state.hh % 12) * 60 + state.m;
      let to = (hh % 12) * 60 + m;
      while (to < from) to += 720;
      state.hh = hh; state.m = m;
      const t0 = performance.now();
      return new Promise((resolve) => {
        const step = (now) => {
          const p = Math.min(1, (now - t0) / ms);
          const e = p < 0.5 ? 2 * p * p : 1 - Math.pow(-2 * p + 2, 2) / 2;
          draw(from + (to - from) * e, null);
          if (p < 1) anim = requestAnimationFrame(step); else { anim = null; resolve(); }
        };
        anim = requestAnimationFrame(step);
      });
    },
    glow(which) {
      glowH.setAttribute("visibility", which === "hour" ? "visible" : "hidden");
      glowM.setAttribute("visibility", which === "minute" ? "visible" : "hidden");
    },
    litNumbers(list) { nums.forEach((c, i) => c.setAttribute("visibility", list.includes(i + 1) ? "visible" : "hidden")); },
    minuteRing(on) { ringG.setAttribute("visibility", on ? "visible" : "hidden"); },

    // She picks a hand, then taps or drags where it goes. The minute hand
    // stops on the 5-minute marks; the hour hand is geared to the minute
    // hand like a real clock (at half past 3 it sits between 3 and 4).
    interactive(onChange) {
      let selected = "hour";
      let dragging = false;
      const ctl = {
        get selected() { return selected; },
        select(which) { selected = which; api.glow(which); ctl.onSelect && ctl.onSelect(which); },
        onSelect: null,
      };
      function angleOf(ev) {
        const pt = svg.createSVGPoint();
        pt.x = ev.clientX; pt.y = ev.clientY;
        const p = pt.matrixTransform(svg.getScreenCTM().inverse());
        return { deg: (Math.atan2(p.x, -p.y) * 180 / Math.PI + 360) % 360, r: Math.hypot(p.x, p.y) };
      }
      function moveTo(deg) {
        if (selected === "minute") {
          state.m = (Math.round(deg / 30) % 12) * 5;
        } else {
          state.hh = ((Math.round(deg / 30 - state.m / 60) % 12) + 12) % 12;
        }
        draw((state.hh % 12) * 60 + state.m, null);
        onChange && onChange({ ...state });
      }
      // The picked hand (big buttons beside the clock) goes where she taps
      // or drags. Tapping never switches hands by itself: at quarter to 9
      // both hands sit near the 9, and she means the one she picked.
      svg.addEventListener("pointerdown", (ev) => {
        const { deg, r } = angleOf(ev);
        if (r > 110) return;
        dragging = true;
        svg.setPointerCapture(ev.pointerId);
        moveTo(deg);
      });
      svg.addEventListener("pointermove", (ev) => { if (dragging) moveTo(angleOf(ev).deg); });
      const stop = () => { dragging = false; };
      svg.addEventListener("pointerup", stop);
      svg.addEventListener("pointercancel", stop);
      api.glow(selected);
      return ctl;
    },
  };
  api.set(0, 0);
  return api;
}

// ---------------------------------------------------------- calendar bits
// A month grid. opts: { onTap(date, cell), marks: true }
function makeMonth(y, mo, opts = {}) {
  const t = today();
  const grid = h("div", { class: "grid" });
  for (const dow of weekOrder()) grid.append(h("div", { class: "dow" }, DAYS[dow].slice(0, 3)));
  const first = mkDate(y, mo, 1);
  const lead = (first.getDay() - weekStart() + 7) % 7;
  for (let i = 0; i < lead; i++) grid.append(h("div", { class: "day blank" }));
  const cells = new Map();
  for (let d = 1; d <= daysInMonth(y, mo); d++) {
    const date = mkDate(y, mo, d);
    const ev = opts.marks === false ? [] : eventsOn(date);
    const cell = h("button", {
      class: "day" + (isWeekend(date.getDay()) ? " weekend" : "") +
        (opts.marks !== false && sameDay(date, t) ? " now" : ""),
      onclick: () => opts.onTap && opts.onTap(date, cell),
    }, String(d), ev.length ? h("span", { class: "ev" }, ev.map((e) => e.emoji || "⭐").join("")) : null);
    cells.set(d, cell);
    grid.append(cell);
  }
  return { el: grid, cells, lead };
}

// Days of the week in a row. opts: { onTap(dow, chip), now: bool }
function makeStrip(opts = {}) {
  const t = today();
  const el = h("div", { class: "strip" });
  const chips = new Map();
  for (const dow of weekOrder()) {
    const chip = h("button", {
      class: "chip" + (isWeekend(dow) ? " weekend" : "") + (opts.now && dow === t.getDay() ? " now" : ""),
      onclick: () => opts.onTap && opts.onTap(dow, chip),
    }, DAYS[dow]);
    chips.set(dow, chip);
    el.append(chip);
  }
  return { el, chips };
}

function makeMonths(opts = {}) {
  const el = h("div", { class: "strip months" });
  const chips = [];
  MONTHS.forEach((name, mo) => {
    const chip = h("button", { class: "chip" + (opts.now && mo === today().getMonth() ? " now" : ""),
      onclick: () => opts.onTap && opts.onTap(mo, chip) },
      name, h("small", {}, season(mo).emoji));
    chips.push(chip);
    el.append(chip);
  });
  return { el, chips };
}

// Light chips one after another (for counting), resolves at the end.
function lightInTurn(els, ms = 650) {
  return new Promise((resolve) => {
    els.forEach((e, i) => later(() => e.classList.add("lit"), i * ms));
    later(resolve, els.length * ms);
  });
}

// ----------------------------------------------------------------- screens
function go(fn, ...args) {
  screenToken++;
  hush();
  cleanup.forEach((f) => f());
  cleanup = [];
  screenEl.replaceChildren();
  fn(...args);
}
function setTitle(t) { titleEl.textContent = t; document.title = t + " · Clock & Calendar"; }
$("#home").addEventListener("click", () => go(homeScreen));

function homeScreen() {
  setTitle("Clock & Calendar");
  const tile = (emoji, word, colour, fn) =>
    h("button", { class: "tile", style: `--c: var(--${colour})`, onclick: () => go(fn) },
      h("span", { class: "emoji" }, emoji), word);
  screenEl.append(h("div", { class: "tiles" },
    tile("🕰️", "Clock", "pink", clockNowScreen),
    tile("📅", "Calendar", "blue", calendarScreen),
    tile("🎓", "Clock games", "mint", () => levelsScreen("clock")),
    tile("🗓️", "Calendar games", "yellow", () => levelsScreen("calendar")),
  ));
  lastSaid = "Do you want the clock, the calendar, clock games, or calendar games?";
}

// The real time, now.
function clockNowScreen() {
  setTitle("Clock");
  const clock = makeClock({ big: true, ring: false });
  const digital = h("div", { class: "digital" });
  const words = h("div", { class: "words" });
  const ringBtn = h("button", { class: "pill ghost", style: "--c: var(--blue)" }, "Minute numbers");
  let ring = false;
  ringBtn.onclick = () => { ring = !ring; clock.minuteRing(ring); };
  const tell = () => say(nowSentence());
  clock.el.addEventListener("click", tell);
  function nowSentence() {
    const n = new Date();
    return `It's ${timeWords(n.getHours(), n.getMinutes())} ${dayPart(n.getHours()).word}.`;
  }
  function tick() {
    const n = new Date();
    clock.set(n.getHours(), n.getMinutes(), n.getSeconds());
    digital.textContent = `${dayPart(n.getHours()).emoji} ${digitalTime(n.getHours(), n.getMinutes())}`;
    words.textContent = `It's ${timeWords(n.getHours(), n.getMinutes(), true)} ${dayPart(n.getHours()).word}`;
  }
  tick();
  every(tick, 1000);
  screenEl.append(h("div", { class: "stage" }, clock.el,
    h("div", { class: "col", style: "flex: 0 1 600px" }, digital, words,
      h("button", { class: "pill", onclick: tell }, "🔈 What time is it?"), ringBtn)));
  tell();
}

// Today, and this month.
function calendarScreen() {
  setTitle("Calendar");
  const t = today();
  let y = t.getFullYear(), mo = t.getMonth();
  const se = season(mo);
  const todayCard = h("button", { class: "today", onclick: () => say(todaySentence()) },
    h("div", { class: "dname" }, DAYS[t.getDay()]),
    h("div", { class: "dnum" }, String(t.getDate())),
    h("div", { class: "month" }, `${MONTHS[t.getMonth()]} ${t.getFullYear()}`),
    h("div", { class: "season" }, `${se.emoji} ${se.name}`));
  function todaySentence() {
    const ev = eventsOn(t).map((e) => ` It's ${e.name}!`).join("");
    return `Today is ${dateWords(t)}. It's ${se.name}.${ev}`;
  }
  const monthBox = h("div", { class: "month" });
  function showMonth(speak) {
    const m = makeMonth(y, mo, {
      onTap(date) {
        const diff = daysBetween(t, date);
        let when = diff === 0 ? "That's today!" : diff === 1 ? "That's tomorrow." : diff === -1 ? "That was yesterday."
          : diff > 0 ? `That's in ${sleepsWords(diff)}.` : `That was ${numberWord(Math.min(-diff, 59))} days ago.`;
        if (Math.abs(diff) >= 60) when = "";
        const ev = eventsOn(date).map((e) => ` ${e.name}!`).join("");
        say(`${dateWords(date)}.${ev} ${when}`);
      },
    });
    monthBox.replaceChildren(
      h("div", { class: "mhead" },
        h("button", { class: "round", "aria-label": "Last month", onclick: () => step(-1) }, "◀"),
        h("div", { class: "mname" }, `${MONTHS[mo]} ${y}`),
        h("button", { class: "round", "aria-label": "Next month", onclick: () => step(1) }, "▶")),
      m.el);
    if (speak) say(`${MONTHS[mo]}.`);
  }
  function step(d) {
    mo += d;
    if (mo < 0) { mo = 11; y--; } else if (mo > 11) { mo = 0; y++; }
    showMonth(true);
  }
  showMonth(false);
  const up = upcomingEvents(2);
  const evLine = h("div", { class: "events" }, up.map((e) =>
    h("div", {}, `${e.emoji || "⭐"} ${e.name}: ${e.sleeps === 0 ? "today!" : e.sleeps === 1 ? "1 sleep" : e.sleeps + " sleeps"}`)));
  evLine.onclick = () => say(up.map((e) => e.sleeps === 0 ? `It's ${e.name} today!`
    : `${sleepsWords(e.sleeps)} until ${e.name}.`).join(" "));
  screenEl.append(h("div", { class: "stage" },
    h("div", { class: "col" }, todayCard, evLine), monthBox));
  say(todaySentence());
}

// ---------------------------------------------------------- lesson levels
// Each level has slides (learn) and questions (play). A question:
//   { say, show, kind: "choose"|"set"|"tap", ... , explain }
const LEVELS = {
  clock: [
    { id: "c0", name: "Meet the clock", note: "the short hand and the long hand", colour: "pink",
      learn: () => clockMeetSlides(), play: () => clockQuestion([0]) },
    { id: "c1", name: "O'clock", note: "3 o'clock, 7 o'clock", colour: "blue",
      learn: () => clockOclockSlides(), play: () => clockQuestion([0]) },
    { id: "c2", name: "Half past", note: "half past 3", colour: "mint",
      learn: () => clockHalfSlides(), play: () => clockQuestion(pick([[30], [30], [0, 30]])) },
    { id: "c3", name: "Quarter past and quarter to", note: "quarter past 3, quarter to 4", colour: "yellow",
      learn: () => clockQuarterSlides(), play: () => clockQuestion(pick([[15], [45], [15, 45, 30, 0]])) },
    { id: "c4", name: "Counting by fives", note: "10 past 3, 20 to 4", colour: "purple",
      learn: () => clockFivesSlides(), play: () => clockQuestion([5, 10, 20, 25, 35, 40, 50, 55]) },
  ],
  calendar: [
    { id: "d1", name: "Days of the week", note: "today, yesterday, tomorrow", colour: "pink",
      learn: () => daysSlides(), play: () => daysQuestion() },
    { id: "d2", name: "Reading the calendar", note: "find a date", colour: "blue",
      learn: () => gridSlides(), play: () => gridQuestion() },
    { id: "d3", name: "Months and seasons", note: "twelve months, four seasons", colour: "mint",
      learn: () => monthsSlides(), play: () => monthsQuestion() },
    { id: "d4", name: "Counting sleeps", note: "how long until...?", colour: "yellow",
      learn: () => sleepsSlides(), play: () => sleepsQuestion() },
  ],
};
const ROUND = 5; // questions per game

function levelsScreen(kind) {
  setTitle(kind === "clock" ? "Clock games" : "Calendar games");
  const stars = loadStars();
  const list = h("div", { class: "levels" });
  for (const lv of LEVELS[kind]) {
    list.append(h("div", { class: "level", style: `--c: var(--${lv.colour})` },
      h("button", { class: "name", style: "background: none; text-align: left", onclick: () => say(lv.name) },
        lv.name, h("small", {}, lv.note)),
      h("div", { class: "got" }, stars[lv.id] ? `⭐ ${stars[lv.id]}` : ""),
      h("button", { class: "pill ghost", style: `--c: var(--${lv.colour})`, onclick: () => go(lessonScreen, kind, lv) }, "📖 Learn"),
      h("button", { class: "pill", style: `--c: var(--${lv.colour})`, onclick: () => go(gameScreen, kind, lv) }, "⭐ Play")));
  }
  screenEl.append(list);
  lastSaid = kind === "clock"
    ? "Pick a clock game. Press Learn to find out how, or Play to have a go."
    : "Pick a calendar game. Press Learn to find out how, or Play to have a go.";
  say(lastSaid);
}

// Slides: { say, show?, visual: () => Node, then?: async () => {} }
function lessonScreen(kind, lv) {
  setTitle(lv.name);
  const slides = lv.learn();
  let i = 0;
  const stage = h("div", { class: "stage column" });
  const nextBtn = h("button", { class: "pill", style: `--c: var(--${lv.colour})` });
  const nav = h("div", { class: "row" }, nextBtn);
  screenEl.append(stage, nav);
  slides.forEach((sl) => prefetch(sl.say));
  let slideToken = 0;
  function show() {
    hush();
    cleanup.forEach((f) => f()); // the last slide's timers
    cleanup = [];
    const token = ++slideToken;
    const sl = slides[i];
    const visual = sl.visual ? sl.visual() : null;
    stage.replaceChildren(h("div", { class: "prompt" }, rich(sl.show || sl.say)), visual);
    const last = i === slides.length - 1;
    nextBtn.textContent = last ? "⭐ Let's play!" : "Next ▶";
    // Resolves when the sentence has been said; never, if she moved on.
    const said = say(sl.say);
    const spoken = new Promise((resolve) => said.then(() => token === slideToken && resolve()));
    if (sl.then) sl.then(spoken);
  }
  nextBtn.onclick = () => {
    if (i < slides.length - 1) { i++; show(); } else go(gameScreen, kind, lv);
  };
  show();
}

// A game: ROUND questions; a star for each right answer.
function gameScreen(kind, lv) {
  setTitle(lv.name);
  const token = screenToken;
  const key = (q) => [q.say, q.show, q.explain].join("|");
  let n = 0, got = 0;
  let queued = lv.play();
  prefetch(queued.say);
  function nextQuestion() {
    if (n >= ROUND) return finish();
    n++;
    const q = queued;
    // Make a different next question ready (and its sentence spoken ahead).
    for (let tries = 0; tries < 20; tries++) {
      queued = lv.play();
      if (key(queued) !== key(q)) break;
    }
    prefetch(queued.say);
    runQuestion(q, (ok, firstTry) => {
      if (token !== screenToken) return; // she went somewhere else
      if (ok) { got++; addStar(lv.id); }
      record(lv, q, ok, firstTry);
      later(nextQuestion, 600);
    });
  }
  function finish() {
    hush();
    screenEl.replaceChildren();
    const msg = got === ROUND ? `Wow! You got all ${numberWord(ROUND)} right!`
      : got >= ROUND - 2 ? `Great work! You got ${numberWord(got)} stars!`
      : got > 0 ? `Good try! You got ${got === 1 ? "one star" : numberWord(got) + " stars"}. Practice makes it easier.`
      : "Good try! Let's learn it together, then play again.";
    screenEl.append(
      h("div", { class: "big-emoji pop" }, got === ROUND ? "🏆" : got > 0 ? "🌟" : "🤗"),
      h("div", { class: "prompt" }, msg),
      h("div", { class: "prompt" }, "⭐".repeat(got)),
      h("div", { class: "row" },
        h("button", { class: "pill ghost", style: `--c: var(--${lv.colour})`, onclick: () => go(lessonScreen, kind, lv) }, "📖 Learn"),
        h("button", { class: "pill", style: `--c: var(--${lv.colour})`, onclick: () => go(gameScreen, kind, lv) }, "⭐ Play again"),
        h("button", { class: "pill ghost", style: "--c: var(--blue)", onclick: () => go(levelsScreen, kind) }, "More games")));
    say(msg);
  }
  nextQuestion();
}

// One line per game question for the parent's weekly note (modules/
// learning-note): which game, the question, right or not. Never blocks play.
function record(lv, q, ok, firstTry) {
  const line = { item: lv.name, question: q.show || q.say, ok, first_try: !!firstTry };
  fetch("progress", { method: "POST", headers: { "Content-Type": "application/json" },
                      body: JSON.stringify(line) }).catch(() => {});
}

// Shows a question, checks answers. First miss: a hint. Second miss: the
// answer is shown and explained. done(rightAnswer).
function runQuestion(q, done) {
  hush();
  screenEl.replaceChildren();
  const prompt = h("div", { class: "prompt" }, rich(q.show || q.say));
  const feedback = h("div", { class: "feedback" });
  const token = screenToken;
  let misses = 0, over = false;
  const ui = q.render({ answer, feedback });
  window.__clockCalendar.question = q; // for the tests
  screenEl.append(prompt, ui, feedback);
  say(q.say);

  let busy = false;
  async function answer(value, el) {
    if (over || busy) return;
    busy = true;
    // Say back what she picked, so she hears it even if she can't read it.
    if (q.echo) await say(q.echo(value), false);
    if (token !== screenToken) return;
    const res = q.check(value);
    if (res.ok) {
      over = true;
      if (el) el.classList.add("right");
      const text = `${pick(["Yes!", "That's right!", "Well done!", "You got it!", "Brilliant!"])} ${q.explain}`;
      feedback.className = "feedback good";
      feedback.replaceChildren(...rich("⭐ " + text));
      await (q.reveal && q.reveal(false));
      await say(text);
      done(true, misses === 0);
      return;
    }
    misses++;
    if (el) el.classList.add("wrong");
    if (misses === 1) {
      const text = `Not quite. ${res.hint}`;
      feedback.className = "feedback try";
      feedback.replaceChildren(...rich(text));
      busy = false;
      say(text);
    } else {
      over = true;
      const text = `Let's look together. ${q.explain}`;
      feedback.className = "feedback try";
      feedback.replaceChildren(...rich(text));
      await (q.reveal && q.reveal(true));
      await say(text);
      later(() => done(false), 800);
    }
  }
}

// Multiple choice buttons. options: [{ label, small?, say, value }]
function choices(options, answer) {
  return h("div", { class: "row" }, options.map((o) => {
    const b = h("button", { class: "choice" }, o.label, o.small ? h("small", {}, o.small) : null);
    b.onclick = () => answer(o.value, b);
    o.el = b;
    return b;
  }));
}
// For the reveal: mark the right choice.
const markRight = (options, value) => options.forEach((o) => o.value === value && o.el && o.el.classList.add("right"));

// --------------------------------------------------------------- clock games
function randomTime(minuteChoices) {
  return { hh: 1 + Math.floor(Math.random() * 12), m: pick(minuteChoices) };
}
const sameTime = (a, b) => a.hh % 12 === b.hh % 12 && a.m === b.m;

// Where the long hand points for m minutes, as a clock number.
const minuteNumber = (m) => (m === 0 ? 12 : m / 5);

function minuteHint(m) {
  if (m === 0) return "For o'clock, the **long blue hand** points straight up to 12.";
  if (m === 30) return "For half past, the **long blue hand** goes half way round, down to 6.";
  if (m === 15) return "For quarter past, the **long blue hand** points to 3.";
  if (m === 45) return "For quarter to, the **long blue hand** points to 9.";
  if (m < 30) return `For ${numberWord(m)} past, count by fives with the **long blue hand**: it points to ${minuteNumber(m)}.`;
  return `For ${numberWord(60 - m)} to, the **long blue hand** points to ${minuteNumber(m)}. Count back by fives from 12.`;
}
function hourHint(t) {
  const hr = hour12(t.hh), next = hour12(t.hh + 1);
  if (t.m === 0) return `Now the **short red hand**. It points to ${hr}.`;
  if (t.m < 30) return `Now the **short red hand**. It has just gone past ${hr}.`;
  if (t.m === 30) return `Now the **short red hand**. It's half way between ${hr} and ${next}.`;
  return `Now the **short red hand**. It's nearly at ${next}, but not there yet.`;
}
function explainTime(t) {
  const hr = hour12(t.hh), next = hour12(t.hh + 1);
  const longPart = t.m === 0 ? "The long hand points to 12" : `The long hand points to ${minuteNumber(t.m)}`;
  const shortPart = t.m === 0 ? `the short hand points to ${hr}`
    : t.m < 30 ? `the short hand has just gone past ${hr}`
    : t.m === 30 ? `the short hand is half way between ${hr} and ${next}`
    : `the short hand is nearly at ${next}`;
  return `${longPart}, and ${shortPart}. So it's **${timeWords(t.hh, t.m, true)}**.`;
}

// Wrong answers that are worth learning from.
function clockDistractors(t, minuteChoices) {
  const out = [];
  const hr = hour12(t.hh);
  const add = (x) => {
    const c = { hh: hour12(x.hh), m: x.m };
    if (!sameTime(c, t) && !out.some((o) => sameTime(o, c))) out.push(c);
  };
  if (t.m !== 0) add({ hh: minuteNumber(t.m), m: 0 });   // read the long hand as the hour
  if (t.m >= 30) add({ hh: hr + 1, m: t.m });            // "half past 4" for 3:30
  if (t.m > 30) add({ hh: hr, m: 60 - t.m });            // quarter to vs quarter past
  if (t.m > 0 && t.m < 30) add({ hh: hr - 1 || 12, m: t.m });
  for (let i = 0; out.length < 6 && i < 50; i++) add(randomTime(minuteChoices.length > 1 ? minuteChoices : [0, ...minuteChoices]));
  return shuffle(out.slice(0, 4)).slice(0, 2);
}

function clockQuestion(minuteChoices) {
  const t = randomTime(minuteChoices);
  const ring = minuteChoices.some((m) => m % 15 !== 0);
  return Math.random() < 0.5 ? readClockQuestion(t, minuteChoices, ring) : setClockQuestion(t, ring);
}

function readClockQuestion(t, minuteChoices, ring) {
  const opts = shuffle([t, ...clockDistractors(t, minuteChoices)]).map((x) => ({
    label: timeWords(x.hh, x.m, true), small: digitalTime(x.hh, x.m),
    say: timeWords(x.hh, x.m), value: x,
  }));
  opts.forEach((o) => prefetch(o.say));
  let clock;
  return {
    options: opts,
    say: "What time does the clock say?",
    explain: explainTime(t),
    echo: (v) => `${timeWords(v.hh, v.m)}.`,
    render({ answer }) {
      clock = makeClock({ ring });
      clock.set(t.hh, t.m);
      const row = choices(opts, answer);
      const hear = h("button", { class: "pill ghost", style: "--c: var(--blue)",
        onclick: async () => { const tk = screenToken; for (const o of opts) { if (tk !== screenToken) break; await say(o.say, false); } } },
        "🔈 Hear the answers");
      return h("div", { class: "stage" }, clock.el, h("div", { class: "col" }, row, hear));
    },
    check(v) {
      if (sameTime(v, t)) return { ok: true };
      if (v.m !== t.m) return { ok: false, hint: minuteHint(t.m) };
      return { ok: false, hint: hourHint(t) };
    },
    reveal() {
      markRight(opts, opts.find((o) => sameTime(o.value, t)).value);
      clock.glow("minute");
      return new Promise((r) => later(() => { clock.glow("hour"); later(() => { clock.glow(null); r(); }, 900); }, 900));
    },
  };
}

function setClockQuestion(t, ring) {
  let clock, ctl, now = { hh: 12, m: 0 };
  const words = timeWords(t.hh, t.m);
  return {
    say: `Can you make the clock say ${words}? Pick the short hand or the long hand, then tap where it goes. Press Done when it's ready.`,
    show: `Make the clock say **${timeWords(t.hh, t.m, true)}**`,
    explain: explainTime(t),
    render({ answer }) {
      clock = makeClock({ ring });
      clock.set(12, 0);
      const shortBtn = h("button", { class: "handbtn short on" }, h("span", { class: "swatch" }), "Short hand");
      const longBtn = h("button", { class: "handbtn long" }, h("span", { class: "swatch" }), "Long hand");
      ctl = clock.interactive((v) => { now = v; });
      ctl.onSelect = (w) => { shortBtn.classList.toggle("on", w === "hour"); longBtn.classList.toggle("on", w === "minute"); };
      shortBtn.onclick = () => { ctl.select("hour"); say("The short hand shows the hour.", false); };
      longBtn.onclick = () => { ctl.select("minute"); say("The long hand shows the minutes.", false); };
      const doneBtn = h("button", { class: "pill", style: "--c: var(--mint)", onclick: () => answer(now, null) }, "✅ Done");
      return h("div", { class: "stage" }, clock.el,
        h("div", { class: "handpick" }, shortBtn, longBtn, doneBtn));
    },
    check(v) {
      if (sameTime(v, t)) return { ok: true };
      if (v.m !== t.m) { ctl.select("minute"); return { ok: false, hint: minuteHint(t.m) }; }
      ctl.select("hour");
      return { ok: false, hint: hourHint(t) };
    },
    reveal(wasWrong) {
      clock.glow(null);
      if (!wasWrong) return null;
      return clock.animateTo(t.hh, t.m, 1800);
    },
  };
}

// Lessons (slides) for the clock.
function demoClock(hh, m, opts = {}) {
  const c = makeClock(opts);
  c.set(hh, m);
  return c;
}
function clockMeetSlides() {
  let c;
  return [
    { say: "This is a clock. It tells us the time. Let's find out how!",
      visual: () => (c = demoClock(10, 10)).el },
    { say: "The clock has the numbers one to twelve, all the way round.",
      visual: () => (c = demoClock(10, 10)).el,
      then: () => { const all = []; for (let n = 1; n <= 12; n++) later(() => { all.push(n); c.litNumbers(all.slice()); }, n * 350); } },
    { say: "It has two hands. The short red hand is the hour hand. It shows the hour.",
      show: "The **short red hand** is the hour hand.",
      visual: () => { c = demoClock(3, 0); c.glow("hour"); return c.el; } },
    { say: "The long blue hand is the minute hand. It goes all the way round the clock in one hour.",
      show: "The **long blue hand** is the minute hand.",
      visual: () => { c = demoClock(3, 0); c.glow("minute"); return c.el; },
      then: (spoken) => spoken.then(() => c.animateTo(4, 0, 5000)) },
    { say: "Look! While the long hand went all the way round, the short hand moved from three to four. One hour went by.",
      visual: () => (c = demoClock(4, 0)).el },
    { say: "Clock hands always go this way round: from twelve, to one, to two, to three. We call it clockwise.",
      show: "Hands go **clockwise**: 12, 1, 2, 3...",
      visual: () => (c = demoClock(12, 0)).el,
      then: () => c.animateTo(3, 0, 4000) },
  ];
}
function clockOclockSlides() {
  let c;
  return [
    { say: "When the long blue hand points straight up to twelve, we say o'clock.",
      show: "Long hand on **12** means **o'clock**",
      visual: () => { c = demoClock(3, 0); c.glow("minute"); c.litNumbers([12]); return c.el; } },
    { say: "Then look at the short red hand. It points to three. So it's three o'clock!",
      show: "Short hand on **3**: it's **3 o'clock**",
      visual: () => { c = demoClock(3, 0); c.glow("hour"); c.litNumbers([3]); return c.el; } },
    { say: "Now the short hand points to seven. It's seven o'clock. Time for dinner?",
      show: "**7 o'clock**",
      visual: () => { c = demoClock(3, 0); return c.el; },
      then: () => c.animateTo(7, 0, 2500).then(() => { c.glow("hour"); c.litNumbers([7]); }) },
    { say: "At twelve o'clock, both hands point straight up, one on top of the other.",
      show: "**12 o'clock**: both hands point up",
      visual: () => (c = demoClock(12, 0)).el },
  ];
}
function clockHalfSlides() {
  let c;
  return [
    { say: "Start at three o'clock. Now watch the long hand go half way round the clock.",
      visual: () => (c = demoClock(3, 0)).el,
      then: (spoken) => spoken.then(() => c.animateTo(3, 30, 3000)).then(() => { c.glow("minute"); c.litNumbers([6]); }) },
    { say: "The long hand points down to six. Half way round means half past.",
      show: "Long hand on **6** means **half past**",
      visual: () => { c = demoClock(3, 30); c.glow("minute"); c.litNumbers([6]); return c.el; } },
    { say: "The short hand has moved too. It's half way between three and four. So it's half past three.",
      show: "Short hand between **3** and **4**: **half past 3**",
      visual: () => { c = demoClock(3, 30); c.glow("hour"); c.litNumbers([3, 4]); return c.el; } },
    { say: "Be careful! For half past, the short hand has gone past the number. We use the number it just went past.",
      show: "**Half past 3**, not half past 4",
      visual: () => { c = demoClock(3, 30); c.glow("hour"); c.litNumbers([3]); return c.el; } },
  ];
}
function clockQuarterSlides() {
  let c;
  return [
    { say: "If we cut the clock into four pieces, like a pizza, each piece is a quarter.",
      show: "Four quarters, like a pizza 🍕",
      visual: () => { c = demoClock(12, 0); c.litNumbers([12, 3, 6, 9]); return c.el; } },
    { say: "When the long hand goes one quarter of the way round, to three, it's quarter past.",
      show: "Long hand on **3** means **quarter past**",
      visual: () => (c = demoClock(2, 0)).el,
      then: (spoken) => spoken.then(() => c.animateTo(2, 15, 2000)).then(() => { c.glow("minute"); c.litNumbers([3]); }) },
    { say: "Here the short hand has just gone past two. So it's quarter past two.",
      show: "**Quarter past 2**",
      visual: () => { c = demoClock(2, 15); c.glow("hour"); c.litNumbers([2]); return c.el; } },
    { say: "When the long hand gets to nine, there's only one quarter left to go. It's quarter to.",
      show: "Long hand on **9** means **quarter to**",
      visual: () => (c = demoClock(2, 15)).el,
      then: (spoken) => spoken.then(() => c.animateTo(2, 45, 2500)).then(() => { c.glow("minute"); c.litNumbers([9]); }) },
    { say: "The short hand is nearly at three. So it's quarter to three. Three o'clock is coming soon!",
      show: "**Quarter to 3**",
      visual: () => { c = demoClock(2, 45); c.glow("hour"); c.litNumbers([3]); return c.el; } },
  ];
}
function clockFivesSlides() {
  let c;
  for (let n = 1; n <= 12; n++) prefetch(numberWord(n * 5));
  return [
    { say: "The long hand counts minutes. Each number is five minutes. Let's count by fives!",
      visual: () => { c = demoClock(4, 0, { ring: true }); return c.el; },
      then: (spoken) => spoken.then(() => {
        const lit = [];
        for (let n = 1; n <= 12; n++) later(() => { lit.push(n); c.litNumbers(lit.slice()); say(numberWord(n * 5), false); }, (n - 1) * 900);
      }) },
    { say: "When the long hand points to two, that's ten minutes. It's ten past four.",
      show: "Long hand on **2**: **10 past 4**",
      visual: () => { c = demoClock(4, 10, { ring: true }); c.glow("minute"); c.litNumbers([2]); return c.el; } },
    { say: "On the other side, we count how many minutes are left until the next hour. Long hand on eight: twenty minutes to go. It's twenty to five.",
      show: "Long hand on **8**: **20 to 5**",
      visual: () => { c = demoClock(4, 40, { ring: true }); c.glow("minute"); c.litNumbers([8, 9, 10, 11]); return c.el; } },
  ];
}

// ------------------------------------------------------------ calendar games
function dayChoices(right, avoid = []) {
  const others = shuffle([0, 1, 2, 3, 4, 5, 6].filter((d) => d !== right && !avoid.includes(d))).slice(0, 2);
  return shuffle([right, ...others]).map((d) => ({ label: DAYS[d], say: DAYS[d], value: d }));
}
function chooseQuestion({ say: q, show, options, right, explain, visual, hint, reveal }) {
  options.forEach((o) => prefetch(o.say));
  return {
    options, say: q, show, explain,
    echo: (v) => `${options.find((o) => o.value === v).say}.`,
    render({ answer }) {
      const row = choices(options, answer);
      const v = visual ? visual() : null;
      return h("div", { class: "stage column" }, v, row);
    },
    check: (v) => (v === right ? { ok: true } : { ok: false, hint }),
    reveal() { markRight(options, right); return reveal ? reveal() : null; },
  };
}

function daysQuestion() {
  const t = today();
  const td = t.getDay();
  let strip;
  const stripVisual = (now) => () => (strip = makeStrip({ now })).el;
  const kind = pick(["today", "tomorrow", "yesterday", "after", "before"]);
  if (kind === "today") {
    return chooseQuestion({
      say: "What day is it today?", options: dayChoices(td), right: td,
      explain: `Today is **${DAYS[td]}**.`, hint: "Have a look at the calendar, or ask a grown-up what today is.",
    });
  }
  if (kind === "tomorrow" || kind === "yesterday") {
    const right = (td + (kind === "tomorrow" ? 1 : 6)) % 7;
    return chooseQuestion({
      say: `Today is ${DAYS[td]}. What day ${kind === "tomorrow" ? "will it be tomorrow" : "was it yesterday"}?`,
      show: `Today is **${DAYS[td]}**. What day ${kind === "tomorrow" ? "is **tomorrow**" : "was **yesterday**"}?`,
      options: dayChoices(right, [td]), right, visual: stripVisual(true),
      hint: kind === "tomorrow" ? "Tomorrow is the day after today. Find today, then look at the next day."
        : "Yesterday is the day before today. Find today, then look at the day before.",
      explain: kind === "tomorrow" ? `The day after ${DAYS[td]} is **${DAYS[right]}**.` : `The day before ${DAYS[td]} is **${DAYS[right]}**.`,
      reveal: () => strip.chips.get(right).classList.add("lit"),
    });
  }
  const from = Math.floor(Math.random() * 7);
  const after = kind === "after";
  const right = (from + (after ? 1 : 6)) % 7;
  return chooseQuestion({
    say: `Which day comes ${after ? "after" : "before"} ${DAYS[from]}?`,
    show: `Which day comes **${after ? "after" : "before"}** ${DAYS[from]}?`,
    options: dayChoices(right, [from]), right, visual: stripVisual(false),
    hint: `Find ${DAYS[from]}, then look at the day ${after ? "next to it" : "just before it"}. The week goes round and round.`,
    explain: `**${DAYS[right]}** comes ${after ? "after" : "before"} ${DAYS[from]}.`,
    reveal: () => { strip.chips.get(from).classList.add("now"); strip.chips.get(right).classList.add("lit"); },
  });
}

function gridQuestion() {
  const t = today();
  const y = t.getFullYear(), mo = t.getMonth();
  const kind = pick(["find", "find", "today", "whatday"]);
  const d = kind === "today" ? t.getDate() : 1 + Math.floor(Math.random() * daysInMonth(y, mo));
  const date = mkDate(y, mo, d);
  if (kind === "whatday") {
    let m;
    return chooseQuestion({
      say: `Look at the calendar. What day is the ${ordinalWord(d)}?`,
      show: `What day is the **${ordinal(d)}**?`,
      options: dayChoices(date.getDay()), right: date.getDay(),
      visual: () => h("div", { class: "month" }, (m = makeMonth(y, mo, { marks: false })).el),
      hint: `Find the number ${d}, then look up to the top of its column.`,
      explain: `The ${ordinal(d)} is in the **${DAYS[date.getDay()]}** column.`,
      reveal: () => m.cells.get(d).classList.add("lit"),
    });
  }
  let m;
  return {
    say: kind === "today" ? "Can you find today on the calendar? Tap it!" : `Can you find the ${ordinalWord(d)} on the calendar? Tap it!`,
    show: kind === "today" ? "Tap **today**" : `Tap the **${ordinal(d)}**`,
    explain: kind === "today" ? `Today is the **${ordinal(d)}**. It's a ${DAYS[date.getDay()]}.`
      : `Here's the **${ordinal(d)}**. It's a ${DAYS[date.getDay()]}.`,
    echo: (v) => `The ${ordinalWord(v)}.`,
    render({ answer }) {
      m = makeMonth(y, mo, { marks: false, onTap: (dt, cell) => answer(dt.getDate(), cell) });
      return h("div", { class: "month" }, h("div", { class: "mname" }, `${MONTHS[mo]} ${y}`), m.el);
    },
    check: (v) => (v === d ? { ok: true } : {
      ok: false,
      hint: kind === "today" ? `Today is the ${ordinalWord(d)}. Look for the number ${d}.`
        : v < d ? `${d} is bigger than ${v}. Keep counting forward.` : `${d} is smaller than ${v}. Look back a bit.`,
    }),
    reveal: () => { m.cells.get(d).classList.add("lit"); },
  };
}

function monthsQuestion() {
  const mo = today().getMonth();
  const kind = pick(["now", "after", "after", "season", "count"]);
  const monthOpts = (right) => shuffle([right, ...shuffle([...Array(12).keys()].filter((x) => x !== right)).slice(0, 2)])
    .map((x) => ({ label: MONTHS[x], say: MONTHS[x], value: x }));
  let months;
  const monthsVisual = () => (months = makeMonths()).el;
  if (kind === "now") {
    return chooseQuestion({
      say: "What month is it now?", options: monthOpts(mo), right: mo,
      hint: "Look at the calendar. The month's name is at the top.",
      explain: `It's **${MONTHS[mo]}**.`,
    });
  }
  if (kind === "after") {
    const from = Math.floor(Math.random() * 12);
    const right = (from + 1) % 12;
    return chooseQuestion({
      say: `Which month comes after ${MONTHS[from]}?`, show: `Which month comes after **${MONTHS[from]}**?`,
      options: monthOpts(right), right, visual: monthsVisual,
      hint: `Find ${MONTHS[from]}, then look at the next one.${from === 11 ? " After the last month, the year starts again." : ""}`,
      explain: `After ${MONTHS[from]} comes **${MONTHS[right]}**.`,
      reveal: () => months.chips[right].classList.add("lit"),
    });
  }
  if (kind === "season") {
    const m2 = Math.floor(Math.random() * 12);
    const se = season(m2).name;
    const opts = ["summer", "autumn", "winter", "spring"].map((x) => ({
      label: `${SEASON_EMOJI[x]} ${x}`, say: x, value: x,
    }));
    return chooseQuestion({
      say: `Where we live, what season is it in ${MONTHS[m2]}?`, show: `What season is it in **${MONTHS[m2]}**?`,
      options: shuffle(opts), right: se, visual: monthsVisual,
      hint: "Each month has a little picture for its season. Find the month and look at its picture.",
      explain: `${MONTHS[m2]} is in **${se}**. The ${se} months are ${seasonMonths(se).join(", ")}.`,
      reveal: () => months.chips[m2].classList.add("lit"),
    });
  }
  const opts = shuffle([7, 12, 10]).map((x) => ({ label: String(x), say: numberWord(x), value: x }));
  return chooseQuestion({
    say: "How many months are in one year?", options: opts, right: 12, visual: monthsVisual,
    hint: "Count the months on the screen, one by one.",
    explain: "There are **12** months in a year.",
    reveal: () => lightInTurn(months.chips, 250),
  });
}

function sleepsQuestion() {
  const t = today();
  const y = t.getFullYear(), mo = t.getMonth();
  // A target 1-7 days ahead that is still in this month's grid, or a weekday.
  const left = daysInMonth(y, mo) - t.getDate();
  const useDate = left >= 2 && Math.random() < 0.5;
  const n = useDate ? 1 + Math.floor(Math.random() * Math.min(7, left)) : 1 + Math.floor(Math.random() * 6);
  const target = addDays(t, n);
  const label = useDate ? `the ${ordinalWord(target.getDate())}` : DAYS[target.getDay()];
  const showLabel = useDate ? `the **${ordinal(target.getDate())}**` : `**${DAYS[target.getDay()]}**`;
  const opts = shuffle([n, ...shuffle([1, 2, 3, 4, 5, 6, 7, 8].filter((x) => x !== n && Math.abs(x - n) <= 3)).slice(0, 2)])
    .map((x) => ({ label: String(x), say: numberWord(x), value: x }));
  let m, strip;
  const inMonth = target.getMonth() === mo;
  return chooseQuestion({
    say: `Today is ${DAYS[t.getDay()]} the ${ordinalWord(t.getDate())}. How many sleeps until ${label}?`,
    show: `How many sleeps until ${showLabel}?`,
    options: opts, right: n,
    visual: () => inMonth ? h("div", { class: "month" }, (m = makeMonth(y, mo)).el) : (strip = makeStrip({ now: true })).el,
    hint: "Start at today. Count one for every day after today, until you get there.",
    explain: `Count the days after today: ${[...Array(n).keys()].map((i) => i + 1).join(", ")}. It's **${sleepsWords(n)}**.`,
    reveal: () => {
      const els = [];
      for (let i = 1; i <= n; i++) {
        const d = addDays(t, i);
        els.push(inMonth ? m.cells.get(d.getDate()) : strip.chips.get(d.getDay()));
      }
      return lightInTurn(els);
    },
  });
}

// Lessons (slides) for the calendar.
function daysSlides() {
  const t = today(), td = t.getDay();
  let st;
  const order = weekOrder();
  return [
    { say: `There are seven days in a week. ${order.map((d) => DAYS[d]).join(", ")}.`,
      show: "A week has **7 days**",
      visual: () => (st = makeStrip()).el,
      then: () => lightInTurn(order.map((d) => st.chips.get(d)), 700) },
    { say: "Saturday and Sunday are the weekend. The other five are weekdays.",
      visual: () => { st = makeStrip(); [6, 0].forEach((d) => st.chips.get(d).classList.add("lit")); return st.el; } },
    { say: `Today is ${DAYS[td]}.`, show: `Today is **${DAYS[td]}**`,
      visual: () => (st = makeStrip({ now: true })).el },
    { say: `Yesterday was the day before today: ${DAYS[(td + 6) % 7]}. Tomorrow is the day after today: ${DAYS[(td + 1) % 7]}.`,
      show: `Yesterday: **${DAYS[(td + 6) % 7]}**. Tomorrow: **${DAYS[(td + 1) % 7]}**`,
      visual: () => { st = makeStrip({ now: true }); st.chips.get((td + 6) % 7).classList.add("lit"); st.chips.get((td + 1) % 7).classList.add("lit"); return st.el; } },
    { say: `After ${DAYS[order[6]]}, the week starts again with ${DAYS[order[0]]}. Round and round!`,
      visual: () => (st = makeStrip()).el,
      then: () => lightInTurn([st.chips.get(order[6]), st.chips.get(order[0])], 900) },
  ];
}
function gridSlides() {
  const t = today(), y = t.getFullYear(), mo = t.getMonth();
  let m;
  const month = (opts) => () => h("div", { class: "month" }, h("div", { class: "mname" }, `${MONTHS[mo]} ${y}`), (m = makeMonth(y, mo, opts)).el);
  return [
    { say: `This is a calendar. It shows all the days in one month. This month is ${MONTHS[mo]}.`,
      visual: month({}) },
    { say: "Each box is one day. The number is the date. We count the days, from one.",
      visual: month({ marks: false }),
      then: () => lightInTurn([1, 2, 3, 4, 5].map((d) => m.cells.get(d)), 600) },
    { say: "Each row is one week. The days' names are at the top.",
      visual: month({ marks: false }),
      then: () => {
        const firstRow = [];
        for (let d = 1; d <= 7 - m.lead; d++) firstRow.push(m.cells.get(d));
        return lightInTurn(firstRow, 300);
      } },
    { say: `Today has a pink box. Today is ${dateWords(t)}.`,
      show: `Today: **${DAYS[t.getDay()]} ${ordinal(t.getDate())}**`, visual: month({}) },
  ];
}
function monthsSlides() {
  const mo = today().getMonth();
  const se = season(mo);
  let ms;
  return [
    { say: `There are twelve months in a year. ${MONTHS.join(", ")}.`,
      show: "A year has **12 months**",
      visual: () => (ms = makeMonths()).el,
      then: () => lightInTurn(ms.chips, 550) },
    { say: `It's ${MONTHS[mo]} now.`, show: `Now it's **${MONTHS[mo]}**`, visual: () => (ms = makeMonths({ now: true })).el },
    { say: "A year also has four seasons: summer, autumn, winter and spring. Each season is three months long.",
      visual: () => (ms = makeMonths()).el },
    { say: `Where we live, it's ${se.name} in ${seasonMonths(se.name).join(", ")}.`,
      show: `${se.emoji} **${se.name}**: ${seasonMonths(se.name).join(", ")}`,
      visual: () => { ms = makeMonths({ now: true }); MONTHS.forEach((_, i) => season(i).name === se.name && ms.chips[i].classList.add("lit")); return ms.el; } },
    { say: "After December, a new year starts again with January.",
      visual: () => { ms = makeMonths(); ms.chips[11].classList.add("lit"); ms.chips[0].classList.add("lit"); return ms.el; } },
  ];
}
function sleepsSlides() {
  const t = today(), y = t.getFullYear(), mo = t.getMonth();
  const left = daysInMonth(y, mo) - t.getDate();
  const n = Math.max(1, Math.min(3, left));
  const target = addDays(t, n);
  const inMonth = target.getMonth() === mo;
  let m, st;
  const vis = () => inMonth ? h("div", { class: "month" }, (m = makeMonth(y, mo)).el) : (st = makeStrip({ now: true })).el;
  const cellsTo = () => [...Array(n).keys()].map((i) => {
    const d = addDays(t, i + 1);
    return inMonth ? m.cells.get(d.getDate()) : st.chips.get(d.getDay());
  });
  const up = upcomingEvents(1)[0];
  const slides = [
    { say: "How long until something special? We can count the sleeps!", visual: vis },
    { say: `Start at today. Then count one for each day after today. Let's count to ${DAYS[target.getDay()]}.`,
      visual: vis,
      then: (spoken) => spoken.then(() => {
        cellsTo().forEach((c, i) => later(() => { c.classList.add("lit"); say(numberWord(i + 1), false); }, i * 900));
      }) },
    { say: `${DAYS[target.getDay()]} is ${sleepsWords(n)} away. Every night you sleep, it gets one closer!`,
      visual: vis, then: () => cellsTo().forEach((c) => c.classList.add("lit")) },
  ];
  if (up && up.sleeps > 0) {
    slides.push({ say: `And ${up.name} is ${sleepsWords(up.sleeps)} away!`, show: `${up.emoji || "⭐"} **${up.name}**: ${up.sleeps} sleeps`,
      visual: () => h("div", { class: "big-emoji pop" }, up.emoji || "⭐") });
  }
  return slides;
}

// ------------------------------------------------------------------- start
fetch("config.json").then((r) => (r.ok ? r.json() : {})).catch(() => ({}))
  .then((cfg) => { CONFIG = { ...CONFIG, ...cfg }; })
  .finally(() => {
    showStars();
    const start = new URLSearchParams(location.search).get("start");
    go(start === "clock" ? clockNowScreen : start === "calendar" ? calendarScreen : homeScreen);
  });

// For tests.
Object.assign(window.__clockCalendar, { timeWords, numberWord, ordinalWord, season, clockDistractors, daysBetween, upcomingEvents, makeClock });
