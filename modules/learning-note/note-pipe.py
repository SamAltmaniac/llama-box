"""
title: Weekly Note
description: The parent's weekly note about a child's week with the tutor (admin only).
"""

# An Open WebUI pipe, installed by sync-note.py for admin accounts only (a
# child's account can't see or pick it). Shows the notes that learning-note
# writes every Sunday evening, and answers the parent's questions about a
# week from that week's recorded facts and her own words.
#
#   (anything short) / "this week"   the newest note
#   "last week", "2026-12-07"        an older one
#   "list"                           which weeks there are
#   "make it now" / "update"         makes this week's note now (asks the
#                                    root service to run; ready in a minute)
#   any other question               answered by the local model from that
#                                    week's facts; numbers it gives that
#                                    aren't in the facts are flagged

import json
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx

DIR = Path(os.environ.get("LEARNING_NOTE_DIR", "/var/lib/open-webui/data/learning-notes"))
LLM_URL = os.environ.get("OPENAI_API_BASE_URL", "http://127.0.0.1:8080/v1").rstrip("/")
LLM_MODEL = os.environ.get("LEARNING_NOTE_LLM_MODEL", "")

LIST = re.compile(r"\b(list|which weeks|all (the )?notes|old notes)\b", re.I)
MAKE = re.compile(r"^(please )?(make|update|refresh|redo)\b|\bnew note\b|\bmake (it|one|a note) now\b", re.I)
LAST = re.compile(r"\b(last|previous) week\b", re.I)
WEEKS_AGO = re.compile(r"\b(\d+|two|three|four) weeks ago\b", re.I)
THIS = re.compile(r"^\s*(hi|hello|hey|note|show|this week|latest|newest|the note|weekly note|"
                  r"show me|show me the note|how was (her|the) week)\W*$", re.I)
ISO = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
NUMS = ["", "one", "two", "three", "four"]


def notes():
    """{end date: {kid dir: path}} newest last."""
    out = {}
    if DIR.is_dir():
        for kid in DIR.iterdir():
            if kid.is_dir():
                for p in kid.glob("????-??-??.md"):
                    out.setdefault(p.stem, {})[kid.name] = p
    return dict(sorted(out.items()))


def pick(said, ns):
    keys = list(ns)
    m = ISO.search(said)
    if m:
        d = date.fromisoformat(m.group(1))
        for k in keys:
            if date.fromisoformat(k) - timedelta(days=6) <= d <= date.fromisoformat(k):
                return k
        return None
    back = 0
    if LAST.search(said):
        back = 1
    m = WEEKS_AGO.search(said)
    if m:
        w = m.group(1).lower()
        back = int(w) if w.isdigit() else NUMS.index(w)
    return keys[-1 - back] if back < len(keys) else None


def text_of(m):
    c = m.get("content", "")
    if isinstance(c, list):
        c = " ".join(p.get("text", "") for p in c if isinstance(p, dict))
    return c or ""


class Pipe:
    async def pipe(self, body, __user__=None, __task__=None):
        if __task__:
            return json.dumps({"title": "Weekly note"}) if "title" in str(__task__) else ""
        if (__user__ or {}).get("role") != "admin":  # belt and braces: the model is admin-only
            return "This is only for grown-ups."
        messages = body.get("messages") or []
        said = text_of(messages[-1]).strip() if messages else ""
        ns = notes()

        if MAKE.search(said) and len(said.split()) <= 6:
            try:
                DIR.mkdir(parents=True, exist_ok=True)
                (DIR / "make-request").write_text(datetime.now().isoformat())
            except OSError as e:
                return f"Couldn't ask for a new note ({e}). On the box: `sudo learning-note make`"
            return ("Making this week's note now. It takes a minute or two (the local model words "
                    "part of it); then say **show**.")
        if not ns:
            return ("No notes yet. The first is made on Sunday evening, or say **make it now** "
                    "(or run `sudo learning-note make` on the box).")
        if LIST.search(said):
            lines = []
            for k, kids in reversed(ns.items()):
                end = date.fromisoformat(k)
                lines.append(f"- {end - timedelta(days=6):%a %-d %b} to {end:%a %-d %b %Y}"
                             f"{'' if len(kids) == 1 else f' ({len(kids)} children)'}")
            return "Weekly notes (say a date, or \"last week\", to open one):\n\n" + "\n".join(lines)

        week = pick(said, ns)
        if week is None:
            return "There's no note for that week. Say **list** to see the weeks there are."
        if not said or THIS.match(said) or ISO.fullmatch(said) or LAST.fullmatch(said.strip(" ?.!")) \
                or len(said.split()) <= 3:
            return "\n\n---\n\n".join(p.read_text() for p in ns[week].values())
        return await self.answer(said, week, ns[week], messages)

    async def answer(self, said, week, kids, messages):
        facts = []
        for kid, p in kids.items():
            try:
                facts.append(json.loads(p.with_suffix(".json").read_text()))
            except (OSError, ValueError):
                pass
        if not facts:
            return "That week's facts file is missing, so I can't answer questions about it."
        system = (
            "You answer a parent's questions about their young child's week with a learning app. "
            "Use ONLY the FACTS below (counted by a program) and the child's own words in them "
            "('said', 'questions', 'worries'). Quote her words exactly when they help. If the facts "
            "don't say, say so plainly; never guess. Be calm and kind, not alarmist; don't diagnose. "
            "Short answers, Australian English.\n\nFACTS:\n"
            + json.dumps(facts, ensure_ascii=False, indent=1))
        history = []
        for m in messages[-7:]:
            if m.get("role") in ("user", "assistant"):
                t = text_of(m)
                if m.get("role") == "assistant" and len(t) > 1500:
                    t = t[:1500] + " …"
                history.append({"role": m["role"], "content": t})
        payload = {"model": LLM_MODEL, "temperature": 0.2,
                   "messages": [{"role": "system", "content": system}] + history}
        key = os.environ.get("OPENAI_API_KEY", "")
        headers = {"Authorization": f"Bearer {key}"} if key and key != "none" else {}
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(300, connect=10)) as c:
                r = await c.post(f"{LLM_URL}/chat/completions", json=payload, headers=headers)
                r.raise_for_status()
                out = r.json()["choices"][0]["message"]["content"] or ""
        except (httpx.HTTPError, KeyError, ValueError) as e:
            return f"The local model isn't answering right now ({type(e).__name__}). The note itself: say **show**."
        out = re.sub(r"<think>.*?</think>", "", out, flags=re.S).strip()
        known = set(re.findall(r"\b\d+\b", json.dumps(facts)))
        odd = sorted(set(re.findall(r"\b\d+\b", out)) - known, key=int)
        if odd:
            out += ("\n\n_Check: " + ", ".join(odd) + (" isn't" if len(odd) == 1 else " aren't") +
                    " in the week's counted facts, so treat " + ("it" if len(odd) == 1 else "them") +
                    " with care._")
        return out + "\n\n_(Answered by the local model from the week's facts.)_"
