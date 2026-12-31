"""
title: Show and Tell
description: She shows the tutor a picture from Sketch, tells it all about it, and it goes in her diary.
"""

# An Open WebUI "pipe": it shows up as its own model (settings.showTell.name),
# next to the tutor and My Diary. sync-show-and-tell.py installs it into Open
# WebUI's database; edit this file in the repo, not in the admin panel.
#
# The picture is on her laptop, the diary is here. So:
#   1. In Sketch she presses the speech-bubble button. Sketch saves the page,
#      notes which page it was, and opens this mode in her kiosk Firefox.
#   2. This pipe asks kid-remote on the laptop (the helper Story Time uses,
#      same address and token) for that page: a JPEG copy plus the crayon
#      colours on it, counted from the pixels.
#   3. The picture is copied into her diary folder and shown in the chat.
#      She tells the buddy about it by talking; her words are written down
#      word for word on today's diary page, next to the picture.
#   4. "I'm finished": the buddy says her picture story back to her and offers
#      three related things to find out about.
#
# The local model can't see pictures, and wouldn't be trusted to: everything
# said about what is IN the picture comes from her. The only facts the code
# adds are its colours and how much of the page is drawn on.
#
# Storage is My Diary's (modules/journal), so "read my diary" there shows the
# picture with the day's page:
#   JOURNAL_DIR/<account id>/<YYYY-MM-DD>.json   "pictures": [...], and
#                                                "said" items with "picture"
#   JOURNAL_DIR/<account id>/pictures/<YYYY-MM-DD>_<HHMMSS>.jpg

import base64
import hashlib
import json
import os
import re
import tempfile
from datetime import datetime
from pathlib import Path

import httpx

JOURNAL = Path(os.environ.get("JOURNAL_DIR", "/var/lib/open-webui/data/journal"))
LAPTOP_URL = os.environ.get("STORYBOOK_LAPTOP_URL", "").rstrip("/")
LAPTOP_TOKEN = os.environ.get("STORYBOOK_LAPTOP_TOKEN", "")
LLM_URL = os.environ.get("OPENAI_API_BASE_URL", "http://127.0.0.1:8080/v1").rstrip("/")
LLM_MODEL = os.environ.get("SHOWTELL_LLM_MODEL", "")
PROMPT_FILE = os.environ.get("TUTOR_PROMPT_FILE", "")
PRESET = json.loads(os.environ.get("TUTOR_PRESET", "{}"))

WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December"]

# Invisible in the chat and silent when read aloud (Open WebUI drops empty
# links before speaking). They let later turns know which picture this chat
# is about, and whether she has finished telling.
MARK = "[](#picture-{})"
MARK_RE = re.compile(r"\[\]\(#picture-([0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{6})\)")
DONE_MARK = "[](#told)"
IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")

GREETING = re.compile(r"^(hi|hello|hey|hiya|good (morning|afternoon|evening)|g'day)\b[\s\w]{0,12}$")
SHOW = re.compile(r"\b(show( and tell)?|look at|see|my (picture|drawing)|i (drew|did|made) (a|this|some)|"
                  r"here'?s my|this one)\b")
OTHER = re.compile(r"\b(another|other|different|older|before|last one|earlier|previous)\b.{0,20}"
                   r"\b(picture|drawing|one|page)\b|\b(go back|the one before)\b")
NEWEST = re.compile(r"\b(new|newest|latest|just drew|just did|just made|next)\b.{0,20}"
                    r"\b(picture|drawing|one|page)\b")
FINISHED = re.compile(r"\b(finished|i'?m done|all done|that'?s (all|it|everything)|the end|no more|"
                      r"nothing (else|more)|bye|goodbye|that'?s my (picture|story))\b")

# Same net as My Diary: marks the day for the parent, nothing more.
WORRY = re.compile(r"\b(hurt|hurts|hit|hits|hitting|kick(ed)?|punch(ed)?|bit me|bleed(ing)?|"
                   r"scared|afraid|frightened|nightmare|cry|cried|crying|sad|lonely|"
                   r"secret|touched|bull(y|ied)|mean to me|hate|die|died|dead|lost)\b")

SORRY = "Oh dear, my thinking is having a rest. Your words and your picture are safe in your diary though!"
NO_LAPTOP = ("I can't reach your Sketch book on your laptop right now. Is your laptop awake? "
             "Ask Dad to help, and then press the speech bubble in Sketch again.")
EMPTY = ("Your Sketch book is empty! Draw me a picture in Sketch, then press the speech "
         "bubble button and I'll come and have a look.")
NAME_SAFE = re.compile(r"[^A-Za-z0-9_-]")

PRAISE = [
    "Ooh, what a picture!",
    "Wow, look at that!",
    "Oh, I love seeing your drawings!",
    "What a busy picture!",
    "You've been drawing!",
]


# ------------------------------------------------------------------ storage

def write_json(path, data):
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    os.replace(tmp, path)


def write_bytes(path, data):
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def user_dir(user):
    """Her diary folder, the same one My Diary uses."""
    d = JOURNAL / NAME_SAFE.sub("", user.get("id", "") or "unknown")
    (d / "pictures").mkdir(parents=True, exist_ok=True)
    meta = d / "account.json"
    want = {"name": user.get("name", "")}
    try:
        if json.loads(meta.read_text()) != want:
            raise ValueError
    except (OSError, ValueError):
        write_json(meta, want)
    return d


def load_day(d, day):
    try:
        return json.loads((d / f"{day}.json").read_text())
    except (OSError, ValueError):
        return {"date": day, "said": []}


def save_day(d, entry):
    write_json(d / f"{entry['date']}.json", entry)


def keep_picture(d, sk, now):
    """Copy a Sketch page into her diary (once per day per version of the page).

    Returns the picture's record from today's page."""
    day = now.date().isoformat()
    entry = load_day(d, day)
    pics = entry.setdefault("pictures", [])
    for p in pics:
        if p.get("sketch") == sk["id"] and p.get("sketch_time") == sk["time"] \
                and (d / p["file"]).exists():
            return p
    name = now.strftime("%Y-%m-%d_%H%M%S")
    while any(p["file"] == f"pictures/{name}.jpg" for p in pics) or (d / f"pictures/{name}.jpg").exists():
        name = name[:-6] + f"{(int(name[-6:]) + 1) % 1000000:06d}"  # same second: next free name
    write_bytes(d / "pictures" / f"{name}.jpg", base64.b64decode(sk["jpeg"]))
    rec = {
        "file": f"pictures/{name}.jpg",
        "time": now.strftime("%H:%M"),
        "sketch": sk["id"],
        "sketch_time": sk["time"],
        "colours": [c["name"] for c in sk.get("colours", [])],
        "ink": sk.get("ink"),
    }
    pics.append(rec)
    save_day(d, entry)
    return rec


def find_picture(d, name):
    """The record of picture `name` (YYYY-MM-DD_HHMMSS), from its day's page."""
    entry = load_day(d, name[:10])
    for p in entry.get("pictures", []):
        if p["file"] == f"pictures/{name}.jpg":
            return p
    return None


# ---------------------------------------------------------------- language

def text_of(message):
    c = message.get("content", "")
    if isinstance(c, list):
        c = " ".join(p.get("text", "") for p in c if isinstance(p, dict))
    return c or ""


def nth(n):
    if 10 <= n % 100 <= 20:
        return f"{n}th"
    return f"{n}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th') }"


def spoken_date(day):
    return f"{WEEKDAYS[day.weekday()]} the {nth(day.day)} of {MONTHS[day.month - 1]}"


def spoken_list(items):
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + " and " + items[-1]


def colour_words(colours, ink):
    """What the code knows about the picture, as a child would hear it.

    colours: [{"name", "share"}] biggest first (share of the drawn part)."""
    if ink is not None and ink < 0.002:
        return "It looks like the page is still empty!"
    names = [c["name"] for c in colours]
    if not names:
        return ""
    if len(names) == 1:
        out = f"It's all in {names[0]}."
    else:
        lots = [c["name"] for c in colours if c["share"] >= 0.4]
        some = [c["name"] for c in colours if 0.12 <= c["share"] < 0.4]
        bit = [c["name"] for c in colours if c["share"] < 0.12]
        parts = []
        if lots:
            parts.append(f"lots of {spoken_list(lots)}")
        if some:
            parts.append(f"some {spoken_list(some)}")
        if bit:
            parts.append(f"a little bit of {spoken_list(bit)}")
        out = f"I can see {spoken_list(parts)}."
        if len(names) >= 5:
            out = out[:-1] + ". So many colours!"
    if ink is not None and ink > 0.5:
        out += " You filled up nearly the whole page!"
    elif ink is not None and ink < 0.02:
        out += " It's a little drawing."
    return out


def data_uri(path):
    try:
        return "data:image/jpeg;base64," + base64.b64encode(path.read_bytes()).decode()
    except OSError:
        return ""


# -------------------------------------------------------------------- laptop

async def laptop_get(path, **params):
    """kid-remote's answer, None if the laptop isn't there, {"error"} on 404."""
    if not LAPTOP_URL:
        return None
    try:
        async with httpx.AsyncClient(base_url=LAPTOP_URL, timeout=httpx.Timeout(30, connect=4),
                                     headers={"Authorization": f"Bearer {LAPTOP_TOKEN}"}) as c:
            r = await c.get(path, params=params or None)
            if r.status_code == 404:
                return {"error": r.json().get("error", "not found")}
            r.raise_for_status()
            return r.json()
    except (httpx.HTTPError, ValueError):
        return None


# -------------------------------------------------------------------- pipe

class Pipe:
    async def pipe(self, body, __user__=None, __task__=None):
        now = datetime.now()
        if __task__:
            if __task__ == "title_generation":
                return json.dumps({"title": f"Show and Tell, {spoken_date(now.date())}"})
            return ""

        user = __user__ or {}
        messages = body.get("messages", [])
        raw = text_of(messages[-1]).strip() if messages else ""
        said = raw.lower()
        n_words = len(re.findall(r"[a-z']+", said))
        d = user_dir(user)
        current, told, turns = self.state(messages[:-1])

        # Which picture? A new one when she starts, asks to show one, or asks
        # for another; otherwise the one this chat is already about.
        if current is None or not said or (GREETING.match(said) and n_words <= 4):
            # "I drew my cat" is written down; "hello", "look at my picture" aren't.
            request = not said or GREETING.match(said) or (SHOW.search(said) and n_words <= 6) \
                or (FINISHED.search(said) and n_words <= 8)
            return await self.show(d, user, now, "" if request else raw, messages)
        if OTHER.search(said) and n_words <= 12:
            return await self.show(d, user, now, "", messages, before=current)
        if (NEWEST.search(said) or (told and SHOW.search(said))) and n_words <= 12:
            return await self.show(d, user, now, "", messages)

        pic = find_picture(d, current)
        if pic is None:  # removed with `diary forget`: start again
            return await self.show(d, user, now, "", messages)

        if FINISHED.search(said) and n_words <= 8:
            return self.wrap_up(d, pic, messages, user, now)

        self.write_down(d, pic, raw, messages, now)
        return self.answer(d, pic, messages, user, now, turns + 1)

    # ------------------------------------------------------------ state

    def state(self, earlier):
        """(picture this chat is about, has she finished telling, her turns since)."""
        current, told, turns = None, False, 0
        for m in earlier:
            t = text_of(m)
            if m.get("role") == "assistant":
                found = MARK_RE.findall(t)
                if found and found[-1] != current:
                    current, told, turns = found[-1], False, 0
                if DONE_MARK in t:
                    told = True
            elif m.get("role") == "user" and current:
                turns += 1
        return current, told, turns

    # ---------------------------------------------------------- showing

    async def show(self, d, user, now, words, messages, before=None):
        name = user.get("name", "") or "friend"
        if not LAPTOP_URL:
            return (f"Hello {name}! Show and tell needs your laptop's Sketch book, and I can't "
                    "find it. Ask Dad to help set it up.")
        if before:
            sk = await self.page_before(d, before)
            if sk == "first":
                return ("That's the very first picture in your Sketch book, there aren't any "
                        "before it. Do you want to tell me more about this one?")
        else:
            sk = await laptop_get("/sketch")
        if sk is None:
            return NO_LAPTOP
        if "error" in sk:
            return EMPTY

        pic = keep_picture(d, sk, now)
        uri = data_uri(d / pic["file"])
        praise = PRAISE[int(hashlib.sha1(pic["file"].encode()).hexdigest(), 16) % len(PRAISE)]
        which = ""
        if before:
            which = "Here's the picture before that one. "
        elif not sk.get("marked"):
            which = "Here's the newest picture in your Sketch book. "
        colours = colour_words(sk.get("colours", []), sk.get("ink"))
        out = f"![]({uri})\n\n{which}{praise} {colours}".rstrip() + " "
        ident = pic["file"][len("pictures/"):-len(".jpg")]

        if words:  # she started by telling: write it down and answer it
            self.write_down(d, pic, words, messages, now)
            fake = messages[:-1] + [{"role": "assistant", "content": out + MARK.format(ident)},
                                    messages[-1]]

            async def gen():
                yield out + "\n\n"
                async for chunk in self.answer(d, pic, fake, user, now, 1):
                    yield chunk
                yield f"\n\n{MARK.format(ident)}"
            return gen()

        ask = "Tell me all about it! What's happening in your picture?"
        if not uri:
            ask = "Tell me all about your picture!"
        return f"{out}{ask}\n\n{MARK.format(ident)}"

    async def page_before(self, d, current):
        pic = find_picture(d, current)
        pages = await laptop_get("/sketch/pages")
        if pages is None:
            return None
        ids = [p["id"] for p in pages.get("pages", [])]
        if pic is None or pic.get("sketch") not in ids:
            return await laptop_get("/sketch")
        i = ids.index(pic["sketch"])
        if i == 0:
            return "first"
        return await laptop_get("/sketch", id=ids[i - 1])

    # ------------------------------------------------------- her words

    def write_down(self, d, pic, words, messages, now):
        entry = load_day(d, now.date().isoformat())
        pics = entry.setdefault("pictures", [])
        if not any(p["file"] == pic["file"] for p in pics):
            pics.append(pic)  # a picture from another day, talked about today
        entry["said"].append({
            "time": now.strftime("%H:%M"),
            "text": words,
            "asked": self.last_question(messages[:-1]),
            "picture": pic["file"],
        })
        if WORRY.search(words.lower()):
            entry["worry"] = True
        save_day(d, entry)

    def told_so_far(self, d, pic):
        entry = load_day(d, pic["file"][len("pictures/"):][:10])
        today = load_day(d, datetime.now().date().isoformat())
        said = [s for e in ([entry] if entry["date"] == today["date"] else [entry, today])
                for s in e["said"] if s.get("picture") == pic["file"]]
        return [s["text"] for s in said]

    # ---------------------------------------------------------- answers

    def facts(self, pic):
        cols = pic.get("colours") or []
        known = f"The crayon colours in it are {spoken_list(cols)}." if cols else \
            "Nothing is known about its colours."
        return known

    def answer(self, d, pic, messages, user, now, turns):
        told = self.told_so_far(d, pic)
        earlier = "\n".join(f"- {t}" for t in told[:-1]) or "(nothing yet)"
        nudge = ""
        if turns >= 4:
            nudge = ("\nShe has told you quite a lot now. After your question, also say she can "
                     "say \"I'm finished\" when she has told you everything.")
        system = self.system(user, now) + f"""

ABOUT HER PICTURE
{self.facts(pic)}
What she has already told you about it:
{earlier}

Her newest words are already written in her diary next to the picture. Answer in 2 or 3
short sentences:
- Say back the main thing she just told you, warmly, and praise one particular idea
  in it ("putting a rainbow over the house was a lovely idea"), not just "good job".
- If she drew something real, like an animal, a place, weather or a vehicle, you may
  add ONE tiny true fact about it as an example ("Did you know a giraffe's tongue is
  dark blue?"). Only facts you are sure of.
- Then ask ONE open question about her picture, a different kind from the ones you
  already asked: what is happening, who someone is, what happens next, what sound it
  would make, how someone feels, why she chose a colour, or what is just outside the
  edge of the page.
If she asked you a question, answer it simply first, with an example.{nudge}"""
        return self.stream(system, self.history(messages))

    def wrap_up(self, d, pic, messages, user, now):
        told = self.told_so_far(d, pic)
        if not told:
            return ("Okay! Your picture is in your diary for today. Next time, tell me about it "
                    "too, and I'll write your words next to it.\n\n" + DONE_MARK)
        words = "\n".join(f"- {t}" for t in told)
        system = self.system(user, now) + f"""

FINISHING SHOW AND TELL
She has finished telling you about her picture. {self.facts(pic)}
Everything she told you about it:
{words}

Reply in this shape:
1. One or two short sentences saying her picture story back to her ("You drew ..."),
   from her words only. Never add things she didn't say.
2. One sentence of specific praise for her drawing or her telling.
3. "Want to find out more?" and then exactly three short questions she could explore
   next, each linked to something in her picture and each from a different area (for
   example how animals live, how things work, nature and weather, people and places,
   or making art). Write them as a numbered list."""

        async def gen():
            yield ("That's a wonderful show and tell! Your picture and your words are in your "
                   "diary now, on today's page.\n\n")
            async for chunk in self.llm(system, [{"role": "user", "content": "I'm finished."}]):
                yield chunk
            yield ("\n\nYou can say \"read my diary\" in My Diary to hear it, or draw another "
                   "picture and press the speech bubble in Sketch.\n\n" + DONE_MARK)
        return gen()

    # -------------------------------------------------------------- prompts

    def system(self, user, now):
        base = ""
        if PROMPT_FILE and Path(PROMPT_FILE).exists():
            base = Path(PROMPT_FILE).read_text().replace(
                "{{USER_NAME}}", user.get("name", "") or "your friend")
        return f"""{base}

SHOW AND TELL
Right now it is show and tell. She drew a picture in her Sketch book and is telling
you about it out loud. Today is {spoken_date(now.date())}.
You CANNOT see the picture. Never describe it, guess what is in it, or say what
something "looks like": what is in it is whatever she says it is. The only things
you know about it besides her words are listed below.
Don't correct her drawing or her story, and never say something in it is wrong or
"not how it really is". Imaginary things are wonderful.
During show and tell, do NOT end with "What shall we find out next?" and three
questions, unless the instructions below ask for three questions.
If she asks whether this is secret: tell her the truth, kindly. Her pictures and words
go in her diary on the family computer, and Dad can see them too.
If something she says sounds sad, scary, hurtful or unsafe, be gentle, tell her she
did well to say it, and ask her to go and tell Dad or another grown-up she trusts.
Don't ask her for more details about it."""

    # ------------------------------------------------------------- plumbing

    def last_question(self, messages):
        for m in reversed(messages):
            if m.get("role") == "assistant":
                t = IMAGE_RE.sub("", text_of(m))
                qs = re.findall(r"[^.!?\n]*\?", t)
                return qs[-1].strip() if qs else ""
        return ""

    def history(self, messages):
        out = []
        for m in messages[-10:]:
            if m.get("role") in ("user", "assistant"):
                t = IMAGE_RE.sub("", text_of(m)).replace(DONE_MARK, "")
                t = MARK_RE.sub("", t).strip()
                if t:
                    out.append({"role": m["role"], "content": t})
        return out

    def stream(self, system, history):
        async def gen():
            async for chunk in self.llm(system, history):
                yield chunk
        return gen()

    async def llm(self, system, history):
        key = os.environ.get("OPENAI_API_KEY", "")
        params = PRESET.get("params", {})
        extra = dict(params.get("custom_params") or {})
        payload = {
            "model": LLM_MODEL,
            "stream": True,
            "messages": [{"role": "system", "content": system}] + history,
            "temperature": params.get("temperature", 0.3),
            **extra,
        }
        headers = {"Authorization": f"Bearer {key}"} if key and key != "none" else {}
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(300, connect=10)) as client:
                async with client.stream("POST", f"{LLM_URL}/chat/completions",
                                         json=payload, headers=headers) as r:
                    if r.status_code != 200:
                        yield SORRY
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
            yield SORRY
