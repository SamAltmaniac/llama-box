"""Checks for maths-time.py that need no Open WebUI and no model.

    python3 -I modules/maths/test_maths_time.py

Every question is generated many times at every level and checked against
what the picture shows, so a wrong sum can't slip through the code either.
"""

import asyncio
import importlib.util
import random
import re
import sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("maths_time", Path(__file__).with_name("maths-time.py"))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

KEYCAP = re.compile("[0-9]️⃣")


def silent(picture):
    """True if Open WebUI's read-aloud would say nothing for the picture."""
    rest = KEYCAP.sub("", picture)
    return not re.search(r"[A-Za-z0-9]", rest)


def count(picture, emoji):
    return picture.count(emoji)


def check_questions():
    rng = random.Random(1)
    for act in m.ACTS:
        for lv in (1, 2, 3):
            for _ in range(3000):
                q = m.new_question(act, lv, rng)
                ans = m.answer_of(q)
                pic, spoken = m.ask(q)
                assert silent(pic), (q, pic)
                assert not re.search(r"[^\x00-\x7f]", spoken), (q, spoken)  # no emoji spoken
                assert m.facts_ok(m.why(q)), (q, m.why(q))
                hpic, hwords = m.hint(q)
                assert silent(hpic), (q, hpic)
                if act == "count":
                    lo, hi = {1: (1, 5), 2: (3, 10), 3: (6, 20)}[lv]
                    assert lo <= ans <= hi and count(pic, m.THINGS[q["thing"]][1]) == ans
                elif act == "add":
                    e = m.THINGS[q["thing"]][1]
                    left, right = pic.split("➕")[0], pic.split("➕")[1]
                    assert count(left, e) == q["a"] and count(right, e) == q["b"], pic
                    assert ans == q["a"] + q["b"] <= {1: 5, 2: 10, 3: 20}[lv] and q["b"] >= 1
                elif act == "take":
                    e = m.THINGS[q["thing"]][1]
                    assert count(pic, e) == q["a"] and 1 <= ans < q["a"] <= {1: 5, 2: 10, 3: 20}[lv]
                    assert count(hpic, e) == ans and hpic.count("❌") == q["b"]
                elif act == "next":
                    assert 1 <= ans <= (20 if lv == 3 else 10)
                    assert ans == q["n"] + (1 if q["way"] == "after" else -1)
                    if lv == 1:
                        assert q["way"] == "after"
                elif act == "compare":
                    assert q["a"] != q["b"]
                    if "thing" in q:
                        top, bottom = pic.split("\n\n")[0], pic.split("\n\n")[-1]
                        ca = count(pic, m.THINGS[q["thing"]][1])
                        cb = count(pic, m.THINGS[q["thing2"]][1])
                        assert (ca, cb) == (q["a"], q["b"]), (q, pic)
                        assert ans == (q["thing"] if ca > cb else q["thing2"])
                    else:
                        assert lv == 3 and ans == max(q["a"], q["b"])
                elif act == "shape":
                    truth = {("triangle", "corners"): 3, ("triangle", "sides"): 3, ("square", "corners"): 4,
                             ("square", "sides"): 4, ("star", "points"): 5, ("circle", "corners"): 0}
                    assert ans == truth[(q["shape"], q["what"])] * q["k"]
                    assert count(pic, m.SHAPES[q["shape"]][0]) == q["k"]
                elif act == "pattern":
                    seq = q["seq"] + [ans]
                    unit = {1: 2, 2: 3, 3: None}[lv]
                    period = next(p for p in range(1, len(seq)) if all(seq[i] == seq[i % p] for i in range(len(seq))))
                    assert period >= 2 and (unit is None or period == unit), q
                    assert len(q["seq"]) >= 2 * period, q  # the pattern shows twice whole
                    assert pic.count(" ") == len(q["seq"])


def check_hearing():
    q = {"act": "count", "thing": "frog", "n": 5}
    for said, n in [("five", 5), ("5", 5), ("it's five frogs", 5), ("fife", 5), ("for", 4), ("to", 2),
                    ("i think it is twenty one", 21), ("seventeen", 17), ("one two three four five", 5),
                    ("eight", 8), ("ate", 8)]:
        assert m.heard(q, said) == n, (said, m.heard(q, said))
    assert m.heard(q, "i want to go for a walk") is None  # "to"/"for" only count on their own
    cmp = {"act": "compare", "thing": "apple", "thing2": "biscuit", "a": 6, "b": 2}
    assert m.heard(cmp, "more apples") == "apple"
    assert m.heard(cmp, "cookies") == "biscuit"
    assert m.heard(cmp, "apples than biscuits") == "apple"
    assert m.heard(cmp, "the top one") == "apple"
    big = {"act": "compare", "a": 7, "b": 9}
    assert m.heard(big, "nine is bigger than seven") == 9
    shape = {"act": "shape", "shape": "circle", "what": "corners", "k": 1}
    assert m.heard(shape, "it has no corners") == 0 and m.heard(shape, "none") == 0
    pat = {"act": "pattern", "seq": ["dog", "cat", "dog"], "next": "cat"}
    assert m.heard(pat, "a kitty") == "cat" and m.heard(pat, "the dog") == "dog"
    assert m.heard(pat, "purple") is None


def check_facts():
    good = ["Three and two make five.", "3 + 2 = 5", "After 7 comes 8.", "Nine is bigger than seven.",
            "A triangle has three sides.", "Ten take away four leaves six.", "Double four is eight.",
            "Twenty one is more than twenty.", "A circle has no corners."]
    bad = ["Three and two make six.", "3 + 2 = 4", "After 7 comes 9.", "Seven is bigger than nine.",
           "A triangle has four sides.", "Ten take away four leaves five.", "A square has 3 corners.",
           "A circle has 2 corners.", "Two times three is five.", "Half of ten is four."]
    for t in good:
        assert m.facts_ok(t), t
    for t in bad:
        assert not m.facts_ok(t), t


class Chat:
    """Plays turns through the pipe the way Open WebUI would."""

    def __init__(self, seed=0, llm_reply="Zero means none at all, like an empty plate."):
        self.pipe = m.Pipe()
        self.pipe.rng = random.Random(seed)
        self.messages = []
        self.llm_calls = []

        async def fake_llm(system, said):
            self.llm_calls.append((system, said))
            return llm_reply
        self.pipe.llm = fake_llm

    def say(self, text):
        self.messages.append({"role": "user", "content": text})
        out = asyncio.run(self.pipe.pipe({"messages": self.messages}, __user__={"name": "Kiddo Example"}))
        self.messages.append({"role": "assistant", "content": out})
        return out

    def state(self):
        return m.last_state(self.messages)

    def right(self):
        q = self.state()["q"]
        a = m.answer_of(q)
        return m.THINGS[a][0] if q["act"] == "compare" and "thing" in q else str(a)

    def wrong(self):
        q = self.state()["q"]
        a = m.answer_of(q)
        if q["act"] == "pattern":
            return next(p for p in q["seq"] if p != a)
        if q["act"] == "compare":
            return m.THINGS[q["thing2"] if a == q["thing"] else q["thing"]][0] if "thing" in q else str(min(q["a"], q["b"]))
        return str(a + 1)


def check_game():
    c = Chat()
    out = c.say("hi")
    assert "Hi Kiddo!" in out and c.state()["q"] is None
    out = c.say("let's count")
    s = c.state()
    assert s["act"] == "count" and s["q"]["act"] == "count" and "How many" in out
    assert m.MARK.search(out) and out.rstrip().endswith(")")

    # Right answer: praised, explained, next question.
    out = c.say(c.right())
    assert any(p.rstrip("!") in out for p in m.PRAISE) and "Next one!" in out and c.state()["ok"] == 1

    # Wrong once: a clue and the same question; wrong again: shown and moved on.
    q = c.state()["q"]
    out = c.say(c.wrong())
    assert "Not quite" in out and c.state()["q"] == q and c.state()["hinted"]
    out = c.say(c.wrong())
    assert "together" in out and c.state()["q"] != q or c.state()["offer"]
    assert c.state()["ok"] == 1 and c.state()["n"] == 2

    # "help" gives a clue; "say it again" repeats.
    q = c.state()["q"]
    out = c.say("I don't know")
    assert "clue" in out and c.state()["q"] == q
    out = c.say("say it again")
    assert c.state()["q"] == q and m.ask(q)[1] in out

    # A question that isn't an answer goes to the model, then back to the game.
    out = c.say("why is zero nothing at all")
    assert c.llm_calls and "Zero means none" in out and m.ask(q)[1] in out
    assert "Do not tell her the answer" in c.llm_calls[-1][0]

    # After five questions she's offered three things.
    while not c.state().get("offer"):
        c.say(c.right())
    s = c.state()
    assert s["n"] == 5 and len(s["offer"]) == 3 and s["offer"][0] == "count"
    out = c.say("take away")
    assert c.state()["act"] == "take"

    # Four first-try answers go up a level.
    c2 = Chat(seed=3)
    c2.say("adding")
    for _ in range(4):
        c2.say(c2.right())
    assert c2.state()["lv"]["add"] == 2

    # Two shown answers go down a level (from 2).
    c3 = Chat(seed=4)
    c3.say("patterns")
    c3.state()  # level 1
    c3.say("harder")
    assert c3.state()["lv"]["pattern"] == 2
    for _ in range(2):
        c3.say(c3.wrong())
        c3.say(c3.wrong())
    assert c3.state()["lv"]["pattern"] == 1

    # Stop: a summary and three things to try at home.
    out = c.say("I'm done")
    assert "three things to try" in out and c.state()["q"] is None

    # A wrong sum from the model never reaches her.
    c4 = Chat(llm_reply="Good question! Two and two make five.")
    c4.say("count")
    out = c4.say("can you tell me why we have ten fingers")
    assert "five" not in out.split("Now, back")[0] and "ask Dad" in out

    # Surprise me: questions from all over.
    c5 = Chat(seed=9)
    c5.say("surprise me")
    acts = set()
    for _ in range(30):
        if c5.state().get("offer"):
            c5.say("yes")
        acts.add(c5.state()["q"]["act"])
        c5.say(c5.right())
    assert len(acts) >= 5, acts

    # Background tasks need no model.
    assert asyncio.run(m.Pipe().pipe({"messages": []}, __task__="title_generation")) == '{"title": "Maths Time"}'


if __name__ == "__main__":
    for t in (check_questions, check_hearing, check_facts, check_game):
        t()
        print(f"ok  {t.__name__}")
    sys.exit(0)
