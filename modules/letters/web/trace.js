// Checking a traced stroke against the model stroke of a letter.
//
// Both are in letter units (the 0-150 four-line box of data.js). The check
// is forgiving, because she is five and writes with a tablet pen while
// looking at the screen, but it does insist on the three things a teacher
// would: start in the right place, go the right way, and get all the way
// round. Shared by the app and test_letters.js.
"use strict";

const TRACE = (() => {
  const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);

  function length(pts) {
    let n = 0;
    for (let i = 1; i < pts.length; i++) n += dist(pts[i - 1], pts[i]);
    return n;
  }

  // n points evenly spaced along the path.
  function resample(pts, n) {
    if (pts.length === 1) return Array.from({ length: n }, () => pts[0].slice());
    const total = length(pts);
    if (total === 0) return Array.from({ length: n }, () => pts[0].slice());
    const step = total / (n - 1);
    const out = [pts[0].slice()];
    let acc = 0;
    let prev = pts[0];
    for (let i = 1; i < pts.length && out.length < n; i++) {
      let cur = pts[i];
      let d = dist(prev, cur);
      while (acc + d >= step && out.length < n) {
        const t = (step - acc) / d;
        const p = [prev[0] + t * (cur[0] - prev[0]), prev[1] + t * (cur[1] - prev[1])];
        out.push(p);
        prev = p;
        d = dist(prev, cur);
        acc = 0;
      }
      acc += d;
      prev = cur;
    }
    while (out.length < n) out.push(pts[pts.length - 1].slice());
    return out;
  }

  // How far along the model she got, following it in order. Each of her
  // points may only move the marker a little way ahead, so going the wrong
  // way round, or jumping across, doesn't count as progress.
  function progress(model, user, tol) {
    let cur = 0;
    for (const p of user) {
      const lo = Math.max(0, cur - 2);
      const hi = Math.min(model.length - 1, cur + 8);
      let minD = Infinity;
      for (let j = lo; j <= hi; j++) minD = Math.min(minD, dist(model[j], p));
      if (minD > tol) continue;
      // Where the path doubles back on itself (down and back up the stick
      // of b, h, n...), points on both legs are equally near: take the one
      // further along.
      for (let j = hi; j >= lo; j--) {
        if (dist(model[j], p) <= minD + 3) { if (j > cur) cur = j; break; }
      }
    }
    return cur / (model.length - 1);
  }

  function nearestTo(model, p) {
    let m = Infinity;
    for (const q of model) m = Math.min(m, dist(p, q));
    return m;
  }

  /**
   * Check one stroke.
   *   model  the letter's stroke, [[x, y], ...] (one point = a dot)
   *   user   her stroke in the same units
   *   tol    how far off the line still counts (letter units)
   * Returns { ok, reason } where reason is one of:
   *   "ok", "start" (began away from the start dot), "backwards",
   *   "short" (stopped too soon), "wobbly" (wandered off the path),
   *   "end" (kept going past the end),
   *   "dot" (a dot was missed).
   */
  function check(model, user, tol = 15) {
    if (!user.length) return { ok: false, reason: "short" };
    if (model.length === 1) {
      const near = user.every((p) => dist(p, model[0]) <= tol * 1.6);
      return near ? { ok: true, reason: "ok" } : { ok: false, reason: "dot" };
    }
    const N = 64;
    const m = resample(model, N);
    const u = resample(user, 96);
    const modelLen = length(model);
    // Measured on a smoothed copy: a pen's tiny jitter adds length.
    const userLen = length(resample(user, 24));
    const startTol = tol * 1.4;

    const fwd = progress(m, u, tol);
    const back = progress(m.slice().reverse(), u, tol);
    const onTrack = u.filter((p) => nearestTo(m, p) <= tol * 1.25).length / u.length;
    const startOk = dist(u[0], m[0]) <= startTol;

    if (!startOk) {
      if (back > 0.8 && dist(u[0], m[N - 1]) <= startTol) return { ok: false, reason: "backwards" };
      // A closed shape (o) starts and ends at the same place: the direction
      // tells forwards from backwards.
      if (back > 0.8 && fwd < 0.5) return { ok: false, reason: "backwards" };
      return { ok: false, reason: "start" };
    }
    if (fwd < 0.5 && back > 0.8) return { ok: false, reason: "backwards" };
    // A scribble over the letter can touch every part of it; it is also
    // much longer than the letter.
    if (onTrack < 0.7 || userLen > modelLen * 1.8 + tol * 2) return { ok: false, reason: "wobbly" };
    const unfinished = (1 - fwd) * modelLen;
    if ((fwd < 0.88 && unfinished > tol * 0.8) || userLen < modelLen * 0.6) return { ok: false, reason: "short" };
    if (dist(u[u.length - 1], m[N - 1]) > startTol * 1.3) return { ok: false, reason: "end" };
    return { ok: true, reason: "ok" };
  }

  return { check, resample, length, progress };
})();

if (typeof module !== "undefined") module.exports = TRACE;
else window.TRACE = TRACE;
