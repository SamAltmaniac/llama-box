"""Checks for games-server.py's progress handling and private words.
Run: python3 -I modules/kid-games/test_games_server.py"""
import importlib.util
import json
import os
import sys
import tempfile

here = os.path.dirname(os.path.abspath(__file__))
tmp = tempfile.mkdtemp()
os.environ.update(STATE_DIR=tmp, WEB_DIR=os.path.join(here, "web"))
spec = importlib.util.spec_from_file_location("gs", os.path.join(here, "games-server.py"))
gs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gs)

fails = 0


def check(cond, what):
    global fails
    if not cond:
        fails += 1
        print("FAIL", what)


def bad(r, what):
    try:
        gs.merge_round(gs.empty_progress(), r)
        check(False, "accepted " + what)
    except ValueError:
        pass


# Game ids and levels agree with the web app.
app = open(os.path.join(here, "web", "app.js")).read()
for gid, top in gs.GAMES.items():
    check(f'id: "{gid}"' in app and f'id: "{gid}", group' in app, f"{gid} in app.js")
    i = app.index(f'id: "{gid}"')
    check(f"levels: {top}," in app[i:i + 200], f"{gid} has {top} levels in app.js")

p = gs.empty_progress()
r = {"game": "find", "level": 1, "next": 2, "stars": 3, "hits": 8, "misses": 1, "seconds": 60,
     "keys": {"b": [2, 1], "q": [1, 0]}}
gs.merge_round(p, r, today="2026-12-16")
gs.merge_round(p, {**r, "next": 2, "level": 2, "stars": 2, "keys": {"b": [1, 2]}}, today="2026-12-17")
check(p["games"]["find"] == {"level": 2, "best": 2, "stars": 5, "rounds": 2, "last": "2026-12-17"}, p["games"])
check(p["keys"]["b"] == [3, 3], p["keys"])
check(p["days"]["2026-12-16"]["rounds"] == 1 and p["days"]["2026-12-16"]["seconds"] == 60, p["days"])
check(gs.tricky_keys(p) == ["b"], gs.tricky_keys(p))
check("Find the letter" in gs.report(p) and "tricky: b" in gs.report(p), gs.report(p))

line = json.loads(gs.feed_line(r))
check(line["item"] == "Find the letter" and line["ok"] and line["first_try"] and "up a level" in line["question"], line)

bad({"game": "nope", "level": 1, "stars": 1}, "unknown game")
bad({"game": "find", "level": 5, "stars": 1}, "level too high")
bad({"game": "find", "level": 1, "stars": 4}, "4 stars")
bad({"game": "find", "level": 1, "stars": True}, "bool stars")
bad({"game": "find", "level": 1, "stars": 1, "keys": {"<script>": [1, 0]}}, "odd key")
bad({"game": "find", "level": 1, "stars": 1, "keys": {"a": [1]}}, "short key entry")
bad([], "a list")

# Private words: only a-z, 2-8 letters; the spoken form keeps her capitals.
check(gs.clean_word({"word": "Mia", "emoji": "👧"}) == {"word": "mia", "emoji": "👧", "say": "Mia"}, "Mia")
check(gs.clean_word({"word": "no way"}) is None, "space in word")
check(gs.clean_word({"word": "a"}) is None, "too short")
check(gs.clean_word("cat") is None, "not an object")

print("ok" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
