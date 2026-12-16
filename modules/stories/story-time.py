"""
title: Story Time
description: Reads a prepared picture book aloud, page by page, and talks with her about it.
"""

# An Open WebUI "pipe": it shows up as its own model (settings.stories.name).
# It is installed into Open WebUI's database by sync-stories.py; edit this
# file in the repo, not in the admin panel.
#
# Books are prepared and approved beforehand with the `storybook` command and
# read from STORYBOOK_LIBRARY/<name>/book.json. Pictures are served by
# Tailscale at STORYBOOK_URL/<name>/pNN.webp on the tutor's own address.
#
# Where she is in a book is read back from the chat itself (the picture link
# in the last page shown), so nothing is stored outside the chat.
#   "read Peter Rabbit"    starts that book
#   "next", "yes", "more"  next page;  "back"  page before;  "again"  same page
#   "which stories?"       lists the books
#   anything else          the tutor answers about the story (local LLM)

import json
import os
import re
from pathlib import Path

import httpx

LIBRARY = Path(os.environ.get("STORYBOOK_LIBRARY", "/var/lib/storybook/public"))
URL = os.environ.get("STORYBOOK_URL", "/stories").rstrip("/")
ALLOWED = json.loads(os.environ.get("STORYBOOK_BOOKS", "[]"))
LLM_URL = os.environ.get("OPENAI_API_BASE_URL", "http://127.0.0.1:8080/v1").rstrip("/")
LLM_MODEL = os.environ.get("STORYBOOK_LLM_MODEL", "")
PROMPT_FILE = os.environ.get("TUTOR_PROMPT_FILE", "")
PRESET = json.loads(os.environ.get("TUTOR_PRESET", "{}"))

# Optional: kid-remote on her laptop (modules/kid-remote) for PDFs in Zathura
# and videos in mpv. Empty URL = off.
LAPTOP_URL = os.environ.get("STORYBOOK_LAPTOP_URL", "").rstrip("/")
LAPTOP_TOKEN = os.environ.get("STORYBOOK_LAPTOP_TOKEN", "")
LAPTOP_MARK = "[](#on-laptop)"  # invisible, and silent when read aloud

PAGE_LINK = re.compile(re.escape(URL) + r"/([a-z0-9-]+)/p(\d+)\.webp")
STOPWORDS = {"the", "tale", "of", "a", "an", "story", "mr", "mrs", "miss", "and", "or", "book"}

NEXT = re.compile(r"\b(next|more|keep (going|reading)|carry on|go on|continue|turn( the)? page|"
                  r"what happens|yes|yeah|yep|yup|ok|okay|sure|and then|please)\b")
BACK = re.compile(r"\b(back|before|previous|last page)\b")
AGAIN = re.compile(r"\b(again|repeat|one more time|say that)\b")
FROM_START = re.compile(r"\b(start (again|over)|from the (start|beginning)|beginning)\b")
LIST = re.compile(r"\b(stor(y|ies)|books?)\b")
READ = re.compile(r"\b(read|start|tell|hear|listen|play)\b")
WATCH = re.compile(r"\b(watch|video|videos|movie|film|cartoon|show|play|listen|song|music)\b")
PAUSE = re.compile(r"\b(pause|wait|hold on)\b")
RESUME = re.compile(r"\b(resume|unpause|keep (playing|watching)|play again|carry on)\b")
STOP = re.compile(r"\b(stop|finish(ed)?|enough|bye|goodbye|good night)\b")

CUES = ["Shall we turn the page?", "Ready for the next page?", "What do you think happens next?"]


def books():
    out = {}
    for name in ALLOWED:
        try:
            out[name] = json.loads((LIBRARY / name / "book.json").read_text())
        except (OSError, ValueError):
            continue  # not prepared and approved yet
    return out


def words(s):
    return re.findall(r"[a-z]+", s.lower())


def text_of(message):
    c = message.get("content", "")
    if isinstance(c, list):
        c = " ".join(p.get("text", "") for p in c if isinstance(p, dict))
    return c or ""


def where(messages, library):
    """(book name, page number) of the last page shown in this chat."""
    for m in reversed(messages):
        if m.get("role") != "assistant":
            continue
        found = PAGE_LINK.findall(text_of(m))
        if found:
            name, n = found[-1]
            if name in library:
                return name, int(n)
    return None, 0


def last_shown_was_laptop(messages):
    for m in reversed(messages):
        if m.get("role") == "assistant":
            return LAPTOP_MARK in text_of(m)
    return False


def last_shown_was_page(messages):
    for m in reversed(messages):
        if m.get("role") == "assistant":
            return bool(PAGE_LINK.search(text_of(m)))
    return False


def match_book(said, library):
    said_words = set(words(said))
    best, score = None, 0
    for name, b in library.items():
        key = {w for w in words(b.get("title", "")) + name.split("-") if w not in STOPWORDS}
        s = len(key & said_words)
        if s > score:
            best, score = name, s
    return best


def best_match(said, titles):
    """(id, score) of the title sharing the most words with what she said."""
    said_words = set(words(said))
    best, score = None, 0
    for key, title in titles.items():
        k = {w for w in words(title) if w not in STOPWORDS}
        n = len(k & said_words)
        if n > score:
            best, score = key, n
    return best, score


def last_mode(messages):
    """'laptop' if the last page shown was in Zathura, 'chat' if in the chat."""
    for m in reversed(messages):
        if m.get("role") != "assistant":
            continue
        t = text_of(m)
        if LAPTOP_MARK in t:
            return "laptop"
        if PAGE_LINK.search(t):
            return "chat"
    return None


class Laptop:
    """Calls kid-remote on her laptop; every failure just means 'no laptop'."""

    def __init__(self):
        self.client = httpx.AsyncClient(base_url=LAPTOP_URL, timeout=httpx.Timeout(20, connect=3),
                                        headers={"Authorization": f"Bearer {LAPTOP_TOKEN}"})

    async def get(self, path):
        r = await self.client.get(path)
        r.raise_for_status()
        return r.json()

    async def post(self, path, **body):
        r = await self.client.post(path, json=body)
        r.raise_for_status()
        return r.json()

    async def close(self):
        await self.client.aclose()


def spoken_list(titles):
    if len(titles) == 1:
        return titles[0]
    return ", ".join(titles[:-1]) + " and " + titles[-1]


def show_page(name, b, n):
    pages = b["pages"]
    text = pages[n - 1]
    out = f"![]({URL}/{name}/p{n:02d}.webp)\n\n"
    if n == 1:
        by = f", by {b['author']}" if b.get("author") else ""
        out += f"{b['title']}{by}.\n\n"
    if text.strip() != "-":  # "-" = a picture-only page
        out += text
    if n < len(pages):
        out += f"\n\n{CUES[n % len(CUES)]}"
    return out


# ------------------------------------------------------- paced reading practice
# "Let's practise reading": one short line at a time, shown big and read
# slowly ("Once... upon... a... time..."), then she reads it back into the
# microphone. Her words (from Whisper) are compared with the line: she gets
# praise, or help with the words she missed (big words in spoken chunks), and
# a second go. State is an invisible marker in the message, like the pages.

PRACTICE = re.compile(r"\b(practi[cs]e|read with me|let me read|my turn|i('ll| will| want to| can) read|"
                      r"help me read|teach me (to|how to) read|learn to read)\b")
PRACTICE_STOP = re.compile(r"\b(stop practi[cs]ing|you read|read (it )?to me|no more practi[cs]e)\b")
SKIP = re.compile(r"\b(skip|next one|too hard|help)\b")
PRACTICE_CHOOSE = "[](#practice-choose)"
PRACTICE_MARK = re.compile(r"\[\]\(#practice:([a-z0-9-]+):(\d+):(\d+):(\d+)\)")
DIGRAPHS = ("ch", "sh", "th", "ph", "wh", "ck", "ng", "qu", "gh", "wr", "kn")
VOWELS = set("aeiouy")
PRAISE = ["Brilliant reading!", "Wow, you read that all by yourself!", "Super reading!",
          "Yes! That's exactly right!", "You're a great reader!"]
MAX_LINE_WORDS = 8


ABBREV = re.compile(r"\b(Mr|Mrs|Ms|Dr|St|Mt)\.$")


def split_sentences(text):
    pieces = re.split(r"(?:(?<=[.!?])|(?<=[.!?][\"'”’]))\s+", text.strip())
    out = []
    for p in pieces:
        if out and ABBREV.search(out[-1]):  # "Mr." doesn't end a sentence
            out[-1] += " " + p
        else:
            out.append(p)
    return out


def practice_lines(text):
    """A page split into short lines a beginner can read in one go: whole
    sentences when short, else comma-separated parts packed up to
    MAX_LINE_WORDS words."""
    if text.strip() == "-":
        return []
    text = re.sub(r"\s*--\s*", ", ", text)  # "were--Flopsy"
    text = re.sub(r"\b([A-Z]{2,})\b", lambda m: m.group(1).capitalize(), text)  # "ONCE upon"
    out = []
    for sent in split_sentences(text):
        if len(sent.split()) <= MAX_LINE_WORDS:
            out.append(sent)
            continue
        cur = []
        for part in re.split(r"(?<=[,;:])\s+", sent):
            pw = part.split()
            if len(cur) > 2 and len(cur) + len(pw) > MAX_LINE_WORDS:
                out.append(" ".join(cur))
                cur = []
            cur += pw
            while len(cur) > MAX_LINE_WORDS + 2:  # one very long part
                out.append(" ".join(cur[:MAX_LINE_WORDS - 1]))
                cur = cur[MAX_LINE_WORDS - 1:]
        if cur:
            out.append(" ".join(cur))
    return [l for l in out if words(l)]


def slow(line):
    """Read aloud word by word: the TTS speaks each 'word...' as its own piece."""
    ws = [re.sub(r"[^\w'’-]", "", w).strip("'’-") for w in line.split()]
    return "... ".join(w for w in ws if w) + "..."


def word_chunks(word):
    """'garden' -> ['gar', 'den']: spoken chunks for sounding a big word out."""
    w = re.sub(r"[^a-z]", "", word.lower())
    units, i = [], 0
    while i < len(w):
        if w[i:i + 2] in DIGRAPHS:
            units.append(w[i:i + 2])
            i += 2
        else:
            units.append(w[i])
            i += 1
    isv = [u[0] in VOWELS and u != "qu" for u in units]
    if units and units[0] == "y":
        isv[0] = False
    parts, cur, j = [], "", 0
    while j < len(units):
        cur += units[j]
        if isv[j] and j + 1 < len(units) and not isv[j + 1]:
            k = j + 1
            while k < len(units) and not isv[k]:
                k += 1
            if k < len(units):
                if k - (j + 1) == 1 and len(cur) > 1:
                    parts.append(cur)
                    cur = ""
                elif k - (j + 1) >= 2:
                    cur += units[j + 1]
                    parts.append(cur)
                    cur = ""
                    j += 1
        j += 1
    if cur:
        if parts and not any(c in VOWELS for c in cur):
            parts[-1] += cur
        else:
            parts.append(cur)
    if len(parts) > 1 and parts[-1] in ("e", "es", "ed"):
        parts[-2] += parts.pop()
    return parts


def missed_words(target, heard):
    """Words of `target` that aren't in what she read (lenient: Whisper and
    a five-year-old's voice don't always agree)."""
    import difflib
    t = [w for w in words(target)]
    said_as = {"missus": "mrs", "misses": "mrs", "mister": "mr", "doctor": "dr"}
    h = [said_as.get(w, w) for w in words(heard)]
    sm = difflib.SequenceMatcher(a=t, b=h, autojunk=False)
    ok = set()
    for a, b, n in sm.get_matching_blocks():
        ok.update(range(a, a + n))
    for i, w in enumerate(t):
        if i not in ok and any(difflib.SequenceMatcher(a=w, b=x).ratio() >= 0.75 for x in h):
            ok.add(i)
    return [t[i] for i in range(len(t)) if i not in ok]


def practice_state(messages):
    for m in reversed(messages):
        if m.get("role") != "assistant":
            continue
        found = PRACTICE_MARK.findall(text_of(m))
        if not found:
            return None
        name, page, idx, tries = found[-1]
        return name, int(page), int(idx), int(tries)
    return None


def show_line(name, b, page, idx, tries=0, before=""):
    """The line to read, big, read aloud slowly, then her turn. Moves on to
    the next page with a line in it when this page has run out."""
    pages = b["pages"]
    while page <= len(pages):
        lines = practice_lines(pages[page - 1])
        if idx < len(lines):
            line = lines[idx]
            out = f"[](#practice:{name}:{page}:{idx}:{tries})\n\n"
            if before:
                out += before + "\n\n"
            if idx == 0 and tries == 0:
                out += f"![]({URL}/{name}/p{page:02d}.webp)\n\n"
            out += f"## {slow(line)}\n\nNow you read it to me!"
            return out
        page, idx = page + 1, 0
    return (f"{before} You read the whole of {b['title']}! I'm so proud of you. "
            "Shall we read another story?").strip()


class Pipe:
    async def pipe(self, body, __user__=None, __task__=None):
        if __task__:
            # Chat titles and other background tasks: no LLM needed.
            if __task__ == "title_generation":
                return json.dumps({"title": "Story time"})
            return ""

        messages = body.get("messages", [])
        said = text_of(messages[-1]).strip().lower() if messages else ""
        library = books()
        user_name = (__user__ or {}).get("name", "")

        answer = self.practice(said, messages, library)
        if answer is not None:
            return answer

        if LAPTOP_URL:
            laptop = Laptop()
            try:
                answer = await self.on_laptop(laptop, said, messages, library, user_name)
            except httpx.HTTPError:
                answer = None  # laptop off or asleep: carry on with chat books
            finally:
                await laptop.close()
            if answer is not None:
                return answer

        if not library:
            return ("There are no stories ready yet. Ask Dad to make one for you, "
                    "and then we can read it together!")

        current, page = where(messages[:-1], library)
        asked = match_book(said, library)
        n_words = len(words(said))

        finished = bool(current) and page >= len(library[current]["pages"])

        # Start a book: its title, said with "read"/"tell" or on its own.
        if asked and (READ.search(said) or LIST.search(said) or n_words <= 5) and (
                asked != current or finished or FROM_START.search(said) or READ.search(said)):
            return show_page(asked, library[asked], 1)

        if current:
            b = library[current]
            last = len(b["pages"])
            if FROM_START.search(said):
                return show_page(current, b, 1)
            if AGAIN.search(said):
                return show_page(current, b, page)
            if BACK.search(said):
                return show_page(current, b, max(1, page - 1))
            if STOP.search(said) and n_words <= 4:
                return (f"Okay! We stopped on page {page} of {b['title']}. "
                        "Say next any time and we'll carry on.")
            # After the last page she is answering the tutor's questions about
            # the story, so "yes, I liked it" is talk, not "next page".
            just_ended = finished and last_shown_was_page(messages[:-1])
            if NEXT.search(said) and n_words <= 6 and not just_ended:
                if page < last:
                    return self.page_then_end(current, b, page + 1, user_name)
                if len(library) == 1:  # "Shall I read it?" "Yes!"
                    return show_page(current, b, 1)
                return self.list_books(library, "That was the end of the story! ")

        if LIST.search(said) or not current:
            return self.list_books(library)

        # Anything else is a question or a thought about the story.
        return self.talk(current, library[current], page, messages, user_name)

    def practice(self, said, messages, library):
        """Paced reading practice, or None when this isn't about it."""
        st = practice_state(messages[:-1])
        if st and st[0] not in library:
            st = None
        if st is None:
            choosing = any(m.get("role") == "assistant" and PRACTICE_CHOOSE in text_of(m)
                           for m in messages[-2:-1])
            if not PRACTICE.search(said) and not (choosing and match_book(said, library)):
                return None
            name, page = match_book(said, library), 1
            if not name:  # the book she's reading, from the page she's on
                name, page = where(messages[:-1], library)
                page = max(page, 1)
            if not name and len(library) == 1:
                name = next(iter(library))
            if not name:
                if not library:
                    return None
                titles = spoken_list([b["title"] for b in library.values()])
                return f"{PRACTICE_CHOOSE}\n\nYes, let's practise reading! Which story shall we use? I have {titles}."
            return show_line(name, library[name], page, 0, before=(
                "Let's read together! I'll read a line slowly first, then it's your turn."))

        name, page, idx, tries = st
        b = library[name]
        lines = practice_lines(b["pages"][page - 1])
        line = lines[idx] if idx < len(lines) else ""
        if PRACTICE_STOP.search(said) or STOP.search(said) and len(words(said)) <= 4:
            return (show_page(name, b, page) if page <= len(b["pages"]) else
                    "Okay! Great practising today.")
        if AGAIN.search(said) and len(words(said)) <= 4:
            return show_line(name, b, page, idx, tries)
        if SKIP.search(said) and len(words(said)) <= 4:
            return show_line(name, b, page, idx + 1, before=f"That one says: {line}")

        missed = missed_words(line, said)
        n = len(words(line))
        if len(missed) <= max(0, n // 6):  # (nearly) all of it
            praise = PRAISE[(page + idx) % len(PRAISE)]
            return show_line(name, b, page, idx + 1, before=praise)
        if tries >= 1:  # second go: read it together and move on
            return show_line(name, b, page, idx + 1, before=(
                f"Good try! Let's say it together: {line} Well done for trying. Here's the next one."))
        help_ = []
        for w in missed[:2]:
            parts = word_chunks(w)
            if len(parts) > 1:
                help_.append(f"This word is {w}. Let's sound it out: {'... '.join(parts)}... {w}!")
            else:
                help_.append(f"This word is {w}. Say it with me: {w}!")
        return show_line(name, b, page, idx, tries + 1,
                         before="Good try! " + " ".join(help_) + " Now have another go at the whole line.")

    async def on_laptop(self, laptop, said, messages, library, user_name):
        """Answer if this is about the laptop's books or videos, else None."""
        lib = await laptop.get("/library")
        status = await laptop.get("/status")
        n_words = len(words(said))
        videos = {v["id"]: v["title"] for v in lib.get("videos", [])}
        pdfs = {b["id"]: b["title"] for b in lib.get("books", [])}

        # Videos: "watch the dinosaur video", "pause", "keep playing", "stop".
        if status.get("video") and n_words <= 4:
            if PAUSE.search(said):
                await laptop.post("/video/pause")
                return "Paused! Say keep playing when you're ready."
            if RESUME.search(said):
                await laptop.post("/video/resume")
                return "Here we go again!"
            if STOP.search(said):
                await laptop.post("/video/stop")
                return "All done! What shall we do next?"
        vid, vscore = best_match(said, videos)
        if vid and WATCH.search(said):
            v = await laptop.post("/video/play", id=vid)
            return f"Here's {v['title']}! Say pause or stop any time."

        # Books in Zathura: "read the gruffalo".
        chat_name = match_book(said, library)
        chat_score = best_match(said, {chat_name: library[chat_name]["title"]})[1] if chat_name else 0
        pdf, pscore = best_match(said, pdfs)
        if pdf and pscore > chat_score and (READ.search(said) or LIST.search(said) or n_words <= 5):
            st = await laptop.post("/book/open", id=pdf, page=1)
            return self.laptop_page(st, first=True)

        if chat_name and chat_score and (READ.search(said) or n_words <= 5):
            if status.get("book"):
                await laptop.post("/book/close")
            return None  # one of the prepared books: read in the chat

        book = status.get("book")
        if not book or last_mode(messages[:-1]) != "laptop":
            if LIST.search(said) or WATCH.search(said):
                return self.list_books(library, pdfs=list(pdfs.values()), videos=list(videos.values()))
            return None
        page, last = book["page"], book["pages"]
        if FROM_START.search(said):
            return self.laptop_page(await laptop.post("/book/goto", page=1), first=True)
        if AGAIN.search(said):
            return self.laptop_page(await laptop.post("/book/goto", page=page))
        if BACK.search(said):
            return self.laptop_page(await laptop.post("/book/goto", delta=-1))
        if STOP.search(said) and n_words <= 4:
            await laptop.post("/book/close")
            return f"Okay, I closed {book['title']}. What shall we do next?"
        just_ended = page >= last and last_shown_was_laptop(messages[:-1])
        if NEXT.search(said) and n_words <= 6 and not just_ended:
            if page < last:
                st = await laptop.post("/book/goto", delta=1)
                out = self.laptop_page(st)
                if st["page"] < last:
                    return out
                texts = (await laptop.post("/book/text", **{"from": 1, "to": last}))["pages"]
                return self.ending(out, {"title": book["title"], "pages": [t or "-" for t in texts]},
                                   user_name)
            return f"That was the end of {book['title']}! Shall we read another one?"
        # A question about the book: the words of the pages so far.
        texts = (await laptop.post("/book/text", **{"from": 1, "to": page}))["pages"]
        b = {"title": book["title"], "pages": [t or "-" for t in texts]}
        return self.talk(None, b, page, messages, user_name)

    def laptop_page(self, st, first=False):
        out = LAPTOP_MARK + "\n\n"
        if first:
            out += f"{st['title']}.\n\n"
        out += st.get("text") or "Look at the picture on this page!"
        if st["page"] < st["pages"]:
            out += f"\n\n{CUES[st['page'] % len(CUES)]}"
        return out

    def ending(self, page_text, b, user_name):
        async def gen():
            said_end = re.search(r"the end\W*$", page_text.strip(), re.I)
            yield page_text + ("\n\n" if said_end else "\n\nThe end.\n\n")
            async for chunk in self.llm(
                    self.system(b, len(b["pages"]), user_name),
                    [{"role": "user", "content":
                      "We just finished the story. In two short sentences, say one thing you "
                      "liked about it. Then ask me three short questions about the story: "
                      "one about a character, one about how someone felt, and one about "
                      "what I would have done."}]):
                yield chunk
        return gen()

    def list_books(self, library, before="", pdfs=(), videos=()):
        titles = [b["title"] for b in library.values()] + list(pdfs)
        out = before
        if titles:
            out += (f"I have one story for you: {titles[0]}. Shall I read it?" if len(titles) == 1
                    else f"I have these stories: {spoken_list(titles)}. Which one would you like?")
        if videos:
            out += f" And you can watch {spoken_list(list(videos))}."
        return out.strip() or "There's nothing ready yet. Ask Dad to add some stories!"

    def page_then_end(self, name, b, n, user_name):
        page = show_page(name, b, n)
        if n < len(b["pages"]):
            return page

        return self.ending(page, b, user_name)

    def talk(self, name, b, page, messages, user_name):
        history = []
        for m in messages[-8:]:
            if m.get("role") in ("user", "assistant"):
                t = PAGE_LINK.sub("", re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text_of(m)))
                t = t.replace(LAPTOP_MARK, "").strip()
                if t:
                    history.append({"role": m["role"], "content": t})

        async def gen():
            async for chunk in self.llm(self.system(b, page, user_name), history):
                yield chunk
        return gen()

    def system(self, b, page, user_name):
        base = ""
        if PROMPT_FILE and Path(PROMPT_FILE).exists():
            base = Path(PROMPT_FILE).read_text().replace("{{USER_NAME}}", user_name or "your friend")
        read = "\n\n".join(p for p in b["pages"][:page] if p.strip() != "-")
        return f"""{base}

STORY TIME
You are reading the picture book "{b['title']}" aloud with her, a page at a time. These are
the pages read so far (page {page} of {len(b['pages'])}):

<pages>
{read}
</pages>

Talk about this story only, using what happens in the pages read so far. Don't tell her
what happens later in the book. If something in the story might worry her, explain it
gently and remind her it is a make-believe story. During story time, do NOT end with
"What shall we find out next?" and three questions. Instead, answer in 2 to 4 short
sentences and end with: "Shall we turn the page?" (or, after the last page, ask what
she liked best)."""

    async def llm(self, system, history):
        key = os.environ.get("OPENAI_API_KEY", "")
        params = PRESET.get("params", {})
        payload = {
            "model": LLM_MODEL,
            "stream": True,
            "messages": [{"role": "system", "content": system}] + history,
            "temperature": params.get("temperature", 0.3),
            **(params.get("custom_params") or {}),
        }
        headers = {"Authorization": f"Bearer {key}"} if key and key != "none" else {}
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(300, connect=10)) as client:
                async with client.stream("POST", f"{LLM_URL}/chat/completions",
                                         json=payload, headers=headers) as r:
                    if r.status_code != 200:
                        yield "Oh dear, my thinking is having a rest. Let's keep reading instead!"
                        return
                    async for line in r.aiter_lines():
                        if not line.startswith("data: ") or line == "data: [DONE]":
                            continue
                        try:
                            delta = json.loads(line[6:])["choices"][0].get("delta", {})
                        except (ValueError, KeyError, IndexError):
                            continue
                        if delta.get("content"):  # reasoning_content is skipped
                            yield delta["content"]
        except httpx.HTTPError:
            yield "Oh dear, my thinking is having a rest. Let's keep reading instead!"
