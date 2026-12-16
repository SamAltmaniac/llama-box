// Checks for Letters & Sounds' fixed data and the tracing checker.
//   node modules/letters/test_letters.js
"use strict";
const assert = require("assert");
const path = require("path");
const P = require(path.join(__dirname, "web", "data.js"));
const T = require(path.join(__dirname, "web", "trace.js"));

let failures = 0;
function test(name, fn) {
  try { fn(); console.log("ok   " + name); } catch (e) { failures++; console.log("FAIL " + name + "\n     " + e.message); }
}

// Seeded random, so a failure can be repeated.
let seed = 12345;
const rand = () => ((seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648);

const soundById = Object.fromEntries(P.SOUNDS.map((s) => [s.id, s]));

test("every sound is in its set's list, and every set member is a sound", () => {
  for (const [set, list] of Object.entries(P.SETS)) {
    for (const id of list.split(" ")) {
      assert(soundById[id], `set ${set}: unknown sound ${id}`);
      assert.strictEqual(soundById[id].set, +set, `${id} is listed in set ${set} but says set ${soundById[id].set}`);
    }
  }
  for (const s of P.SOUNDS) assert(P.SETS[s.set].split(" ").includes(s.id), `${s.id} missing from SETS[${s.set}]`);
});

test("every letter of every sound can be written", () => {
  for (const s of P.SOUNDS) for (const ch of s.g) {
    assert(P.LETTERS[ch], `no handwriting for ${ch}`);
    assert(P.HOW_TO_WRITE[ch], `no how-to-write words for ${ch}`);
  }
});

test("letter strokes stay on the four lines", () => {
  for (const [ch, l] of Object.entries(P.LETTERS)) {
    for (const st of l.strokes) for (const [x, y] of st) {
      assert(x >= -1 && x <= l.w + 1, `${ch}: x ${x} outside 0..${l.w}`);
      assert(y >= -1 && y <= 151, `${ch}: y ${y} outside 0..150`);
    }
  }
});

test("key words start (or end) with their letters", () => {
  for (const s of P.SOUNDS) {
    const w = s.key.replace("-", "");
    if (s.end) assert(w.endsWith(s.g), `${s.key} should end with ${s.g}`);
    else if (s.mid) assert(w.includes(s.g), `${s.key} should contain ${s.g}`);
    else assert(w.startsWith(s.g), `${s.key} should start with ${s.g}`);
  }
});

test("every word is spelled exactly by its sounds, all known sounds", () => {
  for (const w of P.WORDS) {
    for (const id of w.sounds) assert(soundById[id], `${w.word}: unknown sound ${id}`);
    assert.strictEqual(w.sounds.map((id) => soundById[id].g).join(""), w.word, `${w.word} != ${w.sounds.join("+")}`);
    assert(w.pic, `${w.word} has no picture`);
  }
});

test("words are unique, and each set has enough words to play with", () => {
  const seen = new Set();
  for (const w of P.WORDS) { assert(!seen.has(w.word), `${w.word} twice`); seen.add(w.word); }
  const setOf = (w) => Math.max(...w.sounds.map((id) => soundById[id].set));
  for (const set of [2, 3, 4, 5, 6, 7, 8, 9, 10]) {
    const n = P.WORDS.filter((w) => setOf(w) <= set).length;
    assert(n >= 6, `only ${n} words by set ${set}`);
  }
});

// A hand's wobble is slow (a wave along the stroke) plus a little jitter.
function wobble(stroke, amount) {
  const ph1 = rand() * 6, ph2 = rand() * 6;
  return T.resample(stroke, 80).map(([x, y], k) => [
    x + (amount / 2) * Math.sin(k / 9 + ph1) + (rand() - 0.5) * 2,
    y + (amount / 2) * Math.sin(k / 11 + ph2) + (rand() - 0.5) * 2,
  ]);
}

test("a careful trace of every stroke passes", () => {
  for (const [ch, l] of Object.entries(P.LETTERS)) l.strokes.forEach((st, i) => {
    const r = T.check(st, st.length === 1 ? [st[0]] : wobble(st, 8));
    assert(r.ok, `${ch} stroke ${i + 1}: ${r.reason}`);
  });
});

test("a shaky trace that stays near the line passes", () => {
  for (const [ch, l] of Object.entries(P.LETTERS)) l.strokes.forEach((st, i) => {
    if (st.length === 1) return;
    const shifted = wobble(st, 14).map(([x, y]) => [x + 5, y + 4]);
    const r = T.check(st, shifted);
    assert(r.ok, `${ch} stroke ${i + 1}: ${r.reason}`);
  });
});

test("writing a stroke backwards is caught", () => {
  for (const [ch, l] of Object.entries(P.LETTERS)) l.strokes.forEach((st, i) => {
    if (st.length === 1) return;
    const r = T.check(st, wobble(st, 4).reverse());
    assert(!r.ok && (r.reason === "backwards" || r.reason === "start"), `${ch} stroke ${i + 1} backwards: ${r.reason}`);
  });
  // Round letters, where the start and end are close: the reason must be the direction.
  for (const ch of ["o", "c", "a", "s"]) {
    const r = T.check(P.LETTERS[ch].strokes[0], wobble(P.LETTERS[ch].strokes[0], 4).reverse());
    assert.strictEqual(r.reason, "backwards", `${ch}: ${r.reason}`);
  }
});

test("stopping halfway is caught", () => {
  for (const [ch, l] of Object.entries(P.LETTERS)) l.strokes.forEach((st, i) => {
    if (st.length === 1) return;
    const half = T.resample(st, 80).slice(0, 40);
    const r = T.check(st, half);
    assert(!r.ok, `${ch} stroke ${i + 1}: half a stroke passed`);
  });
});

test("a scribble, or another letter, doesn't pass", () => {
  for (const [ch, l] of Object.entries(P.LETTERS)) {
    const st = l.strokes[0];
    if (st.length === 1) continue;
    const scribble = Array.from({ length: 60 }, (_, k) => [st[0][0] + (k ? rand() * 60 - 10 : 0), st[0][1] + (k ? rand() * 60 - 10 : 0)]);
    assert(!T.check(st, scribble).ok, `${ch}: scribble passed`);
    const shapes = ["o", "l", "z", "s", "v"].filter((o) => o !== ch && P.LETTERS[o].strokes[0] !== st);
    for (const o of shapes) {
      const other = P.LETTERS[o].strokes[0];
      // Put the other letter where this one starts.
      const dx = st[0][0] - other[0][0], dy = st[0][1] - other[0][1];
      const moved = other.map(([x, y]) => [x + dx, y + dy]);
      const r = T.check(st, moved);
      // Some pairs genuinely share a first stroke (l is the stick of b, d, h, k).
      if (r.ok) assert(sharesShape(ch, o), `${ch}: writing ${o} passed`);
    }
  }
});
function sharesShape(a, b) {
  const sticks = "bdhkl";
  return (sticks.includes(a) && b === "l") || (a === "l" && sticks.includes(b));
}

test("dots: near passes, far fails", () => {
  const dot = P.LETTERS.i.strokes[1];
  assert(T.check(dot, [[dot[0][0] + 6, dot[0][1] - 5]]).ok);
  assert(!T.check(dot, [[dot[0][0] + 40, dot[0][1]]]).ok);
});

test("the server can say every sound, and only those", () => {
  const src = require("fs").readFileSync(path.join(__dirname, "letters-server.py"), "utf8");
  const block = src.slice(src.indexOf("SOUNDS = {"), src.indexOf("\n}\n", src.indexOf("SOUNDS = {")));
  const specs = {};
  for (const m of block.matchAll(/"([a-z]+)": \("([^"]+)", (\d+), (\d+), ([\d.]+)\)/g)) specs[m[1]] = [m[2], +m[3], +m[4], +m[5]];
  assert.deepStrictEqual(Object.keys(specs).sort(), P.SOUNDS.map((x) => x.id).sort());
  for (const [id, [ps, a, b, slow]] of Object.entries(specs)) {
    const chars = [...ps];
    assert(0 <= a && a < b && b <= chars.length, `${id}: ${a}..${b} outside "${ps}"`);
    assert(!/[ˈˌː]/.test(chars[a]) || /[ˈˌ]/.test(chars[a]), `${id}: cut starts on a length mark`);
    assert(slow > 0.3 && slow <= 1, `${id}: speed factor ${slow}`);
  }
});

if (failures) { console.log(`\n${failures} failed`); process.exit(1); }
console.log("\nall passed");
