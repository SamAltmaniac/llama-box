"""
title: My Diary
description: A diary she talks to: it writes down her day and reads it back to her.
"""

# An Open WebUI "pipe": it shows up as its own model (settings.journal.name),
# next to the tutor. It is installed into Open WebUI's database by
# sync-journal.py; edit this file in the repo, not in the admin panel.
#
# Everything she tells it is written down, word for word (as Whisper heard
# it), under today's date in JOURNAL_DIR/<account id>/<YYYY-MM-DD>.json. When
# she asks to hear a day, the local LLM first turns that day's words into a
# short diary page in her own voice ("Today I went to the park..."), which is
# kept with the day and redone only when she adds more.
#   "hello"                         says today's date and asks about her day
#   "read my diary", "yesterday",   reads that day's page aloud
#     "what did I do on Monday?"
#   "what days are in my diary?"    names the days that have pages
#   another question about it       the LLM answers from her recent pages
#   anything else                   written down, and the buddy answers it
#
# Pictures from Show and Tell (modules/show-and-tell) are kept with the day
# too: "pictures" in the day's file, the JPEGs in <account id>/pictures/, and
# her words about a picture carry its file name. A day's page shows them
# above the words.
#
# A parent reads, and can remove, days with the `diary` command on the box.
# Nothing here is secret from the parent, and the buddy says so if asked.

import base64
import json
import os
import re
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx

JOURNAL = Path(os.environ.get("JOURNAL_DIR", "/var/lib/open-webui/data/journal"))
DAYS_BACK = int(os.environ.get("JOURNAL_DAYS_BACK", "31"))
LLM_URL = os.environ.get("OPENAI_API_BASE_URL", "http://127.0.0.1:8080/v1").rstrip("/")
LLM_MODEL = os.environ.get("JOURNAL_LLM_MODEL", "")
PROMPT_FILE = os.environ.get("TUTOR_PROMPT_FILE", "")
PRESET = json.loads(os.environ.get("TUTOR_PRESET", "{}"))

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December"]

GREETING = re.compile(r"^(hi|hello|hey|hiya|good (morning|afternoon|evening)|g'day)\b[\s\w]{0,12}$")
DIARY = re.compile(r"\b(diary|journal)\b")
READ = re.compile(r"\b(read|hear|listen|tell me|say|show)\b")
# "read yesterday", "can you read me Monday": a request, unlike "Mum read me a book".
ASK_READ = re.compile(r"^(please |can you |could you |will you |i want to |i wanna )?"
                      r"(read|tell me|i want to hear|let me hear)\b")
RECALL = re.compile(r"\bwhat (did|was) i\b|^what happened\b|\bwhen did i\b|\bdid i\b|"
                    r"\bwhat did we\b|\bwhere did (i|we)\b|\bwho did i\b")
WHICH_DAYS = re.compile(r"\b(which|what) days\b|\bhow many (days|pages)\b")
QUESTION = re.compile(r"^(is|are|does|do|who|why|how|can|will|where|what is|what's)\b")
DAY_WORDS = re.compile(r"\b(today|yesterday|day before yesterday|" + "|".join(WEEKDAYS) + r")\b")

# Words that put a small mark on the day for the parent (`diary list`). A
# crude net, not a judgement: it only says "have a look at this one".
WORRY = re.compile(r"\b(hurt|hurts|hit|hits|hitting|kick(ed)?|punch(ed)?|bit me|bleed(ing)?|"
                   r"scared|afraid|frightened|nightmare|cry|cried|crying|sad|lonely|"
                   r"secret|touched|bull(y|ied)|mean to me|hate|die|died|dead|lost)\b")

SORRY = "Oh dear, my thinking is having a rest. Your words are safe in your diary though!"

NAME_SAFE = re.compile(r"[^A-Za-z0-9_-]")
IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")  # pictures: never sent to the LLM
HIDDEN_RE = re.compile(r"\[\]\(#[^)]*\)")  # Show and Tell's invisible markers


# ------------------------------------------------------------------ storage

def user_dir(user):
    d = JOURNAL / NAME_SAFE.sub("", user.get("id", "") or "unknown")
    d.mkdir(parents=True, exist_ok=True)
    meta = d / "account.json"
    want = {"name": user.get("name", "")}
    try:
        if json.loads(meta.read_text()) != want:
            raise ValueError
    except (OSError, ValueError):
        write_json(meta, want)
    return d


def write_json(path, data):
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    os.replace(tmp, path)


def load_day(d, day):
    try:
        return json.loads((d / f"{day.isoformat()}.json").read_text())
    except (OSError, ValueError):
        return {"date": day.isoformat(), "said": []}


def save_day(d, entry):
    write_json(d / f"{entry['date']}.json", entry)


def days_with_entries(d):
    out = []
    for p in d.glob("????-??-??.json"):
        try:
            out.append(date.fromisoformat(p.stem))
        except ValueError:
            pass
    return sorted(out)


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
    # "Tuesday the 15th of December": the way she'll hear dates said at home.
    return f"{WEEKDAYS[day.weekday()].title()} the {nth(day.day)} of {MONTHS[day.month - 1]}"


def relative(day, today):
    if day == today:
        return "today"
    if day == today - timedelta(days=1):
        return "yesterday"
    if today - day < timedelta(days=7):
        return f"on {WEEKDAYS[day.weekday()].title()}"
    return f"on {spoken_date(day)}"


def day_asked(said, today):
    """The day she named, or None."""
    m = DAY_WORDS.search(said)
    if not m:
        return None
    w = m.group(1)
    if w == "today":
        return today
    if w == "yesterday":
        return today - timedelta(days=1)
    if w == "day before yesterday":
        return today - timedelta(days=2)
    # A weekday name means the most recent one, today included only if it is
    # today ("what did I do on Monday" on a Wednesday = two days ago).
    back = (today.weekday() - WEEKDAYS.index(w)) % 7
    return today - timedelta(days=back)


def spoken_list(items):
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + " and " + items[-1]


# -------------------------------------------------------------------- pipe

class Pipe:
    async def pipe(self, body, __user__=None, __task__=None):
        today = datetime.now().date()
        if __task__:
            if __task__ == "title_generation":
                return json.dumps({"title": f"Diary, {spoken_date(today)}"})
            return ""

        user = __user__ or {}
        messages = body.get("messages", [])
        raw = text_of(messages[-1]).strip() if messages else ""
        said = raw.lower()
        name = user.get("name", "") or "friend"
        d = user_dir(user)
        n_words = len(re.findall(r"[a-z']+", said))

        if not said:
            return f"Hello {name}! Today is {spoken_date(today)}. What would you like to tell your diary?"

        if GREETING.match(said) and n_words <= 4:
            had = load_day(d, today)["said"]
            more = " Do you want to tell me some more about your day?" if had else \
                " What did you do today?"
            return f"Hello {name}! Today is {spoken_date(today)}.{more}"

        if WHICH_DAYS.search(said) and (DIARY.search(said) or "page" in said or "day" in said):
            return self.which_days(d, today)

        if DIARY.search(said) and QUESTION.search(said) and not ASK_READ.search(said) \
                and not RECALL.search(said) and not READ.search(said):
            # "Is my diary secret?", "how does the diary work?": talk, don't save.
            return self.about(messages, user, today)

        asked_day = day_asked(said, today)
        wants_reading = (DIARY.search(said) and (READ.search(said) or n_words <= 4)) or \
            (asked_day and (ASK_READ.search(said) or RECALL.search(said)))

        if wants_reading:
            day = asked_day
            if day is None:  # "read my diary": the latest day with something in it
                days = days_with_entries(d)
                day = days[-1] if days else None
            return self.read_day(d, day, today, user)

        if RECALL.search(said) and n_words <= 15:
            # "When did I go to the beach?": answered from her recent pages.
            return self.recall(d, today, messages, user)

        # Anything else is something to write down.
        entry = load_day(d, today)
        entry["said"].append({
            "time": datetime.now().strftime("%H:%M"),
            "text": raw,
            "asked": self.last_question(messages[:-1]),
        })
        if WORRY.search(said):
            entry["worry"] = True
        save_day(d, entry)
        return self.answer(entry, messages, user, today)

    # ----------------------------------------------------------- responses

    def which_days(self, d, today):
        days = [x for x in days_with_entries(d) if today - x <= timedelta(days=DAYS_BACK)]
        if not days:
            return "Your diary is still empty. Tell me about your day, and I'll write it down!"
        names = [relative(x, today) for x in days[-5:]]
        older = len(days) - len(names)
        start = f"Your diary has {len(days)} days in it." if len(days) > 1 else \
            "Your diary has one day in it."
        tail = f" plus {older} more before that" if older else ""
        return f"{start} You told me things {spoken_list(names)}{tail}. Which one shall I read?"

    def read_day(self, d, day, today, user):
        if day is None:
            return "Your diary is still empty. Tell me about your day, and I'll write it down!"
        entry = load_day(d, day)
        when = relative(day, today)
        pictures = self.pictures(d, entry)
        if not entry["said"] and pictures:
            return ("".join(pictures) + f"You showed me {'this picture' if len(pictures) == 1 else 'these pictures'} "
                    f"{when}. Would you like to tell me about "
                    f"{'it' if len(pictures) == 1 else 'them'} now?")
        if not entry["said"]:
            others = [x for x in days_with_entries(d) if x < day][-1:]
            hint = f" The last page is from {relative(others[0], today).removeprefix('on ')}." if others else ""
            return (f"There's nothing in your diary for {when.removeprefix('on ')} yet.{hint} "
                    "Would you like to tell me about it now?")

        async def gen():
            yield f"**{spoken_date(day)}**\n\n"
            for p in pictures:
                yield p
            page = entry.get("page") if entry.get("page_from") == len(entry["said"]) else None
            if page is None:
                parts = []
                async for chunk in self.llm(self.page_prompt(user), [
                        {"role": "user", "content": self.day_words(entry)}], thinking=False):
                    parts.append(chunk)
                    yield chunk
                page = "".join(parts).strip()
                if page and SORRY not in page:
                    entry["page"], entry["page_from"] = page, len(entry["said"])
                    save_day(d, entry)
            else:
                yield page
            yield ("\n\nThat's your diary page. Would you like to hear another day, "
                   "or tell me something new?")
        return gen()

    def recall(self, d, today, messages, user):
        pages = []
        for day in days_with_entries(d):
            if today - day > timedelta(days=DAYS_BACK):
                continue
            e = load_day(d, day)
            text = e.get("page") if e.get("page_from") == len(e["said"]) else \
                " ".join(s["text"] for s in e["said"])
            pages.append(f"{spoken_date(day)} ({relative(day, today)}):\n{text}")
        if not pages:
            return "Your diary is still empty. Tell me about your day, and I'll write it down!"
        system = self.system(user, today) + f"""

She is asking about something in her diary. These are her diary pages from the last
{DAYS_BACK} days, oldest first:

<diary>
{chr(10).join(pages)}
</diary>

Answer from these pages only, in 2 or 3 short sentences, and say which day it was
("on Saturday", "yesterday"). If it isn't in her diary, say so kindly and ask if she
would like to tell you about it now. Never guess or make up something she did."""
        return self.stream(system, self.history(messages))

    def about(self, messages, user, today):
        system = self.system(user, today) + """

She is asking about her diary itself, not telling you about her day, so nothing is
written down. Answer in 1 to 3 short sentences. She can tell it about her day by
talking, say "read my diary" to hear a page, or ask "what did I do yesterday?". Then
ask what she would like to tell her diary today."""
        return self.stream(system, self.history(messages))

    def answer(self, entry, messages, user, today):
        earlier = entry["said"][:-1]
        told = "\n".join(f"- {s['text']}" for s in earlier) or "(nothing yet)"
        system = self.system(user, today) + f"""

What she already told her diary today:
{told}

Her newest words are already written in her diary. Answer in 2 or 3 short sentences:
say back the main thing she told you in a warm way, and if it fits, name the feeling
in it with a simple feelings word (excited, proud, cross, tired, surprised) so she
learns the word. Then ask ONE short question that helps her remember more about her
day: who was there, what it looked, sounded, smelt or tasted like, how she felt, what
was the best bit, or what she would like to do tomorrow. Pick a different kind of
question from the ones you already asked today. If she asked you a question, answer
it simply first. If she says she has finished, tell her that her diary page for today
is ready and she can say "read my diary" to hear it."""
        return self.stream(system, self.history(messages))

    # -------------------------------------------------------------- prompts

    def system(self, user, today):
        base = ""
        if PROMPT_FILE and Path(PROMPT_FILE).exists():
            base = Path(PROMPT_FILE).read_text().replace(
                "{{USER_NAME}}", user.get("name", "") or "your friend")
        return f"""{base}

DIARY TIME
Right now you are her diary friend, not answering questions about the world. She is
telling you about her day so it can be written in her diary. Today is
{spoken_date(today)}. During diary time, do NOT end with "What shall we find out next?"
and three questions; follow the diary instructions below instead. Never correct her
grammar or her memories, and never tell her what she should have felt.
If she asks whether her diary is secret: tell her the truth, kindly. Her diary is kept
safe on the family computer, and Dad can read it too, so he can share her happy days
and help with anything that worried her.
If something she says sounds sad, scary, hurtful or unsafe, be gentle, tell her she
did well to say it, and ask her to go and tell Dad or another grown-up she trusts.
Don't ask her for more details about it."""

    def page_prompt(self, user):
        name = user.get("name", "") or "the child"
        return f"""You write a five-year-old's diary page for her, from what she said out loud
today. Her name is {name}. Write it as she would, in the first person ("Today I..."),
in the past tense, in 3 to 8 short, simple sentences a five-year-old can follow when it is
read aloud. Use her own words and her facts only: do not add places, people, feelings or
events she didn't mention, and leave out anything that was only a question to the diary.
Her words were typed by speech recognition, so quietly fix words that were clearly misheard.
Some of her words may be about a picture she drew: write those as "I drew a picture of ...",
then what she said about it.
Keep it gentle and positive, but true to what she said: if she said she was sad, say so
kindly. No title, no date, no lists, no emoji. Write only the diary page."""

    def day_words(self, entry):
        lines = []
        about = None
        for s in entry["said"]:
            pic = s.get("picture")
            if pic != about:
                lines.append("(She is showing a picture she drew and telling about it.)" if pic
                             else "(She is telling about her day.)")
                about = pic
            if s.get("asked"):
                lines.append(f"(Diary asked: {s['asked']})")
            lines.append(f"She said: {s['text']}")
        return "\n".join(lines)

    def pictures(self, d, entry):
        """Markdown for the day's Show and Tell pictures (shown, not read aloud)."""
        out = []
        for p in entry.get("pictures", []):
            f = d / p.get("file", "")
            if f.parent != d / "pictures" or not f.is_file():
                continue
            try:
                out.append(f"![](data:image/jpeg;base64,{base64.b64encode(f.read_bytes()).decode()})\n\n")
            except OSError:
                continue
        return out

    # ------------------------------------------------------------- plumbing

    def last_question(self, messages):
        for m in reversed(messages):
            if m.get("role") == "assistant":
                qs = re.findall(r"[^.!?\n]*\?", IMAGE_RE.sub("", text_of(m)))
                return qs[-1].strip() if qs else ""
        return ""

    def history(self, messages):
        out = []
        for m in messages[-10:]:
            if m.get("role") in ("user", "assistant"):
                t = HIDDEN_RE.sub("", IMAGE_RE.sub("", text_of(m))).strip()
                if t:
                    out.append({"role": m["role"], "content": t})
        return out

    def stream(self, system, history):
        async def gen():
            async for chunk in self.llm(system, history):
                yield chunk
        return gen()

    async def llm(self, system, history, thinking=None):
        key = os.environ.get("OPENAI_API_KEY", "")
        params = PRESET.get("params", {})
        extra = dict(params.get("custom_params") or {})
        if thinking is not None:
            extra["chat_template_kwargs"] = {**extra.get("chat_template_kwargs", {}),
                                             "enable_thinking": thinking}
        payload = {
            "model": LLM_MODEL,
            "stream": True,
            "messages": [{"role": "system", "content": system}] + history,
            "temperature": params.get("temperature", 0.3),
            **extra,
        }
        headers = {"Authorization": f"Bearer {key}"} if key and key != "none" else {}
        sorry = SORRY
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(300, connect=10)) as client:
                async with client.stream("POST", f"{LLM_URL}/chat/completions",
                                         json=payload, headers=headers) as r:
                    if r.status_code != 200:
                        yield sorry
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
            yield sorry
