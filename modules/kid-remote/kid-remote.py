"""kid-remote: lets Story Time on llama open books and videos on this laptop.

A small HTTP server in the child's desktop session (systemd user service).
It only does these things, and only with files in the library folders that
the parent fills (books/*.pdf, videos/*):

  GET  /library            the books and videos
  GET  /status             what is open now
  POST /book/open          {"id": file, "page": n}  Zathura, presentation mode
  POST /book/goto          {"page": n} or {"delta": +1/-1}
  POST /book/text          {"from": n, "to": m}     words on those pages
  POST /book/close
  POST /video/play         {"id": file}            mpv, full screen
  POST /video/pause | /video/resume | /video/stop
  GET  /sketch               her Sketch page for show and tell (below)
  GET  /sketch?id=page-….png  a given page
  GET  /sketch/pages         her Sketch pages, oldest first

Sketch pages come from her Sketchbook folder (KID_REMOTE_SKETCHBOOK, default
~/Pictures/Sketchbook), read-only. /sketch picks the page she pressed the
show-and-tell button on (Sketch writes .show-and-tell, valid for SHOW_FOR_S),
else her newest page. It answers with a smaller JPEG copy and the crayon
colours on it, counted from the pixels (the tutor's model can't see pictures,
and shouldn't guess).
Every request needs "Authorization: Bearer <token>" (the token file).
Zathura is driven over its D-Bus interface (org.pwmt.zathura.PID-<pid>),
mpv over its JSON IPC socket. Page numbers in this API start at 1.
"""

import base64
import json
import os
import re
import socket
import subprocess
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

LIBRARY = Path(os.environ["KID_REMOTE_LIBRARY"])
BOOKS = LIBRARY / "books"
VIDEOS = LIBRARY / "videos"
TOKEN = Path(os.environ["KID_REMOTE_TOKEN_FILE"]).read_text().strip()
ZATHURA = os.environ.get("KID_REMOTE_ZATHURA", "zathura")
MPV = os.environ.get("KID_REMOTE_MPV", "mpv")
TESSERACT = os.environ.get("KID_REMOTE_TESSERACT", "tesseract")
RUNTIME = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp"))
MPV_SOCKET = RUNTIME / "kid-remote-mpv.sock"
SKETCHBOOK = Path(os.environ.get("KID_REMOTE_SKETCHBOOK") or Path.home() / "Pictures" / "Sketchbook")
SHOW_FOR_S = 30 * 60
VIDEO_EXT = {".mp4", ".mkv", ".webm", ".avi", ".mov", ".m4v", ".mp3", ".ogg", ".m4a", ".flac", ".wav"}

state = {"zathura": None, "book": None, "mpv": None, "video": None}
text_cache = {}


def title_of(path):
    return re.sub(r"[-_]+", " ", path.stem).strip().title()


def library():
    books = sorted(p for p in BOOKS.glob("*.pdf") if p.is_file())
    videos = sorted(p for p in VIDEOS.iterdir() if p.suffix.lower() in VIDEO_EXT) if VIDEOS.is_dir() else []
    return {"books": [{"id": p.name, "title": title_of(p)} for p in books],
            "videos": [{"id": p.name, "title": title_of(p)} for p in videos]}


def in_folder(folder, name):
    """The file `name` directly inside `folder`, or None (no paths, no ..)."""
    if not isinstance(name, str) or "/" in name or name.startswith("."):
        return None
    p = folder / name
    return p if p.is_file() else None


# ---------------------------------------------------------------- Zathura

def zathura_running():
    z = state["zathura"]
    return z is not None and z.poll() is None


def bus_name():
    return f"org.pwmt.zathura.PID-{state['zathura'].pid}"


def busctl(*args):
    r = subprocess.run(["busctl", "--user", *args], capture_output=True, text=True, timeout=10)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "busctl failed")
    return r.stdout.strip()


def zprop(name):
    out = busctl("get-property", bus_name(), "/org/pwmt/zathura", "org.pwmt.zathura", name)
    return int(out.split()[1])  # "u 3"


def page_text(path, n):
    """Words on page n (1-based); OCR if the page has no text layer."""
    key = (str(path), n)
    if key in text_cache:
        return text_cache[key]
    import pymupdf
    doc = pymupdf.open(path)
    if not 1 <= n <= doc.page_count:
        return ""
    page = doc[n - 1]
    text = page.get_text()
    if not text.strip():
        pix = page.get_pixmap(dpi=200, colorspace=pymupdf.csGRAY)
        try:
            text = subprocess.run([TESSERACT, "stdin", "stdout", "-l", "eng"], input=pix.tobytes("png"),
                                  capture_output=True, timeout=120).stdout.decode(errors="replace")
        except (OSError, subprocess.TimeoutExpired):
            text = ""
    text = re.sub(r"\s+", " ", text).strip()
    text_cache[key] = text
    return text


def book_state():
    if not zathura_running() or not state["book"]:
        return None
    try:
        page, pages = zprop("pagenumber") + 1, zprop("numberofpages")
    except Exception:
        return None
    p = state["book"]
    return {"id": p.name, "title": title_of(p), "page": page, "pages": pages}


def close_book():
    z = state["zathura"]
    if z is not None and z.poll() is None:
        z.terminate()
        try:
            z.wait(5)
        except subprocess.TimeoutExpired:
            z.kill()
    state["zathura"] = state["book"] = None


def open_book(name, page=1):
    path = in_folder(BOOKS, name)
    if not path or path.suffix.lower() != ".pdf":
        raise LookupError(f"no book {name!r}")
    stop_video()
    close_book()
    state["zathura"] = subprocess.Popen([ZATHURA, "--mode=presentation", str(path)],
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    state["book"] = path
    for _ in range(100):  # wait for its D-Bus name
        try:
            zprop("numberofpages")
            break
        except Exception:
            time.sleep(0.1)
    else:
        raise RuntimeError("Zathura didn't start")
    return goto(page=page)


def goto(page=None, delta=None):
    if not zathura_running():
        raise LookupError("no book is open")
    cur, total = zprop("pagenumber") + 1, zprop("numberofpages")
    target = cur + int(delta) if delta is not None else int(page)
    target = max(1, min(total, target))
    busctl("call", bus_name(), "/org/pwmt/zathura", "org.pwmt.zathura", "GotoPage", "u", str(target - 1))
    return {**book_state(), "page": target, "text": page_text(state["book"], target)}


# -------------------------------------------------------------------- mpv

def mpv_running():
    m = state["mpv"]
    return m is not None and m.poll() is None


def mpv_cmd(*command):
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(3)
        s.connect(str(MPV_SOCKET))
        s.sendall(json.dumps({"command": list(command)}).encode() + b"\n")
        return s.recv(4096)


def play_video(name):
    path = in_folder(VIDEOS, name)
    if not path or path.suffix.lower() not in VIDEO_EXT:
        raise LookupError(f"no video {name!r}")
    close_book()
    stop_video()
    state["mpv"] = subprocess.Popen(
        [MPV, "--fs", "--no-terminal", "--keep-open=no", "--force-window=yes",
         f"--input-ipc-server={MPV_SOCKET}", "--", str(path)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    state["video"] = path
    return {"id": path.name, "title": title_of(path)}


def stop_video():
    m = state["mpv"]
    if m is not None and m.poll() is None:
        m.terminate()
        try:
            m.wait(5)
        except subprocess.TimeoutExpired:
            m.kill()
    state["mpv"] = state["video"] = None


def video_state():
    if not mpv_running():
        return None
    p = state["video"]
    return {"id": p.name, "title": title_of(p)}


# ----------------------------------------------------------------- Sketch

# Sketch's crayon box (modules/kid-desktop/sketchbook/sketchbook.py), named
# the way she'd say them, plus the paper.
CRAYONS = {
    "black": (0x1e, 0x1a, 0x22), "red": (0xe8, 0x31, 0x2f), "orange": (0xff, 0x8a, 0x1f),
    "yellow": (0xff, 0xd4, 0x00), "green": (0x2f, 0xb1, 0x4a), "blue": (0x2f, 0x7d, 0xe1),
    "purple": (0x9b, 0x4f, 0xd1), "pink": (0xff, 0x6f, 0xb5),
}
PAPER = (0xff, 0xff, 0xff)
NEAR = 60 ** 2  # squared RGB distance: closer than this counts as that crayon
MAX_WIDTH = 1440  # pixels across in the copy sent to llama


def sketch_pages():
    if not SKETCHBOOK.is_dir():
        return []
    pages = [p for p in SKETCHBOOK.glob("page-*.png") if p.is_file()]
    return sorted(pages, key=lambda p: p.name)  # names are page-<date>_<time>.png


def shown_page():
    """The page she pressed show and tell on, if that was recent."""
    try:
        mark = json.loads((SKETCHBOOK / ".show-and-tell").read_text())
        if time.time() - float(mark["at"]) < SHOW_FOR_S:
            return in_folder(SKETCHBOOK, mark["page"])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def colours(pix):
    """[(crayon, share of the ink)], biggest first, and the share of the page inked.

    Edge pixels blended with the paper are close to no crayon and are left out."""
    counts = {name: 0 for name in CRAYONS}
    paper = 0
    total = pix.width * pix.height
    for px, n in pix.color_count(colors=True).items():
        rgb = tuple(px[:3])
        best, dist = None, None
        for name, c in list(CRAYONS.items()) + [("paper", PAPER)]:
            d = sum((a - b) ** 2 for a, b in zip(rgb, c))
            if dist is None or d < dist:
                best, dist = name, d
        if dist > NEAR:
            continue
        if best == "paper":
            paper += n
        else:
            counts[best] += n
    ink = sum(counts.values())
    found = sorted(((k, v / ink) for k, v in counts.items() if ink and v / ink >= 0.02),
                   key=lambda kv: -kv[1])
    return [{"name": k, "share": round(v, 3)} for k, v in found], \
        round(1 - paper / total, 3) if total else 0.0


def sketch(name=None):
    if name:
        path = in_folder(SKETCHBOOK, name)
        if not path or not path.name.startswith("page-") or path.suffix != ".png":
            raise LookupError(f"no Sketch page {name!r}")
        marked = False
    else:
        path = shown_page()
        marked = path is not None
        if path is None:
            pages = sketch_pages()
            if not pages:
                raise LookupError("Sketch has no pages yet")
            path = pages[-1]
    import pymupdf
    pix = pymupdf.Pixmap(str(path))
    if pix.alpha:
        pix = pymupdf.Pixmap(pix, 0)  # drop alpha
    if pix.n != 3:
        pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
    halvings = 0
    while (pix.width >> halvings) > MAX_WIDTH:
        halvings += 1
    if halvings:
        pix.shrink(halvings)
    found, ink = colours(pix)
    names = [p.name for p in sketch_pages()]
    return {
        "id": path.name,
        "time": path.stat().st_mtime,
        "marked": marked,  # she pressed show and tell on it
        "number": names.index(path.name) + 1 if path.name in names else None,
        "pages": len(names),
        "width": pix.width,
        "height": pix.height,
        "colours": found,
        "ink": ink,
        "jpeg": base64.b64encode(pix.tobytes("jpg", jpg_quality=82)).decode(),
    }


# ------------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print(f"{self.address_string()} {fmt % args}", flush=True)

    def reply(self, code, data):
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def authorised(self):
        if self.headers.get("Authorization", "") == f"Bearer {TOKEN}":
            return True
        self.reply(401, {"error": "unauthorised"})
        return False

    def do_GET(self):
        if not self.authorised():
            return
        url = urlsplit(self.path)
        if url.path == "/library":
            return self.reply(200, library())
        if url.path == "/status":
            return self.reply(200, {"book": book_state(), "video": video_state()})
        try:
            if url.path == "/sketch":
                name = (parse_qs(url.query).get("id") or [None])[0]
                return self.reply(200, sketch(name))
            if url.path == "/sketch/pages":
                return self.reply(200, {"pages": [{"id": p.name, "time": p.stat().st_mtime}
                                                  for p in sketch_pages()]})
        except LookupError as e:
            return self.reply(404, {"error": str(e)})
        except Exception as e:  # noqa: BLE001 - report, keep serving
            return self.reply(500, {"error": str(e)})
        self.reply(404, {"error": "not found"})

    def do_POST(self):
        if not self.authorised():
            return
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}") if n else {}
            p = self.path
            if p == "/book/open":
                out = open_book(body.get("id"), int(body.get("page", 1)))
            elif p == "/book/goto":
                out = goto(page=body.get("page"), delta=body.get("delta"))
            elif p == "/book/text":
                if not state["book"]:
                    raise LookupError("no book is open")
                lo, hi = int(body.get("from", 1)), int(body.get("to", 1))
                out = {"pages": [page_text(state["book"], i) for i in range(lo, min(hi, lo + 60) + 1)]}
            elif p == "/book/close":
                close_book()
                out = {}
            elif p == "/video/play":
                out = play_video(body.get("id"))
            elif p in ("/video/pause", "/video/resume"):
                if not mpv_running():
                    raise LookupError("no video is playing")
                mpv_cmd("set_property", "pause", p.endswith("pause"))
                out = {}
            elif p == "/video/stop":
                stop_video()
                out = {}
            else:
                return self.reply(404, {"error": "not found"})
            self.reply(200, out)
        except LookupError as e:
            self.reply(404, {"error": str(e)})
        except Exception as e:  # noqa: BLE001 - report, keep serving
            self.reply(500, {"error": str(e)})


def main():
    port = int(os.environ.get("KID_REMOTE_PORT", "7655"))
    print(f"kid-remote on :{port}, library {LIBRARY}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
