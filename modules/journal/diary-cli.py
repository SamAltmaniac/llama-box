"""diary: read a child's diary from the tutor (for the parent, on the box).

  diary                        every account's diary: days, how much was said,
                               and a ! on days with a worrying word in them
  diary show [DAY] [-c NAME]   one day: the diary page (if she has heard it)
                               and everything she said, with times, and
                               any Show and Tell pictures (file paths)
                               DAY = today (default), yesterday, a weekday,
                               or 2026-12-16
  diary forget DAY [-c NAME]   remove one day from her diary (and its pictures)

-c picks the child's account by name when there is more than one.
"""

import argparse
import json
import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

JOURNAL = Path(os.environ["JOURNAL_DIR"])
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def accounts():
    out = []
    if not JOURNAL.is_dir():
        return out
    for d in sorted(JOURNAL.iterdir()):
        if not d.is_dir():
            continue
        try:
            name = json.loads((d / "account.json").read_text()).get("name") or d.name
        except (OSError, ValueError):
            name = d.name
        out.append((name, d))
    return out


def pick(child):
    acc = accounts()
    if not acc:
        sys.exit("No diaries yet. They appear after she first talks to the diary.")
    if child:
        acc = [a for a in acc if a[0].lower() == child.lower()]
        if not acc:
            sys.exit(f"No diary for an account named {child!r}. Run `diary` to see the names.")
    if len(acc) > 1:
        sys.exit("More than one diary: add -c NAME (" + ", ".join(a[0] for a in acc) + ").")
    return acc[0]


def parse_day(s):
    today = datetime.now().date()
    s = (s or "today").lower()
    if s == "today":
        return today
    if s == "yesterday":
        return today - timedelta(days=1)
    if s in WEEKDAYS:
        return today - timedelta(days=(today.weekday() - WEEKDAYS.index(s)) % 7)
    try:
        return date.fromisoformat(s)
    except ValueError:
        sys.exit(f"Don't know the day {s!r}: use today, yesterday, a weekday or YYYY-MM-DD.")


def load(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def cmd_list(_):
    acc = accounts()
    if not acc:
        print("No diaries yet. They appear after she first talks to the diary.")
        return
    for name, d in acc:
        print(f"{name}:")
        days = sorted(d.glob("????-??-??.json"))
        if not days:
            print("  (empty)")
        for p in days:
            e = load(p) or {"said": []}
            day = date.fromisoformat(p.stem)
            mark = "!" if e.get("worry") else " "
            n = len(e.get("said", []))
            np = len(e.get("pictures", []))
            pics = f", {np} picture{'s' if np != 1 else ''}" if np else ""
            print(f"  {mark} {p.stem} {day.strftime('%a')}  {n} thing{'s' if n != 1 else ''} said{pics}")
    if any((load(p) or {}).get("worry") for _, d in acc for p in d.glob("????-??-??.json")):
        print("\n! = has a word like hurt, scared, sad or secret in it. Have a look: `diary show DAY`.")


def cmd_show(a):
    name, d = pick(a.child)
    day = parse_day(a.day)
    e = load(d / f"{day.isoformat()}.json")
    if not e or not (e.get("said") or e.get("pictures")):
        print(f"Nothing in {name}'s diary for {day.isoformat()}.")
        return
    print(f"{name}, {day.strftime('%A %-d %B %Y')}{'   (! worrying word)' if e.get('worry') else ''}\n")
    if e.get("page"):
        stale = "" if e.get("page_from") == len(e["said"]) else \
            " (written before she added more; redone next time she hears it)"
        print(f"Diary page{stale}:\n{e['page']}\n")
    pics = {p["file"]: i + 1 for i, p in enumerate(e.get("pictures", []))}
    if pics:
        print("Show and Tell pictures:")
        for p in e["pictures"]:
            cols = ", ".join(p.get("colours") or []) or "no colours found"
            print(f"  [{pics[p['file']]}] {p.get('time', '--:--')}  {d / p['file']}  ({cols})")
        print()
    if e.get("said"):
        print("What she said:")
    for s in e.get("said", []):
        if s.get("asked"):
            print(f"         (asked: {s['asked']})")
        about = f"[{pics[s['picture']]}] " if s.get("picture") in pics else \
            "[picture] " if s.get("picture") else ""
        print(f"  {s.get('time', '--:--')}  {about}{s['text']}")
    if pics:
        print("\nCopy a picture off the box: sudo cp PATH ~/  (it's in Open WebUI's state directory)")


def cmd_forget(a):
    name, d = pick(a.child)
    day = parse_day(a.day)
    p = d / f"{day.isoformat()}.json"
    if not p.exists():
        print(f"Nothing in {name}'s diary for {day.isoformat()}.")
        return
    if input(f"Remove {day.isoformat()} from {name}'s diary? [y/N] ").strip().lower() != "y":
        print("Kept.")
        return
    e = load(p) or {}
    for pic in e.get("pictures", []):
        f = d / pic.get("file", "")
        # Only this day's own copies (pictures/<day>_<time>.jpg).
        if f.parent == d / "pictures" and f.name.startswith(day.isoformat()):
            f.unlink(missing_ok=True)
    p.unlink()
    print("Removed. (Her chat with the diary that day is still in the tutor's chats.)")


def main():
    ap = argparse.ArgumentParser(prog="diary", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("list").set_defaults(fn=cmd_list)
    for c, fn in (("show", cmd_show), ("forget", cmd_forget)):
        p = sub.add_parser(c)
        p.add_argument("day", nargs="?" if c == "show" else None)
        p.add_argument("-c", "--child")
        p.set_defaults(fn=fn)
    a = ap.parse_args()
    (getattr(a, "fn", None) or cmd_list)(a)


if __name__ == "__main__":
    main()
