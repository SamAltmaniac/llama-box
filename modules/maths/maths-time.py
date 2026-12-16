"""
title: Maths Time
description: A maths game for a five-year-old. The questions, answers and checking are done by code; the model only chats.
"""

# An Open WebUI "pipe": it shows up as its own model (settings.maths.name).
# It is installed into Open WebUI's database by sync-maths.py; edit this file
# in the repo, not in the admin panel.
#
# Why a pipe and not a prompt: language models are unreliable at sums and at
# counting things, and a tutor that is confidently wrong about 3 + 2 is worse
# than none. So every question, its answer, the check of her answer, the hints
# and the explanations are made here, by plain code. The local LLM is only
# asked when she says something that isn't an answer ("why is zero nothing?"),
# and its reply is thrown away if it states a sum or a number fact that the
# code can check and finds wrong (see facts_ok).
#
# Pictures are emoji, which Open WebUI leaves out when it reads an answer
# aloud, so the screen shows the frogs and the voice asks the question. The
# game's state (which question, her level, her score) rides along in the chat
# as an invisible empty link at the end of each reply, [](#maths:...), so
# nothing is stored outside the chat and regenerating a reply just works.
#
# Activities (Foundation-year level, with three levels each):
#   count    how many frogs?                      1-5, 1-10, 6-20
#   add      3 ducks and 2 more swim over         to 5, to 10, to 20
#   take     5 biscuits, 2 get eaten              from 5, from 10, from 20
#   next     what comes after / before 7?         to 10 after, to 10 both, to 20
#   compare  more apples or more bananas?         pictures to 5, to 10, numbers to 20
#   shape    how many corners does a triangle have?
#   pattern  red, blue, red, blue, what's next?   AB, AAB / ABB, ABC
# Four first-try answers in a row go up a level; two shown answers go down.
# Every five questions she is offered three related things to do next.

import base64
import json
import os
import random
import re
from pathlib import Path

NAME = os.environ.get("MATHS_NAME", "Maths Time")
START_LEVEL = max(1, min(3, int(os.environ.get("MATHS_START_LEVEL", "1") or 1)))
LLM_URL = os.environ.get("OPENAI_API_BASE_URL", "http://127.0.0.1:8080/v1").rstrip("/")
LLM_MODEL = os.environ.get("MATHS_LLM_MODEL", "")
PROMPT_FILE = os.environ.get("TUTOR_PROMPT_FILE", "")
PRESET = json.loads(os.environ.get("TUTOR_PRESET", "{}") or "{}")

ROUND = 5  # questions before she is offered something new
LEVEL_UP = 4  # first-try answers in a row to go up a level
LEVEL_DOWN = 2  # shown answers in a row to go down a level

# ------------------------------------------------------------------ numbers

SMALL = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
         "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen",
         "eighteen", "nineteen"]
TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
        "eighty": 80, "ninety": 90}
WORD_NUM = {w: i for i, w in enumerate(SMALL)}
WORD_NUM.update(TENS)
WORD_NUM.update({"none": 0, "nothing": 0, "nought": 0, "hundred": 100})
# What Whisper writes for a small child saying a number on its own.
SOUNDS_LIKE = {"won": 1, "to": 2, "too": 2, "tu": 2, "tree": 3, "free": 3, "for": 4, "fore": 4,
               "fife": 5, "sex": 6, "sick": 6, "sicks": 6, "ate": 8, "nein": 9, "tin": 10,
               "oh": 0}


def say(n):
    """A number in words, as she'd count it (0-100)."""
    if n < 20:
        return SMALL[n]
    if n == 100:
        return "one hundred"
    t, u = divmod(n, 10)
    tens = [k for k, v in TENS.items() if v == t * 10][0]
    return tens if u == 0 else f"{tens} {SMALL[u]}"


def to_digits(text, short=False):
    """Lower-case text with number words turned into digits.

    short: the whole utterance is a word or two, so "for" is 4 and "to" is 2.
    """
    toks = re.findall(r"[a-z]+|\d+|[^\sa-z\d]", text.lower())
    out = []
    i = 0
    while i < len(toks):
        w = toks[i]
        n = WORD_NUM.get(w)
        if n is None and short:
            n = SOUNDS_LIKE.get(w)
        if n is not None and w in TENS and i + 1 < len(toks):
            u = WORD_NUM.get(toks[i + 1].strip("-"))
            if u is not None and 0 < u < 10:
                n, i = n + u, i + 1
        out.append(str(n) if n is not None else w)
        i += 1
    return " ".join(out)


def numbers_in(text):
    short = len(re.findall(r"[a-z]+|\d+", text.lower())) <= 3
    return [int(x) for x in re.findall(r"\b\d+\b", to_digits(text, short))]


def keycap(n):
    """Numbers as emoji: shown, never read aloud."""
    if n == 10:
        return "🔟"
    if 0 <= n <= 9:
        return f"{n}️⃣"
    if 10 < n <= 20:
        return "🔟➕" + keycap(n - 10)  # 14 = ten and four
    return ""


def rows(emoji, n):
    """n emoji in rows of ten, with a gap after every five."""
    out = []
    for start in range(0, n, 10):
        k = min(10, n - start)
        out.append(emoji * min(5, k) + ("  " + emoji * (k - 5) if k > 5 else ""))
    return "\n\n".join(out)


# -------------------------------------------------------------------- things

# name, plural, emoji, where they are, (comes, come), (goes, go)
THINGS = {
    "frog": ("frogs", "🐸", "on the lily pad", ("hops on", "hop on"), ("hops away", "hop away")),
    "duck": ("ducks", "🦆", "in the pond", ("swims over", "swim over"), ("waddles off", "waddle off")),
    "apple": ("apples", "🍎", "in the bowl", ("is put in", "are put in"), ("gets eaten", "get eaten")),
    "balloon": ("balloons", "🎈", "at the party", ("is blown up", "are blown up"),
                ("floats away", "float away")),
    "butterfly": ("butterflies", "🦋", "on the flowers", ("flutters over", "flutter over"),
                  ("flutters away", "flutter away")),
    "strawberry": ("strawberries", "🍓", "on the plate", ("is added", "are added"),
                   ("gets eaten", "get eaten")),
    "fish": ("fish", "🐟", "in the tank", ("swims in", "swim in"), ("hides behind a rock", "hide behind a rock")),
    "car": ("cars", "🚗", "in the car park", ("drives in", "drive in"), ("drives away", "drive away")),
    "biscuit": ("biscuits", "🍪", "on the plate", ("is added", "are added"), ("gets eaten", "get eaten")),
    "ladybird": ("ladybirds", "🐞", "on the leaf", ("flies over", "fly over"), ("flies away", "fly away")),
    "teddy": ("teddies", "🧸", "on the bed", ("joins them", "join them"),
              ("goes in the toy box", "go in the toy box")),
    "cupcake": ("cupcakes", "🧁", "on the tray", ("comes out of the oven", "come out of the oven"),
                ("gets eaten", "get eaten")),
}
FRUIT = ["apple", "strawberry", "biscuit", "cupcake"]
EXTRA_NAMES = {"frog": ["froggy", "froggies"], "duck": ["ducky", "duckies", "ducklings"],
               "biscuit": ["cookie", "cookies", "bikkie", "bikkies"], "teddy": ["teddy bear", "bears", "bear"],
               "ladybird": ["ladybug", "ladybugs", "bug", "bugs"], "car": ["car", "cars"],
               "fish": ["fishes", "fishy"], "cupcake": ["cake", "cakes"]}


def noun(thing, n):
    return thing if n == 1 else THINGS[thing][0]


def be(n):
    return "is" if n == 1 else "are"


# Pattern pieces: name, emoji, words she might use for it.
PIECES = {
    "red": ("🔴", ["red"]), "blue": ("🔵", ["blue"]), "yellow": ("🟡", ["yellow"]),
    "green": ("🟢", ["green"]),
    "dog": ("🐶", ["dog", "doggy", "puppy", "doggie"]), "cat": ("🐱", ["cat", "kitty", "kitten", "pussycat"]),
    "bunny": ("🐰", ["bunny", "rabbit", "bunnies"]),
    "sun": ("☀️", ["sun", "sunny", "sunshine"]), "moon": ("🌙", ["moon"]), "star": ("⭐", ["star"]),
}
PIECE_SETS = [["red", "blue", "yellow", "green"], ["dog", "cat", "bunny"], ["sun", "moon", "star"]]
PATTERNS = {1: ["AB"], 2: ["AAB", "ABB"], 3: ["ABC", "AABB"]}

# Shapes: name, emoji, {what: how many}, what she does to count.
SHAPES = {
    "triangle": ("🔺", {"corners": 3, "sides": 3}),
    "square": ("🟦", {"corners": 4, "sides": 4}),
    "star": ("⭐", {"points": 5}),
    "circle": ("🔵", {"corners": 0}),
}
SHAPE_LEVELS = {1: ["triangle", "square", "star"], 2: ["triangle", "square", "star", "circle"],
                3: ["triangle", "square", "star"]}


def shape_word(what):
    return {"corners": "pointy corner", "sides": "straight side", "points": "point"}[what]


# ------------------------------------------------------------- activities

ACTS = ["count", "add", "take", "next", "compare", "shape", "pattern"]
ACT_NAMES = {"count": "counting", "add": "adding", "take": "take away",
             "next": "what comes next", "compare": "which has more",
             "shape": "shapes", "pattern": "patterns"}
RELATED = {"count": ["add", "compare", "pattern"], "add": ["take", "count", "next"],
           "take": ["add", "compare", "count"], "next": ["count", "add", "pattern"],
           "compare": ["count", "next", "take"], "shape": ["count", "pattern", "compare"],
           "pattern": ["shape", "count", "next"]}
TOPIC = [
    ("pattern", re.compile(r"\bpatterns?\b")),
    ("shape", re.compile(r"\bshapes?\b|\btriangles?\b|\bsquares?\b|\bcircles?\b|\bcorners?\b")),
    ("take", re.compile(r"\btak(e|ing) ?aways?\b|\bsubtract|\bminus\b")),
    ("compare", re.compile(r"\bmore or (less|fewer)\b|\bwhich (one )?(has|is) (more|bigger)|\bcompar|"
                           r"\bbigger\b|\bbiggest\b|\bwhich has more\b")),
    ("add", re.compile(r"\badd(s|ing|ition)?\b|\bplus\b|\baltogether\b|\bsums?\b")),
    ("next", re.compile(r"\bcomes? next\b|\bnext number\b|\bnumber line\b|\bafter\b|\bbefore\b")),
    ("count", re.compile(r"\bcount(ing)?\b|\bhow many\b|\bnumbers?\b")),
    ("mix", re.compile(r"\bsurprise\b|\banything\b|\byou (choose|pick)\b|\bmix|\brandom\b|\ball of (them|it)\b|"
                       r"\beverything\b")),
]

TRY_IT = {
    "count": ["Can you count the spoons in the kitchen drawer?",
              "Count the stairs when you go up them. Do you get the same number coming down?",
              "How many windows are in your house? Walk around and count them.",
              "Count your toes, then count Dad's toes. Who has more?"],
    "add": ["Put 2 teddies on your bed, then add 1 more. How many now?",
            "At dinner, how many forks do you need if 2 more people come?",
            "Hold up 3 fingers on one hand and 2 on the other. How many fingers altogether?"],
    "take": ["Line up 5 grapes, eat 1, and count how many are left.",
             "Build a tower of 6 blocks and take 2 off. How tall is it now?",
             "Put 4 toys in a box, take 1 out, and count what's still inside."],
    "next": ["Hop along the hallway and count one number for every hop.",
             "Look at the numbers on a clock. What comes after 3?",
             "Find house numbers on your street. What number comes next door?"],
    "compare": ["Grab a handful of pegs, and Dad grabs some too. Who has more?",
                "Are there more red cars or white cars on the street today?",
                "Make two piles of pasta and line them up. Which pile has more?"],
    "shape": ["Find something shaped like a circle in your house, like a plate.",
              "Look for triangles outside. A roof can be a triangle!",
              "Is a book a square or a rectangle? Count its corners."],
    "pattern": ["Make a pattern with your socks: red, blue, red, blue.",
                "Clap a pattern: clap, clap, stomp, clap, clap, stomp.",
                "Thread beads or pasta in a pattern, then ask Dad what comes next."],
}

PRAISE = ["Yes!", "That's right!", "Well done!", "You got it!", "Brilliant!", "Great thinking!"]
CHEER = ["Good try!", "Nice try!", "Ooh, close!"]


def new_question(act, lv, rng):
    lv = max(1, min(3, lv))
    if act == "count":
        thing = rng.choice(list(THINGS))
        lo, hi = {1: (1, 5), 2: (3, 10), 3: (6, 20)}[lv]
        return {"act": act, "thing": thing, "n": rng.randint(lo, hi)}
    if act == "add":
        top = {1: 5, 2: 10, 3: 20}[lv]
        a = rng.randint(1, min(top - 1, 10 if lv == 3 else top - 1))
        b = rng.randint(1, min(top - a, 10))
        return {"act": act, "thing": rng.choice(list(THINGS)), "a": a, "b": b}
    if act == "take":
        top = {1: 5, 2: 10, 3: 20}[lv]
        a = rng.randint(2, top)
        b = rng.randint(1, min(a - 1, 10))
        return {"act": act, "thing": rng.choice(list(THINGS)), "a": a, "b": b}
    if act == "next":
        way = "after" if lv == 1 else rng.choice(["after", "before"])
        top = 20 if lv == 3 else 10
        n = rng.randint(1, top - 1) if way == "after" else rng.randint(2, top)
        return {"act": act, "way": way, "n": n}
    if act == "compare":
        top = {1: 5, 2: 10, 3: 20}[lv]
        gap = 2 if lv == 1 else 1
        while True:
            a, b = rng.randint(1, top), rng.randint(1, top)
            if abs(a - b) >= gap:
                break
        if lv == 3:
            return {"act": act, "a": a, "b": b}
        x, y = rng.sample(list(THINGS), 2)
        return {"act": act, "thing": x, "thing2": y, "a": a, "b": b}
    if act == "shape":
        shape = rng.choice(SHAPE_LEVELS[lv])
        what = rng.choice(list(SHAPES[shape][1]))
        k = rng.randint(2, 3) if lv == 3 else 1
        return {"act": act, "shape": shape, "what": what, "k": k}
    if act == "pattern":
        kind = rng.choice(PATTERNS[lv])
        pieces = rng.sample(rng.choice(PIECE_SETS), len(set(kind)))
        unit = [pieces[ord(c) - ord("A")] for c in kind]
        shown = rng.randint(2 * len(unit), 2 * len(unit) + 1)  # the pattern twice, at least
        seq = [unit[i % len(unit)] for i in range(shown)]
        return {"act": act, "seq": seq, "next": unit[shown % len(unit)]}
    raise ValueError(act)


def answer_of(q):
    """The right answer, worked out from the question (never by the model)."""
    act = q["act"]
    if act == "count":
        return q["n"]
    if act == "add":
        return q["a"] + q["b"]
    if act == "take":
        return q["a"] - q["b"]
    if act == "next":
        return q["n"] + 1 if q["way"] == "after" else q["n"] - 1
    if act == "compare":
        bigger = q["a"] > q["b"]
        if "thing" in q:
            return q["thing"] if bigger else q["thing2"]
        return max(q["a"], q["b"])
    if act == "shape":
        return SHAPES[q["shape"]][1][q["what"]] * q["k"]
    if act == "pattern":
        return q["next"]
    raise ValueError(act)


def ask(q):
    """(picture, spoken question). The picture is emoji only: seen, not read aloud."""
    act = q["act"]
    if act == "count":
        t, n = q["thing"], q["n"]
        return rows(THINGS[t][1], n), f"How many {THINGS[t][0]} can you count?"
    if act == "add":
        t, a, b = q["thing"], q["a"], q["b"]
        e = THINGS[t][1]
        pic = f"{rows(e, a)}  ➕  {rows(e, b)}" if a + b <= 10 else f"{rows(e, a)}\n\n➕\n\n{rows(e, b)}"
        pic += f"\n\n{keycap(a)} ➕ {keycap(b)} 🟰 ❓"
        come = THINGS[t][3][0 if b == 1 else 1]
        return pic, (f"{a} {noun(t, a)} {be(a)} {THINGS[t][2]}. {b} more {come}. "
                     f"How many {THINGS[t][0]} are there now?")
    if act == "take":
        t, a, b = q["thing"], q["a"], q["b"]
        go = THINGS[t][4][0 if b == 1 else 1]
        pic = f"{rows(THINGS[t][1], a)}\n\n{keycap(a)} ➖ {keycap(b)} 🟰 ❓"
        return pic, f"{a} {noun(t, a)} {be(a)} {THINGS[t][2]}. {b} {go}. How many are left?"
    if act == "next":
        n = q["n"]
        if q["way"] == "after":
            return f"{keycap(n)} ➡️ ❓", f"What number comes after {n}?"
        return f"❓ ➡️ {keycap(n)}", f"What number comes just before {n}?"
    if act == "compare":
        a, b = q["a"], q["b"]
        if "thing" in q:
            x, y = q["thing"], q["thing2"]
            pic = f"{rows(THINGS[x][1], a)}\n\n{rows(THINGS[y][1], b)}"
            return pic, f"Are there more {THINGS[x][0]} or more {THINGS[y][0]}?"
        return f"{keycap(a)}    {keycap(b)}", f"Which number is bigger, {a} or {b}?"
    if act == "shape":
        e, _ = SHAPES[q["shape"]]
        k, what = q["k"], q["what"]
        if k == 1:
            return e, f"How many {what} does a {q['shape']} have?"
        return "  ".join([e] * k), f"How many {what} do {k} {q['shape']}s have altogether?"
    if act == "pattern":
        pic = " ".join(PIECES[p][0] for p in q["seq"]) + " ❓"
        spoken = ", ".join(q["seq"])
        return pic, f"Here is a pattern: {spoken}. What comes next?"
    raise ValueError(act)


def why(q):
    """One sentence on why the answer is right, with the counting she can copy."""
    act, ans = q["act"], answer_of(q)
    if act == "count":
        t, n = q["thing"], q["n"]
        if n <= 10:
            return f"Let's count them: {', '.join(say(i) for i in range(1, n + 1))}. {n} {noun(t, n)}!"
        return (f"Count the first ten, then keep going: ten, "
                f"{', '.join(say(i) for i in range(11, n + 1))}. {n} {noun(t, n)}!")
    if act == "add":
        a, b = q["a"], q["b"]
        return (f"Start at {a} and count on {b} more: "
                f"{', '.join(say(i) for i in range(a + 1, a + b + 1))}. {a} and {b} make {ans}.")
    if act == "take":
        a, b = q["a"], q["b"]
        return (f"Start at {a} and count back {b}: "
                f"{', '.join(say(i) for i in range(a - 1, a - b - 1, -1))}. {a} take away {b} leaves {ans}.")
    if act == "next":
        n = q["n"]
        if q["way"] == "after":
            return f"{say(n).capitalize()}, {say(n + 1)}. After {n} comes {n + 1}."
        return f"{say(n - 1).capitalize()}, {say(n)}. Just before {n} comes {n - 1}."
    if act == "compare":
        a, b = q["a"], q["b"]
        hi, lo = max(a, b), min(a, b)
        if "thing" in q:
            big, small = (q["thing"], q["thing2"]) if a > b else (q["thing2"], q["thing"])
            return (f"There are {hi} {noun(big, hi)} and {lo} {noun(small, lo)}, "
                    f"so there are more {THINGS[big][0]}. {hi} is more than {lo}.")
        return f"When we count, {lo} comes first and {hi} comes later, so {hi} is bigger."
    if act == "shape":
        shape, what, k = q["shape"], q["what"], q["k"]
        each = SHAPES[shape][1][what]
        if each == 0:
            return f"A {shape} is round all the way, so it has no {what} at all."
        one = f"A {shape} has {each} {what}"
        if k == 1:
            return f"{one}. Point and count: {', '.join(say(i) for i in range(1, each + 1))}."
        return f"{one}, so {k} of them have {' and '.join([str(each)] * k)}, which makes {ans}."
    if act == "pattern":
        unit_len = next(n for n in range(1, len(q["seq"]) + 1)
                        if all(q["seq"][i] == q["seq"][i % n] for i in range(len(q["seq"]))))
        unit = ", ".join(q["seq"][:unit_len])
        return f"The pattern goes {unit}, again and again, so {ans} comes next."
    raise ValueError(act)


def hint(q):
    """(extra picture or "", spoken hint). Never gives the answer away outright."""
    act = q["act"]
    if act == "count":
        return "", "Touch each one with your finger and say a number: one, two, and keep going."
    if act == "add":
        a, b = q["a"], q["b"]
        if b == 1:
            return "", f"Start at {a} and count just one more."
        return "", f"Hold {a} in your head, then count on {b} more on your fingers: {a + 1}, and keep going."
    if act == "take":
        t, a, b = q["thing"], q["a"], q["b"]
        e = THINGS[t][1]
        return f"{rows(e, a - b)}  {'❌' * b}", f"The crosses show the {b} that went. Count the ones still here."
    if act == "next":
        n = q["n"]
        if q["way"] == "after":
            line = " ".join(keycap(i) for i in range(max(1, n - 2), n + 1)) + " ❓"
            return line, f"Count up with me: {', '.join(str(i) for i in range(max(1, n - 2), n + 1))}, and then?"
        line = " ".join(keycap(i) for i in range(max(1, n - 4), n - 1)) + " ❓ " + keycap(n)
        return line, f"Count up slowly and stop just before {n}."
    if act == "compare":
        if "thing" in q:
            x, y = q["thing"], q["thing2"]
            return "", (f"Count the {THINGS[x][0]}, then count the {THINGS[y][0]}. "
                        "The one with the bigger number has more.")
        return "", "Count up from one. The number you reach last is the bigger one."
    if act == "shape":
        return "", f"Trace it with your finger and count each {shape_word(q['what'])}."
    if act == "pattern":
        return "", f"Say it out loud with me: {', '.join(q['seq'])}, and then?"
    raise ValueError(act)


def heard(q, said):
    """Her answer from what she said: a number, a name, or None if no answer was found."""
    act = q["act"]
    if act == "pattern":
        pos = []
        for name, (_, words) in PIECES.items():
            for w in words:
                m = re.search(rf"\b{w}s?\b", said)
                if m:
                    pos.append((m.start(), name))
        return min(pos)[1] if pos else None
    if act == "compare" and "thing" in q:
        pos = []
        for t in (q["thing"], q["thing2"]):
            for w in [t, THINGS[t][0]] + EXTRA_NAMES.get(t, []):
                m = re.search(rf"\b{re.escape(w)}\b", said)
                if m:
                    pos.append((m.start(), t))
        if pos:
            return min(pos)[1]
        if re.search(r"\b(first|top)\b", said):
            return q["thing"]
        if re.search(r"\b(second|bottom|other)\b", said):
            return q["thing2"]
        if re.search(r"\bsame\b", said):
            return "same"
        return None
    nums = numbers_in(said)
    if act == "shape" and not nums and re.search(r"\bno\b|\bnone\b|\bzero\b", said):
        return 0
    if not nums:
        return None
    if act == "compare":  # "9 is bigger than 7": the first of the two she says
        for n in nums:
            if n in (q["a"], q["b"]):
                return n
    return nums[-1]


# ---------------------------------------------------------------- state

MARK = re.compile(r"\[\]\(#maths:([A-Za-z0-9_\-=]+)\)")


def pack(state):
    raw = json.dumps(state, separators=(",", ":")).encode()
    return f"[](#maths:{base64.urlsafe_b64encode(raw).decode()})"


def unpack(text):
    found = MARK.findall(text or "")
    if not found:
        return None
    try:
        return json.loads(base64.urlsafe_b64decode(found[-1]))
    except ValueError:
        return None


def text_of(message):
    c = message.get("content", "")
    if isinstance(c, list):
        c = " ".join(p.get("text", "") for p in c if isinstance(p, dict))
    return c or ""


def last_state(messages):
    for m in reversed(messages):
        if m.get("role") == "assistant":
            s = unpack(text_of(m))
            if s is not None:
                return s
    return None


def fresh_state():
    return {"q": None, "act": None, "mix": False, "lv": {a: START_LEVEL for a in ACTS},
            "run": 0, "miss": 0, "tries": 0, "hinted": False, "n": 0, "ok": 0, "offer": None}


def spoken_list(items, joiner="or"):
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + f" {joiner} " + items[-1]


STOP = re.compile(r"\b(stop|finish(ed)?|enough|bye|goodbye|good night|all done|i'?m done|no more)\b")
HELP = re.compile(r"\b(help|hint|clue|don'?t know|dunno|not sure|no idea|too hard)\b")
AGAIN = re.compile(r"\b(again|repeat|say (it|that)|what was the question|pardon|what\??$)")
EASIER = re.compile(r"\b(easier|easy ones?|too hard)\b")
HARDER = re.compile(r"\b(harder|tricky|trickier|bigger numbers|too easy|more difficult)\b")
YES = re.compile(r"\b(yes|yeah|yep|yup|ok|okay|sure|keep going|more|same|again|carry on|go on)\b")
WONDER = re.compile(r"\b(why|how come|what is|what's|whats|where|who|when|is it true|can you tell|"
                    r"tell me|i wonder|does|do you)\b")


# ---------------------------------------------------------------- facts

FACT_PATTERNS = [
    (re.compile(r"\b(\d+) (?:\+|plus|and|add) (\d+)(?: more)? (?:is|are|makes?|make|equals?|=|gives?|"
                r"gets? you|is equal to) (\d+)\b"), lambda a, b, c: a + b == c),
    (re.compile(r"\b(\d+) (?:-|minus|take ?away|takeaway|less) (\d+) (?:is|are|makes?|equals?|=|leaves?|"
                r"gives?) (\d+)\b"), lambda a, b, c: a - b == c),
    (re.compile(r"\b(\d+) (?:x|×|\*|times|lots of|groups of) (\d+) (?:is|are|makes?|equals?|=|gives?) (\d+)\b"),
     lambda a, b, c: a * b == c),
    (re.compile(r"\b(\d+) (?:is|are) (?:bigger|more|greater|larger|higher) than (\d+)\b"),
     lambda a, b: a > b),
    (re.compile(r"\b(\d+) (?:is|are) (?:smaller|less|fewer|lower) than (\d+)\b"), lambda a, b: a < b),
    (re.compile(r"\bafter (\d+) (?:comes|is) (\d+)\b"), lambda a, b: b == a + 1),
    (re.compile(r"\b(\d+) comes (?:right |just )?after (\d+)\b"), lambda a, b: a == b + 1),
    (re.compile(r"\bbefore (\d+) (?:comes|is) (\d+)\b"), lambda a, b: b == a - 1),
    (re.compile(r"\b(\d+) comes (?:right |just )?before (\d+)\b"), lambda a, b: a == b - 1),
    (re.compile(r"\bdouble (\d+) (?:is|makes) (\d+)\b"), lambda a, b: b == 2 * a),
    (re.compile(r"\bhalf of (\d+) (?:is|makes) (\d+)\b"), lambda a, b: 2 * b == a),
]
SHAPE_FACT = re.compile(r"\b(?:an?|every|each|the) (triangle|square|rectangle|pentagon|hexagon|octagon|circle)s? "
                        r"(?:has|have|has got|got) (\d+) (corners|sides|points|edges|vertices)\b")
SHAPE_TRUTH = {"triangle": 3, "square": 4, "rectangle": 4, "pentagon": 5, "hexagon": 6, "octagon": 8,
               "circle": 0}


def facts_ok(text):
    """False if the text states a sum or number fact that is wrong.

    It catches the way facts are said out loud to a child ("three and two
    make five", "after 7 comes 8", "a triangle has 3 sides"), in digits or
    words. It can't judge everything, so the model is also told not to do
    sums at all; this is the safety net for when it does anyway.
    """
    t = to_digits(text)
    t = re.sub(r"\s+([,.!?])", r"\1", t)
    t = re.sub(r"\s+", " ", t)
    for pat, ok in FACT_PATTERNS:
        for m in pat.finditer(t):
            if not ok(*map(int, m.groups())):
                return False
    for m in SHAPE_FACT.finditer(t):
        shape, n, what = m.group(1), int(m.group(2)), m.group(3)
        if shape == "circle" and what in ("corners", "vertices", "points") and n != 0:
            return False
        if shape != "circle" and what != "points" and n != SHAPE_TRUTH[shape]:
            return False
    return True


# ------------------------------------------------------------------ the game

class Pipe:
    def __init__(self):
        self.rng = random.Random()

    async def pipe(self, body, __user__=None, __task__=None):
        if __task__:
            if __task__ == "title_generation":
                return json.dumps({"title": NAME})
            return ""
        messages = body.get("messages", [])
        said = text_of(messages[-1]).strip().lower() if messages else ""
        said = re.sub(r"\s+", " ", said)
        name = ((__user__ or {}).get("name") or "").split(" ")[0]
        state = last_state(messages[:-1]) or fresh_state()
        return await self.turn(state, said, name)

    # One reply: text, then the state for next time.
    def reply(self, state, *parts):
        return "\n\n".join(p for p in parts if p) + "\n\n" + pack(state)

    def show(self, q):
        pic, spoken = ask(q)
        return f"{pic}\n\n{spoken}"

    def start(self, state, act, before=""):
        state["mix"] = act == "mix"
        if act == "mix":
            act = self.rng.choice(ACTS)
        state.update(act=act, offer=None, tries=0, hinted=False, run=0, miss=0)
        state["q"] = new_question(act, state["lv"][act], self.rng)
        return self.reply(state, before, self.show(state["q"]))

    def menu(self, state, name, before=""):
        state.update(q=None, act=None, offer=None)
        hi = f"Hi {name}! " if name and not before else ""
        return self.reply(state, before + hi + "Let's play maths! We can count things, add, take away, "
                          "find what comes next, see which has more, look at shapes, or make patterns. "
                          "Which one would you like?")

    def topic(self, said):
        for act, rx in TOPIC:
            if rx.search(said):
                return act
        return None

    async def turn(self, state, said, name):
        q = state.get("q")

        if STOP.search(said):
            return self.goodbye(state, name)

        if state.get("offer"):  # she was offered three things to do next
            act = self.topic(said)
            if act:
                return self.start(state, act)
            if YES.search(said):
                return self.start(state, "mix" if state.get("mix") else state["offer"][0])
            for i, word in enumerate(["first", "second", "third|last"]):
                if re.search(rf"\b({word})\b", said):
                    return self.start(state, state["offer"][i])

        if q is None:
            act = self.topic(said)
            if act:
                return self.start(state, act)
            if YES.search(said) and len(said.split()) <= 3:
                return self.start(state, "count")
            if not said or not WONDER.search(said):
                return self.menu(state, name)
            aside = await self.chat(said, None, name)
            return self.menu(state, name, before=aside + "\n\n")

        if HELP.search(said) and heard(q, said) is None:
            if EASIER.search(said):
                return self.level(state, -1, "Let's try an easier one.")
            if state.get("hinted"):
                return self.shown(state, "Let's work it out together.")
            state["hinted"] = True
            pic, words = hint(q)
            return self.reply(state, "That's okay, here's a clue.", pic, words, ask(q)[1])
        if EASIER.search(said):
            return self.level(state, -1, "Let's try an easier one.")
        if HARDER.search(said):
            return self.level(state, +1, "Ooh, let's make it trickier!")
        if AGAIN.search(said) and heard(q, said) is None:
            return self.reply(state, self.show(q))

        # "Why is zero nothing?" is a question, not the answer 0.
        wondering = WONDER.search(said) and len(said.split()) > 4
        answer = None if wondering else heard(q, said)
        if answer is not None:
            return self.check(state, answer, name)

        act = self.topic(said)
        if act == q["act"] and not WONDER.search(said):  # "how many?": ask it again
            return self.reply(state, self.show(q))
        if act and act != "mix" and len(said.split()) <= 8 and not WONDER.search(said):
            return self.start(state, act, "Okay, let's do " + ACT_NAMES[act] + "!")
        if act == "mix":
            return self.start(state, "mix", "Okay, a surprise!")

        if WONDER.search(said) or len(said.split()) > 4:
            aside = await self.chat(said, q, name)
            return self.reply(state, aside, "Now, back to our question.", self.show(q))
        return self.reply(state, "I didn't quite hear an answer.", ask(q)[1])

    def check(self, state, answer, name):
        q = state["q"]
        right = answer_of(q)
        if answer == right:
            first_try = state["tries"] == 0 and not state["hinted"]
            state["ok"] += 1
            state["miss"] = 0
            state["run"] = state["run"] + 1 if first_try else 0
            praise = self.rng.choice(PRAISE)
            if name and self.rng.random() < 0.3:
                praise = praise.rstrip("!") + f", {name}!"
            return self.advance(state, praise + " " + why(q))
        state["tries"] += 1
        if state["tries"] >= 2:
            return self.shown(state, "Good thinking! Let's work it out together.")
        state["hinted"] = True
        pic, words = hint(q)
        not_quite = self.rng.choice(CHEER) + " Not quite."
        if q["act"] == "compare" and answer == "same":
            not_quite = "Good looking! They aren't quite the same."
        return self.reply(state, not_quite, pic, words, ask(q)[1])

    def shown(self, state, lead):
        """Two misses: show the answer, kindly, and move on."""
        q = state["q"]
        state["run"] = 0
        state["miss"] += 1
        text = lead + " " + why(q)
        if state["miss"] >= LEVEL_DOWN and state["lv"][q["act"]] > 1:
            state["lv"][q["act"]] -= 1
            state["miss"] = 0
            text += " Let's try some easier ones."
        return self.advance(state, text)

    def level(self, state, step, words):
        act = state["act"]
        state["lv"][act] = max(1, min(3, state["lv"][act] + step))
        state.update(run=0, miss=0, tries=0, hinted=False)
        state["q"] = new_question(act, state["lv"][act], self.rng)
        return self.reply(state, words, self.show(state["q"]))

    def advance(self, state, said_first):
        q = state["q"]
        act = q["act"]
        state["n"] += 1
        state.update(tries=0, hinted=False)
        extra = ""
        if state["run"] >= LEVEL_UP and state["lv"][act] < 3:
            state["lv"][act] += 1
            state["run"] = 0
            extra = "You're so good at this, let's make it a little trickier!"
        elif state["n"] % 3 == 0 and state["n"] % ROUND:
            extra = "Here's one to try at home: " + self.rng.choice(TRY_IT[act])

        if state["n"] % ROUND == 0:
            options = RELATED[act] if not state.get("mix") else self.rng.sample(ACTS, 3)
            options = [act] + [o for o in options if o != act][:2]
            state.update(q=None, offer=options)
            names = [ACT_NAMES[o] for o in options]
            return self.reply(state, said_first, extra,
                              f"You've done {state['n']} questions! What shall we do next? "
                              f"We could keep going with {names[0]}, or try {spoken_list(names[1:])}.")
        if state.get("mix"):
            act = self.rng.choice(ACTS)
            state["act"] = act
        state["q"] = new_question(act, state["lv"][act], self.rng)
        return self.reply(state, said_first, extra, "Next one!", self.show(state["q"]))

    def goodbye(self, state, name):
        done = state.get("n", 0)
        acts = [state["act"]] if state.get("act") else []
        acts += [a for a in RELATED.get(state.get("act") or "count", ACTS) if a not in acts]
        ideas = [self.rng.choice(TRY_IT[a]) for a in acts[:3]]
        who = f", {name}" if name else ""
        if done:
            got = state.get("ok", 0)
            first = f"Great maths today{who}! You answered {got} {'question' if got == 1 else 'questions'}."
        else:
            first = f"Okay{who}, maybe next time!"
        state.update(q=None, act=None, offer=None)
        return self.reply(state, first, "Here are three things to try with a grown-up: " + " ".join(ideas),
                          "Say hello whenever you want to play again.")

    # -------------------------------------------------------------- talk

    async def chat(self, said, q, name):
        """Her question or thought that isn't an answer: the tutor answers.

        The model is told not to do sums, and its reply is dropped if
        facts_ok finds a wrong one.
        """
        base = ""
        if PROMPT_FILE and Path(PROMPT_FILE).exists():
            base = Path(PROMPT_FILE).read_text().replace("{{USER_NAME}}", name or "your friend")
        if q is not None:
            current = (f"The game has just asked her: \"{ask(q)[1]}\" Do not tell her the answer or "
                       "give clues for it; the game does that.")
        else:
            current = "She hasn't picked a game yet."
        system = f"""{base}

MATHS TIME
You are playing a maths game with her. A separate program asks the questions, checks her
answers and does all the counting and sums. {current}

She has said something that isn't an answer. Reply to it kindly in 1 to 3 short sentences.
- Do NOT do any sums, counting or number facts yourself, and do not make up new number
  questions. If she asks for a sum, say that the game will give her lots of them.
- If it's a question about maths (like why we count, or what zero means), explain the idea
  with an everyday example and no calculations.
- Don't end with "What shall we find out next?" or three questions: the game carries on
  straight after you."""
        reply = await self.llm(system, said)
        if not reply or not facts_ok(reply):
            return "That's a great thing to wonder about! Let's ask Dad about it later."
        return reply.strip()

    async def llm(self, system, said):
        import httpx  # Open WebUI's own; only needed when she chats

        key = os.environ.get("OPENAI_API_KEY", "")
        params = PRESET.get("params", {})
        payload = {
            "model": LLM_MODEL,
            "stream": False,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": said}],
            "temperature": params.get("temperature", 0.3),
            **(params.get("custom_params") or {}),
        }
        headers = {"Authorization": f"Bearer {key}"} if key and key != "none" else {}
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(180, connect=10)) as client:
                r = await client.post(f"{LLM_URL}/chat/completions", json=payload, headers=headers)
                if r.status_code != 200:
                    return ""
                content = r.json()["choices"][0]["message"].get("content") or ""
        except (httpx.HTTPError, ValueError, KeyError, IndexError):
            return ""
        # Some templates leave the reasoning in the text.
        return re.sub(r"<think>.*?</think>", "", content, flags=re.S).strip()
