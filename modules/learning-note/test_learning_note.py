"""Checks for learning-note.py that need no Open WebUI and no GPU.

    python3 -I modules/learning-note/test_learning_note.py

Plays a made-up week through the REAL Maths Time and Story Time pipes (so
their markers are exactly what the note has to read), stores the chats the
way Open WebUI does, adds diary days and Clock & Calendar lines, then makes a
note and checks every count. A fake llama-server checks that the model's
wording is used when it sticks to the facts and dropped when it invents a
number.
"""

import asyncio
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import types
import uuid
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODULES = HERE.parent
TMP = Path(tempfile.mkdtemp(prefix="learning-note-test-"))
DATA = TMP / "open-webui" / "data"
LIB = TMP / "storybook" / "public"
DATA.mkdir(parents=True)
LIB.mkdir(parents=True)

if "httpx" not in sys.modules:  # the pipes import it; not needed for what's played here
    try:
        import httpx  # noqa: F401
    except ImportError:
        stub = types.ModuleType("httpx")
        stub.HTTPError = Exception
        sys.modules["httpx"] = stub

# A three-page book with short lines, for reading and reading practice.
BOOK = {"title": "The Little Red Hen", "author": "Anon",
        "pages": ["The hen found a seed. She planted it in the garden.",
                  "Who will help me? Not I, said the cat.",
                  "The hen ate the bread. It was good."]}
(LIB / "red-hen").mkdir()
(LIB / "red-hen" / "book.json").write_text(json.dumps(BOOK))
os.environ.update(STORYBOOK_LIBRARY=str(LIB), STORYBOOK_URL="/stories",
                  STORYBOOK_BOOKS='["red-hen"]', STORYBOOK_LAPTOP_URL="")


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


maths = load("maths_time", MODULES / "maths" / "maths-time.py")
stories = load("story_time", MODULES / "stories" / "story-time.py")

# The week: Monday 7 to Sunday 13 December 2026; the week before for comparison.
END = datetime(2026, 12, 13).date()
MON = datetime(2026, 12, 7, 16, 0)


def say(pipe, msgs, user):
    """One turn of a real pipe, as Open WebUI stores it (a streamed reply joined up)."""
    async def go():
        r = await pipe.pipe({"messages": [dict(m) for m in msgs]}, __user__=user)
        if hasattr(r, "__aiter__"):
            r = "".join([c async for c in r])
        return r
    return asyncio.run(go())


def play(pipe, lines, at, user, answer_fn=None):
    """Talk to a real pipe; returns Open WebUI-style messages with timestamps."""
    msgs = []
    t = at
    for said in lines:
        if callable(said):
            said = said(msgs)
        msgs.append({"role": "user", "content": said, "timestamp": int(t.timestamp())})
        t += timedelta(seconds=40)
        reply = say(pipe, msgs, user)
        msgs.append({"role": "assistant", "content": reply, "timestamp": int(t.timestamp())})
        t += timedelta(seconds=20)
    return msgs


def store(db, uid, model, msgs, title="Chat"):
    """As Open WebUI keeps a chat: a history tree plus the current id."""
    tree, parent = {}, None
    for m in msgs:
        mid = str(uuid.uuid4())
        tree[mid] = {**m, "id": mid, "parentId": parent, "childrenIds": []}
        if m["role"] == "assistant":
            tree[mid]["model"] = model
        if parent:
            tree[parent]["childrenIds"].append(mid)
        parent = mid
    # A side branch (a regenerated reply) that she didn't end up seeing.
    if parent:
        side = str(uuid.uuid4())
        tree[side] = {"id": side, "parentId": tree[parent]["parentId"], "role": "assistant",
                      "content": "I am a discarded branch about being scared", "model": model,
                      "timestamp": msgs[-1]["timestamp"]}
    chat = {"models": [model], "history": {"messages": tree, "currentId": parent}, "messages": msgs}
    db.execute("INSERT INTO chat (id, user_id, title, chat, updated_at, created_at) VALUES (?,?,?,?,?,?)",
               (str(uuid.uuid4()), uid, title, json.dumps(chat), msgs[-1]["timestamp"], msgs[0]["timestamp"]))


def answer_right(msgs):
    s = maths.unpack(msgs[-1]["content"])
    return str(maths.answer_of(s["q"])) if s and s.get("q") and isinstance(maths.answer_of(s["q"]), int) \
        else "more"


def answer_wrong(msgs):
    s = maths.unpack(msgs[-1]["content"])
    a = maths.answer_of(s["q"]) if s and s.get("q") else 0
    return str(a + 7) if isinstance(a, int) else "same"


def build():
    db = sqlite3.connect(DATA / "webui.db")
    db.executescript("""
        CREATE TABLE user (id TEXT, name TEXT, role TEXT, email TEXT);
        CREATE TABLE chat (id TEXT, user_id TEXT, title TEXT, chat TEXT, updated_at INTEGER, created_at INTEGER);
        CREATE TABLE model (id TEXT, name TEXT);
    """)
    db.execute("INSERT INTO user VALUES ('admin1', 'Dad', 'admin', '')")
    db.execute("INSERT INTO user VALUES ('kid-1', 'Pip Test', 'user', '')")
    db.execute("INSERT INTO model VALUES ('music', 'Music Time')")
    user = {"id": "kid-1", "name": "Pip Test", "role": "user"}

    # Tutor: questions in her words (plain text chat; the tutor is a preset).
    tutor = []
    t = MON
    for said in ["Why is the sky blue?", "how do bees make honey", "Hello",
                 "Do dinosaurs still live anywhere?", "Why did my fish die?",
                 "I love the moon", "A boy at school hit me today"]:
        tutor += [{"role": "user", "content": said, "timestamp": int(t.timestamp())},
                  {"role": "assistant", "content": "An answer.", "timestamp": int(t.timestamp()) + 30}]
        t += timedelta(minutes=2)
    store(db, "kid-1", "tutor", tutor)
    # The admin's own chat must never appear.
    store(db, "admin1", "tutor", [{"role": "user", "content": "I am scared of admin things?",
                                   "timestamp": int(MON.timestamp())}])

    # Maths, Tuesday: 4 right first time (level 1 -> 2 in adding), then a
    # miss-then-right (clue), then two misses (shown).
    m = maths.Pipe()
    m.rng.seed(3)
    # After 5 questions it offers what to do next: "yes" carries on.
    lines = ["let's do adding"] + [answer_right] * 4 + [answer_wrong, answer_right, "yes"] + \
        [answer_wrong, answer_wrong]
    store(db, "kid-1", "maths", play(m, lines, MON + timedelta(days=1), user))

    # Story Time, Wednesday: read to her (pages 1-3), then practice.
    s = stories.Pipe()
    lib = stories.books()
    # Practice starts on the page she is on (the last): "The hen ate the bread." "It was good."
    last = stories.practice_lines(BOOK["pages"][2])
    read = ["read the little red hen", "next", "next"]
    practice = ["let me read", "the hen ate the",      # missed "bread": help
                last[0],                               # right second go
                last[1],                               # right first go
                ]
    practice2 = ["let me read", "the hen", "i don't know"]  # help, then read together
    msgs = []
    t = MON + timedelta(days=2)
    for said in read + practice + ["read the little red hen"] + practice2:
        msgs.append({"role": "user", "content": said, "timestamp": int(t.timestamp())})
        reply = say(s, msgs, user)
        msgs.append({"role": "assistant", "content": reply, "timestamp": int(t.timestamp()) + 20})
        t += timedelta(minutes=1)
    assert lib, "book not found"
    store(db, "kid-1", "storytime", msgs)

    # A model the note has no reader for (a sibling activity): counted.
    store(db, "kid-1", "music", [{"role": "user", "content": "play the scary song",
                                  "timestamp": int((MON + timedelta(days=3)).timestamp())},
                                 {"role": "assistant", "content": "ok", "timestamp":
                                  int((MON + timedelta(days=3)).timestamp()) + 5}])

    # Late on Saturday, after bedtime.
    late = MON + timedelta(days=5, hours=5)  # Sat 9 pm
    store(db, "kid-1", "tutor", [{"role": "user", "content": "What is the biggest number?",
                                  "timestamp": int(late.timestamp())},
                                 {"role": "assistant", "content": "x", "timestamp": int(late.timestamp()) + 9}])

    # The week before: 3 minutes of tutor.
    prev = MON - timedelta(days=7)
    store(db, "kid-1", "tutor", [{"role": "user", "content": "Why is grass green?",
                                  "timestamp": int(prev.timestamp())},
                                 {"role": "assistant", "content": "x", "timestamp": int(prev.timestamp()) + 120}])
    db.commit()
    db.close()

    # Diary, Thursday and Friday.
    d = DATA / "journal" / "kid-1"
    d.mkdir(parents=True)
    (d / "account.json").write_text('{"name": "Pip Test"}')
    (d / "2026-12-10.json").write_text(json.dumps({"date": "2026-12-10", "said": [
        {"time": "17:05", "text": "Today I went to the beach with Nana", "asked": None},
        {"time": "17:06", "text": "We found a crab", "asked": "What did you see?"}]}))
    (d / "2026-12-11.json").write_text(json.dumps({"date": "2026-12-11", "worry": True, "said": [
        {"time": "18:00", "text": "I was sad because I lost my teddy", "asked": None}]}))

    # Clock & Calendar lines, as clock-server.py writes them.
    feed = TMP / "progress.jsonl"
    with open(feed, "w") as f:
        for i, ok in enumerate([True, True, False]):
            f.write(json.dumps({"time": f"2026-12-12T10:0{i}:00+11:00", "item": "Half past",
                                "question": f"Q{i}", "ok": ok, "first_try": ok and i == 0}) + "\n")
        f.write(json.dumps({"time": "2026-12-01T10:00:00+11:00", "item": "Old", "ok": True}) + "\n")
    return feed


class FakeLLM(BaseHTTPRequestHandler):
    reply = {}

    def log_message(self, *a):
        pass

    strict = False  # like an engine that rejects JSON mode

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if FakeLLM.strict and "response_format" in body:
            self.send_response(400)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        FakeLLM.seen = body
        out = json.dumps({"choices": [{"message": {"content": json.dumps(FakeLLM.reply)}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


def run(feed, llm_port=None, notes="notes"):
    env = {**os.environ, "BACKUP_STATUS": str(TMP / "backup-summary.json"), "NOTES_DIR": str(TMP / notes), "WEBUI_DATA": str(DATA),
           "STORY_LIBRARY": str(LIB), "TZ": "Australia/Sydney", "BEDTIME": "18:30,19:00",
           "FEEDS": json.dumps({"clock": {"title": "Clock & Calendar", "path": str(feed)}}),
           "LLM_URL": f"http://127.0.0.1:{llm_port or 9}/v1", "LLM_MODEL": "m"}
    args = [sys.executable, "-I", str(HERE / "learning-note.py"), "make", "--end", END.isoformat()]
    if not llm_port:
        args.append("--no-llm")
    r = subprocess.run(args, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    md = (TMP / notes / "kid-1" / f"{END}.md").read_text()
    facts = json.loads((TMP / notes / "kid-1" / f"{END}.json").read_text())
    return md, facts, r.stderr


def main():
    os.environ["TZ"] = "Australia/Sydney"
    import time as _t
    _t.tzset()
    feed = build()
    md, f, _ = run(feed)
    assert "## Backups" not in md  # kid-backup not installed: no section
    (TMP / "backup-summary.json").write_text(json.dumps({
        "machines": {"llama": {"last": "2026-12-13T02:00:00+11:00"}, "kidbook": {"last": None}},
        "copies": {}, "warnings": ["kidbook has not been backed up for more than 72 hours"],
        "updated": "2026-12-13T09:00:00+11:00"}))
    md, f, _ = run(feed, None, "notes-b")
    assert "- llama: last backed up Sun 13 Dec, 2:00 am." in md and "- kidbook: last backed up never." in md, md
    assert "Needs a look: kidbook has not been backed up" in md, md

    assert not (TMP / "notes" / "admin1").exists(), "admin got a note"
    assert f["child"] == "Pip Test"
    # Maths: 6 questions: 4 first try (then level 2), 1 with a clue, 1 shown.
    mt = {m["activity"]: m for m in f["maths"]}
    add = mt["Adding"]
    assert (add["questions"], add["first_try"], add["with_a_clue"], add["shown_answer"]) == (6, 4, 1, 1), add
    assert add["level"] == 2, add
    assert len(add["found_tricky"]) == 1 and "+" in add["found_tricky"][0], add
    # Story Time: three pages read to her, the whole book.
    assert f["books"] == [{"title": "The Little Red Hen", "pages": 3, "of": 3, "finished": True}], f["books"]
    rp = f["reading_practice"]
    assert rp == {"first": 1, "second": 1, "together": 1}, rp
    assert "bread" in f["tricky_words"], f["tricky_words"]
    # Her read-backs are not "her words" (no worry hits from the book's text).
    assert not any("hen ate" in s["said"] for s in f["said"]), f["said"]
    # Questions in her words, including Maths/Story asides, not greetings.
    qs = f["questions"]
    for q in ["Why is the sky blue?", "how do bees make honey", "Do dinosaurs still live anywhere?",
              "Why did my fish die?", "What is the biggest number?"]:
        assert q in qs, (q, qs)
    assert "Hello" not in qs and "Why is grass green?" not in qs  # greeting; last week
    # Worries: hers, with "about her" told apart; the discarded branch isn't hers.
    ws = {w["said"]: w["about_her"] for w in f["worries"]}
    assert ws.get("A boy at school hit me today") is True, ws
    assert ws.get("Why did my fish die?") is True, ws
    assert ws.get("I was sad because I lost my teddy") is True, ws
    assert ws.get("play the scary song") is False, ws
    assert not any("discarded" in x or "admin" in x for x in ws), ws
    # Diary
    assert f["diary_days"] == 2 and f["diary_things_said"] == 3 and f["diary_marked_days"] == ["Fri 11 Dec"], f
    # Clock & Calendar feed: only this week's lines.
    assert f["other"] == [{"activity": "Clock & Calendar", "item": "Half past", "times": 3, "right": 2,
                           "wrong": 1, "first_try": 1, "found_tricky": ["Q2"]}], f["other"]
    assert f["other_models"] == {"Music Time": 1}, f["other_models"]
    # Time
    assert f["after_bedtime_days"] == ["Sat 12 Dec"], f["after_bedtime_days"]
    assert f["days_used"] == 6, f["minutes_by_day"]
    assert "I love the moon" in f["loves"]
    assert "(last week 4, up)" in md, md  # 3 min of tutor + 1 clock line
    assert "A boy at school hit me today" in md and "Big questions" in md
    assert "Opening written by the local model" not in md
    print(md)

    # The model's wording: used when it sticks to the facts...
    srv = HTTPServer(("127.0.0.1", 0), FakeLLM)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    n_adding = add["questions"]
    FakeLLM.reply = {"summary": f"A busy week: she did {n_adding} adding questions and finished a book.",
                     "topics": [{"label": "Nature", "questions": [1, 2]}, {"label": "Bad", "questions": [99]}],
                     "chat_ideas": [{"idea": "Ask her how bees make honey.", "from": [2]},
                                    {"idea": "Bad one", "from": [42]}]}
    md2, f2, err = run(feed, port, "notes2")
    assert "A busy week" in md2 and "Opening written by the local model" in md2, md2
    assert "**Nature**" in md2 and "Bad" not in md2.split("## Worth a chat")[0].split("## What she asked")[1]
    assert "Ask her how bees make honey." in md2 and "Bad one" not in md2
    assert FakeLLM.seen["response_format"] == {"type": "json_object"}
    assert "Pip" in json.dumps(FakeLLM.seen)  # the model sees facts (on this box only)
    # An engine without JSON mode: asked again without it.
    FakeLLM.strict = True
    md2b, _, _ = run(feed, port, "notes2b")
    assert "A busy week" in md2b and "response_format" not in FakeLLM.seen
    FakeLLM.strict = False
    # ...and dropped when it makes up a number.
    FakeLLM.reply = {"summary": "She did 4711 sums!", "topics": [], "chat_ideas": []}
    md3, _, err = run(feed, port, "notes3")
    assert "4711" not in md3 and "dropped the model's summary" in err, err
    srv.shutdown()

    # Nothing in the week: a short note, no crash.
    global END
    END = END + timedelta(days=28)
    md4, f4, _ = run(feed, None, "notes4")
    assert "didn't use the tutor" in md4 and f4["minutes"] == 0
    print("\nall learning-note checks passed")


if __name__ == "__main__":
    main()
