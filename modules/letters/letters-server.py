"""Letters & Sounds: serves the app, its voice, and her progress.

  GET    /                  the app (static files from WEB_DIR)
  GET    /config.json       settings from Nix, plus which sounds are recorded
  GET    /speak?text=...    a sentence as MP3 in the tutor's Kokoro voice
  GET    /sound/<id>        one letter sound (s, a, sh, igh, ...): a grown-up's
                            recording if there is one, else made by Kokoro
                            (?from=kokoro skips the recording)
  PUT    /recording/<id>    save a grown-up's recording of a sound (WAV)
  DELETE /recording/<id>    go back to Kokoro's sound
  GET    /progress          her stars and practice counts (JSON)
  PUT    /progress          save them

Every sentence and word is written by the app's code; nothing here asks a
language model anything. Text-to-speech can't be trusted to say a bare
sound ("sss", not "ess" or "suh"), so each sound is cut out of a short word
that Kokoro says slowly (SOUNDS below, and synthesize_sound in
modules/tutor/kokoro-server.py). If one still sounds wrong, a grown-up can
record it in their own voice on the app's grown-ups page, and the recording
is used from then on.

Behind `tailscale serve --set-path /letters`; works whether or not the
/letters prefix is passed through.
"""

import hashlib
import json
import logging
import mimetypes
import os
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

log = logging.getLogger("letters")
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

HOST = os.environ.get("LETTERS_HOST", "127.0.0.1")
PORT = int(os.environ.get("LETTERS_PORT", "8096"))
PREFIX = os.environ.get("LETTERS_PREFIX", "/letters")
WEB_DIR = os.path.realpath(os.environ["WEB_DIR"])
CONFIG_FILE = os.environ["CONFIG_FILE"]
STATE_DIR = os.environ.get("STATE_DIR", "/var/lib/letters")
KOKORO = os.environ.get("KOKORO_URL", "http://127.0.0.1:8880/v1/audio/speech").rsplit("/", 1)[0]
VOICE = os.environ.get("KOKORO_VOICE", "bf_emma")
SPEED = float(os.environ.get("KOKORO_SPEED", "0.9"))
MAX_CHARS = 300
MAX_CACHE_FILES = 5000
MAX_RECORDING = 3 * 1024 * 1024
MAX_PROGRESS = 256 * 1024

# Each sound: a short word in Kokoro's phonemes (British voices; spellings
# from misaki's gb_gold lexicon), which of its phonemes to keep
# (start..end-1, counted in characters, stress marks included), and how
# slowly to say the word. Sounds you can hold (s, m, sh) come from the start
# of a slow word so they are long; sounds you can't hold (t, p, k) come from
# the end of a word so they keep their little puff and have no "uh" after.
SOUNDS = {
    "s": ("sˈʌn", 0, 1, 0.5),       # Sun
    "a": ("ˈant", 0, 2, 0.75),      # Ant
    "t": ("ˈat", 2, 3, 1.0),        # aT
    "p": ("tˈap", 3, 4, 1.0),       # taP
    "i": ("ˈɪŋk", 0, 2, 0.75),      # Ink
    "n": ("nˈɛt", 0, 1, 0.55),      # Net
    "m": ("mˈʌm", 0, 1, 0.55),      # Mum
    "d": ("bˈɛd", 3, 4, 1.0),       # beD
    "g": ("pˈɪɡ", 3, 4, 1.0),       # piG
    "o": ("ˌɒn", 0, 2, 0.75),       # On
    "c": ("dˈʌk", 3, 4, 1.0),       # duCK
    "k": ("dˈʌk", 3, 4, 1.0),
    "ck": ("dˈʌk", 3, 4, 1.0),
    "e": ("ˈɛɡ", 0, 2, 0.75),       # Egg
    "u": ("ˌʌp", 0, 2, 0.75),       # Up
    "r": ("ɹˈat", 0, 1, 0.55),      # Rat
    "h": ("hˈat", 0, 1, 0.7),       # Hat
    "b": ("wˈɛb", 3, 4, 1.0),       # weB
    "f": ("fˈan", 0, 1, 0.5),       # Fan
    "ff": ("fˈan", 0, 1, 0.5),
    "l": ("lˈɛɡ", 0, 1, 0.55),      # Leg
    "ll": ("lˈɛɡ", 0, 1, 0.55),
    "ss": ("sˈʌn", 0, 1, 0.5),
    "j": ("bɹˈɪʤ", 4, 5, 1.0),      # bridGE
    "v": ("vˈan", 0, 1, 0.55),      # Van
    "w": ("wˈɛb", 0, 1, 0.7),       # Web
    "x": ("fˈɒks", 3, 5, 1.0),      # foX
    "y": ("jˈɛs", 0, 1, 0.7),       # Yes
    "z": ("zˈɪp", 0, 1, 0.5),       # Zip
    "zz": ("zˈɪp", 0, 1, 0.5),
    "qu": ("kwˈiːn", 0, 2, 0.8),    # QUeen
    "ch": ("ɹˈɪʧ", 3, 4, 1.0),      # riCH
    "sh": ("ʃˈɪp", 0, 1, 0.5),      # SHip
    "th": ("θˈɪn", 0, 1, 0.5),      # THin
    "ng": ("ɹˈɪŋ", 3, 4, 0.6),      # riNG
    "ai": ("ɹˈAn", 1, 3, 0.8),      # rAIn
    "ee": ("bˈiː", 1, 4, 0.8),      # bEE
    "igh": ("nˈIt", 1, 3, 0.8),     # nIGHt
    "oa": ("bˈQt", 1, 3, 0.8),      # bOAt
    "oo": ("mˈuːn", 1, 4, 0.8),     # mOOn
    "ar": ("kˈɑː", 1, 4, 0.8),      # cAR
    "or": ("fˈɔːk", 1, 4, 0.8),     # fORk
}

CACHE_DIR = os.environ.get("CACHE_DIR", os.path.join(STATE_DIR, "speech"))
REC_DIR = os.path.join(STATE_DIR, "recordings")
PROGRESS_FILE = os.path.join(STATE_DIR, "progress.json")
os.makedirs(CACHE_DIR, exist_ok=True)
os.makedirs(REC_DIR, exist_ok=True)
locks = {}
locks_guard = threading.Lock()
progress_lock = threading.Lock()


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


def cached(key, make):
    """MP3 bytes for key, from the disk cache or made once by make()."""
    key = hashlib.sha256(key.encode()).hexdigest()
    path = os.path.join(CACHE_DIR, key + ".mp3")
    with locks_guard:
        lock = locks.setdefault(key, threading.Lock())
    with lock:  # asked twice at once: made once
        try:
            with open(path, "rb") as f:
                return f.read()
        except FileNotFoundError:
            pass
        audio = make()
        tmp = path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(audio)
        os.replace(tmp, path)
    with locks_guard:
        locks.pop(key, None)
    trim_cache()
    return audio


def kokoro(endpoint, body):
    req = urllib.request.Request(f"{KOKORO}/{endpoint}", json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def speech(text):
    return cached(f"speak|{VOICE}|{SPEED}|{text}", lambda: kokoro(
        "speech", {"model": "kokoro", "input": text, "voice": VOICE, "speed": SPEED}))


def kokoro_sound(sid):
    ps, start, end, slow = SOUNDS[sid]
    speed = round(SPEED * slow, 3)
    return cached(f"sound|{VOICE}|{speed}|{ps}|{start}|{end}", lambda: kokoro(
        "sound", {"phonemes": ps, "start": start, "end": end, "voice": VOICE, "speed": speed}))


def recording_path(sid):
    return os.path.join(REC_DIR, sid + ".wav")


def recorded():
    return sorted(f[:-4] for f in os.listdir(REC_DIR) if f.endswith(".wav") and f[:-4] in SOUNDS)


def load_config():
    with open(CONFIG_FILE) as f:
        cfg = json.load(f)
    cfg["recorded"] = recorded()
    return cfg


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
        return path or "/", urllib.parse.parse_qs(url.query)

    def body(self, limit):
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > limit:
            return None
        return self.rfile.read(n)

    def sound_id(self, path, prefix):
        sid = path[len(prefix):]
        return sid if sid in SOUNDS else None

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        path, query = self.route()

        if path == "/speak":
            text = " ".join(query.get("text", [""])[0].split())
            if not text or len(text) > MAX_CHARS:
                self.reply(400, "text must be 1-%d characters" % MAX_CHARS)
                return
            try:
                self.reply(200, speech(text), "audio/mpeg", "max-age=31536000, immutable")
            except (urllib.error.URLError, OSError) as e:
                log.warning("speech failed: %s", e)
                self.reply(503, "speech is not available")
            return

        if path.startswith("/sound/"):
            sid = self.sound_id(path, "/sound/")
            if not sid:
                self.reply(404, "no such sound")
                return
            if query.get("from", [""])[0] != "kokoro":
                try:
                    with open(recording_path(sid), "rb") as f:
                        self.reply(200, f.read(), "audio/wav")
                        return
                except FileNotFoundError:
                    pass
            try:
                self.reply(200, kokoro_sound(sid), "audio/mpeg")
            except (urllib.error.URLError, OSError) as e:
                log.warning("sound %s failed: %s", sid, e)
                self.reply(503, "sound is not available")
            return

        if path == "/config.json":
            try:
                self.reply(200, json.dumps(load_config()), "application/json")
            except (OSError, ValueError) as e:
                log.exception("config")
                self.reply(500, str(e))
            return

        if path == "/progress":
            try:
                with open(PROGRESS_FILE, "rb") as f:
                    self.reply(200, f.read(), "application/json")
            except FileNotFoundError:
                self.reply(200, "{}", "application/json")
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

    def do_PUT(self):
        path, _ = self.route()
        if path.startswith("/recording/"):
            sid = self.sound_id(path, "/recording/")
            data = self.body(MAX_RECORDING)
            if not sid or not data or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
                self.reply(400, "send a WAV file for a known sound")
                return
            tmp = recording_path(sid) + ".tmp"
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, recording_path(sid))
            log.info("recorded sound %s (%d bytes)", sid, len(data))
            self.reply(200, "saved")
            return
        if path == "/progress":
            data = self.body(MAX_PROGRESS)
            try:
                if not isinstance(json.loads(data or b""), dict):
                    raise ValueError
            except ValueError:
                self.reply(400, "send a JSON object")
                return
            with progress_lock:
                tmp = PROGRESS_FILE + ".tmp"
                with open(tmp, "wb") as f:
                    f.write(data)
                os.replace(tmp, PROGRESS_FILE)
            self.reply(200, "saved")
            return
        self.reply(404, "not found")

    def do_DELETE(self):
        path, _ = self.route()
        sid = self.sound_id(path, "/recording/") if path.startswith("/recording/") else None
        if not sid:
            self.reply(404, "not found")
            return
        try:
            os.remove(recording_path(sid))
        except FileNotFoundError:
            pass
        self.reply(200, "removed")


if __name__ == "__main__":
    mimetypes.add_type("application/javascript", ".js")
    assert all(re.fullmatch(r"[a-z]+", k) for k in SOUNDS)
    log.info("serving %s on %s:%d", WEB_DIR, HOST, PORT)
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
