"""Clock & Calendar: serves the lesson pages and speaks their sentences.

  GET /                 the app (static files from WEB_DIR)
  GET /config.json      settings from Nix, plus private events (see below)
  GET /speak?text=...   that sentence as MP3 in the tutor's Kokoro voice
  POST /progress        one game question's result, appended as a JSON line
                        to PROGRESS_FILE for the parent's weekly note
                        (modules/learning-note)

Every sentence the app speaks is written by the app's own code (lessons pick
the time or date and check her answer themselves; no language model is
involved), so /speak only reads short text aloud. Audio is cached on disk:
each sentence is made once.

Private events (birthdays and the like, which don't belong in the public
repo) are read from PRIVATE_EVENTS, a JSON list such as
  [{"month": 3, "day": 14, "name": "Mia's birthday", "emoji": "🎂"}]

Behind `tailscale serve --set-path /clock`; works whether or not the
/clock prefix is passed through.
"""

import datetime
import hashlib
import json
import logging
import mimetypes
import os
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

log = logging.getLogger("clock-calendar")
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

HOST = os.environ.get("CLOCK_HOST", "127.0.0.1")
PORT = int(os.environ.get("CLOCK_PORT", "8095"))
PREFIX = os.environ.get("CLOCK_PREFIX", "/clock")
WEB_DIR = os.path.realpath(os.environ["WEB_DIR"])
CONFIG_FILE = os.environ["CONFIG_FILE"]
PRIVATE_EVENTS = os.environ.get("PRIVATE_EVENTS", "/var/lib/clock-calendar/events.json")
CACHE_DIR = os.environ.get("CACHE_DIR", "/var/lib/clock-calendar/speech")
PROGRESS_FILE = os.environ.get("PROGRESS_FILE", "/var/lib/clock-calendar/progress.jsonl")
progress_lock = threading.Lock()
KOKORO_URL = os.environ.get("KOKORO_URL", "http://127.0.0.1:8880/v1/audio/speech")
VOICE = os.environ.get("KOKORO_VOICE", "af_heart")
SPEED = float(os.environ.get("KOKORO_SPEED", "0.9"))
MAX_CHARS = 300
MAX_CACHE_FILES = 5000

os.makedirs(CACHE_DIR, exist_ok=True)
locks = {}
locks_guard = threading.Lock()


def load_config():
    with open(CONFIG_FILE) as f:
        cfg = json.load(f)
    try:
        with open(PRIVATE_EVENTS) as f:
            extra = json.load(f)
        if isinstance(extra, list):
            cfg["events"] = cfg.get("events", []) + [
                e for e in extra
                if isinstance(e, dict) and isinstance(e.get("month"), int) and isinstance(e.get("day"), int)
            ]
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as e:
        log.warning("ignoring %s: %s", PRIVATE_EVENTS, e)
    return cfg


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

    def do_POST(self):
        path = urllib.parse.urlsplit(self.path).path
        if path.startswith(PREFIX + "/"):
            path = path[len(PREFIX):]
        if path != "/progress":
            self.reply(404, "not found")
            return
        try:
            n = int(self.headers.get("Content-Length") or 0)
            got = json.loads(self.rfile.read(min(n, 4096)) or b"{}")
            line = {
                "time": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                "item": str(got.get("item", ""))[:80],
                "question": " ".join(str(got.get("question", "")).split())[:200],
                "ok": bool(got.get("ok")),
                "first_try": bool(got.get("first_try")),
            }
        except (ValueError, AttributeError):
            self.reply(400, "bad progress line")
            return
        with progress_lock, open(PROGRESS_FILE, "a") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
        self.reply(204, "")

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(url.path)
        if path == PREFIX or path.startswith(PREFIX + "/"):
            path = path[len(PREFIX):]
        path = path or "/"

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
    mimetypes.add_type("application/javascript", ".js")
    log.info("serving %s on %s:%d", WEB_DIR, HOST, PORT)
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
