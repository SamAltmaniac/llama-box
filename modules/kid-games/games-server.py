"""Keyboard & Mouse Games: serves the games, speaks their sentences, and
keeps her progress.

  GET  /                 the games (static files from WEB_DIR)
  GET  /config.json      settings from Nix, plus private words (see below)
  GET  /speak?text=...   that sentence as MP3 in the tutor's Kokoro voice
  GET  /progress.json    her levels, stars and tricky keys
  POST /progress         one finished round, merged into the above

Every sentence is written by the games' own code (no language model), so
/speak only reads short text aloud. Audio is cached on disk: each sentence
is made once.

Private words for the typing game (her name, family names: they don't belong
in the public repo) are read from PRIVATE_WORDS, a JSON list such as
  [{"word": "mia", "emoji": "👧", "say": "Mia"}]

`python3 games-server.py --report` prints a summary of her progress.

Behind `tailscale serve --set-path /games`; works whether or not the /games
prefix is passed through.
"""

import datetime
import hashlib
import json
import logging
import mimetypes
import os
import re
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

log = logging.getLogger("kid-games")
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

HOST = os.environ.get("GAMES_HOST", "127.0.0.1")
PORT = int(os.environ.get("GAMES_PORT", "8121"))
PREFIX = os.environ.get("GAMES_PREFIX", "/games")
WEB_DIR = os.path.realpath(os.environ.get("WEB_DIR", os.path.join(os.path.dirname(__file__), "web")))
CONFIG_FILE = os.environ.get("CONFIG_FILE", "")
STATE_DIR = os.environ.get("STATE_DIR", "/var/lib/kid-games")
PRIVATE_WORDS = os.environ.get("PRIVATE_WORDS", os.path.join(STATE_DIR, "words.json"))
PROGRESS_FILE = os.path.join(STATE_DIR, "progress.json")
FEED_FILE = os.path.join(STATE_DIR, "progress.jsonl")  # one line a round, for the weekly note
CACHE_DIR = os.environ.get("CACHE_DIR", os.path.join(STATE_DIR, "speech"))
KOKORO_URL = os.environ.get("KOKORO_URL", "http://127.0.0.1:8880/v1/audio/speech")
VOICE = os.environ.get("KOKORO_VOICE", "af_heart")
SPEED = float(os.environ.get("KOKORO_SPEED", "0.9"))
MAX_CHARS = 300
MAX_CACHE_FILES = 5000
MAX_BODY = 8192

# Game ids and their highest level; must match GAMES in web/app.js.
GAMES = {
    "bubbles": 3, "balloons": 3, "feed": 3, "sea": 3,
    "find": 4, "rain": 3, "bigkeys": 3, "arrows": 3, "words": 3,
}
KEY_RE = re.compile(r"^([a-z0-9]|space|return|delete|left|right|up|down)$")

locks = {}
locks_guard = threading.Lock()
progress_lock = threading.Lock()


def load_config():
    cfg = {}
    if CONFIG_FILE:
        with open(CONFIG_FILE) as f:
            cfg = json.load(f)
    words = list(cfg.get("words", []))
    try:
        with open(PRIVATE_WORDS) as f:
            extra = json.load(f)
        if isinstance(extra, list):
            words += extra
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as e:
        log.warning("ignoring %s: %s", PRIVATE_WORDS, e)
    cfg["words"] = [w for w in (clean_word(w) for w in words) if w]
    return cfg


def clean_word(w):
    """A typing-game word, or None. Only a-z, 2-8 letters."""
    if not isinstance(w, dict) or not isinstance(w.get("word"), str):
        return None
    word = w["word"].strip().lower()
    if not re.fullmatch(r"[a-z]{2,8}", word):
        return None
    emoji = w.get("emoji") if isinstance(w.get("emoji"), str) else "⭐"
    say = w.get("say") if isinstance(w.get("say"), str) else w["word"].strip()
    return {"word": word, "emoji": emoji[:16], "say": say[:40]}


# ----------------------------------------------------------------- speech
def trim_cache():
    files = [os.path.join(CACHE_DIR, f) for f in os.listdir(CACHE_DIR) if f.endswith(".mp3")]
    if len(files) <= MAX_CACHE_FILES:
        return
    files.sort(key=os.path.getmtime)
    for f in files[: len(files) - MAX_CACHE_FILES]:
        try:
            os.remove(f)
        except OSError:
            pass


def speech(text):
    """MP3 bytes for text, from the cache or made by Kokoro."""
    key = hashlib.sha256(f"{VOICE}|{SPEED}|{text}".encode()).hexdigest()
    path = os.path.join(CACHE_DIR, key + ".mp3")
    with locks_guard:
        lock = locks.setdefault(key, threading.Lock())
    with lock:  # the same sentence asked twice at once is made once
        try:
            with open(path, "rb") as f:
                return f.read()
        except FileNotFoundError:
            pass
        body = json.dumps({"model": "kokoro", "input": text, "voice": VOICE, "speed": SPEED}).encode()
        req = urllib.request.Request(KOKORO_URL, body, {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as r:
            audio = r.read()
        tmp = path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(audio)
        os.replace(tmp, path)
    with locks_guard:
        locks.pop(key, None)
    trim_cache()
    return audio


# --------------------------------------------------------------- progress
def empty_progress():
    return {"games": {}, "keys": {}, "days": {}}


def read_progress():
    try:
        with open(PROGRESS_FILE) as f:
            p = json.load(f)
        if isinstance(p, dict):
            base = empty_progress()
            base.update({k: v for k, v in p.items() if k in base and isinstance(v, dict)})
            return base
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as e:
        log.warning("starting fresh, could not read %s: %s", PROGRESS_FILE, e)
    return empty_progress()


def write_progress(p):
    tmp = PROGRESS_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(p, f, indent=1, sort_keys=True)
    os.replace(tmp, PROGRESS_FILE)


def feed_line(r, now=None):
    """The weekly note's JSON-lines record of one finished round."""
    now = now or datetime.datetime.now().astimezone()
    return json.dumps({
        "time": now.isoformat(timespec="seconds"),
        "item": NAMES[r["game"]],
        "ok": r["stars"] >= 2,
        "first_try": r["stars"] == 3,
        "question": "level %d: %d right, %d slips%s" % (
            r["level"], r.get("hits", 0), r.get("misses", 0),
            ", up a level" if r.get("next", r["level"]) > r["level"] else ""),
    }, ensure_ascii=False)


def as_int(v, lo, hi):
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise ValueError("number out of range")
    return v


def merge_round(p, r, today=None):
    """Merge one finished round (from the app) into progress p. Raises
    ValueError on anything malformed, so a bad request changes nothing."""
    if not isinstance(r, dict):
        raise ValueError("not an object")
    game = r.get("game")
    if game not in GAMES:
        raise ValueError("unknown game")
    level = as_int(r.get("level"), 1, GAMES[game])
    nxt = as_int(r.get("next", level), 1, GAMES[game])
    stars = as_int(r.get("stars"), 0, 3)
    hits = as_int(r.get("hits", 0), 0, 1000)
    misses = as_int(r.get("misses", 0), 0, 1000)
    seconds = as_int(r.get("seconds", 0), 0, 3600)
    keys = r.get("keys", {})
    if not isinstance(keys, dict) or len(keys) > 64:
        raise ValueError("bad keys")
    clean = {}
    for k, v in keys.items():
        if not isinstance(k, str) or not KEY_RE.match(k) or not isinstance(v, list) or len(v) != 2:
            raise ValueError("bad key entry")
        clean[k] = (as_int(v[0], 0, 1000), as_int(v[1], 0, 1000))

    today = today or datetime.date.today().isoformat()
    g = p["games"].setdefault(game, {"level": 1, "stars": 0, "rounds": 0})
    g["level"] = nxt
    g["best"] = max(g.get("best", 1), level)
    g["stars"] = g.get("stars", 0) + stars
    g["rounds"] = g.get("rounds", 0) + 1
    g["last"] = today
    for k, (h, m) in clean.items():
        e = p["keys"].setdefault(k, [0, 0])
        e[0] += h
        e[1] += m
    d = p["days"].setdefault(today, {"rounds": 0, "seconds": 0, "hits": 0, "misses": 0})
    d["rounds"] += 1
    d["seconds"] += seconds
    d["hits"] += hits
    d["misses"] += misses
    # Keep the daily log to about a year.
    for old in sorted(p["days"])[:-370]:
        del p["days"][old]
    return p


def tricky_keys(p, n=6):
    """Keys she misses most, as a share of tries (at least 4 tries)."""
    rows = [(m / (h + m), k) for k, (h, m) in p["keys"].items() if h + m >= 4 and m]
    return [k for _, k in sorted(rows, reverse=True)[:n]]


NAMES = {
    "bubbles": "Bubbles (moving the pointer)", "balloons": "Balloons (clicking)",
    "feed": "Feed the animals (dragging)", "sea": "Under the sea (scrolling)",
    "find": "Find the letter", "rain": "Letter bubbles", "bigkeys": "Big keys (space, return, delete)",
    "arrows": "Puppy walk (arrow keys)", "words": "Type a word",
}


def report(p):
    names = NAMES
    out = ["Keyboard & Mouse Games", ""]
    for gid, top in GAMES.items():
        g = p["games"].get(gid)
        if g:
            out.append(f"  {names[gid]:<36} level {g['level']}/{top}  {g['rounds']:>3} rounds  "
                       f"{g['stars']:>3} stars  last {g.get('last', '?')}")
        else:
            out.append(f"  {names[gid]:<36} not played yet")
    days = sorted(p["days"].items())[-7:]
    if days:
        out += ["", "Last days played:"]
        for day, d in days:
            out.append(f"  {day}  {d['rounds']} rounds, {round(d['seconds'] / 60)} min")
    tricky = tricky_keys(p)
    if tricky:
        out += ["", "Keys she finds tricky: " + ", ".join(tricky)]
    return "\n".join(out)


# ------------------------------------------------------------------- http
class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        log.debug(fmt, *args)

    def reply(self, code, body, ctype="text/plain; charset=utf-8", cache="no-cache"):
        if isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def route(self):
        url = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(url.path)
        if path == PREFIX or path.startswith(PREFIX + "/"):
            path = path[len(PREFIX):]
        return url, path or "/"

    def do_HEAD(self):
        self.do_GET()

    def do_POST(self):
        _, path = self.route()
        if path != "/progress":
            self.reply(404, "not found")
            return
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if not 0 < n <= MAX_BODY:
                raise ValueError("body size")
            r = json.loads(self.rfile.read(n))
            with progress_lock:
                p = merge_round(read_progress(), r)
                write_progress(p)
                with open(FEED_FILE, "a") as f:
                    f.write(feed_line(r) + "\n")
        except (ValueError, TypeError) as e:
            self.reply(400, "bad round: %s" % e)
            return
        except OSError as e:
            log.warning("progress not saved: %s", e)
            self.reply(500, "not saved")
            return
        self.reply(200, json.dumps(p), "application/json")

    def do_GET(self):
        url, path = self.route()

        if path == "/speak":
            text = " ".join(urllib.parse.parse_qs(url.query).get("text", [""])[0].split())
            if not text or len(text) > MAX_CHARS:
                self.reply(400, "text must be 1-%d characters" % MAX_CHARS)
                return
            try:
                self.reply(200, speech(text), "audio/mpeg", "max-age=31536000, immutable")
            except (urllib.error.URLError, OSError) as e:
                log.warning("speech failed: %s", e)
                self.reply(503, "speech is not available")
            return

        if path == "/config.json":
            try:
                self.reply(200, json.dumps(load_config()), "application/json")
            except (OSError, ValueError) as e:
                log.exception("config")
                self.reply(500, str(e))
            return

        if path == "/progress.json":
            with progress_lock:
                p = read_progress()
            p["tricky"] = tricky_keys(p)
            self.reply(200, json.dumps(p), "application/json")
            return

        if path.endswith("/"):
            path += "index.html"
        full = os.path.realpath(os.path.join(WEB_DIR, path.lstrip("/")))
        if not full.startswith(WEB_DIR + os.sep) or not os.path.isfile(full):
            self.reply(404, "not found")
            return
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "image/svg+xml"):
            ctype += "; charset=utf-8"
        with open(full, "rb") as f:
            self.reply(200, f.read(), ctype)


if __name__ == "__main__":
    if "--report" in sys.argv:
        print(report(read_progress()))
        sys.exit(0)
    os.makedirs(CACHE_DIR, exist_ok=True)
    mimetypes.add_type("application/javascript", ".js")
    log.info("serving %s on %s:%d", WEB_DIR, HOST, PORT)
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
