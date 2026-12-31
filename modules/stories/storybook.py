"""storybook: prepare picture books for the tutor's Story Time.

Each book goes through these steps, all run by you (the parent) on this box:

  add      download the text from Project Gutenberg, clean it up and split it
           into short pages (pages.txt, which you can edit)
  plan     the local LLM reads the book, fixes how each character looks, and
           describes one calm picture per page. It also marks pages that
           might frighten or upset a young child, for you to check.
  paint    paints a picture per page (local FLUX.2 [klein] or a cloud API)
  review   shows every page with its picture on your tailnet
  approve  publishes the book: only then does she see it in Story Time

Only books listed in settings.nix (stories.books) can be prepared.
Settings come from the JSON file in $STORYBOOK_CONFIG (built by Nix).
"""

import argparse
import base64
import hashlib
import io
import json
import os
import random
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

CFG = json.loads(Path(os.environ["STORYBOOK_CONFIG"]).read_text())
STATE = Path(CFG["stateDir"])
BOOKS = STATE / "books"
PUBLIC = STATE / "public"
PAGE_BREAK = "----"


def say(msg):
    print(msg, flush=True)


def die(msg):
    print(f"storybook: {msg}", file=sys.stderr)
    sys.exit(1)


def text_hash(s):
    return hashlib.sha1(s.encode()).hexdigest()[:12]


def book_dir(name):
    if name not in CFG["books"]:
        die(f"'{name}' is not in settings.nix stories.books. Listed: {', '.join(sorted(CFG['books']))}")
    return BOOKS / name


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except FileNotFoundError:
        return default


def write_json(path, data):
    tmp = Path(str(path) + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    tmp.replace(path)


def http_json(url, payload=None, headers=None, timeout=600):
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")[:500]
        raise RuntimeError(f"{url}: HTTP {e.code}: {body}") from None


# ------------------------------------------------------------------ pages

def save_pages(name, pages):
    header = (
        f"# {name}: one page per block, blocks separated by a line with only {PAGE_BREAK}\n"
        "# Edit freely: cut a scary sentence, merge or split pages. Lines starting with # are ignored.\n"
        "# Then run `storybook plan` and `storybook paint` again; only changed pages are redone.\n"
    )
    body = f"\n{PAGE_BREAK}\n".join(pages)
    (book_dir(name) / "pages.txt").write_text(header + "\n" + body + "\n")


def pages_from_file(name):
    raw = (book_dir(name) / "pages.txt").read_text()
    raw = "\n".join(l for l in raw.splitlines() if not l.startswith("#"))
    pages = [re.sub(r"\s+", " ", p).strip() for p in raw.split(f"\n{PAGE_BREAK}\n")]
    return [p for p in pages if p]


def clean_gutenberg(raw):
    """The story text without Project Gutenberg's header, footer and notes."""
    info = {}
    for key in ("Title", "Author"):
        m = re.search(rf"^{key}:\s*(.+)$", raw, re.M)
        if m:
            info[key.lower()] = m.group(1).strip()
    start = re.search(r"\*\*\* ?START OF (THE|THIS) PROJECT GUTENBERG EBOOK[^*]*\*\*\*", raw)
    end = re.search(r"\*\*\* ?END OF (THE|THIS) PROJECT GUTENBERG EBOOK", raw)
    text = raw[start.end() if start else 0:end.start() if end else len(raw)]
    text = re.sub(r"\[Illustration[^\]]*\]", "", text, flags=re.S)
    text = re.sub(r"_([^_]+)_", r"\1", text)  # _italics_
    text = text.replace("\r", "")
    return text, info


def to_paragraphs(text, start=None, end=None):
    lines = text.splitlines()
    if start:
        idx = next((i for i, l in enumerate(lines) if start in l), None)
        if idx is None:
            die(f"start marker not found: {start!r}")
        lines = lines[idx:]
    if end:
        idx = next((i for i, l in enumerate(lines) if end in l), None)
        if idx is None:
            die(f"end marker not found: {end!r}")
        lines = lines[:idx]
    paras = [re.sub(r"\s+", " ", p).strip() for p in "\n".join(lines).split("\n\n")]
    paras = [p for p in paras if p]

    def is_front_matter(p):
        words = p.split()
        return (
            len(words) < 8
            or p.upper() == p
            or re.search(r"copyright|gutenberg|transcriber|produced by|frederick warne|all rights", p, re.I)
        )

    if not start:  # skip title page, copyright lines etc.
        while paras and is_front_matter(paras[0]):
            paras.pop(0)
    out = []
    for p in paras:
        if re.fullmatch(r"THE END\.?", p, re.I):
            break
        if re.search(r"transcriber'?s note", p, re.I):
            continue
        out.append(p)
    return out


def paginate(paras, target):
    units = []
    for p in paras:
        if len(p.split()) > target * 1.5:
            for piece in re.split(r"(?:(?<=[.!?])|(?<=[.!?][\"'”’]))\s+(?=[A-Z\"'“‘])", p):
                if units and re.search(r"\b(Mr|Mrs|Ms|Dr|St|Mt)\.$", units[-1]):
                    units[-1] += " " + piece  # "Mr." doesn't end a sentence
                else:
                    units.append(piece)
        else:
            units.append(p)
    pages, cur = [], []

    def words(xs):
        return sum(len(x.split()) for x in xs)

    for u in units:
        if cur and words(cur) + len(u.split()) > target and words(cur) >= target * 0.5:
            pages.append(" ".join(cur))
            cur = []
        cur.append(u)
    if cur:
        if pages and words(cur) < target * 0.3:
            pages[-1] += " " + " ".join(cur)
        else:
            pages.append(" ".join(cur))
    return pages


def cmd_add(a):
    d = book_dir(a.name)
    if (d / "pages.txt").exists() and not a.force:
        die(f"'{a.name}' is already added. Edit it with `storybook edit {a.name}`, or add --force to download it again (your edits are lost).")
    b = CFG["books"][a.name]
    if "pdf" in b:
        return add_pdf(a.name, b)
    gid = b["gutenberg"]
    url = f"https://www.gutenberg.org/cache/epub/{gid}/pg{gid}.txt"
    say(f"Downloading {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "storybook (personal use)"})
    with urllib.request.urlopen(req, timeout=120) as r:
        raw = r.read().decode("utf-8", errors="replace")
    text, info = clean_gutenberg(raw)
    paras = to_paragraphs(text, b.get("start"), b.get("end"))
    pages = paginate(paras, CFG["wordsPerPage"])
    d.mkdir(parents=True, exist_ok=True)
    (d / "source.txt").write_text(raw)
    write_json(d / "info.json", {"name": a.name, "gutenberg": gid,
                                 "title": info.get("title", a.name.replace("-", " ").title()),
                                 "author": info.get("author", "")})
    save_pages(a.name, pages)
    say(f"{len(pages)} pages, {sum(len(p.split()) for p in pages)} words: {d / 'pages.txt'}")
    say(f"Check the first and last pages (title pages or notes can slip in): storybook edit {a.name}")


# ------------------------------------------------------------------- PDFs

SILENT = "-"  # a page block with only this: show the page, read nothing


def pdf_mode(name):
    b = CFG["books"][name]
    return "pdf" in b and b.get("pictures", "pdf") == "pdf"


def parse_range(spec, n):
    """'3-30' or '1,3,5-9' (1-based) -> 0-based page indexes."""
    if not spec:
        return list(range(n))
    out = []
    for part in str(spec).split(","):
        lo, _, hi = part.strip().partition("-")
        out += range(int(lo) - 1, min(int(hi or lo), n))
    return [i for i in out if 0 <= i < n]


def ocr(page):
    """Text of a scanned page, with tesseract (empty if it finds none)."""
    import pymupdf
    pix = page.get_pixmap(dpi=200, colorspace=pymupdf.csGRAY)
    try:
        r = subprocess.run([CFG["tesseract"], "stdin", "stdout", "-l", "eng"],
                           input=pix.tobytes("png"), capture_output=True, timeout=120)
        return r.stdout.decode(errors="replace")
    except (OSError, subprocess.TimeoutExpired):
        return ""


def add_pdf(name, b):
    import pymupdf
    src = Path(b["pdf"])
    if not src.exists():
        die(f"{src} doesn't exist (stories.books.{name}.pdf)")
    d = book_dir(name)
    d.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open(src)
    meta = doc.metadata or {}
    idx = parse_range(b.get("pages"), doc.page_count)
    info = {"name": name, "pdf": str(src),
            "title": b.get("title") or meta.get("title") or name.replace("-", " ").title(),
            "author": b.get("author") or meta.get("author") or ""}
    if pdf_mode(name):
        # Picture book: one story page per PDF page, the page itself is the picture.
        pages, ocred = [], 0
        for i in idx:
            text = re.sub(r"\s+", " ", doc[i].get_text()).strip()
            if not text:
                text = re.sub(r"\s+", " ", ocr(doc[i])).strip()
                ocred += bool(text)
            pages.append(text or SILENT)
        info["pdfPages"] = [i + 1 for i in idx]
        write_json(d / "info.json", info)
        save_pages(name, pages)
        silent = sum(p == SILENT for p in pages)
        say(f"{len(pages)} pages from {src.name}" + (f", {ocred} read by OCR" if ocred else "")
            + (f", {silent} with no words (shown, not read aloud)" if silent else "") + ".")
        say(f"In this book each block is one PDF page: fix the words but keep the number of blocks "
            f"(a block with just {SILENT} is shown without reading). storybook edit {name}")
    else:
        # Text ebook: split into short pages and paint them, like a Gutenberg book.
        text = "\n\n".join(doc[i].get_text() for i in idx)
        paras = [re.sub(r"\s+", " ", p).strip() for p in re.split(r"\n\s*\n", text)]
        pages = paginate([p for p in paras if p], CFG["wordsPerPage"])
        write_json(d / "info.json", info)
        save_pages(name, pages)
        say(f"{len(pages)} pages, {sum(len(p.split()) for p in pages)} words: {d / 'pages.txt'}")


def render_pdf_pages(name):
    import pymupdf
    d = book_dir(name)
    info = read_json(d / "info.json", {})
    pages = pages_from_file(name)
    nums = info.get("pdfPages", [])
    if len(nums) != len(pages):
        die(f"pages.txt has {len(pages)} blocks but the PDF part has {len(nums)} pages: "
            f"keep one block per PDF page, or `storybook add --force {name}`")
    doc = pymupdf.open(info["pdf"])
    pics = d / "pictures"
    pics.mkdir(exist_ok=True)
    w, h = (int(x) for x in CFG["images"]["size"].split("x"))
    for k, num in enumerate(nums):
        page = doc[num - 1]
        zoom = min(w / page.rect.width, h / page.rect.height) * 1.5  # sharp on a Retina screen
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom))
        save_picture(pix.tobytes("png"), pics / f"p{k + 1:02d}.webp")
        write_json(pics / f"p{k + 1:02d}.json", {"pdfPage": num})
    say(f"Rendered {len(nums)} PDF pages. Next: storybook review {name}")
    write_review(name)


def cmd_edit(a):
    path = book_dir(a.name) / "pages.txt"
    if not path.exists():
        die(f"add it first: storybook add {a.name}")
    subprocess.call([os.environ.get("EDITOR", "vim"), str(path)])
    say(f"{len(pages_from_file(a.name))} pages. Next: storybook plan {a.name}")


# ------------------------------------------------------------------- plan

def llm_key():
    kf = CFG.get("llmKeyFile")
    if not kf or not Path(kf).exists():
        return None
    for line in Path(kf).read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            return line.strip()
    return None


def llm_json(system, user):
    key = llm_key()
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    payload = {
        "model": CFG["llmModel"],
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "temperature": 0.4,
        "response_format": {"type": "json_object"},
        "chat_template_kwargs": {"enable_thinking": False},
    }
    try:
        r = http_json(f"{CFG['llmUrl']}/chat/completions", payload, headers, timeout=600)
    except urllib.error.URLError as e:
        die(f"The LLM at {CFG['llmUrl']} isn't answering ({e}). Is it running? systemctl status basalt llama-server")
    content = r["choices"][0]["message"]["content"]
    content = re.sub(r"^```(json)?|```$", "", content.strip()).strip()
    return json.loads(content)


PLANNER = """You plan the pictures for a picture book that a parent will read aloud to a 5-year-old.
Answer with JSON only."""

CAST_TASK = """Here is the story:

<story>
{story}
</story>

List the characters who appear in it (at most 8) and give each a fixed look, so that an
illustrator draws them the same on every page: kind of animal or person, size, colours,
clothes. Keep every look friendly and gentle. Also describe the main place in one sentence.

JSON: {{"characters": [{{"name": "...", "look": "..."}}], "setting": "..."}}"""

PAGE_TASK = """Characters:
{cast}
Main place: {setting}

Previous page: {prev}

THIS PAGE: {text}

1. Describe ONE picture for THIS PAGE, in one or two sentences: who is in it, what they are
   doing, and where. Draw a calm, friendly moment. Never show violence, weapons, injuries,
   blood, death, traps closing, crying in fear, threatening animals or anything spooky. If the
   page is frightening, pick a safe, calm moment from it instead (for example the character
   safe at home, or the place without the danger).
2. Decide if a parent should check this page before a 5-year-old hears it: "check" if the
   TEXT has anything frightening, violent, about death, very sad, or with dated or unkind
   words about people; otherwise "ok". Give a short reason when "check".

JSON: {{"scene": "...", "characters": ["names of the characters in the picture"], "flag": "ok" or "check", "why": "..."}}"""


def cmd_plan(a):
    d = book_dir(a.name)
    pages = pages_from_file(a.name)
    plan = read_json(d / "plan.json", {}) or {}
    story_hash = text_hash("\n".join(pages))
    if pdf_mode(a.name):  # the PDF's own pictures: only the text checks are needed
        plan.setdefault("characters", [])
        plan.setdefault("setting", "")
    elif a.all or "characters" not in plan or plan.get("storyHash") != story_hash and a.cast:
        say("Reading the whole story for its characters...")
        story = "\n\n".join(pages)
        if len(story.split()) > 12000:
            story = " ".join(story.split()[:12000])
        cast = llm_json(PLANNER, CAST_TASK.format(story=story))
        plan["characters"] = cast.get("characters", [])
        plan["setting"] = cast.get("setting", "")
        plan["storyHash"] = story_hash
        for c in plan["characters"]:
            say(f"  {c.get('name')}: {c.get('look')}")
    cast_txt = "\n".join(f"- {c['name']}: {c['look']}" for c in plan["characters"]) or "(see the page)"
    old = {p["hash"]: p for p in plan.get("pages", [])}
    new_pages = []
    for i, text in enumerate(pages):
        h = text_hash(text)
        if h in old and not a.all:
            new_pages.append(old[h])
            continue
        if text == SILENT:
            new_pages.append({"hash": h, "scene": "", "characters": [], "flag": "ok", "why": ""})
            continue
        say(f"Page {i + 1}/{len(pages)}...")
        r = llm_json(PLANNER, PAGE_TASK.format(
            cast=cast_txt, setting=plan.get("setting", ""),
            prev=pages[i - 1] if i else "(this is the first page)", text=text))
        new_pages.append({
            "hash": h,
            "scene": str(r.get("scene", "")).strip(),
            "characters": [str(c) for c in r.get("characters", [])],
            "flag": "check" if r.get("flag") == "check" else "ok",
            "why": str(r.get("why", "")).strip(),
        })
    plan["pages"] = new_pages
    write_json(d / "plan.json", plan)
    flagged = [i + 1 for i, p in enumerate(new_pages) if p["flag"] == "check"]
    say(f"Planned {len(pages)} pages." + (f" Pages to check: {flagged}" if flagged else ""))
    say(f"Next: storybook paint {a.name}")


# ------------------------------------------------------------------ paint

def prompt_for(plan, page):
    looks = {c["name"].lower(): c["look"] for c in plan.get("characters", [])}
    who = [f"{n}: {looks[n.lower()]}" for n in page.get("characters", []) if n.lower() in looks]
    parts = [CFG["images"]["style"], f"Scene: {page['scene']}"]
    if who:
        parts.append("Characters: " + "; ".join(who) + ".")
    if plan.get("setting"):
        parts.append(f"Place: {plan['setting']}")
    return " ".join(parts)


def seed_for(name, i):
    return int(hashlib.sha1(f"{name}/{i}".encode()).hexdigest()[:7], 16)


def save_picture(raw, path):
    from PIL import Image
    img = Image.open(io.BytesIO(raw)).convert("RGB")
    img.save(path, "WEBP", quality=85, method=4)


class LocalPainter:
    """stable-diffusion.cpp's sd-server with FLUX.2 [klein] 4B, while the LLM engine is stopped."""

    def __init__(self, logfile):
        self.loc = CFG["images"]["local"]
        self.port = 1235
        self.logfile = logfile
        self.proc = None
        self.stopped = []  # engines to start again afterwards

    def weights(self):
        mdir = Path(CFG["imageModelDir"])
        mdir.mkdir(parents=True, exist_ok=True)
        paths = {}
        for key, (repo, file) in CFG["imageWeights"].items():
            p = mdir / file
            if not p.exists():
                say(f"Downloading {repo} {file} (first time only)...")
                subprocess.run([CFG["hf"], "download", repo, file, "--local-dir", str(mdir)], check=True)
            paths[key] = p
        return paths

    def __enter__(self):
        w = self.weights()
        # Whichever engine is up (never both, but a stop of one is harmless).
        for unit in ("basalt", "llama-server"):
            if subprocess.run(["systemctl", "is-active", "--quiet", unit]).returncode == 0:
                say(f"Stopping {unit} to free the GPU (the tutor is off until painting ends)...")
                subprocess.run(["systemctl", "stop", unit], check=True)
                self.stopped.append(unit)
        env = dict(os.environ, CUDA_DEVICE_ORDER="PCI_BUS_ID", CUDA_VISIBLE_DEVICES=str(self.loc["gpu"]))
        args = [CFG["sdServer"],
                "--listen-ip", "127.0.0.1", "--listen-port", str(self.port),
                "--diffusion-model", str(w["diffusion"]), "--vae", str(w["vae"]), "--llm", str(w["llm"]),
                "--cfg-scale", "1.0",
                "--offload-to-cpu"]
        say("Starting the painter (stable-diffusion.cpp)...")
        self.log = open(self.logfile, "w")
        self.proc = subprocess.Popen(args, env=env, stdout=self.log, stderr=subprocess.STDOUT)
        for _ in range(300):
            if self.proc.poll() is not None:
                self.__exit__(None, None, None)
                die(f"sd-server exited; see {self.logfile}")
            try:
                http_json(f"http://127.0.0.1:{self.port}/v1/models", timeout=5)
                return self
            except Exception:
                time.sleep(1)
        self.__exit__(None, None, None)
        die(f"sd-server didn't start; see {self.logfile}")

    def paint(self, prompt, seed):
        extra = {"seed": seed, "sample_params": {"sample_method": "euler", "sample_steps": self.loc["steps"],
                                                 "guidance": {"txt_cfg": 1.0}}}
        r = http_json(f"http://127.0.0.1:{self.port}/v1/images/generations", {
            "prompt": f"{prompt}<sd_cpp_extra_args>{json.dumps(extra)}</sd_cpp_extra_args>",
            "n": 1, "size": CFG["images"]["size"], "output_format": "png",
        }, timeout=900)
        return base64.b64decode(r["data"][0]["b64_json"])

    def __exit__(self, *exc):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(30)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        for unit in self.stopped:
            say(f"Starting {unit} again...")
            subprocess.run(["systemctl", "start", "--no-block", unit])
        self.stopped = []


class CloudPainter:
    def __init__(self):
        c = CFG["images"]["cloud"]
        if c["model"] in ("", "CHANGE-ME"):
            die("set stories.images.cloud.model in settings.nix")
        kf = Path(c["keyFile"])
        if not kf.exists():
            die(f"no API key: sudo install -m 600 /dev/stdin {kf}  (paste the key, then Ctrl-D)")
        self.key = kf.read_text().strip()
        self.c = c

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def paint(self, prompt, seed):
        r = http_json(f"{self.c['baseUrl'].rstrip('/')}/images/generations", {
            "model": self.c["model"], "prompt": prompt, "n": 1, "size": CFG["images"]["size"],
        }, {"Authorization": f"Bearer {self.key}"}, timeout=600)
        item = r["data"][0]
        if item.get("b64_json"):
            return base64.b64decode(item["b64_json"])
        with urllib.request.urlopen(item["url"], timeout=120) as resp:
            return resp.read()


def cmd_paint(a, only=None, new_seed=False):
    d = book_dir(a.name)
    if pdf_mode(a.name):
        return render_pdf_pages(a.name)
    pages = pages_from_file(a.name)
    plan = read_json(d / "plan.json")
    if not plan or [p["hash"] for p in plan.get("pages", [])] != [text_hash(t) for t in pages]:
        die(f"the plan is missing or out of date: storybook plan {a.name}")
    pics = d / "pictures"
    pics.mkdir(exist_ok=True)
    todo = []
    for i, page in enumerate(plan["pages"]):
        n = i + 1
        if only and n not in only:
            continue
        prompt = prompt_for(plan, page)
        meta = read_json(pics / f"p{n:02d}.json", {}) or {}
        if not only and (pics / f"p{n:02d}.webp").exists() and meta.get("prompt") == prompt:
            continue
        seed = random.randrange(1 << 31) if new_seed else meta.get("seed", seed_for(a.name, n))
        todo.append((n, prompt, seed))
    if not todo:
        say("Every page already has a picture. Redo one with: storybook redo NAME PAGE")
        return
    backend = CFG["images"]["backend"]
    painter = LocalPainter(d / "sd-server.log") if backend == "local" else CloudPainter()
    t0 = time.time()
    with painter:
        for k, (n, prompt, seed) in enumerate(todo):
            t = time.time()
            raw = painter.paint(prompt, seed)
            save_picture(raw, pics / f"p{n:02d}.webp")
            write_json(pics / f"p{n:02d}.json", {"prompt": prompt, "seed": seed, "backend": backend})
            say(f"Page {n}: {time.time() - t:.1f} s ({k + 1}/{len(todo)})")
    say(f"Painted {len(todo)} pictures in {time.time() - t0:.0f} s. Next: storybook review {a.name}")
    write_review(a.name)


def cmd_redo(a):
    d = book_dir(a.name)
    if pdf_mode(a.name):
        die("this book uses the PDF's own pages as pictures; there's nothing to repaint")
    plan = read_json(d / "plan.json")
    if not plan:
        die(f"plan it first: storybook plan {a.name}")
    if a.scene:
        if not 1 <= a.page <= len(plan["pages"]):
            die(f"page {a.page} doesn't exist")
        p = plan["pages"][a.page - 1]
        p["scene"] = a.scene
        if a.characters is not None:
            p["characters"] = [c.strip() for c in a.characters.split(",") if c.strip()]
        write_json(d / "plan.json", plan)
    cmd_paint(a, only={a.page}, new_seed=not a.scene)


# ----------------------------------------------------------------- review

def write_review(name):
    import html
    d = book_dir(name)
    pages = pages_from_file(name)
    plan = read_json(d / "plan.json", {}) or {}
    info = read_json(d / "info.json", {}) or {}
    pdf = pdf_mode(name)
    rows = []
    for i, text in enumerate(pages):
        n = i + 1
        p = plan.get("pages", [])[i] if i < len(plan.get("pages", [])) else {}
        img = f"pictures/p{n:02d}.webp"
        exists = (d / img).exists()
        flag = p.get("flag") == "check"
        rows.append(f"""
<section class="{'flag' if flag else ''}">
  <div class="pic">{f'<img src="{img}?v={int((d / img).stat().st_mtime)}">' if exists else '<div class="none">no picture yet</div>'}</div>
  <div class="txt">
    <h2>Page {n}</h2>
    <p>{html.escape(text)}</p>
    {f'<p class="why">Check: {html.escape(p.get("why") or "flagged by the planner")}</p>' if flag else ''}
    {'' if pdf else f'<p class="scene">Picture: {html.escape(p.get("scene", ""))}</p>'}
    {'' if pdf else f"""<code>storybook redo {name} {n}</code> new picture &nbsp;·&nbsp;
    <code>storybook redo {name} {n} --scene "..."</code> your own description"""}
  </div>
</section>""")
    cast = "".join(f"<li><b>{html.escape(c['name'])}</b>: {html.escape(c['look'])}</li>"
                   for c in plan.get("characters", []))
    (d / "review.html").write_text(f"""<!doctype html><meta charset="utf-8">
<title>Review: {html.escape(info.get('title', name))}</title>
<style>
body {{ font: 16px/1.5 system-ui, sans-serif; margin: 2rem auto; max-width: 1200px; padding: 0 1rem; }}
section {{ display: flex; gap: 1.5rem; padding: 1rem; border-bottom: 1px solid #ddd; }}
section.flag {{ background: #fff4e0; border-left: 6px solid #f0a020; }}
.pic img {{ width: 480px; border-radius: 8px; }}
.none {{ width: 480px; height: 360px; background: #eee; display: grid; place-items: center; }}
.why {{ color: #a05000; font-weight: bold; }} .scene {{ color: #555; font-style: italic; }}
code {{ background: #f3f3f3; padding: 1px 4px; }}
</style>
<h1>{html.escape(info.get('title', name))}</h1>
<p>{html.escape(info.get('author', ''))} · {len(pages)} pages · not visible to her until you run
<code>storybook approve {name}</code></p>
<h3>Characters</h3><ul>{cast}</ul>
{''.join(rows)}
""")


def cmd_review(a):
    d = book_dir(a.name)
    write_review(a.name)
    say(f"On this box: firefox {d / 'review.html'}")
    try:
        st = json.loads(subprocess.run(["tailscale", "status", "--json"], capture_output=True, text=True).stdout)
        host = st["Self"]["DNSName"].rstrip(".")
    except Exception:
        say("(Tailscale isn't up, so only the local file works.)")
        return
    port = CFG["reviewPort"]
    say(f"From your own devices: https://{host}:{port}/review.html  (tailnet only; Ctrl-C to stop sharing)")
    try:
        subprocess.run(["tailscale", "serve", f"--https={port}", str(d)])
    except KeyboardInterrupt:
        pass


def cmd_approve(a):
    d = book_dir(a.name)
    pages = pages_from_file(a.name)
    plan = read_json(d / "plan.json")
    if not plan or [p["hash"] for p in plan["pages"]] != [text_hash(t) for t in pages]:
        die(f"the plan (and its checks of the text) is out of date: storybook plan {a.name}"
            + ("" if pdf_mode(a.name) else f" && storybook paint {a.name}"))
    if pdf_mode(a.name) and len(pages) != len(info_pages(a.name)):
        die(f"pages.txt no longer has one block per PDF page: storybook paint {a.name}")
    missing = [i + 1 for i in range(len(pages)) if not (d / "pictures" / f"p{i + 1:02d}.webp").exists()]
    if missing:
        die(f"pages without a picture: {missing}. Run: storybook paint {a.name}")
    info = read_json(d / "info.json", {})
    out = PUBLIC / a.name
    tmp = PUBLIC / f".{a.name}.new"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    for i in range(len(pages)):
        shutil.copy(d / "pictures" / f"p{i + 1:02d}.webp", tmp / f"p{i + 1:02d}.webp")
    write_json(tmp / "book.json", {"name": a.name, "title": info.get("title", a.name),
                                   "author": info.get("author", ""), "pages": pages})
    for p in [tmp, *tmp.iterdir()]:
        os.chmod(p, 0o755 if p.is_dir() else 0o644)
    shutil.rmtree(out, ignore_errors=True)
    tmp.rename(out)
    say(f"Published '{info.get('title', a.name)}' ({len(pages)} pages). It's in Story Time now.")


def info_pages(name):
    return (read_json(book_dir(name) / "info.json", {}) or {}).get("pdfPages", [])


def cmd_unpublish(a):
    book_dir(a.name)
    shutil.rmtree(PUBLIC / a.name, ignore_errors=True)
    say(f"'{a.name}' is no longer in Story Time.")


def cmd_list(a):
    for name in sorted(CFG["books"]):
        d = BOOKS / name
        if (PUBLIC / name / "book.json").exists():
            state = "published"
        elif (d / "pictures").exists():
            state = "painted, not approved"
        elif (d / "plan.json").exists():
            state = "planned"
        elif (d / "pages.txt").exists():
            state = "added"
        else:
            state = "-"
        say(f"{name:22} {state}")


def cmd_make(a):
    if not (book_dir(a.name) / "pages.txt").exists():
        a.force = False
        cmd_add(a)
    a.all = False
    a.cast = True
    cmd_plan(a)
    cmd_paint(a)
    say(f"Look through it: storybook review {a.name}   then: storybook approve {a.name}")


def main():
    ap = argparse.ArgumentParser(prog="storybook", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="books in settings.nix and how far each is")
    p = sub.add_parser("make", help="add + plan + paint in one go")
    p.add_argument("name")
    p = sub.add_parser("add", help="download and split into pages")
    p.add_argument("name")
    p.add_argument("--force", action="store_true", help="download again, losing your edits")
    p = sub.add_parser("edit", help="edit the pages in $EDITOR")
    p.add_argument("name")
    p = sub.add_parser("plan", help="characters and a picture description per page (needs the LLM running)")
    p.add_argument("name")
    p.add_argument("--all", action="store_true", help="redo every page, not just changed ones")
    p.add_argument("--cast", action="store_true", help="also re-read the characters if the text changed")
    p = sub.add_parser("paint", help="paint the pages that need a picture")
    p.add_argument("name")
    p = sub.add_parser("redo", help="paint one page again")
    p.add_argument("name")
    p.add_argument("page", type=int)
    p.add_argument("--scene", help="your own description of the picture")
    p.add_argument("--characters", help="with --scene: comma-separated character names in it")
    p = sub.add_parser("review", help="look through every page and picture")
    p.add_argument("name")
    p = sub.add_parser("approve", help="publish to Story Time")
    p.add_argument("name")
    p = sub.add_parser("unpublish", help="take out of Story Time")
    p.add_argument("name")
    a = ap.parse_args()
    BOOKS.mkdir(parents=True, exist_ok=True)
    PUBLIC.mkdir(parents=True, exist_ok=True)
    {"list": cmd_list, "make": cmd_make, "add": cmd_add, "edit": cmd_edit, "plan": cmd_plan,
     "paint": cmd_paint, "redo": cmd_redo, "review": cmd_review, "approve": cmd_approve,
     "unpublish": cmd_unpublish}[a.cmd](a)


if __name__ == "__main__":
    main()
