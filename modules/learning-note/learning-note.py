"""learning-note: a weekly note for the parent about a child's week with the tutor.

  learning-note                  print the newest note (every child)
  learning-note list             the notes there are
  learning-note show DATE        the note for the week that ends on DATE
                                 (or contains it), e.g. 2026-12-20
  learning-note make [--end DATE | --last-week] [--no-llm] [--print]
                                 make this week's note now (the timer does
                                 it on Sunday evening, and again early on
                                 Monday so Sunday evening is in it too);
                                 --end or --last-week makes an older week

What she asked, read and practised, and anything worth a chat, for each
non-admin account of the tutor. Every count, date, word list and quote is
worked out by this code from what the activities recorded; the local model is
only asked to word a short opening and to sort her questions into topics, and
what it writes is checked against those facts (a number it made up, or a
question it pointed at that doesn't exist, and its text is dropped). Parts it
wrote are marked in the note.

Sources (read-only):
  - Open WebUI's database: her chats with the tutor, Story Time (pages read
    to her and her reading practice, from the markers in its replies), Maths
    Time (every question, from the game state in its replies), and any other
    model she talked to (counted, and her words checked for worries)
  - the diary's files (modules/journal)
  - feeds: JSON-lines files or URLs that other activities write, one line per
    thing she did (see FEEDS below, and README "Weekly note")

Notes are written for the parent only: root-only under NOTES_DIR, plus a copy
in Open WebUI's state directory for the admin-only "Weekly Note" model.
"""

import argparse
import json
import os
import re
import sqlite3
import sys
import tempfile
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta
from pathlib import Path

ENV = os.environ.get
NOTES_DIR = Path(ENV("NOTES_DIR", "/var/lib/learning-note"))
WEBUI_DATA = Path(ENV("WEBUI_DATA", "/var/lib/open-webui/data"))
WEBUI_DB = Path(ENV("WEBUI_DB", str(WEBUI_DATA / "webui.db")))
COPY_DIR = Path(ENV("COPY_DIR", str(WEBUI_DATA / "learning-notes")))
JOURNAL_DIR = Path(ENV("JOURNAL_DIR", str(WEBUI_DATA / "journal")))
STORY_LIBRARY = Path(ENV("STORY_LIBRARY", "/var/lib/storybook/public"))
STORY_URL = ENV("STORY_URL", "/stories").rstrip("/")
LLM_URL = ENV("LLM_URL", "http://127.0.0.1:8080/v1").rstrip("/")
LLM_MODEL = ENV("LLM_MODEL", "")
LLM_KEY_FILE = ENV("LLM_KEY_FILE", "")
# "HH:MM" every day, or "weekday HH:MM, weekend HH:MM" (matches kidbook's screensOff).
BEDTIME = ENV("BEDTIME", "18:30,19:00")


def bedtime(day):
    """Bedtime on that date: the second time is for Saturday and Sunday."""
    times = [x.strip() for x in BEDTIME.split(",") if x.strip()]
    hh, mm = map(int, times[min(len(times) - 1, 1 if day.weekday() >= 5 else 0)].split(":"))
    return time(hh, mm)
# Model ids of the activities this code understands (from the Nix modules).
IDS = {
    "tutor": ENV("TUTOR_ID", "tutor"),
    "stories": ENV("STORIES_ID", "storytime"),
    "maths": ENV("MATHS_ID", "maths"),
    "diary": ENV("JOURNAL_ID", "journal"),
}
# Other activities' records: {"<key>": {"title": ..., "path": ... | "url": ..., "tokenFile": ...}}
FEEDS = json.loads(ENV("FEEDS", "{}"))
# modules/kid-backup's health summary (written by `kid-backup status`), if it's installed.
BACKUP_STATUS = Path(ENV("BACKUP_STATUS", "/var/lib/kid-backup/status/summary.json"))

SESSION_GAP = timedelta(minutes=10)  # quieter than this = a new sitting
MAX_QUOTES = 8

# ----------------------------------------------------------------- words

# Her own words that are worth a look. A crude net (Whisper also mishears a
# five-year-old), so the note shows each with where and when, and doesn't
# judge. Wider than the diary's list, which only marks days.
WORRY = re.compile(
    r"\b(hurt|hurts|hurting|hit|hits|hitting|smack(ed)?|kick(ed|ing)?|punch(ed)?|push(ed)? me|"
    r"pinch(ed)?|bit me|bite me|bleed(ing)?|blood|"
    r"scared|scary|afraid|frightened|nightmares?|bad dreams?|monsters?|"
    r"cry|cried|crying|sad|lonely|alone|nobody likes|no friends|left out|"
    r"secret|touch(ed)? me|bull(y|ies|ied)|mean to me|teas(e|ed|ing) me|laughed at me|"
    r"hate|stupid|dumb|ugly|"
    r"die|died|dies|dying|dead|death|kill(ed)?|"
    r"lost|run away|ran away|sick|ill|hospital|doctor|"
    r"angry|cross|shout(ed|ing)?|yell(ed|ing)?|fight(ing)?|fought)\b", re.I)
ABOUT_HER = re.compile(r"\b(i|i'm|im|me|my|myself|mine|we|us)\b", re.I)
LIKES = re.compile(r"\bi (really |really really )?(love|like|liked|loved|enjoy|enjoyed)\b|"
                   r"\bmy favou?rite\b|\b(is|was) (so |really )?(fun|cool|awesome|amazing)\b", re.I)
QUESTION_START = re.compile(r"^(why|how|what|whats|what's|where|when|who|which|is|are|do|does|did|"
                            r"can|could|will|would|should|tell me|i wonder)\b", re.I)


def words(text):
    return re.findall(r"[a-z']+", (text or "").lower())


def clean(text, limit=220):
    text = re.sub(r"\[[^\]]*\]\([^)]*\)", "", text or "")  # markers and images
    text = text.replace("**", "")
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def is_question(text):
    t = text.strip()
    return t.endswith("?") or bool(QUESTION_START.match(t))


# ------------------------------------------------------------- time window

def local(ts):
    """Open WebUI timestamps (seconds, or ms/ns in some versions) -> local datetime."""
    ts = float(ts or 0)
    while ts > 1e11:
        ts /= 1000
    return datetime.fromtimestamp(ts)


def parse_time(v):
    if isinstance(v, (int, float)):
        return local(v)
    try:
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d.astimezone().replace(tzinfo=None) if d.tzinfo else d


def week_of(end):
    """The seven days ending on `end` (a date): Monday..Sunday when end is a Sunday."""
    start = datetime.combine(end - timedelta(days=6), time())
    return start, datetime.combine(end + timedelta(days=1), time())


def default_end(now=None):
    """The note made on any day covers the week ending this coming Sunday
    (so the Sunday-evening timer covers Monday to Sunday)."""
    today = (now or datetime.now()).date()
    return today + timedelta(days=(6 - today.weekday()) % 7)


# ------------------------------------------------------------ Open WebUI

def connect():
    return sqlite3.connect(f"file:{WEBUI_DB}?mode=ro", uri=True, timeout=30)


def children(db):
    """Non-admin, active accounts: [(id, name)]."""
    rows = db.execute("SELECT id, name, role FROM user").fetchall()
    return [(i, n or "her") for i, n, role in rows if role == "user"]


def model_names(db):
    try:
        return dict(db.execute("SELECT id, name FROM model").fetchall())
    except sqlite3.Error:
        return {}


def branch(chat):
    """The messages she saw, oldest first: the current branch of the chat's
    history tree (edits and regenerations make side branches)."""
    hist = chat.get("history") or {}
    msgs = hist.get("messages") or {}
    cur = hist.get("currentId")
    out, seen = [], set()
    while cur and cur in msgs and cur not in seen:
        seen.add(cur)
        out.append(msgs[cur])
        cur = msgs[cur].get("parentId")
    if out:
        return out[::-1]
    return list(chat.get("messages") or [])


def text_of(m):
    c = m.get("content", "")
    if isinstance(c, list):
        c = " ".join(p.get("text", "") for p in c if isinstance(p, dict))
    return c or ""


def chats_of(db, uid, start, end):
    """[(model id, title, [messages with a local 'at' datetime])] with any
    message in [start, end)."""
    lo = start.timestamp() - 86400
    out = []
    for title, raw, upd in db.execute("SELECT title, chat, updated_at FROM chat WHERE user_id = ?", (uid,)):
        if upd is not None and local(upd).timestamp() < lo:
            continue
        try:
            chat = json.loads(raw) if isinstance(raw, str) else (raw or {})
        except ValueError:
            continue
        msgs = []
        for m in branch(chat):
            m = dict(m)
            m["at"] = local(m.get("timestamp") or upd or 0)
            msgs.append(m)
        if not any(start <= m["at"] < end for m in msgs):
            continue
        model = next((m.get("model") for m in reversed(msgs) if m.get("role") == "assistant" and m.get("model")),
                     None) or (chat.get("models") or [None])[0] or "?"
        out.append((model, title or "", msgs))
    return out


def turns(msgs, start, end):
    """(her message, the reply before it, the reply after it) for each of her
    messages in the window."""
    for i, m in enumerate(msgs):
        if m.get("role") != "user" or not (start <= m["at"] < end):
            continue
        before = next((x for x in reversed(msgs[:i]) if x.get("role") == "assistant"), None)
        after = next((x for x in msgs[i + 1:] if x.get("role") == "assistant"), None)
        yield m, before, after


# ---------------------------------------------------------------- the week

class Week:
    """Everything counted for one child over one window."""

    def __init__(self, name, start, end):
        self.name, self.start, self.end = name, start, end
        self.times = []                     # every moment she was doing something
        self.where = Counter()              # activity title -> things she said/did
        self.said = []                      # (at, activity, text, context) her own words
        self.questions = []                 # (at, activity, text)
        self.tutor_chats = 0
        self.story_pages = defaultdict(set)  # book -> pages read to her
        self.practice = Counter()           # first, second, together, skipped
        self.practice_books = Counter()
        self.tricky_words = Counter()
        self.maths = defaultdict(Counter)    # act -> asked/first/clue/shown
        self.maths_level = {}               # act -> highest level reached
        self.maths_missed = defaultdict(list)
        self.diary_days = []                # (date, [her lines], marked)
        self.feeds = defaultdict(lambda: defaultdict(Counter))  # title -> item -> plays/right/first
        self.feed_missed = defaultdict(list)  # (activity, item) -> questions she didn't get
        self.other = Counter()              # unknown models: title -> things she said

    def at(self, t, activity):
        if t and self.start <= t < self.end:
            self.times.append(t)
            self.where[activity] += 1

    def hear(self, t, activity, text, context=""):
        """Her own words (not reading-practice read-backs or bare answers)."""
        text = clean(text, 400)
        if not text or not (self.start <= t < self.end):
            return
        self.said.append((t, activity, text, clean(context, 160)))
        if is_question(text) and len(words(text)) >= 3:
            self.questions.append((t, activity, text))


# --- readers for chats, by model id. A new Open WebUI activity gets the
# --- generic one (counted + her words checked) without any code here.

def read_tutor(w, msgs, title):
    w.tutor_chats += 1
    for m, before, _ in turns(msgs, w.start, w.end):
        w.at(m["at"], "Tutor")
        w.hear(m["at"], "Tutor", text_of(m), text_of(before) if before else "")


PAGE_LINK = None
PRACTICE_MARK = re.compile(r"\[\]\(#practice:([a-z0-9-]+):(\d+):(\d+):(\d+)\)")
PRACTICE_CHOOSE = "[](#practice-choose)"
PRAISES = ("Brilliant reading!", "Wow, you read that all by yourself!", "Super reading!",
           "Yes! That's exactly right!", "You're a great reader!")


def read_stories(w, msgs, title):
    global PAGE_LINK
    PAGE_LINK = PAGE_LINK or re.compile(re.escape(STORY_URL) + r"/([a-z0-9-]+)/p(\d+)\.webp")
    for i, m in enumerate(msgs):
        if m.get("role") != "assistant" or not (w.start <= m["at"] < w.end):
            continue
        t = text_of(m)
        if not PRACTICE_MARK.search(t):
            for book, page in PAGE_LINK.findall(t):
                w.story_pages[book].add(int(page))
    for m, before, after in turns(msgs, w.start, w.end):
        w.at(m["at"], "Story Time")
        bt = text_of(before) if before else ""
        at = text_of(after) if after else ""
        st = PRACTICE_MARK.findall(bt)
        if not st:  # talking about the story, not reading a line back
            if PRACTICE_CHOOSE not in bt:
                w.hear(m["at"], "Story Time", text_of(m), bt)
            continue
        book, _, _, tries = st[-1]
        tries = int(tries)
        w.practice_books[book] += 1
        if any(p in at for p in PRAISES):
            w.practice["first" if tries == 0 else "second"] += 1
        elif "Let's say it together" in at:
            w.practice["together"] += 1
        elif "That one says:" in at:
            w.practice["skipped"] += 1
        for word in re.findall(r"This word is ([A-Za-z'’-]+)\.", at):
            w.tricky_words[word.lower()] += 1


MATHS_MARK = re.compile(r"\[\]\(#maths:([A-Za-z0-9_\-=]+)\)")
ACT_NAMES = {"count": "Counting", "add": "Adding", "take": "Take away", "next": "What comes next",
             "compare": "Which has more", "shape": "Shapes", "pattern": "Patterns"}


def maths_state(text):
    import base64
    found = MATHS_MARK.findall(text or "")
    if not found:
        return None
    try:
        return json.loads(base64.urlsafe_b64decode(found[-1]))
    except ValueError:
        return None


def maths_question(q):
    act = q.get("act")
    if act == "add":
        return f"{q['a']} + {q['b']}"
    if act == "take":
        return f"{q['a']} − {q['b']}"
    if act == "count":
        return f"count {q['n']} {q.get('thing', 'things')}"
    if act == "next":
        return f"what comes {q['way']} {q['n']}"
    if act == "compare":
        return f"which has more, {q['a']} or {q['b']}"
    if act == "shape":
        return f"{q.get('what', '')} of a {q.get('shape', 'shape')}".strip()
    if act == "pattern":
        return "what comes next in " + " ".join(map(str, q.get("seq", [])))
    return act or "?"


def read_maths(w, msgs, title):
    prev = None
    for m in msgs:
        if m.get("role") != "assistant":
            continue
        s = maths_state(text_of(m))
        if s is None:
            continue
        inside = w.start <= m["at"] < w.end
        for act, lv in (s.get("lv") or {}).items():
            if inside:
                w.maths_level[act] = max(w.maths_level.get(act, 0), lv)
        if inside and prev and prev.get("q") and s.get("n", 0) == prev.get("n", 0) + 1:
            q = prev["q"]
            act = q.get("act", "?")
            c = w.maths[act]
            c["asked"] += 1
            if s.get("ok", 0) == prev.get("ok", 0) + 1:
                if prev.get("tries", 0) == 0 and not prev.get("hinted"):
                    c["first"] += 1
                else:
                    c["clue"] += 1
            else:
                c["shown"] += 1
                w.maths_missed[act].append(maths_question(q))
        prev = s
    for m, before, _ in turns(msgs, w.start, w.end):
        w.at(m["at"], "Maths Time")
        t = text_of(m)
        if len(words(t)) > 4:  # not a bare answer like "seven"
            w.hear(m["at"], "Maths Time", t, text_of(before) if before else "")


def read_diary_chat(w, msgs, title):
    # Her diary words are read from the diary's own files (read_diary); the
    # chats only say when she was there.
    for m, _, _ in turns(msgs, w.start, w.end):
        w.at(m["at"], "My Diary")


def read_other(name):
    def reader(w, msgs, title):
        for m, before, _ in turns(msgs, w.start, w.end):
            w.at(m["at"], name)
            w.other[name] += 1
            w.hear(m["at"], name, text_of(m), text_of(before) if before else "")
    return reader


def read_diary(w, uid):
    d = JOURNAL_DIR / re.sub(r"[^A-Za-z0-9_-]", "", uid)
    day = w.start.date()
    while day < w.end.date():
        try:
            e = json.loads((d / f"{day.isoformat()}.json").read_text())
        except (OSError, ValueError):
            e = None
        if e and e.get("said"):
            lines = []
            for s in e["said"]:
                hh, mm = (s.get("time") or "12:00").split(":")[:2]
                t = datetime.combine(day, time(int(hh), int(mm)))
                w.at(t, "My Diary")
                w.hear(t, "My Diary", s.get("text", ""), s.get("asked") or "")
                lines.append(clean(s.get("text", ""), 200))
            w.diary_days.append((day, lines, bool(e.get("worry"))))
        day += timedelta(days=1)


def read_feeds(w, uid, child_count):
    """Each feed line: {"time": ISO or epoch, "child": account name or id
    (optional when there is one child), "item": what she did, "ok": true/false
    (optional), "first_try": true/false (optional), "said": her own words
    (optional, checked like any other), "activity": title (optional)}."""
    for key, f in FEEDS.items():
        title = f.get("title") or key
        for line in feed_lines(f):
            try:
                e = json.loads(line)
            except ValueError:
                continue
            who = e.get("child")
            if who and who not in (uid, w.name):
                continue
            if not who and child_count > 1:
                continue
            t = parse_time(e.get("time"))
            if not t or not (w.start <= t < w.end):
                continue
            act = e.get("activity") or title
            w.at(t, act)
            item = clean(str(e.get("item") or "played"), 60)
            c = w.feeds[act][item]
            c["plays"] += 1
            if e.get("ok") is True:
                c["right"] += 1
            if e.get("ok") is False:
                c["wrong"] += 1
                if e.get("question"):
                    w.feed_missed[(act, item)].append(clean(str(e["question"]), 80))
            if e.get("first_try") is True:
                c["first"] += 1
            if e.get("said"):
                w.hear(t, act, str(e["said"]))


def feed_lines(f):
    try:
        if f.get("path"):
            with open(f["path"], errors="replace") as fh:
                return fh.read().splitlines()
        if f.get("url"):
            req = urllib.request.Request(f["url"])
            if f.get("tokenFile") and os.path.exists(f["tokenFile"]):
                req.add_header("Authorization", "Bearer " + Path(f["tokenFile"]).read_text().strip())
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.read().decode(errors="replace").splitlines()
    except OSError as e:
        print(f"learning-note: feed {f.get('title')}: {e}", file=sys.stderr)
    return []


READERS = {
    IDS["tutor"]: read_tutor,
    IDS["stories"]: read_stories,
    IDS["maths"]: read_maths,
    IDS["diary"]: read_diary_chat,
}


def gather(db, uid, name, start, end, child_count, names):
    w = Week(name, start, end)
    for model, title, msgs in chats_of(db, uid, start, end):
        reader = READERS.get(model) or read_other(names.get(model) or model)
        reader(w, msgs, title)
        # Replies count as time spent too (she listens to them), not as things she did.
        w.times += [m["at"] for m in msgs if m.get("role") == "assistant" and w.start <= m["at"] < w.end]
    read_diary(w, uid)
    read_feeds(w, uid, child_count)
    w.times.sort()
    w.said.sort()
    w.questions.sort()
    return w


# ------------------------------------------------------------------ facts

def sittings(times):
    """[(start, end)] runs of activity with no gap over SESSION_GAP."""
    out = []
    for t in times:
        if out and t - out[-1][1] <= SESSION_GAP:
            out[-1][1] = t
        else:
            out.append([t, t])
    return [(a, b) for a, b in out]


def minutes(span):
    a, b = span
    return max(1, round((b - a).total_seconds() / 60) + 1)


def worries(w):
    """Her words with a worry word: [(at, activity, text, context, about_her)]."""
    out = []
    for t, act, text, ctx in w.said:
        if WORRY.search(text):
            out.append((t, act, text, ctx, bool(ABOUT_HER.search(text))))
    return out


def book_info(name):
    try:
        b = json.loads((STORY_LIBRARY / name / "book.json").read_text())
        return b.get("title") or name, len(b.get("pages") or [])
    except (OSError, ValueError):
        return name.replace("-", " ").title(), 0


def facts(w):
    """Plain numbers and lists: what the note says, and what the model may use."""
    spans = sittings(w.times)
    per_day = defaultdict(int)
    for s in spans:
        per_day[s[0].date()] += minutes(s)
    late = sorted({t.date() for t in w.times if t.time() >= bedtime(t.date()) or t.time() < time(5)})
    books = []
    for name, pages in sorted(w.story_pages.items()):
        title, total = book_info(name)
        books.append({"title": title, "pages": len(pages), "of": total,
                      "finished": bool(total) and len(pages) >= total})
    maths = []
    for act in ACT_NAMES:
        c = w.maths.get(act)
        if c and c["asked"]:
            maths.append({"activity": ACT_NAMES[act], "questions": c["asked"], "first_try": c["first"],
                          "with_a_clue": c["clue"], "shown_answer": c["shown"],
                          "level": w.maths_level.get(act, 1),
                          "found_tricky": list(dict.fromkeys(w.maths_missed[act]))[:6]})
    feeds = []
    for act, items in w.feeds.items():
        for item, c in sorted(items.items(), key=lambda x: -x[1]["plays"]):
            feeds.append({"activity": act, "item": item, "times": c["plays"],
                          "right": c["right"], "wrong": c["wrong"], "first_try": c["first"],
                          "found_tricky": list(dict.fromkeys(w.feed_missed[(act, item)]))[:4]})
    return {
        "child": w.name,
        "from": w.start.date().isoformat(),
        "to": (w.end.date() - timedelta(days=1)).isoformat(),
        "days_used": len(per_day),
        "minutes": sum(per_day.values()),
        "sittings": len(spans),
        "minutes_by_day": {d.strftime("%a %-d %b"): m for d, m in sorted(per_day.items())},
        "latest": max((t for t in w.times), key=lambda t: (t - timedelta(hours=5)).time(), default=None),
        "after_bedtime_days": [d.strftime("%a %-d %b") for d in late],
        "activities": dict(w.where.most_common()),
        "tutor_chats": w.tutor_chats,
        "questions": [q for _, _, q in w.questions],
        "books": books,
        "reading_practice": dict(w.practice),
        "practice_books": [book_info(b)[0] for b in w.practice_books],
        "tricky_words": [x for x, _ in w.tricky_words.most_common(12)],
        "maths": maths,
        "diary_days": len(w.diary_days),
        "diary_things_said": sum(len(x[1]) for x in w.diary_days),
        "diary_marked_days": [d.strftime("%a %-d %b") for d, _, m in w.diary_days if m],
        "other": feeds,
        "other_models": dict(w.other),
        "loves": list(dict.fromkeys(t for _, _, t, _ in w.said if LIKES.search(t)))[:6],
    }


# ---------------------------------------------------------------- the model

def llm(system, user):
    key = ""
    if LLM_KEY_FILE and os.path.exists(LLM_KEY_FILE):
        key = next((l.strip() for l in Path(LLM_KEY_FILE).read_text().splitlines()
                    if l.strip() and not l.startswith("#")), "")
    payload = {
        "model": LLM_MODEL,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
        "chat_template_kwargs": {"enable_thinking": False},
    }

    def ask(payload):
        req = urllib.request.Request(f"{LLM_URL}/chat/completions", data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json"})
        if key:
            req.add_header("Authorization", f"Bearer {key}")
        with urllib.request.urlopen(req, timeout=600) as r:
            return json.loads(r.read())["choices"][0]["message"]["content"]

    try:
        out = ask(payload)
    except urllib.error.HTTPError as e:
        if e.code not in (400, 422):
            raise
        # An engine that doesn't take the JSON mode or template options
        # (they differ between llama-server and Basalt): plain request; the
        # prompt asks for JSON anyway.
        for k in ("response_format", "chat_template_kwargs"):
            payload.pop(k)
        out = ask(payload)
    out = re.sub(r"<think>.*?</think>", "", out or "", flags=re.S)
    out = re.sub(r"^```(json)?|```$", "", out.strip()).strip()
    if not out.startswith("{") and "{" in out:  # some words around the JSON
        out = out[out.index("{"):out.rindex("}") + 1]
    return json.loads(out)


SYSTEM = """You help a parent read a weekly note about their five-year-old daughter's
week with a learning app. You are given FACTS (counted by a program, all correct) and
her QUESTIONS, numbered. Reply with JSON only:
{"summary": "...", "topics": [{"label": "...", "questions": [numbers]}],
 "chat_ideas": [{"idea": "...", "from": [numbers]}]}
- summary: 2 to 4 warm, plain sentences for the parent about her week. Use ONLY the
  facts. Don't add numbers that aren't in the facts; words like "a few" are fine.
  Don't diagnose or guess at feelings. If worry_count is above 0, say calmly that a
  few things she said are listed further down, worth a gentle look.
- topics: group her questions into up to 6 topics with short labels (e.g. "Animals",
  "Space"). Each question number goes in at most one topic. Leave out greetings.
- chat_ideas: up to 3 short, friendly things the parent could ask or do with her,
  each grounded in the question numbers in "from" (may be empty if based on facts).
Write in Australian English."""


def numbers_in(text):
    return {int(x) for x in re.findall(r"\b\d+\b", text)}


def allowed_numbers(f):
    out = set()

    def walk(v):
        if isinstance(v, bool):
            return
        if isinstance(v, (int, float)):
            out.add(int(v))
        elif isinstance(v, str):
            out.update(numbers_in(v))
        elif isinstance(v, dict):
            for k, x in v.items():
                walk(k)
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
    walk(f)
    return out


def worded(f, qs, worry_count):
    """The model's wording, checked; None for any part that fails."""
    model_facts = {k: v for k, v in f.items() if k not in ("questions", "latest")}
    model_facts["worry_count"] = worry_count
    user = "FACTS:\n" + json.dumps(model_facts, ensure_ascii=False, default=str, indent=1) + \
           "\n\nQUESTIONS:\n" + "\n".join(f"{i + 1}. {q}" for i, q in enumerate(qs))
    try:
        out = llm(SYSTEM, user)
    except Exception as e:  # no model, a slow one, or bad JSON: the note goes without
        print(f"learning-note: no model wording ({e!r})", file=sys.stderr)
        return {}
    ok = allowed_numbers(model_facts) | {worry_count} | set(range(0, 11))
    res = {}
    s = str(out.get("summary") or "").strip()
    if s and numbers_in(s) <= ok and len(s) < 1200:
        res["summary"] = s
    elif s:
        print(f"learning-note: dropped the model's summary (numbers not in the facts): {s!r}", file=sys.stderr)
    used, topics = set(), []
    for t in out.get("topics") or []:
        nums = [n for n in t.get("questions") or [] if isinstance(n, int) and 1 <= n <= len(qs) and n not in used]
        label = clean(str(t.get("label") or ""), 40)
        if nums and label and not numbers_in(label) - ok:
            used.update(nums)
            topics.append((label, nums))
    if topics:
        res["topics"] = topics
    ideas = []
    for i in out.get("chat_ideas") or []:
        idea = clean(str(i.get("idea") or ""), 240)
        src = [n for n in i.get("from") or [] if isinstance(n, int) and 1 <= n <= len(qs)]
        if idea and numbers_in(idea) <= ok and len(src) == len(i.get("from") or []):
            ideas.append((idea, src))
    if ideas:
        res["ideas"] = ideas[:3]
    return res


# ------------------------------------------------------------------ note

def ago(prev, now):
    if prev is None:
        return ""
    if now > prev:
        return f" (last week {prev}, up)"
    if now < prev:
        return f" (last week {prev}, down)"
    return " (same as last week)"


def when(t):
    return t.strftime("%a %-d %b, %-I:%M %p").replace("AM", "am").replace("PM", "pm")


def render(w, f, prev, words_, worry):
    L = []
    first = f["child"].split()[0] if f["child"] else "Her"
    span = f"{datetime.fromisoformat(f['from']):%a %-d %b} to {datetime.fromisoformat(f['to']):%a %-d %b %Y}"
    L.append(f"# {first}'s week: {span}\n")
    if not w.times:
        L.append(f"{first} didn't use the tutor or its activities this week.\n")
        L.append(FOOTER)
        return "\n".join(L)

    if words_.get("summary"):
        L.append(f"{words_['summary']}\n\n_(Opening written by the local model from the counts below.)_\n")

    # ---- at a glance
    L.append("## At a glance\n")
    p = prev or {}
    L.append(f"- **{f['days_used']} day{'s' * (f['days_used'] != 1)}**, about **{f['minutes']} minutes** "
             f"of tutor and activity time (not whole-laptop screen time) "
             f"in {f['sittings']} sitting{'s' * (f['sittings'] != 1)}{ago(p.get('minutes'), f['minutes']) if prev else ''}.")
    if f["minutes_by_day"]:
        L.append("- Tutor and activity time by day: " + ", ".join(f"{d} {m} min" for d, m in f["minutes_by_day"].items()) + ".")
    if f["after_bedtime_days"]:
        L.append(f"- Used after bedtime on: {', '.join(f['after_bedtime_days'])}.")
    acts = ", ".join(f"{a} {n}" for a, n in f["activities"].items())
    L.append(f"- Things she said or did, by activity: {acts}.\n")

    # ---- questions
    qs = f["questions"]
    if qs:
        L.append("## What she asked about\n")
        L.append(f"{len(qs)} question{'s' * (len(qs) != 1)} in her own words "
                 f"(as the speech recogniser heard them).\n")
        listed = set()
        for label, nums in words_.get("topics", []):
            L.append(f"**{label}**")
            for n in nums:
                L.append(f"- {qs[n - 1]}")
                listed.add(n)
            L.append("")
        rest = [q for i, q in enumerate(qs, 1) if i not in listed]
        if rest:
            if listed:
                L.append("**Other questions**")
            L.extend(f"- {q}" for q in rest[:30])
            if len(rest) > 30:
                L.append(f"- …and {len(rest) - 30} more (`learning-note show` has them all in the facts file).")
            L.append("")
        if words_.get("topics"):
            L.append("_(Topic names chosen by the local model; the questions are exactly what she asked.)_\n")

    # ---- reading
    rp = f["reading_practice"]
    if f["books"] or rp:
        L.append("## Reading\n")
        for b in f["books"]:
            of = f" of {b['of']}" if b["of"] else ""
            done = ", to the end" if b["finished"] else ""
            L.append(f"- Read to her: **{b['title']}**, {b['pages']} page{'s' * (b['pages'] != 1)}{of}{done}.")
        if rp:
            total = sum(rp.values())
            L.append(f"- Reading practice ({', '.join(f['practice_books'])}): she read back {total} "
                     f"line{'s' * (total != 1)}. On her own first go: {rp.get('first', 0)}; "
                     f"after help with a word: {rp.get('second', 0)}; read together: {rp.get('together', 0)}; "
                     f"skipped: {rp.get('skipped', 0)}.")
        if f["tricky_words"]:
            L.append(f"- Words she needed help with: {', '.join(f['tricky_words'])}.")
        L.append("")

    # ---- maths
    if f["maths"]:
        L.append("## Maths\n")
        L.append("| Activity | Questions | First try | With a clue | Shown the answer | Level (1-3) |")
        L.append("|---|---|---|---|---|---|")
        for m in f["maths"]:
            L.append(f"| {m['activity']} | {m['questions']} | {m['first_try']} | {m['with_a_clue']} | "
                     f"{m['shown_answer']} | {m['level']} |")
        tricky = [(m["activity"], m["found_tricky"]) for m in f["maths"] if m["found_tricky"]]
        if tricky:
            L.append("")
            for act, qs_ in tricky:
                L.append(f"- {act}: needed the answer shown for {'; '.join(qs_)}.")
        L.append("")

    # ---- diary
    if w.diary_days:
        L.append("## Diary\n")
        L.append(f"She talked to her diary on {f['diary_days']} day{'s' * (f['diary_days'] != 1)} "
                 f"({f['diary_things_said']} things). Her first words each day:\n")
        for d, lines, marked in w.diary_days:
            mark = " ⚑" if marked else ""
            L.append(f"- {d:%a %-d %b}{mark}: “{lines[0]}”" + (f" (+{len(lines) - 1} more)" if len(lines) > 1 else ""))
        L.append("\nEverything she said: `diary show DATE`.\n")

    # ---- other activities (feeds and models this note has no reader for)
    if f["other"] or f["other_models"]:
        L.append("## Other activities\n")
        by = defaultdict(list)
        for o in f["other"]:
            by[o["activity"]].append(o)
        for act, items in by.items():
            parts = []
            for o in items[:8]:
                s = f"{o['item']} ×{o['times']}"
                if o["right"] or o["wrong"]:
                    s += f" ({o['right']} right" + (f", {o['first_try']} first try" if o["first_try"] else "") + ")"
                parts.append(s)
            L.append(f"- **{act}**: {'; '.join(parts)}.")
            for o in items[:8]:
                if o["found_tricky"]:
                    L.append(f"  - {o['item']}, not right this time: {'; '.join(o['found_tricky'])}")
        for name, n in f["other_models"].items():
            L.append(f"- **{name}**: she said {n} thing{'s' * (n != 1)}.")
        L.append("")

    # ---- worth a chat
    L.append("## Worth a chat\n")
    if worry:
        about = [x for x in worry if x[4]]
        general = [x for x in worry if not x[4]]
        L.append("A word list picked these out of what she said. Most of the time it's nothing "
                 "(a story, a game, a word misheard), but each is worth a gentle, curious question "
                 "rather than a worried one.\n")
        if about:
            L.append("**About herself or people she knows**")
            for t, act, text, ctx, _ in about[:MAX_QUOTES]:
                L.append(f"- {when(t)}, {act}: “{text}”" + (f"  \n  _(after: “{ctx}”)_" if ctx else ""))
            L.append("")
        if general:
            L.append("**Big questions** (normal at five, and good ones to talk about)")
            for t, act, text, ctx, _ in general[:MAX_QUOTES]:
                L.append(f"- {when(t)}, {act}: “{text}”")
            L.append("")
        if len(worry) > 2 * MAX_QUOTES:
            L.append(f"_({len(worry)} in all; the rest are in the facts file.)_\n")
    else:
        L.append("Nothing she said matched the worry word list this week.\n")
    if f["loves"]:
        L.append("**Things she said she loves or likes**")
        L.extend(f"- “{x}”" for x in f["loves"])
        L.append("")
    if words_.get("ideas"):
        L.append("**Ideas for a chat** _(suggested by the local model)_")
        for idea, src in words_["ideas"]:
            ref = ""
            if src:
                ref = " (from: " + "; ".join(f"“{qs[n - 1]}”" for n in src[:2]) + ")"
            L.append(f"- {idea}{ref}")
        L.append("")

    L.extend(backups())
    L.append(FOOTER)
    return "\n".join(L)


def backups():
    """A short line on her work's backups, from kid-backup's own summary."""
    try:
        b = json.loads(BACKUP_STATUS.read_text())
    except (OSError, ValueError):
        return []
    L = ["## Backups\n"]
    for host, m in sorted((b.get("machines") or {}).items()):
        last = parse_time(m.get("last")) if m.get("last") else None
        L.append(f"- {host}: last backed up {when(last) if last else 'never'}.")
    for name, c in sorted((b.get("copies") or {}).items()):
        last = parse_time(c.get("lastSuccess")) if c.get("lastSuccess") else None
        L.append(f"- Second copy {name}: {when(last) if last else 'never'}.")
    made = parse_time(b.get("updated")) if b.get("updated") else None
    warn = b.get("warnings") or []
    if warn:
        L.append("- Needs a look: " + "; ".join(str(x) for x in warn[:5]) + ". Details: `sudo kid-backup status`.")
    else:
        L.append("- All good" + (f" (checked {when(made)})." if made else "."))
    L.append("")
    return L


FOOTER = ("---\n_Counts, quotes and word lists come straight from what the activities recorded. "
          "Her words are as the speech recogniser heard them, so the odd one may be misheard. "
          "Made on this box; nothing in it leaves it._\n")


# ------------------------------------------------------------------ files

def write(path, text, mode=0o600, owner=None):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    with os.fdopen(fd, "w") as fh:
        fh.write(text)
    os.chmod(tmp, mode)
    if owner:
        os.chown(tmp, *owner)
    os.replace(tmp, path)


def make(end, use_llm=True, show=False):
    start, stop = week_of(end)
    if not WEBUI_DB.exists():
        sys.exit("No tutor database yet (Open WebUI hasn't been set up).")
    db = connect()
    kids = children(db)
    names = model_names(db)
    if not kids:
        print("No child accounts in the tutor yet.")
        return
    copy_owner = None
    if WEBUI_DATA.is_dir():
        st = WEBUI_DATA.stat()
        copy_owner = (st.st_uid, st.st_gid)
    for uid, name in kids:
        w = gather(db, uid, name, start, stop, len(kids), names)
        f = facts(w)
        pw = gather(db, uid, name, start - timedelta(days=7), start, len(kids), names)
        prev = {"minutes": sum(minutes(s) for s in sittings(pw.times))} if pw.times else None
        worry = worries(w)
        words_ = worded(f, f["questions"], len(worry)) if use_llm and w.times else {}
        note = render(w, f, prev, words_, worry)
        f["worries"] = [{"at": t.isoformat(timespec="minutes"), "activity": a, "said": x, "after": c,
                         "about_her": h} for t, a, x, c, h in worry]
        f["said"] = [{"at": t.isoformat(timespec="minutes"), "activity": a, "said": x} for t, a, x, _ in w.said]
        f["latest"] = f["latest"].isoformat(timespec="minutes") if f["latest"] else None
        f["made"] = datetime.now().isoformat(timespec="minutes")
        f["model_wording"] = {k: v for k, v in words_.items()}
        stem = end.isoformat()
        kid = re.sub(r"[^A-Za-z0-9_-]", "", uid)
        write(NOTES_DIR / kid / f"{stem}.md", note)
        write(NOTES_DIR / kid / f"{stem}.json", json.dumps(f, indent=1, ensure_ascii=False, default=str))
        write(NOTES_DIR / kid / "name", name + "\n")
        if copy_owner:  # for the admin-only Weekly Note model in the tutor
            for p in (COPY_DIR, COPY_DIR / kid):
                p.mkdir(exist_ok=True, mode=0o700)
                os.chown(p, *copy_owner)
            write(COPY_DIR / kid / f"{stem}.md", note, owner=copy_owner)
            write(COPY_DIR / kid / f"{stem}.json", json.dumps(f, indent=1, ensure_ascii=False, default=str),
                  owner=copy_owner)
            write(COPY_DIR / kid / "name", name + "\n", owner=copy_owner)
        print(f"learning-note: wrote {NOTES_DIR / kid / stem}.md for {name}"
              f"{'' if words_ or not use_llm else ' (without model wording)'}", file=sys.stderr)
        if show:
            print(note)


# ------------------------------------------------------------------- CLI

def notes():
    out = []
    if NOTES_DIR.is_dir():
        for d in sorted(NOTES_DIR.iterdir()):
            if d.is_dir():
                name = (d / "name").read_text().strip() if (d / "name").exists() else d.name
                out += [(p.stem, name, p) for p in d.glob("????-??-??.md")]
    return sorted(out)


def cmd_list(_):
    ns = notes()
    if not ns:
        print("No notes yet. Make one now: learning-note make")
    for stem, name, _ in ns:
        end = date.fromisoformat(stem)
        print(f"{stem}  {name}  ({end - timedelta(days=6):%a %-d %b} to {end:%a %-d %b})")


def cmd_show(a):
    ns = notes()
    if not ns:
        sys.exit("No notes yet. Make one now: learning-note make")
    if a.day:
        d = date.fromisoformat(a.day)
        ns = [n for n in ns if date.fromisoformat(n[0]) - timedelta(days=6) <= d <= date.fromisoformat(n[0])]
        if not ns:
            sys.exit(f"No note covers {a.day}. `learning-note make --end <a Sunday>` makes one.")
    else:
        last = ns[-1][0]
        ns = [n for n in ns if n[0] == last]
    for _, _, p in ns:
        print(p.read_text())


def main():
    ap = argparse.ArgumentParser(prog="learning-note", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("list").set_defaults(fn=cmd_list)
    s = sub.add_parser("show")
    s.add_argument("day", nargs="?")
    s.set_defaults(fn=cmd_show)
    m = sub.add_parser("make")
    m.add_argument("--end", help="last day of the week (default: this coming Sunday)")
    m.add_argument("--last-week", action="store_true", help="the week that ended last Sunday")
    m.add_argument("--no-llm", action="store_true", help="counts only, no model wording")
    m.add_argument("--print", action="store_true", help="print the note too")
    m.set_defaults(fn=lambda a: make(
        date.fromisoformat(a.end) if a.end else
        default_end() - timedelta(days=7) if a.last_week else default_end(),
        not a.no_llm, a.print))
    a = ap.parse_args()
    if not a.cmd:
        a.day = None
        return cmd_show(a)
    a.fn(a)


if __name__ == "__main__":
    main()
