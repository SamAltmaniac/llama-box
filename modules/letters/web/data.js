// Letters & Sounds data: which sounds, in what order, how each letter is
// written, and the words she can build and read.
//
// The order follows the common UK/Australian synthetic-phonics sequence
// (lower-case letters first, a few sounds at a time, words made only from
// sounds already met). Everything here is fixed and checked by
// test_letters.js: every word is spelled exactly by its sounds, and only
// uses sounds from its own set or earlier ones.
"use strict";

// (Wrapped so its names don't clash with app.js's in the browser.)
(function () {

// ------------------------------------------------------------ handwriting
// Letters are drawn on four lines, in letter units with y pointing down:
//   0 = top of tall letters, 50 = top of small letters,
//   100 = the line letters sit on, 150 = bottom of tails (g j p q y).
// Each letter is a list of strokes (one pen-down each), in writing order.
// A stroke is a list of [x, y] points; arcs are expanded below. A stroke of
// one point is a dot (i, j).

function arc(cx, cy, rx, ry, a0, a1) {
  // Angles in degrees, 0 = right, 90 = down (screen coordinates), so going
  // from a larger angle to a smaller one is anticlockwise on screen.
  const pts = [];
  const n = Math.max(2, Math.ceil(Math.abs(a1 - a0) / 6));
  for (let i = 0; i <= n; i++) {
    const a = ((a0 + ((a1 - a0) * i) / n) * Math.PI) / 180;
    pts.push([+(cx + rx * Math.cos(a)).toFixed(2), +(cy + ry * Math.sin(a)).toFixed(2)]);
  }
  return pts;
}
const L = (...pts) => pts; // straight segments through the given points
const join = (...parts) => parts.flat().filter((p, i, a) => !i || p[0] !== a[i - 1][0] || p[1] !== a[i - 1][1]);

// The round part of a, d, g, q: start at the top right, go round anticlockwise.
const bowl = () => arc(28, 75, 22, 25, -25, -385);

const LETTERS = {
  a: { w: 58, strokes: [join(bowl(), L([50, 50], [50, 100]))] },
  b: { w: 56, strokes: [join(L([8, 0], [8, 100], [8, 75]), arc(30, 75, 22, 25, 180, 535))] },
  c: { w: 52, strokes: [arc(28, 75, 22, 25, -40, -320)] },
  d: { w: 58, strokes: [join(bowl(), L([50, 0], [50, 100]))] },
  e: { w: 56, strokes: [join(L([6, 75], [50, 75]), arc(28, 75, 22, 25, 0, -320))] },
  f: { w: 46, strokes: [join(arc(30, 18, 14, 16, -20, -180), L([16, 100])), L([4, 50], [34, 50])] },
  g: { w: 58, strokes: [join(bowl(), L([50, 50], [50, 128]), arc(34, 128, 16, 18, 0, 165))] },
  h: { w: 52, strokes: [join(L([8, 0], [8, 100], [8, 72]), arc(26, 72, 18, 20, 180, 360), L([44, 100]))] },
  i: { w: 16, strokes: [L([8, 50], [8, 100]), [[8, 28]]] },
  j: { w: 36, strokes: [join(L([26, 50], [26, 130]), arc(13, 130, 13, 16, 0, 165)), [[26, 28]]] },
  k: { w: 46, strokes: [L([8, 0], [8, 100]), L([40, 50], [9, 78], [40, 100])] },
  l: { w: 18, strokes: [L([9, 0], [9, 100])] },
  m: { w: 70, strokes: [join(L([6, 50], [6, 100], [6, 70]), arc(20, 70, 14, 18, 180, 360), L([34, 100], [34, 70]), arc(48, 70, 14, 18, 180, 360), L([62, 100]))] },
  n: { w: 52, strokes: [join(L([8, 50], [8, 100], [8, 72]), arc(26, 72, 18, 20, 180, 360), L([44, 100]))] },
  o: { w: 56, strokes: [arc(28, 75, 22, 25, -90, -450)] },
  p: { w: 56, strokes: [join(L([8, 50], [8, 150], [8, 75]), arc(30, 75, 22, 25, 180, 535))] },
  q: { w: 62, strokes: [join(bowl(), L([50, 50], [50, 150], [58, 140]))] },
  r: { w: 46, strokes: [join(L([8, 50], [8, 100], [8, 72]), arc(26, 72, 18, 20, 180, 305))] },
  s: { w: 42, strokes: [join(arc(21, 62.5, 16, 12.5, -30, -270), arc(21, 87.5, 16, 12.5, -90, 150))] },
  t: { w: 42, strokes: [join(L([18, 20], [18, 90]), arc(28, 90, 10, 10, 180, 45)), L([6, 50], [36, 50])] },
  u: { w: 52, strokes: [join(L([8, 50], [8, 78]), arc(26, 78, 18, 22, 180, 0), L([44, 50], [44, 100]))] },
  v: { w: 48, strokes: [L([4, 50], [24, 100], [44, 50])] },
  w: { w: 64, strokes: [L([4, 50], [18, 100], [32, 62], [46, 100], [60, 50])] },
  x: { w: 48, strokes: [L([6, 50], [42, 100]), L([42, 50], [6, 100])] },
  y: { w: 50, strokes: [L([6, 50], [25, 99]), L([44, 50], [14, 150])] },
  z: { w: 48, strokes: [L([6, 50], [42, 50], [6, 100], [42, 100])] },
};

// What the voice says while showing how to write each letter: where to
// start and which way to go, in words a five-year-old knows.
const HOW_TO_WRITE = {
  a: "Start at the top. Round like a ball, then up, and straight down.",
  b: "Start at the top. Down tall, back up a little, and round the tummy.",
  c: "Start at the top. Curl round, like a ball.",
  d: "Start at the top. Round like a ball, then up tall, and down.",
  e: "Start in the middle. Go across, then curl round.",
  f: "Start at the top. Curl over, and down. Then a line across.",
  g: "Start at the top. Round like a ball, then down, and a hook at the bottom.",
  h: "Start at the top. Down tall, back up, over the hill, and down.",
  i: "Down. Then a dot on the top.",
  j: "Down, past the line, and a hook. Then a dot on the top.",
  k: "Start at the top. Down tall. Then in, and out.",
  l: "Start at the top. Down tall.",
  m: "Down, back up, over the hill, and down. Over the next hill, and down.",
  n: "Down, back up, over the hill, and down.",
  o: "Start at the top. All the way round, back to the start.",
  p: "Down, past the line. Back up, and round.",
  q: "Start at the top. Round like a ball, then up, and down past the line, with a flick.",
  r: "Down, back up, and over a little bit.",
  s: "Start at the top. Curl round one way, then curl round the other way.",
  t: "Start up high. Down, with a curl at the bottom. Then a line across.",
  u: "Down, round the bottom, up, and down.",
  v: "Down to the bottom, and back up.",
  w: "Down, up, down, up.",
  x: "One line down this way. Then one line down that way.",
  y: "Down to the middle. Then a long line down past the line.",
  z: "Across, down to the corner, and across.",
};

// ------------------------------------------------------------------ sounds
// One entry per sound she learns. `g` is how it's written, `set` is when it
// comes in (sets build on each other), `key` is a word that starts with the
// sound (or ends with it, `end: true`), with its picture.
const SOUNDS = [
  { id: "s", g: "s", set: 1, key: "sun", pic: "☀️" },
  { id: "a", g: "a", set: 1, key: "ant", pic: "🐜" },
  { id: "t", g: "t", set: 1, key: "tiger", pic: "🐯" },
  { id: "p", g: "p", set: 1, key: "pig", pic: "🐷" },
  { id: "i", g: "i", set: 2, key: "insect", pic: "🐞" },
  { id: "n", g: "n", set: 2, key: "nest", pic: "🪺" },
  { id: "m", g: "m", set: 2, key: "monkey", pic: "🐒" },
  { id: "d", g: "d", set: 2, key: "dog", pic: "🐶" },
  { id: "g", g: "g", set: 3, key: "goat", pic: "🐐" },
  { id: "o", g: "o", set: 3, key: "octopus", pic: "🐙" },
  { id: "c", g: "c", set: 3, key: "cat", pic: "🐱" },
  { id: "k", g: "k", set: 3, key: "kite", pic: "🪁" },
  { id: "ck", g: "ck", set: 4, key: "duck", pic: "🦆", end: true },
  { id: "e", g: "e", set: 4, key: "egg", pic: "🥚" },
  { id: "u", g: "u", set: 4, key: "umbrella", pic: "☂️" },
  { id: "r", g: "r", set: 4, key: "rabbit", pic: "🐰" },
  { id: "h", g: "h", set: 5, key: "horse", pic: "🐴" },
  { id: "b", g: "b", set: 5, key: "bear", pic: "🐻" },
  { id: "f", g: "f", set: 5, key: "fish", pic: "🐟" },
  { id: "ff", g: "ff", set: 5, key: "puff", pic: "💨", end: true },
  { id: "l", g: "l", set: 5, key: "lion", pic: "🦁" },
  { id: "ll", g: "ll", set: 5, key: "bell", pic: "🔔", end: true },
  { id: "ss", g: "ss", set: 5, key: "dress", pic: "👗", end: true },
  { id: "j", g: "j", set: 6, key: "jellyfish", pic: "🪼" },
  { id: "v", g: "v", set: 6, key: "volcano", pic: "🌋" },
  { id: "w", g: "w", set: 6, key: "web", pic: "🕸️" },
  { id: "x", g: "x", set: 6, key: "fox", pic: "🦊", end: true },
  { id: "y", g: "y", set: 7, key: "yo-yo", pic: "🪀" },
  { id: "z", g: "z", set: 7, key: "zebra", pic: "🦓" },
  { id: "zz", g: "zz", set: 7, key: "buzz", pic: "🐝", end: true },
  { id: "qu", g: "qu", set: 7, key: "queen", pic: "👸" },
  { id: "ch", g: "ch", set: 8, key: "chick", pic: "🐤" },
  { id: "sh", g: "sh", set: 8, key: "ship", pic: "🚢" },
  { id: "th", g: "th", set: 8, key: "thumb", pic: "👍" },
  { id: "ng", g: "ng", set: 8, key: "ring", pic: "💍", end: true },
  { id: "ai", g: "ai", set: 9, key: "rain", pic: "🌧️", mid: true },
  { id: "ee", g: "ee", set: 9, key: "tree", pic: "🌳", end: true },
  { id: "igh", g: "igh", set: 9, key: "night", pic: "🌃", mid: true },
  { id: "oa", g: "oa", set: 9, key: "boat", pic: "⛵", mid: true },
  { id: "oo", g: "oo", set: 9, key: "moon", pic: "🌙", mid: true },
  { id: "ar", g: "ar", set: 10, key: "car", pic: "🚗", end: true },
  { id: "or", g: "or", set: 10, key: "fork", pic: "🍴", mid: true },
];

const SETS = {
  1: "s a t p", 2: "i n m d", 3: "g o c k", 4: "ck e u r", 5: "h b f l ff ll ss",
  6: "j v w x", 7: "y z zz qu", 8: "ch sh th ng", 9: "ai ee igh oa oo", 10: "ar or",
};

// ------------------------------------------------------------------- words
// Words with a clear picture, split into their sounds. Each uses only sounds
// from its set and earlier ones (checked by the test). All are everyday,
// gentle words.
const WORDS = [
  // set 1-2
  ["ant", "a n t", "🐜"], ["pan", "p a n", "🍳"], ["pin", "p i n", "📌"],
  ["map", "m a p", "🗺️"], ["tap", "t a p", "🚰"], ["tin", "t i n", "🥫"],
  ["sad", "s a d", "😢"], ["nap", "n a p", "😴"], ["man", "m a n", "👨"],
  // set 3
  ["cat", "c a t", "🐱"], ["dog", "d o g", "🐶"], ["pig", "p i g", "🐷"],
  ["cap", "c a p", "🧢"], ["kid", "k i d", "🧒"], ["pod", "p o d", "🫛"],
  ["dot", "d o t", "⚫"], ["mop", "m o p", "🧹"],
  // set 4
  ["duck", "d u ck", "🦆"], ["sock", "s o ck", "🧦"], ["rock", "r o ck", "🪨"],
  ["net", "n e t", "🥅"], ["pen", "p e n", "🖊️"], ["ten", "t e n", "🔟"],
  ["red", "r e d", "🟥"], ["sun", "s u n", "☀️"], ["cup", "c u p", "☕"],
  ["nut", "n u t", "🥜"], ["run", "r u n", "🏃"], ["rat", "r a t", "🐀"],
  ["tent", "t e n t", "⛺"], ["drum", "d r u m", "🥁"], ["nest", "n e s t", "🪺"],
  ["rocket", "r o ck e t", "🚀"],
  // set 5
  ["hat", "h a t", "🎩"], ["bed", "b e d", "🛏️"], ["bat", "b a t", "🦇"],
  ["bus", "b u s", "🚌"], ["bug", "b u g", "🐛"], ["fan", "f a n", "🪭"],
  ["leg", "l e g", "🦵"], ["log", "l o g", "🪵"], ["hen", "h e n", "🐔"],
  ["hug", "h u g", "🫂"], ["bell", "b e ll", "🔔"], ["doll", "d o ll", "🪆"],
  ["hill", "h i ll", "⛰️"], ["frog", "f r o g", "🐸"], ["bin", "b i n", "🗑️"],
  ["bag", "b a g", "👜"], ["hut", "h u t", "🛖"], ["milk", "m i l k", "🥛"],
  ["elf", "e l f", "🧝"], ["dress", "d r e ss", "👗"], ["cliff", "c l i ff", "🏔️"],
  // set 6
  ["van", "v a n", "🚐"], ["web", "w e b", "🕸️"], ["box", "b o x", "📦"],
  ["fox", "f o x", "🦊"], ["six", "s i x", "6️⃣"], ["wind", "w i n d", "🌬️"],
  ["jet", "j e t", "✈️"], ["jug", "j u g", "🫗"],
  // set 7
  ["yum", "y u m", "😋"], ["zip", "z i p", "🤐"], ["quack", "qu a ck", "🦆"],
  ["buzz", "b u zz", "🐝"],
  // set 8
  ["ship", "sh i p", "🚢"], ["fish", "f i sh", "🐟"], ["shop", "sh o p", "🏪"],
  ["shell", "sh e ll", "🐚"], ["chick", "ch i ck", "🐤"], ["chip", "ch i p", "🍟"],
  ["bath", "b a th", "🛁"], ["ring", "r i ng", "💍"], ["king", "k i ng", "🤴"],
  ["wing", "w i ng", "🪽"], ["sing", "s i ng", "🎤"], ["lunch", "l u n ch", "🍱"],
  ["think", "th i n k", "🤔"], ["cash", "c a sh", "💵"],
  // set 9
  ["rain", "r ai n", "🌧️"], ["snail", "s n ai l", "🐌"], ["tree", "t r ee", "🌳"],
  ["bee", "b ee", "🐝"], ["feet", "f ee t", "🦶"], ["sheep", "sh ee p", "🐑"],
  ["three", "th r ee", "3️⃣"], ["night", "n igh t", "🌃"], ["light", "l igh t", "💡"],
  ["boat", "b oa t", "⛵"], ["goat", "g oa t", "🐐"], ["coat", "c oa t", "🧥"],
  ["moon", "m oo n", "🌙"], ["spoon", "s p oo n", "🥄"], ["queen", "qu ee n", "👸"],
  ["tooth", "t oo th", "🦷"],
  // set 10
  ["car", "c ar", "🚗"], ["star", "s t ar", "⭐"], ["shark", "sh ar k", "🦈"],
  ["fork", "f or k", "🍴"], ["corn", "c or n", "🌽"], ["horn", "h or n", "📯"],
  ["storm", "s t or m", "⛈️"], ["farm", "f ar m", "🚜"],
].map(([word, sounds, pic]) => ({ word, sounds: sounds.split(" "), pic }));

// Tricky words: common in early books, but they can't be sounded out with
// the sounds above yet, so she learns to spot them whole. `set` = when they
// come in.
const TRICKY = [
  ["I", 2], ["the", 3], ["to", 4], ["no", 4], ["go", 4], ["into", 4],
  ["he", 5], ["she", 8], ["we", 6], ["me", 5], ["be", 5], ["was", 6],
  ["my", 7], ["you", 7], ["they", 8], ["all", 8], ["are", 10], ["her", 10],
].map(([word, set]) => ({ word, set }));

const PHONICS = { LETTERS, HOW_TO_WRITE, SOUNDS, SETS, WORDS, TRICKY };
if (typeof module !== "undefined") module.exports = PHONICS;
else window.PHONICS = PHONICS;
})();
