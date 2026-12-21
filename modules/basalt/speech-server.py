"""Speech for Basalt's chat drawer: Whisper in, Kokoro out, on the CPU.

  GET  /speech/health       {"stt": true, "tts": <Kokoro answering>, "voice": ...}
  POST /speech/transcribe   recorded audio (webm/ogg/mp4/wav body) -> {"text": "..."}
  POST /speech/speak        {"input": "...", "voice": "af_heart", "speed": 1.0} -> audio/mpeg

Published by `tailscale serve` on the same HTTPS address as Basalt's page, so
the page reaches it as "speech/..." on its own origin. Works whether or not
the /speech prefix is passed through. Listens on 127.0.0.1 only.

Speech out is forwarded to the tutor's Kokoro server (modules/tutor), so the
box keeps one copy of that model in memory. Speech in runs faster-whisper
here, loaded on the first recording (the GPUs belong to Basalt).

With an API key file, every route but /health needs "Authorization: Bearer
<key>" with any key in that file, the same keys Basalt's page unlocks with.
"""

import hmac
import json
import logging
import os
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

log = logging.getLogger("basalt-speech")
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

HOST = os.environ.get("SPEECH_HOST", "127.0.0.1")
PORT = int(os.environ.get("SPEECH_PORT", "8882"))
PREFIX = os.environ.get("SPEECH_PREFIX", "/speech")
KOKORO_URL = os.environ.get("KOKORO_URL", "http://127.0.0.1:8880")
VOICE = os.environ.get("SPEECH_VOICE", "af_heart")
SPEED = float(os.environ.get("SPEECH_SPEED", "1.0"))
WHISPER_MODEL = os.environ.get("WHISPER_MODEL", "small.en")
WHISPER_THREADS = int(os.environ.get("WHISPER_THREADS", "4"))
LANGUAGE = os.environ.get("WHISPER_LANGUAGE", "en") or None
# systemd's LoadCredential=api-keys:<file> puts the key file here.
KEY_FILE = os.environ.get("SPEECH_KEY_FILE") or (
    os.path.join(os.environ["CREDENTIALS_DIRECTORY"], "api-keys") if os.environ.get("CREDENTIALS_DIRECTORY") else "")
MAX_AUDIO = 25 << 20   # ~25 minutes of Opus; a press-to-talk clip is far smaller
MAX_TEXT = 4000        # what Kokoro takes in one request


def load_keys():
    if not KEY_FILE:
        return []
    with open(KEY_FILE) as f:
        return [ln.strip() for ln in f if ln.strip() and not ln.lstrip().startswith("#")]


KEYS = load_keys()

_whisper = None
_whisper_lock = threading.Lock()


def whisper():
    """The Whisper model, loaded (and on first use downloaded) on the first recording."""
    global _whisper
    with _whisper_lock:
        if _whisper is None:
            from faster_whisper import WhisperModel
            t0 = time.monotonic()
            _whisper = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8",
                                    cpu_threads=WHISPER_THREADS)
            log.info("whisper %s loaded in %.1f s", WHISPER_MODEL, time.monotonic() - t0)
        return _whisper


def transcribe(audio: bytes) -> str:
    # PyAV (inside faster-whisper) reads the browser's webm/ogg/mp4 from a file.
    with tempfile.NamedTemporaryFile(suffix=".audio") as f:
        f.write(audio)
        f.flush()
        model = whisper()
        with _whisper_lock:  # one transcription at a time: the CPU is the limit
            segments, _ = model.transcribe(f.name, language=LANGUAGE, beam_size=5,
                                           vad_filter=True, condition_on_previous_text=False)
            return " ".join(s.text.strip() for s in segments).strip()


def kokoro(path, body=None, timeout=120):
    req = urllib.request.Request(KOKORO_URL + path, data=body,
                                 headers={"Content-Type": "application/json"} if body else {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "basalt-speech"

    def log_message(self, fmt, *args):
        log.debug(fmt, *args)

    def reply(self, code, body, ctype="application/json"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def route(self):
        path = self.path.split("?")[0]
        if path == PREFIX or path.startswith(PREFIX + "/"):
            path = path[len(PREFIX):]
        return path.rstrip("/") or "/"

    def authorized(self):
        if not KEYS:
            return True
        got = (self.headers.get("Authorization") or "").removeprefix("Bearer ").strip()
        return any(hmac.compare_digest(got.encode(), k.encode()) for k in KEYS)

    def body(self, limit):
        n = int(self.headers.get("Content-Length") or 0)
        if not 0 < n <= limit:
            raise ValueError(f"send a body of 1 byte to {limit >> 20} MiB")
        return self.rfile.read(n)

    def do_GET(self):
        if self.route() != "/health":
            return self.reply(404, {"error": "not found"})
        try:
            kokoro("/health", timeout=3)
            tts = True
        except (OSError, urllib.error.URLError):
            tts = False
        self.reply(200, {"stt": True, "tts": tts, "voice": VOICE, "speed": SPEED,
                         "whisper": WHISPER_MODEL, "auth": bool(KEYS)})

    def do_POST(self):
        path = self.route()
        if path not in ("/transcribe", "/speak"):
            return self.reply(404, {"error": "not found"})
        if not self.authorized():
            self.close_connection = True  # the body is left unread
            return self.reply(401, {"error": "unlock the Basalt page with its API key first"})
        try:
            if path == "/transcribe":
                audio = self.body(MAX_AUDIO)
                t0 = time.monotonic()
                text = transcribe(audio)
                log.info("heard %d bytes in %.1f s: %d chars", len(audio), time.monotonic() - t0, len(text))
                return self.reply(200, {"text": text})
            req = json.loads(self.body(1 << 20))
            text = str(req.get("input", "")).strip()[:MAX_TEXT]
            if not text:
                return self.reply(400, {"error": "empty input"})
            out = {"input": text, "voice": req.get("voice") or VOICE,
                   "speed": float(req.get("speed") or SPEED)}
            self.reply(200, kokoro("/v1/audio/speech", json.dumps(out).encode()), "audio/mpeg")
        except ValueError as e:
            self.reply(400, {"error": str(e)})
        except (OSError, urllib.error.URLError) as e:
            log.warning("%s failed: %s", path, e)
            self.reply(502, {"error": f"speech service not answering: {e}"})
        except Exception as e:  # keep serving; the page shows the error
            log.exception("%s failed", path)
            self.reply(500, {"error": str(e)})


if __name__ == "__main__":
    log.info("listening on %s:%d (prefix %s), Kokoro at %s, whisper %s, %s",
             HOST, PORT, PREFIX, KOKORO_URL, WHISPER_MODEL,
             f"{len(KEYS)} API key(s)" if KEYS else "no API key")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
