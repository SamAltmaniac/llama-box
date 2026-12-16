// Checks every Turtle Code level against the game's own rules:
//   node modules/turtle/test_turtle.js [web dir]
// - the worked answer solves the level, within its block limit
// - the worked answer only uses blocks that are on the palette
// - starting from an empty program, following the hint again and again
//   solves the level (so a hint never leads her astray or gets stuck)
// - a program that bumps or draws a wrong line gets a hint about that block
// - parse/unparse round-trip, and Logo output for a nested repeat
"use strict";
const path = require("path");
const assert = require("assert");
const G = require(path.join(process.argv[2] || path.join(__dirname, "web"), "game.js"));

let checks = 0;
const ok = (cond, msg) => { assert.ok(cond, msg); checks++; };

const levels = G.allLevels();
const ids = new Set();
for (const L of levels) {
  ok(!ids.has(L.id), `${L.id}: duplicate id`);
  ids.add(L.id);
  ok(L.intro && L.learn, `${L.id}: needs intro and learn`);

  const run = G.simulate(L, L.solutionProg);
  ok(run.outcome === "ok", `${L.id}: worked answer gives ${run.outcome}`);
  if (L.maxBlocks) ok(G.countBlocks(L.solutionProg) <= L.maxBlocks, `${L.id}: answer has ${G.countBlocks(L.solutionProg)} blocks, limit ${L.maxBlocks}`);

  const offered = new Set(L.palette.map((b) => (b.t === "repeat" ? "repeat" : G.unparse([b]))));
  (function walk(list) {
    for (const b of list) {
      if (b.t === "repeat") { ok(offered.has("repeat"), `${L.id}: answer needs repeat`); walk(b.body); }
      else ok(offered.has(G.unparse([b])), `${L.id}: answer uses ${G.unparse([b])}, not on the palette`);
    }
  })(L.solutionProg);

  if (L.kind === "maze") {
    ok(L.map.start && L.map.goal, `${L.id}: map needs a turtle and a flower`);
  } else {
    ok(L.target.size > 0, `${L.id}: empty picture`);
  }

  // Follow the hints from an empty program.
  const prog = [];
  let solved = false;
  for (let i = 0; i < 200; i++) {
    const h = G.hint(L, prog);
    if (!h) { solved = true; break; }
    ok(h.kind === "more", `${L.id}: hint-following program went wrong: ${h.say}`);
    ok(h.next, `${L.id}: hint has no next block after ${G.unparse(prog)}: ${h.say}`);
    prog.push(G.clone(h.next));
  }
  ok(solved && G.simulate(L, prog).outcome === "ok", `${L.id}: following hints didn't solve it (${G.unparse(prog)})`);

  // A first block that bumps or draws off the picture is pointed at.
  for (const b of L.palette) {
    if (b.t === "repeat" || b.t === "colour") continue;
    const r = G.simulate(L, [b]);
    if (r.outcome === "bump" || r.outcome === "wrong") {
      const h = G.hint(L, [b]);
      ok(h.kind === "fix" && h.path.join() === "0", `${L.id}: bad first block ${G.unparse([b])} not pointed at`);
    }
  }
}

// Watch-first and fix-it levels start with a program in the bar.
for (const L of levels.filter((l) => l.start)) {
  ok(L.startProg.length > 0, `${L.id}: start program parsed`);
}

// Round trip, counting, Logo.
for (const src of ["4[F R]", "6[6[F r6] r6]", "> v < ^", "5[F3 s5]", "c:mint 2[H2 l3]"]) {
  ok(G.unparse(G.parse(src)) === src, `round trip ${src}: ${G.unparse(G.parse(src))}`);
}
ok(G.countBlocks(G.parse("4[4[F R] R]")) === 5, "count nested");
ok(G.logo(G.parse("4[F R]")) === "repeat 4 [\n  forward 50\n  right 90\n]", "logo:\n" + G.logo(G.parse("4[F R]")));

// Spin: a wrong turn is pointed at, and a mirror-image square isn't accepted.
const spin2 = levels.find((l) => l.id === "spin2");
const wrongTurn = G.hint(spin2, G.parse("3[F2 r4]"));
ok(wrongTurn.kind === "fix" && wrongTurn.path.join() === "0,body,1", "spin2 wrong turn pointed at: " + JSON.stringify(wrongTurn.path));
ok(G.simulate(spin2, G.parse("3[F2 l3]")).outcome !== "ok", "mirror triangle is a different picture");

// Maze: walking past the flower without the star doesn't win.
const walk5 = levels.find((l) => l.id === "walk5");
ok(G.simulate(walk5, G.parse("> > > >")).outcome === "short", "flower without the star");

// A wrong turn before a bad step is pointed at, not the step.
const draw3 = levels.find((l) => l.id === "draw3");
const wt = G.hint(draw3, G.parse("F F R F F L F"));
ok(wt.kind === "fix" && wt.path.join() === "5" && G.unparse([wt.next]) === "R", "draw3 wrong turn: " + wt.say);

// The see-through turtle is one move away, not at the flower.
const walk4 = levels.find((l) => l.id === "walk4");
const g4 = G.hint(walk4, G.parse("> > >")).ghost;
ok(g4.x === 1 && g4.y === 0, "walk4 ghost next to the turtle: " + JSON.stringify(g4));

// Free Draw ideas all run.
const free = G.prepare(G.FREE, { id: "free", solution: "F", intro: "-", learn: "-" });
for (const [, src] of G.FREE.ideas) {
  if (!src) continue;
  const r = G.simulate(free, G.parse(src), { ignoreTarget: true });
  ok(r.actions.length > 0 && r.actions.length < G.MAX_ACTIONS, "idea runs: " + src);
}

console.log(`turtle: ${levels.length} levels, ${checks} checks passed`);
