"use strict";
/* Speech for Basalt's chat drawer (llama-box modules/basalt, README "Basalt" > "Speech").

   - A microphone button beside Send: tap to talk, tap again to stop. Whisper on the box turns it into text. An empty box
     sends it at once; text already typed gets it added on, for you to send.
   - "Read aloud" beside Thinking and Salty: answers are spoken by Kokoro as they stream, sentence by sentence (the
     thinking is never read). A speaker button under each answer plays it again, or stops it.

   It talks to the box's speech service at "speech/..." on this page's own address, which `tailscale serve` provides
   on the HTTPS address only. Browsers only give a page the microphone over HTTPS (or on localhost), so on the plain
   http://<host>:<port>/ page both controls are greyed out and say where to go instead.

   Added to the upstream page at build time; nothing in chat.js is changed. It reads the drawer's state through
   BTChat.state() and splits thinking from answer with chat.js's own chatSplit(). */
(function () {
  const HTTPS_PORT = "@httpsPort@";                  // filled in by modules/basalt/default.nix
  const READ_KEY = "basalt.speech.read";
  const store = {
    get: (k, d) => { try { const v = localStorage.getItem(k); return v == null ? d : v; } catch (_) { return d; } },
    put: (k, v) => { try { localStorage.setItem(k, v); } catch (_) { /* private mode */ } },
  };
  const key = () => (typeof BTLock !== "undefined" && BTLock ? BTLock.key() : sessionStorage.getItem("basalt.key")) || "";
  const auth = () => key() ? { Authorization: `Bearer ${key()}` } : {};
  const errText = async r => { try { return (await r.json()).error || `HTTP ${r.status}`; } catch (_) { return `HTTP ${r.status}`; } };

  const MIC = `<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/></svg>`;
  const SPK = `<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 9h4l5-4v14l-5-4H4z"/><path d="M16.5 8.5a5 5 0 0 1 0 7M19 6a8.5 8.5 0 0 1 0 12"/></svg>`;
  const STOP = `<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><rect x="7" y="7" width="10" height="10" rx="1.5" fill="currentColor"/></svg>`;

  const css = `
#chat .sp-mic { flex: none; display: grid; place-items: center; width: 34px; height: 34px; border: 1px solid var(--line); border-radius: 8px; color: var(--fg-2); background: none; }
#chat .sp-mic .ic { width: 18px; height: 18px; fill: none; stroke: currentColor; stroke-width: 1.6; stroke-linecap: round; }
#chat .sp-mic:hover:not(:disabled) { color: var(--fg); border-color: var(--accent-line); }
#chat .sp-mic:disabled { opacity: .45; cursor: not-allowed; }
#chat .sp-mic[data-s="rec"] { color: #fff; background: var(--garnet); border-color: var(--garnet); animation: sp-pulse 1.2s ease-in-out infinite; }
#chat .sp-mic[data-s="busy"] { color: var(--accent); border-color: var(--accent-line); cursor: progress; }
#chat .sp-mic[data-s="busy"] .ic { animation: sp-spin 1s linear infinite; }
@keyframes sp-pulse { 50% { box-shadow: 0 0 0 5px rgba(217, 58, 91, .25); } }
@keyframes sp-spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { #chat .sp-mic[data-s] { animation: none; } #chat .sp-mic[data-s] .ic { animation: none; } }
#chat .tg.sp-read .ic { fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
#chat .sp-say { align-self: flex-start; display: inline-flex; align-items: center; gap: 5px; margin-top: 4px; padding: 2px 6px; border: 0; border-radius: 4px; background: none; font: 400 11px/1 var(--font-sans); color: var(--fg-3); cursor: pointer; }
#chat .sp-say .ic { width: 13px; height: 13px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
#chat .sp-say:hover { color: var(--fg); background: var(--surface); }
#chat .sp-say[data-on] { color: var(--accent); }
#chat .sp-note { flex: none; padding: 0 16px 8px; font: 400 11px/1.4 var(--font-sans); color: var(--fg-3); }
#chat .sp-note.er { color: var(--garnet); }
`;

  // ---- text to speak: the answer's markdown, read the way a person would read it out ----
  function speakable(md) {
    return String(md || "")
      .replace(/```[\s\S]*?(```|$)/g, " (code shown on screen) ")   // code blocks are not read out
      .replace(/^\s*\|.*\|\s*$/gm, "")                                // table rows
      .replace(/!\[([^\]]*)\]\([^)]*\)/g, "$1")
      .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")                         // links: their words only
      .replace(/https?:\/\/\S+/g, "a link")
      .replace(/`([^`]*)`/g, "$1")
      .replace(/^\s{0,3}#{1,6}\s*/gm, "")
      .replace(/^\s*>\s?/gm, "")
      .replace(/^\s*([-*+]|\d+[.)])\s+/gm, "")
      .replace(/(\*\*|__|\*|_|~~)(?=\S)([\s\S]*?\S)\1/g, "$2")
      .replace(/^\s*[-*_]{3,}\s*$/gm, "")
      .replace(/[ \t]+/g, " ")
      .trim();
  }
  // how far into `text` the finished sentences reach (a line break also ends one); 0 if none is finished yet
  function sentenceEnd(text) {
    let end = 0;
    const re = /[.!?…:;](?=["')\]]*\s)|\n/g;
    for (let m; (m = re.exec(text));) end = m.index + m[0].length;
    return end;
  }

  // ---- playback: chunks are fetched in order as soon as they are known, and played one after another ----
  let gen = 0, queue = [], playing = false, audio = null, onIdle = () => {};
  function player() {
    if (!audio) { audio = new Audio(); audio.preload = "auto"; }
    return audio;
  }
  function stop() {
    gen++; queue = []; playing = false;
    if (audio) { audio.pause(); audio.removeAttribute("src"); audio.load(); }
    onIdle();
  }
  function say(text) {
    text = speakable(text);
    if (!text || !/[\p{L}\p{N}]/u.test(text)) return;
    const g = gen;
    const p = fetch("speech/speak", { method: "POST", headers: { "Content-Type": "application/json", ...auth() },
      body: JSON.stringify({ input: text }) })
      .then(async r => { if (!r.ok) throw new Error(await errText(r)); return URL.createObjectURL(await r.blob()); });
    p.catch(() => {});
    queue.push(p);
    if (!playing) next(g);
  }
  async function next(g) {
    if (g !== gen) return;
    const p = queue.shift();
    if (!p) { playing = false; onIdle(); return; }
    playing = true;
    let url;
    try { url = await p; } catch (e) { note(`Read aloud: ${e.message}`, true); return next(g); }
    if (g !== gen) { URL.revokeObjectURL(url); return; }
    const a = player();
    a.src = url;
    const done = () => { a.onended = a.onerror = null; URL.revokeObjectURL(url); next(g); };
    a.onended = done; a.onerror = done;
    a.play().catch(e => { note(`Read aloud: ${e.message}`, true); done(); });
  }

  // ---- the drawer ----
  let root, ta, sendBtn, mic, readBtn, noteEl, ok = { stt: false, tts: false }, why = "";
  let readOn = store.get(READ_KEY, "1") === "1";

  function note(text, err = false) {
    if (!noteEl) return;
    noteEl.textContent = text || ""; noteEl.hidden = !text; noteEl.classList.toggle("er", !!err);
  }
  const httpsHint = () => `Speech works on the HTTPS address: https://${location.hostname.includes(".") ? location.hostname : `${location.hostname}.<tailnet>.ts.net`}:${HTTPS_PORT}/`;

  function controls() {
    const micOk = ok.stt && window.isSecureContext && !!(navigator.mediaDevices && window.MediaRecorder);
    mic.disabled = !micOk && rec == null;
    if (rec == null && mic.dataset.s !== "busy") {
      mic.title = micOk ? "Talk (tap again to stop)" : (why || httpsHint());
      mic.setAttribute("aria-label", mic.title);
    }
    readBtn.disabled = !ok.tts;
    readBtn.setAttribute("aria-pressed", String(readOn && ok.tts));
    readBtn.title = ok.tts ? (readOn ? "Read answers aloud: on" : "Read answers aloud: off") : (why || httpsHint());
  }

  async function probe() {
    try {
      const r = await fetch("speech/health", { cache: "no-store" });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const h = await r.json();
      ok = { stt: !!h.stt, tts: !!h.tts };
      why = h.tts ? "" : "Read aloud: the box's Kokoro voice is not running (systemctl status kokoro-tts)";
    } catch (_) {
      ok = { stt: false, tts: false };
      why = httpsHint();
    }
    controls();
  }

  // ---- recording ----
  let rec = null, chunks = [], t0 = 0, timer = 0;
  function pickType() {
    for (const t of ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4", "audio/webm"])
      if (window.MediaRecorder && MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported(t)) return t;
    return "";
  }
  async function startRec() {
    stop();                                           // talking over the reader stops it
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
    } catch (e) {
      note(`Microphone: ${e.name === "NotAllowedError" ? "permission refused (allow it in the address bar)" : e.message}`, true);
      return;
    }
    const type = pickType();
    rec = new MediaRecorder(stream, type ? { mimeType: type } : undefined);
    chunks = [];
    rec.ondataavailable = e => { if (e.data && e.data.size) chunks.push(e.data); };
    rec.onstop = () => { stream.getTracks().forEach(t => t.stop()); finishRec(rec.mimeType || type); };
    rec.start();
    t0 = performance.now();
    mic.dataset.s = "rec"; mic.innerHTML = STOP; mic.disabled = false;
    mic.title = "Stop and send"; mic.setAttribute("aria-label", mic.title);
    const tick = () => note(`Listening… ${Math.floor((performance.now() - t0) / 1000)} s (tap the button to stop)`);
    tick(); timer = setInterval(tick, 500);
  }
  function stopRec() { clearInterval(timer); if (rec && rec.state !== "inactive") rec.stop(); }
  async function finishRec(type) {
    rec = null;
    const blob = new Blob(chunks, { type: (type || "audio/webm").split(";")[0] });
    chunks = [];
    if (performance.now() - t0 < 400 || blob.size < 1000) { idleMic(); note(""); return; }
    mic.dataset.s = "busy"; mic.disabled = true;
    note("Writing down what you said…");
    try {
      const r = await fetch("speech/transcribe", { method: "POST", headers: { "Content-Type": blob.type, ...auth() }, body: blob });
      if (!r.ok) throw new Error(await errText(r));
      const text = ((await r.json()).text || "").trim();
      if (!text) { note("Didn't catch any words. Try again a little closer to the microphone.", true); return; }
      const had = ta.value.trim();
      ta.value = had ? `${ta.value.replace(/\s+$/, "")} ${text}` : text;
      ta.dispatchEvent(new Event("input", { bubbles: true }));    // chat.js keeps the draft and resizes the box
      note("");
      if (!had && !sendBtn.classList.contains("q")) sendBtn.click();
      else ta.focus();
    } catch (e) {
      note(`Speech to text: ${e.message}`, true);
    } finally {
      idleMic();
    }
  }
  function idleMic() { delete mic.dataset.s; mic.innerHTML = MIC; controls(); }

  // ---- reading answers as they stream ----
  const msgs = () => (BTChat && BTChat.state().msgs) || [];
  const answerOf = m => (m && m.role === "assistant" && !(m.tool_calls || []).length) ? chatSplit(m).body : "";
  let live = null;                                    // { m, done, over }: the reply being read and how much of it was queued
  let old = new WeakSet();                            // messages already there when the page loaded: never read on their own
  let lastSeen = null;
  function follow() {
    const streaming = sendBtn.classList.contains("q");
    const list = msgs(), m = list[list.length - 1];
    if (m !== lastSeen) {                             // a new message: a question sent, or a reply (or round) starting
      lastSeen = m;
      if (m && m.role === "user") { stop(); live = null; }
    }
    if (!m || m.role !== "assistant" || old.has(m) || !readOn || !ok.tts) return;
    if (!live || live.m !== m) live = { m, done: 0, over: false };
    if (live.over) return;
    const body = answerOf(m), rest = body.slice(live.done);
    if (!streaming) {                                 // finished (a short reply can start and end between two looks)
      say(rest); live.done = body.length; live.over = true;
      return;
    }
    // while it streams, the finished sentences: at least ~60 characters at a time, so the voice doesn't stutter
    // between tiny pieces, but the first piece may be short, so it starts talking early
    const cut = sentenceEnd(rest);
    if (!cut || (cut < 60 && !(live.done === 0 && cut >= 12))) return;
    // never cut inside a code block that is still open
    if (((body.slice(0, live.done + cut).match(/```/g) || []).length % 2) !== 0) return;
    say(rest.slice(0, cut)); live.done += cut;
  }

  // ---- a speaker button under each finished answer ----
  function turnsAnswers() {
    // the drawer draws one .cm.a per run of assistant/tool messages after a user turn; its answer is the last
    // assistant message in that run that called no tools (as chat.js's renderTurn does)
    const out = [], list = msgs();
    let cur = null;
    list.forEach(m => {
      if (m.role === "user") { cur = null; return; }
      if (!cur) { cur = { ans: null }; out.push(cur); }
      if (m.role === "assistant") cur.ans = (m.tool_calls || []).length ? null : m;
    });
    return out.map(t => t.ans);
  }
  let saying = null;                                  // the message the per-answer button is reading
  function buttons() {
    const streaming = sendBtn.classList.contains("q");
    const answers = turnsAnswers(), rows = root.querySelectorAll(".clog > .cm.a");
    rows.forEach((row, i) => {
      const m = answers[i];
      const want = ok.tts && m && answerOf(m) && !(streaming && i === rows.length - 1);
      let b = row.querySelector(":scope > .sp-say");
      if (!want) { if (b) b.remove(); return; }
      if (!b) {
        b = document.createElement("button");
        b.type = "button"; b.className = "sp-say";
        row.append(b);
      }
      const on = saying === m && playing;
      const h = on ? `${STOP}<span>Stop</span>` : `${SPK}<span>Read aloud</span>`;
      if (b._h !== h) { b.innerHTML = h; b._h = h; }
      b.toggleAttribute("data-on", on);
      b._m = m;
    });
  }

  function build() {
    root = document.getElementById("chat");
    if (!root || typeof BTChat === "undefined" || !BTChat) return void setTimeout(build, 100);
    ta = root.querySelector("textarea"); sendBtn = root.querySelector("[data-send]");
    const style = document.createElement("style"); style.textContent = css; document.head.append(style);

    mic = document.createElement("button");
    mic.type = "button"; mic.className = "sp-mic"; mic.innerHTML = MIC;
    sendBtn.before(mic);

    readBtn = document.createElement("button");
    readBtn.type = "button"; readBtn.className = "tg sp-read";
    readBtn.innerHTML = `${SPK}<span>Read aloud</span>`;
    root.querySelector("[data-ctx]").after(readBtn);

    noteEl = document.createElement("div");
    noteEl.className = "sp-note"; noteEl.hidden = true; noteEl.setAttribute("aria-live", "polite");
    root.querySelector(".copt").after(noteEl);

    mic.addEventListener("click", () => { if (rec) stopRec(); else if (mic.dataset.s !== "busy") startRec(); });
    readBtn.addEventListener("click", () => {
      readOn = !readOn; store.put(READ_KEY, readOn ? "1" : "0");
      if (!readOn) stop();
      // switched on: start with the next answer (or the rest of the one streaming now), not the last one
      else if (!sendBtn.classList.contains("q")) msgs().forEach(m => old.add(m));
      controls();
    });
    root.addEventListener("click", e => {
      const b = e.target.closest(".sp-say");
      if (!b) return;
      const again = saying === b._m && playing;
      stop();
      if (again) return;
      saying = b._m;
      // split into a few pieces so the first one starts quickly
      let text = answerOf(saying);
      for (let cut; text && (cut = sentenceEnd(text.slice(0, 400))) > 0 && text.length > 400;) { say(text.slice(0, cut)); text = text.slice(cut); }
      say(text);
      buttons();
    });
    // Escape while it talks: stop talking first (the drawer still closes on a second Escape)
    document.addEventListener("keydown", e => {
      if (e.key === "Escape" && (playing || rec)) { e.stopImmediatePropagation(); if (rec) stopRec(); stop(); }
    }, true);
    // iOS Safari only lets a page play sound it started inside a tap: unlock the player on the first one
    const unlock = () => {
      const a = player();
      a.src = "data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEAESsAACJWAAACABAAZGF0YQAAAAA=";
      a.play().then(() => a.pause(), () => {});
      document.removeEventListener("pointerdown", unlock, true);
    };
    document.addEventListener("pointerdown", unlock, true);

    msgs().forEach(m => old.add(m));
    lastSeen = msgs()[msgs().length - 1] || null;
    onIdle = () => { if (!playing) saying = null; buttons(); };
    setInterval(() => { follow(); buttons(); }, 200);
    controls();
    probe();
    setInterval(probe, 60000);                        // the service may start after the page
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", build); else build();
})();
