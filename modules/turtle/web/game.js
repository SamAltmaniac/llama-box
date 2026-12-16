// Turtle Code: the rules of the game, with no screen code in them.
//
// Everything with a right answer is decided here: the levels, what each
// block does, whether a program solves its level, and what hint to give.
// No language model is involved. app.js draws and animates what this file
// works out, and test_turtle.js checks every level against these rules.
//
// Works in the browser (window.TurtleGame) and in Node (module.exports).
"use strict";
(function (root) {

// ------------------------------------------------------------------ blocks
// A program is a list of blocks:
//   {t:"move", d}            grid worlds: face d (0 up, 1 right, 2 down, 3 left), step once
//   {t:"fd", n}              step forward n
//   {t:"turn", s, k, m}      turn m/k of a whole circle; s = 1 right, -1 left
//   {t:"hop", n}             step forward n without drawing
//   {t:"repeat", n, body}    do body n times
//   {t:"colour", c}          change the pen colour
const COLOURS = ["pink", "blue", "mint", "yellow", "purple", "red"];
const TURN_FRACTIONS = [[1, 4], [1, 3], [1, 5], [1, 6], [1, 8], [1, 12], [2, 5], [1, 2]]; // [m, k]
const MAX_ACTIONS = 3000; // a program can't loop forever, but nested repeats can get long

const clone = (x) => JSON.parse(JSON.stringify(x));

// Short text form, used for level data, saved pictures and tests:
//   ^ > v <      grid arrows          F F2 F3   forward 1/2/3
//   L R          quarter turns        r3 l6     turn right/left 1/k
//   s5           star turn (2/5 right)        H  hop      c:pink  colour
//   4[ ... ]     repeat
function parse(src) {
  const toks = src.match(/\d+\[|\]|[\^>v<]|c:[a-z]+|[FH]\d*|[LR]|[rl]\d+|s5/g) || [];
  let i = 0;
  function list(inner) {
    const out = [];
    while (i < toks.length) {
      const tok = toks[i++];
      if (tok === "]") { if (inner) return out; throw new Error("unmatched ]"); }
      if (tok.endsWith("[")) { out.push({ t: "repeat", n: parseInt(tok, 10), body: list(true) }); continue; }
      const arrow = "^>v<".indexOf(tok);
      if (arrow >= 0) out.push({ t: "move", d: arrow });
      else if (tok[0] === "F") out.push({ t: "fd", n: parseInt(tok.slice(1) || "1", 10) });
      else if (tok[0] === "H") out.push({ t: "hop", n: parseInt(tok.slice(1) || "1", 10) });
      else if (tok === "L" || tok === "R") out.push({ t: "turn", s: tok === "R" ? 1 : -1, k: 4, m: 1 });
      else if (tok === "s5") out.push({ t: "turn", s: 1, k: 5, m: 2 });
      else if (tok[0] === "r" || tok[0] === "l") out.push({ t: "turn", s: tok[0] === "r" ? 1 : -1, k: parseInt(tok.slice(1), 10), m: 1 });
      else if (tok.startsWith("c:")) out.push({ t: "colour", c: tok.slice(2) });
    }
    if (inner) throw new Error("missing ]");
    return out;
  }
  return list(false);
}

function unparse(prog) {
  return prog.map((b) => {
    switch (b.t) {
      case "move": return "^>v<"[b.d];
      case "fd": return b.n === 1 ? "F" : "F" + b.n;
      case "hop": return b.n === 1 ? "H" : "H" + b.n;
      case "turn":
        if (b.k === 4 && b.m === 1) return b.s > 0 ? "R" : "L";
        if (b.k === 5 && b.m === 2 && b.s > 0) return "s5";
        return (b.s > 0 ? "r" : "l") + b.k;
      case "repeat": return b.n + "[" + unparse(b.body) + "]";
      case "colour": return "c:" + b.c;
    }
    return "";
  }).join(" ");
}

// Blocks count as she sees them: a repeat is one block plus what's inside.
function countBlocks(prog) {
  return prog.reduce((n, b) => n + 1 + (b.t === "repeat" ? countBlocks(b.body) : 0), 0);
}

// Real Logo for the same program, a bridge for later (one step = 50).
function logo(prog, indent = "") {
  const lines = [];
  for (const b of prog) {
    switch (b.t) {
      case "move": lines.push(`setheading ${b.d * 90} forward 50`); break;
      case "fd": lines.push(`forward ${50 * b.n}`); break;
      case "hop": lines.push(`penup forward ${50 * b.n} pendown`); break;
      case "turn": lines.push(`${b.s > 0 ? "right" : "left"} ${+(360 * b.m / b.k).toFixed(2)}`); break;
      case "colour": lines.push(`setpencolor "${b.c}`); break;
      case "repeat":
        lines.push(`repeat ${b.n} [`);
        lines.push(logo(b.body, indent + "  "));
        lines.push("]");
        break;
    }
  }
  return lines.map((l) => (l.startsWith(indent) ? l : indent + l)).join("\n");
}

// The words for a block, as the voice says them.
function blockWords(b) {
  switch (b.t) {
    case "move": return ["go up", "go right", "go down", "go left"][b.d];
    case "fd": return b.n === 1 ? "forward" : `forward ${b.n} steps`;
    case "hop": return "hop";
    case "turn": return (b.s > 0 ? "turn right" : "turn left") + (b.k === 4 && b.m === 1 ? "" : " " + fractionWords(b.m, b.k));
    case "repeat": return "repeat";
    case "colour": return b.c;
  }
  return "";
}
function fractionWords(m, k) {
  const names = { 2: "a half", 3: "a third", 4: "a quarter", 5: "a fifth", 6: "a sixth", 8: "an eighth", 12: "a twelfth" };
  if (m === 2 && k === 5) return "two fifths";
  return names[k] || `1/${k}`;
}

// --------------------------------------------------------------- running
// Positions: grid worlds use cells (mazes) or dots (drawing) with y going
// down. Headings are degrees clockwise from up.
const r3 = (v) => { const r = Math.round(v * 1000) / 1000; return r === 0 ? 0 : r; };
const ptKey = (x, y) => `${r3(x)},${r3(y)}`;
function segKey(a, b) {
  const ka = ptKey(a.x, a.y), kb = ptKey(b.x, b.y);
  return ka < kb ? ka + "|" + kb : kb + "|" + ka;
}

function parseMap(rows) {
  const cells = rows.map((r) => r.trim().split(/\s+/));
  const h = cells.length, w = cells[0].length;
  const map = { w, h, rocks: new Set(), stars: [], goal: null, start: null };
  cells.forEach((row, y) => row.forEach((c, x) => {
    if (row.length !== w) throw new Error("ragged map");
    if (c === "R" || c === "~") map.rocks.add(ptKey(x, y));
    if (c === "*") map.stars.push({ x, y });
    if (c === "G") map.goal = { x, y };
    const dir = "^>v<".indexOf(c);
    if (dir >= 0) map.start = { x, y, h: dir * 90 };
  }));
  map.water = new Set();
  cells.forEach((row, y) => row.forEach((c, x) => { if (c === "~") map.water.add(ptKey(x, y)); }));
  return map;
}

// Each world's levels are prepared once: maps parsed, targets drawn.
function prepare(world, level) {
  const L = Object.assign({}, level);
  L.kind = world.kind;
  L.world = world.id;
  L.solutionProg = parse(level.solution);
  L.startProg = level.start ? parse(level.start) : [];
  L.palette = (level.palette || world.palette).map((p) => (typeof p === "string" ? parse(p)[0] : p));
  if (L.kind === "maze") {
    L.map = parseMap(level.map);
    if (level.home) L.map.goal = { x: L.map.start.x, y: L.map.start.y };
  } else if (L.kind === "draw") {
    L.map = { w: level.size[0], h: level.size[1], rocks: new Set(), stars: [], goal: null,
      start: { x: level.at[0], y: level.at[1], h: level.at[2] || 0 } };
  } else {
    L.map = { start: { x: 0, y: 0, h: level.heading || 0 } };
  }
  if (L.kind !== "maze") {
    const run = simulate(L, L.solutionProg, { ignoreTarget: true });
    L.target = run.drawn;
    L.targetSegs = run.segments;
  }
  L.par = countBlocks(L.solutionProg);
  return L;
}

// Run a program on a level. Returns every action (for the animation) and
// the outcome:
//   ok        solved
//   bump      walked into a rock, water or the edge (at action i)
//   wrong     drew a line that isn't in the picture (draw/spin: at action i)
//   short     finished without solving
function simulate(level, prog, opts = {}) {
  const map = level.map;
  const st = { x: map.start.x, y: map.start.y, h: map.start.h, colour: "pink" };
  const actions = [];
  const drawn = new Set();
  const segments = []; // in order, with colour, for drawing
  const got = new Set();
  let result = null;
  let firstWrong = null;
  const grid = level.kind !== "spin";

  const inside = (x, y) => level.kind === "maze"
    ? x >= 0 && y >= 0 && x < map.w && y < map.h
    : level.kind === "draw" ? x >= 0 && y >= 0 && x <= map.w && y <= map.h : true;

  function step(path, draw) {
    const rad = (st.h * Math.PI) / 180;
    let nx = st.x + Math.sin(rad), ny = st.y - Math.cos(rad);
    if (grid) { nx = Math.round(nx); ny = Math.round(ny); } else { nx = r3(nx); ny = r3(ny); }
    if (!inside(nx, ny) || (map.rocks && map.rocks.has(ptKey(nx, ny)))) {
      actions.push({ path, kind: "bump", x: st.x, y: st.y, h: st.h, tx: nx, ty: ny });
      result = { outcome: "bump", at: actions.length - 1 };
      return false;
    }
    const from = { x: st.x, y: st.y };
    st.x = nx; st.y = ny;
    const a = { path, kind: draw ? "line" : "walk", x: st.x, y: st.y, h: st.h, fx: from.x, fy: from.y, colour: st.colour };
    actions.push(a);
    if (draw) {
      const key = segKey(from, st);
      drawn.add(key);
      segments.push({ x1: from.x, y1: from.y, x2: st.x, y2: st.y, colour: st.colour });
      if (!opts.ignoreTarget && level.target && !level.target.has(key) && firstWrong === null) {
        firstWrong = actions.length - 1;
        a.wrong = true;
      }
    }
    if (level.kind === "maze") {
      const si = map.stars.findIndex((s) => s.x === st.x && s.y === st.y);
      if (si >= 0 && !got.has(si)) { got.add(si); a.star = si; }
      if (map.goal && st.x === map.goal.x && st.y === map.goal.y && got.size === map.stars.length) {
        a.goal = true;
        result = { outcome: "ok", at: actions.length - 1 };
        return false;
      }
    }
    return true;
  }

  function exec(list, path) {
    for (let i = 0; i < list.length; i++) {
      const b = list[i];
      const p = path.concat(i);
      if (actions.length >= MAX_ACTIONS) { result = result || { outcome: "short", at: actions.length - 1, tooLong: true }; return false; }
      switch (b.t) {
        case "move":
          st.h = b.d * 90;
          if (!step(p, level.kind !== "maze")) return false;
          break;
        case "fd":
        case "hop":
          for (let k = 0; k < b.n; k++) if (!step(p, b.t === "fd" && level.kind !== "maze")) return false;
          break;
        case "turn": {
          const from = st.h;
          st.h = from + (b.s * 360 * b.m) / b.k;
          actions.push({ path: p, kind: "turn", x: st.x, y: st.y, h: st.h, fh: from });
          break;
        }
        case "colour":
          st.colour = b.c;
          actions.push({ path: p, kind: "colour", x: st.x, y: st.y, h: st.h, colour: b.c });
          break;
        case "repeat":
          for (let k = 0; k < b.n; k++) {
            if (!exec(b.body, p.concat("body"))) return false;
          }
          break;
      }
    }
    return true;
  }
  exec(prog, []);

  if (!result) {
    if (level.kind === "maze") result = { outcome: "short", at: actions.length - 1 };
    else if (opts.ignoreTarget) result = { outcome: "ok", at: actions.length - 1 };
    else if (firstWrong !== null) result = { outcome: "wrong", at: firstWrong };
    else if (level.target && drawn.size === level.target.size) result = { outcome: "ok", at: actions.length - 1 };
    else result = { outcome: "short", at: actions.length - 1 };
  }
  // A line already drawn and then drawn again is fine; ok needs every line.
  return Object.assign(result, { actions, drawn, segments, end: { ...st }, stars: got });
}

// Every block of a program, by path, for highlighting and editing.
function blockAt(prog, path) {
  let list = prog, b = null;
  for (const p of path) {
    if (p === "body") { list = b.body; continue; }
    b = list[p];
  }
  return b;
}

// ------------------------------------------------------------------ hints
// What the turtle should do next from a position, as one primitive block.
// Mazes: shortest path to the flower picking up every star (breadth-first
// over position, heading and stars collected). Drawings: shortest way to
// the nearest line not yet drawn, walking only along the picture's lines
// (or hopping, if hop is on the palette).
function primitives(level) {
  const out = [];
  const seen = new Set();
  const visit = (list) => list.forEach((b) => {
    if (b.t === "repeat") return;
    if (b.t === "colour") return;
    const key = unparse([b]);
    if (!seen.has(key)) { seen.add(key); out.push(b); }
  });
  visit(level.palette);
  return out;
}

function nextMove(level, from, drawnSoFar, starsSoFar) {
  const map = level.map;
  const moves = primitives(level).filter((b) => b.t !== "turn" || (b.k === 4 && b.m === 1));
  const norm = (h) => (((Math.round(h) % 360) + 360) % 360);
  const S0 = { x: from.x, y: from.y, h: norm(from.h) };

  if (level.kind === "maze") {
    const allStars = map.stars.length;
    const key = (s, mask) => `${s.x},${s.y},${s.h},${mask}`;
    let mask0 = 0;
    for (const i of starsSoFar) mask0 |= 1 << i;
    const q = [{ s: S0, mask: mask0, first: null }];
    const seen = new Set([key(S0, mask0)]);
    while (q.length) {
      const cur = q.shift();
      for (const b of moves) {
        let { x, y, h } = cur.s;
        if (b.t === "turn") h = norm(h + b.s * 90);
        else {
          if (b.t === "move") h = b.d * 90;
          const rad = (h * Math.PI) / 180;
          x += Math.round(Math.sin(rad)); y -= Math.round(Math.cos(rad));
          if (x < 0 || y < 0 || x >= map.w || y >= map.h || map.rocks.has(ptKey(x, y))) continue;
        }
        let mask = cur.mask;
        const si = map.stars.findIndex((s) => s.x === x && s.y === y);
        if (si >= 0) mask |= 1 << si;
        const first = cur.first || b;
        const s = { x, y, h };
        const firstState = cur.firstState || { x, y, h };
        if (b.t !== "turn" && map.goal && x === map.goal.x && y === map.goal.y && mask === (1 << allStars) - 1) {
          return { block: first, x: firstState.x, y: firstState.y, h: firstState.h };
        }
        const k = key(s, mask);
        if (seen.has(k)) continue;
        seen.add(k);
        q.push({ s, mask, first, firstState });
      }
    }
    return null;
  }

  if (level.kind === "draw") {
    const canHop = moves.some((b) => b.t === "hop");
    const key = (s) => `${s.x},${s.y},${s.h}`;
    const q = [{ s: S0, first: null, firstState: null }];
    const seen = new Set([key(S0)]);
    while (q.length) {
      const cur = q.shift();
      for (const b of moves) {
        let { x, y, h } = cur.s;
        let done = false;
        if (b.t === "turn") h = norm(h + b.s * 90);
        else {
          if (b.t === "move") h = b.d * 90;
          const rad = (h * Math.PI) / 180;
          const nx = x + Math.round(Math.sin(rad)), ny = y - Math.round(Math.cos(rad));
          if (nx < 0 || ny < 0 || nx > map.w || ny > map.h) continue;
          const k = segKey({ x, y }, { x: nx, y: ny });
          const inPic = level.target.has(k);
          if (b.t === "hop") { if (!canHop) continue; }
          else if (!inPic) continue; // drawing off the picture
          if (b.t !== "hop" && !drawnSoFar.has(k)) done = true;
          x = nx; y = ny;
        }
        const s = { x, y, h };
        const first = cur.first || b;
        const firstState = cur.firstState || s;
        if (done) return { block: first, x: firstState.x, y: firstState.y, h: firstState.h };
        const k = key(s);
        if (seen.has(k)) continue;
        seen.add(k);
        q.push({ s, first, firstState });
      }
    }
    return null;
  }
  return null;
}

// The whole hint for a program that didn't solve its level:
//   {kind, block (the block of hers to look at, by path) or null,
//    next (the block that would help), ghost (where it would take the turtle),
//    say (the sentence)}
function hint(level, prog) {
  const run = simulate(level, prog);
  if (run.outcome === "ok") return null;
  const blocks = countBlocks(prog);

  // Spin shapes: compare with the worked-out answer action by action.
  if (level.kind === "spin") {
    const ref = simulate(level, level.solutionProg, { ignoreTarget: true }).actions;
    const mine = run.actions;
    let i = 0;
    while (i < mine.length && i < ref.length && sameAction(mine[i], ref[i])) i++;
    const want = ref[i] ? blockAt(level.solutionProg, ref[i].path) : null;
    if (i < mine.length) {
      const b = blockAt(prog, mine[i].path);
      return {
        kind: "fix", path: mine[i].path, next: want, ghost: ref[i] || null,
        say: want ? `Look at this ${blockWords(b)} block. Here the turtle needs to ${blockWords(want)}.`
          : "The shape is finished before this block. Try taking it away.",
      };
    }
    return {
      kind: "more", path: null, next: want, ghost: ref[i] || null,
      say: want ? `Good so far! Next, the turtle needs to ${blockWords(want)}.` : "Nearly there!",
    };
  }

  // Mazes and drawings: find where things first went wrong.
  let badAt = null;
  if (run.outcome === "bump" || run.outcome === "wrong") badAt = run.at;
  const before = badAt === null ? run.actions.length : badAt;
  const lastGood = before > 0 ? run.actions[before - 1] : null;
  const from = lastGood ? { x: lastGood.x, y: lastGood.y, h: lastGood.h } : { ...level.map.start };
  const drawnSoFar = new Set();
  const starsSoFar = new Set();
  for (let i = 0; i < before; i++) {
    const a = run.actions[i];
    if (a.kind === "line") drawnSoFar.add(segKey({ x: a.fx, y: a.fy }, a));
    if (a.star !== undefined) starsSoFar.add(a.star);
  }
  const nm = nextMove(level, from, drawnSoFar, starsSoFar);
  const nextWords = nm ? blockWords(nm.block) : null;

  // A wrong turn just before the bad step is usually the real mistake:
  // "turn left, forward" into a rock wants "turn right", not a U-turn.
  if (badAt !== null && nm && nm.block.t === "turn") {
    let j = badAt;
    while (j > 0 && run.actions[j - 1].kind === "turn") j--;
    if (j < badAt) {
      const prev = j > 0 ? run.actions[j - 1] : null;
      const at = prev ? { x: prev.x, y: prev.y, h: prev.h } : { ...level.map.start };
      const nm2 = nextMove(level, at, drawnSoFar, starsSoFar);
      const turnBlock = blockAt(prog, run.actions[j].path);
      if (nm2 && unparse([nm2.block]) !== unparse([turnBlock])) {
        return {
          kind: "fix", path: run.actions[j].path, next: nm2.block, ghost: nm2,
          say: `Look at this ${blockWords(turnBlock)} block. Here the turtle needs to ${blockWords(nm2.block)}.`,
        };
      }
    }
  }

  if (badAt !== null) {
    const b = blockAt(prog, run.actions[badAt].path);
    const what = run.outcome === "bump"
      ? (run.actions[badAt].tx < 0 || run.actions[badAt].ty < 0 || (level.kind === "maze" && (run.actions[badAt].tx >= level.map.w || run.actions[badAt].ty >= level.map.h))
        || (level.kind === "draw" && (run.actions[badAt].tx > level.map.w || run.actions[badAt].ty > level.map.h))
        ? "Bonk! This block walks off the edge." : "Bonk! This block walks into a rock.")
      : "Oops! This block draws a line that isn't in the picture.";
    return {
      kind: "fix", path: run.actions[badAt].path, next: nm && nm.block, ghost: nm,
      say: what + (nextWords ? ` From there, the turtle needs to ${nextWords}.` : ""),
    };
  }
  if (level.maxBlocks && blocks >= level.maxBlocks && nm) {
    return {
      kind: "more", path: null, next: nm.block, ghost: nm,
      say: `No more room! Can a repeat block help? Next, the turtle needs to ${nextWords}.`,
    };
  }
  return {
    kind: "more", path: null, next: nm && nm.block, ghost: nm,
    say: nm ? `${run.actions.length ? "Good so far! " : ""}Next, the turtle needs to ${nextWords}.`
      : "Try pressing the reset button and starting again.",
  };
}

function sameAction(a, b) {
  if (a.kind !== b.kind) return false;
  return Math.abs(a.x - b.x) < 1e-3 && Math.abs(a.y - b.y) < 1e-3 && Math.abs(norm360(a.h) - norm360(b.h)) < 1e-3;
}
const norm360 = (h) => (((h % 360) + 360) % 360);

// ----------------------------------------------------------------- levels
// Each level: map or picture, the blocks on offer, a worked answer (used
// for the picture and checked by test_turtle.js), and what the voice says.
//   intro  said when the level opens     learn  said when she solves it
//   maxBlocks  how many blocks fit (shown as empty slots)
//   start  a program already in the bar (watch-first and fix-it levels)
const WORLDS = [
  {
    id: "walk", explore: "You can plan a whole path! Maps and directions are how people find their way. Ask the tutor how a map works, or try giving someone directions around your house.",
    emoji: "🌼", name: "Garden Walk", colour: "mint", kind: "maze",
    palette: ["^", ">", "v", "<"],
    about: "Tap the arrows to tell the turtle where to walk.",
    levels: [
      { id: "walk1", map: [". . . . .", "> . . G .", ". . . . ."], palette: [">"], solution: "> > >",
        intro: "Help the turtle walk to the flower! Tap the arrow three times, then press the green play button.",
        learn: "You made your first program! A program is a list of steps for the turtle." },
      { id: "walk2", map: [". . G . .", ". . . . .", ". . . . .", ". . ^ . ."], palette: [">", "^"], solution: "^ ^ ^",
        intro: "The flower is up high this time. Which arrow points up?",
        learn: "Up, up, up! The arrow shows which way the turtle walks." },
      { id: "walk3", map: ["> . . . .", ". . . . .", ". . . . .", ". . . G ."], palette: [">", "v"], solution: "> > > v v v",
        intro: "Now the flower is across and down. Use both arrows!",
        learn: "Across, then down. There are other ways too. Could you go down first, then across?" },
      { id: "walk4", map: [". . . . .", "> . R . G", ". . . . ."], solution: "^ > > > v >",
        intro: "Oh no, a rock is in the way! Can you help the turtle walk around it?",
        learn: "You went around the rock! Programmers often find a way around a problem." },
      { id: "walk5", map: [". . * . .", ". . . . .", "> . . . G"], solution: "^ ^ > > v v > >",
        intro: "Pick up the star on the way to the flower!",
        learn: "Star collected! The order of the steps matters: star first, then the flower." },
      { id: "walk6", map: ["G . . . .", "R R R R .", "< . . . ."], solution: "> > > > ^ ^ < < < <",
        intro: "The turtle is facing the wrong way. The flower is behind the rocks!",
        learn: "A long way round! Sometimes you have to go away from the flower to get to it." },
      { id: "walk7", map: ["* . . R G", ". R . R .", ". R . . .", "> R * . ."], solution: "^ ^ ^ > > v v v > > ^ ^ ^",
        intro: "Two stars to find this time, and a twisty path!",
        learn: "Both stars! You planned a long path, one step at a time." },
      { id: "walk8", map: ["> . R . . G", "R . R . R .", ". . . . R .", ". R R . . .", ". . * . R .", "R . . . . ."],
        solution: "> v v > > v v < > ^ ^ ^ ^ > >",
        intro: "A big garden maze! Find the star, then the flower. You can test your program a bit at a time.",
        learn: "What a maze! Testing a few steps at a time is what real programmers do." },
    ],
  },
  {
    id: "turns", explore: "Left and right depend on which way you face! Try it yourself: stand up, turn right, and walk three steps. Robot vacuum cleaners turn and go forward just like the turtle.",
    emoji: "🐢", name: "Turtle Turns", colour: "blue", kind: "maze",
    palette: ["F", "L", "R"],
    about: "Forward walks the way the turtle's head points. Turns spin it round.",
    levels: [
      { id: "turns1", map: [". . . . .", "> . . . G", ". . . . ."], palette: ["F"], solution: "F F F F", start: "F F F F",
        intro: "This program is ready. Forward means walk the way the turtle's head points. Press play and watch!",
        learn: "Forward, forward, forward, forward. Four steps the way it was facing." },
      { id: "turns2", map: [". . . . .", "^ . . . G", ". . . . ."], palette: ["F", "R"], solution: "R F F F F",
        intro: "The turtle is looking up, but the flower is to the right. Turn right first, then go forward.",
        learn: "A turn doesn't move the turtle. It only changes the way its head points." },
      { id: "turns3", map: ["G . . . .", ". . . . .", "> . . . ."], palette: ["F", "L"], solution: "L F F",
        intro: "Which way should the turtle turn to face the flower?",
        learn: "Turn left, then forward. Left is the way your thumb points on your left hand." },
      { id: "turns4", map: [". . . . G", ". . . . .", "> . . . ."], solution: "F F F F L F F",
        intro: "Walk along, then turn to reach the flower.",
        learn: "Forward, turn, forward. Turns help the turtle go round corners." },
      { id: "turns5", map: [". . . . .", ". . R . .", "^ . R . G", ". . R . .", ". . . . ."], solution: "F F R F F F F R F F",
        intro: "A wall of rocks! Go up and over it.",
        learn: "Up, over and down. You turned the same way twice." },
      { id: "turns6", map: ["G . . . . .", ". . . . . .", ". . . . . <"], palette: ["F", "L", "R"], solution: "F F F F F R F F",
        intro: "The turtle is facing left this time. Turning right from here points up!",
        learn: "Tricky! Right and left depend on the way the turtle faces, not on the screen." },
      { id: "turns7", map: ["G R . . . .", ". R . R R .", ". . . R * .", "R R ^ . . ."], solution: "R F F L F L L F R F F R F L F F R F F",
        intro: "Grab the star, then find the flower behind the rocks.",
        learn: "Star and flower! Now you can steer the turtle anywhere." },
      { id: "turns8", map: [". . . . . .", ". R R R R .", ". . . . R .", "R R G . R .", "R R R R R .", "> . . . . ."],
        solution: "F F F F F L F F F F F L F F F F F L F F L F F R F",
        intro: "The flower is inside a snail-shell maze! Go all the way round and in.",
        learn: "Round and round into the middle! A long program, built one step at a time." },
    ],
  },
  {
    id: "loops", explore: "Repeats are everywhere! Your heart beats again and again, and the seasons come round every year. Can you think of something you do again and again every day?",
    emoji: "🔁", name: "Loop the Loop", colour: "yellow", kind: "maze",
    palette: ["F", "L", "R", "2[]"],
    about: "A repeat block does the blocks inside it again and again.",
    levels: [
      { id: "loops1", map: [". . . . . . .", "> . . . . . G", ". . . . . . ."], palette: ["F", "2[]"], solution: "6[F]", start: "6[F]",
        intro: "Meet the repeat block! It says six, so it does forward six times. Press play and watch.",
        learn: "Six steps, with only two blocks! That's the power of repeat." },
      { id: "loops2", map: [". . . . . .", "> . . . . G", ". . . . . ."], palette: ["F", "2[]"], solution: "5[F]", maxBlocks: 2,
        intro: "Only two blocks fit! Put forward inside a repeat, then tap the number to change it.",
        learn: "Repeat five times forward. Counting the steps tells you the number." },
      { id: "loops3", map: [". . . G", ". . . .", ". . . .", "^ . . ."], palette: ["F", "L", "R", "2[]"], solution: "3[F R F L]", maxBlocks: 5,
        intro: "Stairs! Up, right, up, right. Can you build one stair and repeat it?",
        learn: "One stair, repeated three times. Look for the part that is the same." },
      { id: "loops4", map: ["* . . *", ". . . .", ". . . .", "^ . . *"], palette: ["F", "R", "2[]"], solution: "4[F F F R]", maxBlocks: 5,
        home: true,
        intro: "Collect all three stars by walking round the square, then come back home to the flower.",
        learn: "Round the square: three steps and a turn, four times. A square has four sides." },
      { id: "loops5", map: [". . . . . . .", "> . . . . . G", ". . . . . . ."], palette: ["F", "2[]"], solution: "6[F]", start: "5[F]", maxBlocks: 2,
        intro: "Uh oh, this program has a bug. The turtle stops too soon! Press play, then fix it.",
        learn: "Bug fixed! Finding and fixing mistakes is called debugging." },
      { id: "loops6", map: ["v . . . . .", ". . . . . .", ". . . . . .", ". . . . . .", ". . . . . .", ". . . . . G"],
        palette: ["F", "L", "R", "2[]"], solution: "5[F L F R]", maxBlocks: 5,
        intro: "Stairs going down. Which block goes first this time?",
        learn: "Down the stairs! Same idea as before, with different blocks inside." },
      { id: "loops7", map: [". . . . . . .", "> * . * . * G", ". . . . . . ."], palette: ["F", "2[]", "L", "R"], solution: "3[F F]", maxBlocks: 3,
        intro: "Three stars in a row, every second square. Can you do it with only three blocks?",
        learn: "Two forwards inside a repeat. Repeat can hold more than one block." },
      { id: "loops8", map: ["v . . . . .", ". . . . . .", ". . . . . .", "R R . . . .", ". . . . . .", ". . . . . G"],
        palette: ["F", "L", "R", "2[]"], solution: "2[F F L F F R] F L F F", maxBlocks: 11,
        intro: "Big steps down to the flower. Use a repeat, then add more blocks after it to finish the path.",
        learn: "The repeat finished, then the turtle carried on with the next blocks. A program can mix both." },
    ],
  },
  {
    id: "draw", explore: "You drew shapes with code! Look around the room for squares and lines. Next, try the Spin Shapes world, where the turtle turns in different sized pies.",
    emoji: "🖍️", name: "Draw with Turtle", colour: "pink", kind: "draw",
    palette: ["F", "L", "R", "2[]", "c:pink"],
    about: "Now the turtle has a pen! Wherever it walks, it draws a line.",
    levels: [
      { id: "draw1", size: [5, 4], at: [1, 2, 90], palette: ["F"], solution: "F F F", start: "F F F",
        intro: "Now the turtle has a pen! It draws a line wherever it walks. Press play and watch it draw.",
        learn: "A straight line! The dotted lines show what to draw." },
      { id: "draw2", size: [5, 4], at: [1, 3, 0], palette: ["F", "L", "R"], solution: "F F R F F",
        intro: "Draw this corner shape. Copy the dotted lines!",
        learn: "A corner! That's the shape of the letter L, upside down." },
      { id: "draw3", size: [4, 4], at: [1, 3, 0], palette: ["F", "L", "R"], solution: "F F R F F R F F R F F",
        intro: "Can you draw a square? Four sides, all the same.",
        learn: "A square! Forward and turn, four times. Next time, a repeat block can make it shorter." },
      { id: "draw4", size: [5, 5], at: [1, 4, 0], palette: ["F", "R", "2[]"], solution: "4[F F F R]", maxBlocks: 5,
        intro: "A big square, with only five blocks. Use a repeat!",
        learn: "Three steps and a turn, four times. One repeat drew the whole square." },
      { id: "draw5", size: [5, 5], at: [0, 4, 0], palette: ["F", "L", "R", "2[]"], solution: "4[F R F L]", maxBlocks: 6,
        intro: "Draw the stairs. Find the part that repeats!",
        learn: "Stairs going up! Each stair is up, turn, across, turn." },
      { id: "draw6", size: [5, 4], at: [1, 1, 90], palette: ["F", "R", "H"], solution: "F F F R H R F F F",
        intro: "Two lines that don't touch! The hop block jumps without drawing.",
        learn: "An equals sign! Hop lifts the pen, so the turtle moves without a line." },
      { id: "draw7", size: [5, 5], at: [2, 4, 0], palette: ["F", "L", "R", "H"], solution: "F F F F L F F R R F F F F",
        intro: "Draw a big letter T. Walking back over a line is fine!",
        learn: "The letter T! You walked over the same line again, and that's allowed." },
      { id: "draw8", size: [4, 4], at: [2, 2, 0], palette: ["F", "R", "2[]"], solution: "4[4[F R] R]", maxBlocks: 5,
        intro: "A window with four panes! Only five blocks. Hint: one little square, four times, with a turn each time.",
        learn: "A repeat inside a repeat! Four little squares make a window." },
    ],
  },
  {
    id: "spin", explore: "Every closed shape is one whole spin! Look for hexagons in a honeycomb, pentagons on a football, and stars in the sky. Now try Free Draw and invent your own pattern.",
    emoji: "⭐", name: "Spin Shapes", colour: "purple", kind: "spin",
    palette: ["F2", "r4", "2[]"],
    about: "The pie on a turn block shows how far round the turtle turns.",
    levels: [
      { id: "spin1", palette: ["F2", "r4", "2[]"], solution: "4[F2 r4]", start: "4[F2 r4]",
        intro: "Look at the turn block. Its pie is a quarter, so the turtle turns a quarter of the way round. Press play!",
        learn: "Four quarter turns make one whole spin. And that drew a square." },
      { id: "spin2", palette: ["F2", "r4", "r3", "2[]"], solution: "3[F2 r3]", maxBlocks: 3,
        intro: "A triangle has three sides. Which pie turns the turtle a third of the way round?",
        learn: "Three thirds make one whole spin, and three sides make a triangle!" },
      { id: "spin3", palette: ["F", "r3", "r6", "2[]"], solution: "6[F r6]", maxBlocks: 3,
        intro: "A hexagon has six sides, like a honeycomb cell. Pick the pie that fits six times round.",
        learn: "Six sixths make one whole spin. Bees build hexagons in their honeycomb!" },
      { id: "spin4", palette: ["F2", "r4", "r5", "r6", "2[]"], solution: "5[F2 r5]", maxBlocks: 3,
        intro: "Five sides this time. That's a pentagon!",
        learn: "A pentagon! Every shape that comes back home adds up to one whole spin." },
      { id: "spin5", palette: ["F", "r4", "r6", "r8", "2[]"], solution: "8[F r8]", maxBlocks: 3,
        intro: "Eight sides, like a stop sign. That's an octagon!",
        learn: "An octagon! The more sides, the rounder it looks. What would a hundred sides look like?" },
      { id: "spin6", heading: 90, palette: ["F3", "r5", "s5", "2[]"], solution: "5[F3 s5]", maxBlocks: 3,
        intro: "Let's make a star! It has five points. Try the big pie, two fifths.",
        learn: "A star! Five turns of two fifths is two whole spins, so the lines cross over." },
      { id: "spin7", palette: ["F", "r6", "2[]"], solution: "6[6[F r6] r6]", maxBlocks: 5,
        intro: "Make a flower out of hexagons! Draw one hexagon, turn, and repeat it six times.",
        learn: "A hexagon flower! A repeat inside a repeat makes patterns." },
    ],
  },
];

// Free Draw: every block, any number up to 36, and her saved pictures.
const FREE = {
  id: "free", emoji: "🎨", name: "Free Draw", colour: "red", kind: "spin",
  palette: ["F", "F2", "F3", "L", "R", "r3", "r5", "r6", "r8", "r12", "s5", "H", "2[]",
    "c:pink", "c:blue", "c:mint", "c:yellow", "c:purple", "c:red"],
  ideas: [
    ["Try a repeat of twelve, with forward and a twelfth turn. What shape do you get?", "12[F r12]"],
    ["Put a square inside a repeat of eight, with an eighth turn after it. What happens?", "8[4[F2 R] r8]"],
    ["Make a star in every colour! Change the colour inside the repeat.", "5[c:pink F3 s5 c:blue F3 s5]"],
    ["Draw a triangle, then turn a sixth, six times. It looks like a spinning wheel!", "6[3[F2 r3] r6]"],
    ["Draw stairs going up and down, like a mountain. Up, up, up, then down, down, down.", "3[F R F L] 3[F R F L]"],
    ["What does a repeat of thirty-six with a small turn make? Use forward and a twelfth turn, three times round.", "36[F r12]"],
    ["Can you draw your own name's first letter?", ""],
    ["Can you draw a house? A square, with a triangle on top.", ""],
  ],
};

function allLevels() {
  const out = [];
  for (const w of WORLDS) for (const l of w.levels) out.push(prepare(w, l));
  return out;
}

const api = {
  COLOURS, TURN_FRACTIONS, WORLDS, FREE, MAX_ACTIONS,
  parse, unparse, countBlocks, logo, blockWords, fractionWords,
  prepare, simulate, hint, nextMove, blockAt, allLevels, clone, segKey,
};
if (typeof module !== "undefined" && module.exports) module.exports = api;
else root.TurtleGame = api;
})(typeof window !== "undefined" ? window : globalThis);
