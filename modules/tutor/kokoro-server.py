"""Kokoro text-to-speech behind a tiny OpenAI-compatible API, for Open WebUI.

  POST /v1/audio/speech   {"input": "...", "voice": "af_heart", "speed": 1.0}  -> audio/mpeg
  GET  /v1/audio/voices   voice list for Open WebUI's settings
  GET  /health

Runs on the CPU (the GPUs belong to llama-server). The model (~330 MB) and
voices come from Hugging Face (hexgrad/Kokoro-82M) on first start, into
HF_HOME; after that it works offline.
"""

import io
import json
import logging
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import soundfile as sf
import torch
from kokoro import KModel, KPipeline

log = logging.getLogger("kokoro-tts")
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

HOST = os.environ.get("KOKORO_HOST", "127.0.0.1")
PORT = int(os.environ.get("KOKORO_PORT", "8880"))
DEFAULT_VOICE = os.environ.get("KOKORO_VOICE", "af_heart")
DEFAULT_SPEED = float(os.environ.get("KOKORO_SPEED", "1.0"))
REPO = "hexgrad/Kokoro-82M"
SAMPLE_RATE = 24000
MAX_CHARS = 4000

# English voices only: the tutor speaks English. First letter = accent
# (a = American, b = British), second = female/male.
VOICES = {
    "af_heart": "Heart (US, female)",
    "af_bella": "Bella (US, female)",
    "af_nicole": "Nicole (US, female, soft)",
    "af_sarah": "Sarah (US, female)",
    "am_michael": "Michael (US, male)",
    "am_fenrir": "Fenrir (US, male)",
    "bf_emma": "Emma (UK, female)",
    "bf_isabella": "Isabella (UK, female)",
    "bf_alice": "Alice (UK, female)",
    "bf_lily": "Lily (UK, female)",
    "bm_george": "George (UK, male)",
    "bm_fable": "Fable (UK, male)",
}

torch.set_num_threads(int(os.environ.get("KOKORO_THREADS", "4")))
model = KModel(repo_id=REPO).eval()
pipelines = {}
lock = threading.Lock()  # one synthesis at a time; the CPU is the limit anyway


def pipeline_for(voice):
    lang = voice[0]
    if lang not in pipelines:
        pipelines[lang] = KPipeline(lang_code=lang, repo_id=REPO, model=model)
    return pipelines[lang]


def synthesize(text, voice, speed):
    with lock, torch.inference_mode():
        parts = [r.audio.numpy() for r in pipeline_for(voice)(text, voice=voice, speed=speed) if r.audio is not None]
    audio = np.concatenate(parts) if parts else np.zeros(SAMPLE_RATE // 10, dtype=np.float32)
    buf = io.BytesIO()
    sf.write(buf, audio, SAMPLE_RATE, format="MP3")
    return buf.getvalue()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        log.debug(fmt, *args)

    def reply(self, code, body, ctype="application/json"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0].rstrip("/")
        if path == "/health":
            self.reply(200, {"status": "ok"})
        elif path in ("/v1/audio/voices", "/audio/voices"):
            self.reply(200, {"voices": [{"id": k, "name": v} for k, v in VOICES.items()]})
        elif path in ("/v1/models", "/models"):
            self.reply(200, {"object": "list", "data": [{"id": "kokoro", "object": "model"}]})
        else:
            self.reply(404, {"error": "not found"})

    def do_POST(self):
        path = self.path.split("?")[0].rstrip("/")
        if path not in ("/v1/audio/speech", "/audio/speech"):
            self.reply(404, {"error": "not found"})
            return
        try:
            req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            text = str(req.get("input", "")).strip()[:MAX_CHARS]
            voice = req.get("voice") or DEFAULT_VOICE
            if voice not in VOICES:
                voice = DEFAULT_VOICE
            speed = float(req.get("speed") or DEFAULT_SPEED)
            if not text:
                self.reply(400, {"error": "empty input"})
                return
            audio = synthesize(text, voice, speed)
            log.info("%s: %d chars -> %d bytes", voice, len(text), len(audio))
            self.reply(200, audio, "audio/mpeg")
        except Exception as e:  # keep serving; Open WebUI shows the error
            log.exception("synthesis failed")
            self.reply(500, {"error": str(e)})


if __name__ == "__main__":
    # Load the default voice's pipeline (and download it on first start)
    # before accepting requests, so the first answer isn't the slow one.
    synthesize("Hello!", DEFAULT_VOICE, DEFAULT_SPEED)
    log.info("listening on %s:%d, default voice %s", HOST, PORT, DEFAULT_VOICE)
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
