"""Turtle Code: serves the game, keeps her progress, speaks its sentences.

  GET /                 the game (static files from WEB_DIR)
  GET /config.json      settings from Nix
  GET /progress.json    levels solved and saved pictures
  PUT /progress.json    the same, written by the game (one child, one file)
  POST /activity        one thing she did (a level tried, a picture saved),
                        appended to ACTIVITY_FILE as a JSON line for the
                        weekly note (modules/learning-note)
  GET /speak?text=...   that sentence as MP3 in the tutor's Kokoro voice

Every sentence the game speaks is written by its own code (web/game.js
decides every answer and hint; no language model is involved), so /speak
only reads short text aloud. Audio is cached on disk: each sentence is made
once.

Behind `tailscale serve --set-path /turtle`; works whether or not the
/turtle prefix is passed through.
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

log = logging.getLogger("turtle-code")
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

HOST = os.environ.get("TURTLE_HOST", "127.0.0.1")
PORT = int(os.environ.get("TURTLE_PORT", "8131"))
PREFIX = os.environ.get("TURTLE_PREFIX", "/turtle")
WEB_DIR = os.path.realpath(os.environ["WEB_DIR"])
CONFIG_FILE = os.environ["CONFIG_FILE"]
PROGRESS_FILE = os.environ.get("PROGRESS_FILE", "/var/lib/turtle-code/progress.json")
ACTIVITY_FILE = os.environ.get("ACTIVITY_FILE", "/var/lib/turtle-code/activity.jsonl")
MAX_ACTIVITY_BYTES = 4 * 1024 * 1024
CACHE_DIR = os.environ.get("CACHE_DIR", "/var/lib/turtle-code/speech")
KOKORO_URL = os.environ.get("KOKORO_URL", "http://127.0.0.1:8880/v1/audio/speech")
VOICE = os.environ.get("KOKORO_VOICE", "af_heart")
SPEED = float(os.environ.get("KOKORO_SPEED", "0.9"))
MAX_CHARS = 300
MAX_CACHE_FILES = 5000
MAX_PROGRESS_BYTES = 512 * 1024

os.makedirs(CACHE_DIR, exist_ok=True)
locks = {}
locks_guard = threading.Lock()


def load_config():
    with open(CONFIG_FILE) as f:
        return json.load(f)


progress_lock = threading.Lock()


def read_progress():
    try:
        with open(PROGRESS_FILE, "rb") as f:
            return f.read()
    except FileNotFoundError:
        return b"{}"


def write_progress(raw):
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("progress must be a JSON object")
    with progress_lock:
        tmp = PROGRESS_FILE + ".tmp"
        with open(tmp, "w") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, PROGRESS_FILE)


def add_activity(raw):
    """Append {"time", "item", "ok", "first_try", "question"} as one line."""
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get("item"), str):
        raise ValueError("activity needs an item")
    line = {"time": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
            "item": data["item"][:80]}
    for key in ("ok", "first_try"):
        if isinstance(data.get(key), bool):
            line[key] = data[key]
    if isinstance(data.get("question"), str):
        line["question"] = data["question"][:200]
    with progress_lock:
        # Keep the file small: past the limit, drop the older half.
        try:
            if os.path.getsize(ACTIVITY_FILE) > MAX_ACTIVITY_BYTES:
                with open(ACTIVITY_FILE) as f:
                    lines = f.readlines()
                with open(ACTIVITY_FILE + ".tmp", "w") as f:
                    f.writelines(lines[len(lines) // 2:])
                os.replace(ACTIVITY_FILE + ".tmp", ACTIVITY_FILE)
        except FileNotFoundError:
            pass
        with open(ACTIVITY_FILE, "a") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")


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

        if path == "/progress.json":
            self.reply(200, read_progress(), "application/json")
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


    def do_POST(self):
        self.do_PUT()

    def do_PUT(self):
        path = urllib.parse.unquote(urllib.parse.urlsplit(self.path).path)
        if path == PREFIX or path.startswith(PREFIX + "/"):
            path = path[len(PREFIX):]
        routes = {("PUT", "/progress.json"): write_progress, ("POST", "/activity"): add_activity}
        handler = routes.get((self.command, path))
        if handler is None:
            self.reply(404, "not found")
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > MAX_PROGRESS_BYTES:
            self.close_connection = True  # the body is left unread
            self.reply(413, "progress too large")
            return
        try:
            handler(self.rfile.read(length))
        except (ValueError, OSError) as e:
            self.reply(400, str(e))
            return
        self.reply(200, "saved")


if __name__ == "__main__":
    mimetypes.add_type("application/javascript", ".js")
    log.info("serving %s on %s:%d", WEB_DIR, HOST, PORT)
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
