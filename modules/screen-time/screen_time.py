#!/usr/bin/env python3
"""Screen time for a young child: a daily allowance, a screens-off time, wiggle
breaks, and a gentle wind-down, enforced on the laptop itself.

One file, three jobs:

  screen-time daemon        root service: counts her minutes, decides when the
                            screen is locked, writes the status for the bar and
                            the overlay, fetches the spoken lines from llama
  screen-time <command>     the parent's controls (status, add, pause, ...),
                            and two the child's bar buttons use (say-left,
                            grownup)
  (the overlay, the sounds and the screen warmth live in agent.py, which runs
  in her desktop session and only follows the daemon's status)

Why on the laptop and as root: she can't stop or edit a root service, it keeps
working when llama or the Wi-Fi is down, and her minutes are saved to
/var/lib/screen-time every 30 seconds, so a reboot or a long press of the power
key gives nothing back. Minutes are counted with the monotonic clock, and the
wall clock is never allowed to go backwards (see Clock), so changing the time
gives nothing back either.

The policy is the pure function `evaluate` plus `State` updates, both tested in
test_screen_time.py without any of the I/O below.
"""

import datetime as dt
import getpass
import hashlib
import hmac
import json
import logging
import os
import secrets
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

log = logging.getLogger("screen-time")

STATE_DIR = os.environ.get("SCREEN_TIME_STATE", "/var/lib/screen-time")
RUN_DIR = os.environ.get("SCREEN_TIME_RUN", "/run/screen-time")
SOCKET = os.path.join(RUN_DIR, "sock")
STATUS_FILE = os.path.join(RUN_DIR, "status.json")
BAR_FILE = os.path.join(RUN_DIR, "bar")
SPEECH_DIR = os.path.join(STATE_DIR, "speech")

TICK = 5  # seconds between checks
SAVE_EVERY = 30  # seconds between state saves (fewer SSD writes)
HISTORY_DAYS = 60

# ------------------------------------------------------------------- config

DEFAULT_CONFIG = {
    "user": "kid",
    "minutes": {"weekday": 60, "weekend": 90},
    "morning": "07:00",
    "screensOff": {"weekday": "18:30", "weekend": "19:00"},
    "weekendDays": ["Sat", "Sun"],
    "windDown": 20,
    "warnings": [10, 5, 1],
    "breaks": {"every": 30, "length": 5},
    "idleMinutes": 10,
    "sleepAfter": 10,
    "closeApps": ["firefox", "tuxpaint", "gcompris-qt", "sketchbook", "zathura", "mpv"],
    "speakUrl": "",
    "colours": {
        "fg": "#ffffff", "dim": "#3e3549", "mint": "#74dfc4",
        "yellow": "#ffe261", "red": "#ff3e7b", "purple": "#b381c5",
    },
}

DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def load_config(path=None):
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    path = path or os.environ.get("SCREEN_TIME_CONFIG")
    if path:
        with open(path) as f:
            for k, v in json.load(f).items():
                if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                    cfg[k].update(v)
                else:
                    cfg[k] = v
    return cfg


def hhmm(s):
    h, m = s.split(":")
    return dt.time(int(h), int(m))


def is_weekend(cfg, day):
    return DAY_NAMES[day.weekday()] in cfg["weekendDays"]


def day_kind(cfg, day):
    return "weekend" if is_weekend(cfg, day) else "weekday"


def allowance_minutes(cfg, day):
    return int(cfg["minutes"][day_kind(cfg, day)])


def screens_off_at(cfg, day):
    """The screens-off time for `day`, or None for no screens-off time."""
    s = cfg["screensOff"][day_kind(cfg, day)]
    return dt.datetime.combine(day, hhmm(s)) if s else None


def morning_at(cfg, day):
    s = cfg.get("morning")
    return dt.datetime.combine(day, hhmm(s)) if s else None


# -------------------------------------------------------------------- state


def fresh_day(day):
    return {
        "day": day.isoformat(),
        "used": 0.0,  # seconds counted today
        "bonus": 0.0,  # extra seconds granted today
        "stretch": 0.0,  # seconds of use since her last break
        "rest": 0.0,  # seconds of no use since then (a long rest counts as a break)
        "breakUntil": None,  # timestamp
        "windowUntil": None,  # timestamp: morning/screens-off rules lifted until then
        "paused": None,  # "day" (no limits today) or a timestamp (no limits until then)
        "warned": [],  # warnings already given today, e.g. "allowance-5"
        "lockedSince": None,
        "sleptForLock": False,
    }


def new_state():
    return {"today": None, "history": {}, "lastWall": 0.0, "pin": None,
            "pinFails": 0, "pinBlockedUntil": 0.0, "events": [], "eventId": 0}


def roll_day(state, day):
    """Start a new day's counters, keeping yesterday's minutes in the history."""
    t = state.get("today")
    if t and t["day"] == day.isoformat():
        return False
    if t:
        state["history"][t["day"]] = round(t["used"] / 60)
        for k in sorted(state["history"])[:-HISTORY_DAYS]:
            del state["history"][k]
    state["today"] = fresh_day(day)
    return True


def add_event(state, kind, **kw):
    state["eventId"] += 1
    state["events"] = (state["events"] + [dict(id=state["eventId"], kind=kind, **kw)])[-20:]


# ---------------------------------------------------------------- evaluate


def evaluate(cfg, state, now):
    """What the screen should do right now. Pure: reads `state`, changes nothing.

    now: a naive local datetime (the trusted one, see Clock).

    Returns a dict:
      mode      "free" (no limits), "on" (counting), "break", or "locked"
      reason    for "locked": "morning", "bedtime" or "allowance"
      left      seconds of screen time left today (None when free)
      limit     what runs out first: "allowance" or "bedtime"
      until     for "break"/"morning": timestamp it ends
      windDown  0..1 how far into the wind-down before screens-off (or None)
    """
    t = state["today"]
    ts = now.timestamp()
    day = now.date()

    paused = t["paused"]
    if paused == "day" or (isinstance(paused, (int, float)) and paused > ts):
        return {"mode": "free", "reason": None, "left": None, "limit": None,
                "until": paused if paused != "day" else None, "windDown": None}

    window_until = t["windowUntil"] or 0
    lifted = window_until > ts

    left_allow = allowance_minutes(cfg, day) * 60 + t["bonus"] - t["used"]

    off = screens_off_at(cfg, day)
    if off is not None:
        off_ts = max(off.timestamp(), window_until)
        left_bed = off_ts - ts
    else:
        left_bed = None

    morning = morning_at(cfg, day)
    if morning is not None and now < morning and not lifted:
        return {"mode": "locked", "reason": "morning", "left": 0, "limit": None,
                "until": morning.timestamp(), "windDown": None}
    if left_bed is not None and left_bed <= 0:
        return {"mode": "locked", "reason": "bedtime", "left": 0, "limit": "bedtime",
                "until": None, "windDown": 1.0}
    if left_allow <= 0:
        return {"mode": "locked", "reason": "allowance", "left": 0, "limit": "allowance",
                "until": None, "windDown": None}

    if left_bed is not None and left_bed < left_allow:
        left, limit = left_bed, "bedtime"
    else:
        left, limit = left_allow, "allowance"

    wind = None
    wd = cfg.get("windDown") or 0
    if left_bed is not None and wd > 0 and left_bed <= wd * 60:
        wind = round(1 - left_bed / (wd * 60), 3)

    if t["breakUntil"] and t["breakUntil"] > ts:
        return {"mode": "break", "reason": None, "left": left, "limit": limit,
                "until": t["breakUntil"], "windDown": wind}

    return {"mode": "on", "reason": None, "left": left, "limit": limit,
            "until": None, "windDown": wind}


def step(cfg, state, now, dt_s, using):
    """Advance the state by dt_s seconds. `using`: she is at the screen
    (her session is active and she isn't idle). Returns evaluate()'s result
    after the step. Adds events for warnings, locks, unlocks and breaks."""
    rolled = roll_day(state, now.date())
    t = state["today"]
    before = evaluate(cfg, state, now)

    if before["mode"] == "on" and using:
        t["used"] += dt_s
        t["stretch"] += dt_s
        t["rest"] = 0.0
    elif before["mode"] in ("on", "free"):
        # Away from the screen: a rest as long as a break counts as one.
        t["rest"] += dt_s
        if t["rest"] >= cfg["breaks"]["length"] * 60:
            t["stretch"] = 0.0

    ts = now.timestamp()
    # Break over?
    if t["breakUntil"] and t["breakUntil"] <= ts:
        t["breakUntil"] = None
        t["stretch"] = 0.0
        add_event(state, "break-over")

    after = evaluate(cfg, state, now)

    # Time for a wiggle break? Not when the day ends within the next ten minutes.
    every, length = cfg["breaks"]["every"], cfg["breaks"]["length"]
    if (after["mode"] == "on" and every and length and t["stretch"] >= every * 60
            and after["left"] > length * 60 + 10 * 60):
        t["breakUntil"] = ts + length * 60
        t["stretch"] = 0.0
        add_event(state, "break", minutes=length)
        after = evaluate(cfg, state, now)

    # Warnings, each once a day per limit; given back if more time is granted.
    if after["mode"] in ("on", "break") and after["left"] is not None:
        mins_left = after["left"] / 60
        for w in sorted(cfg["warnings"], reverse=True):
            key = f"{after['limit']}-{w}"
            if mins_left <= w and key not in t["warned"]:
                # Skip warnings that were already overtaken (e.g. after a reboot).
                # Only near its moment: after a reboot with 3 minutes left
                # she hears the one-minute warning, not "ten more minutes".
                smaller = [x for x in cfg["warnings"] if x < w and mins_left <= x]
                t["warned"].append(key)
                if not smaller and mins_left > w - 1:
                    add_event(state, "warn", minutes=w, limit=after["limit"])
        t["warned"] = [k for k in t["warned"]
                       if mins_left <= int(k.rsplit("-", 1)[1]) + 0.5]

    # Lock / unlock transitions.
    was_locked = t["lockedSince"] is not None
    if after["mode"] == "locked" and not was_locked:
        t["lockedSince"] = ts
        t["sleptForLock"] = False
        if not rolled:  # a new day that starts locked (midnight) isn't news
            add_event(state, "locked", reason=after["reason"])
    elif after["mode"] != "locked" and was_locked:
        t["lockedSince"] = None
        add_event(state, "unlocked")
    return after


# ------------------------------------------------------------ parent actions


def grant(cfg, state, now, minutes):
    """She gets `minutes` more from now, whatever was stopping her: the
    allowance, screens-off, the morning rule or a break."""
    roll_day(state, now.date())
    t = state["today"]
    ts = now.timestamp()
    secs = minutes * 60
    t["breakUntil"] = None
    t["stretch"] = 0.0
    day = now.date()
    left_allow = allowance_minutes(cfg, day) * 60 + t["bonus"] - t["used"]
    if left_allow < secs:
        t["bonus"] += secs - max(0.0, left_allow)
    off = screens_off_at(cfg, day)
    morning = morning_at(cfg, day)
    if (off is not None and ts + secs > max(off.timestamp(), t["windowUntil"] or 0)) or \
            (morning is not None and now < morning):
        t["windowUntil"] = max(t["windowUntil"] or 0, ts + secs)
    add_event(state, "granted", minutes=minutes)


def stop_now(cfg, state, now):
    """Screen time is over for today (e.g. dinner is ready)."""
    roll_day(state, now.date())
    t = state["today"]
    t["paused"] = None
    t["windowUntil"] = None
    t["breakUntil"] = None
    # Negative when she still had minutes: today's allowance ends now.
    t["bonus"] = t["used"] - allowance_minutes(cfg, now.date()) * 60


def pause(state, now, until=None):
    """No limits for the rest of today (until=None) or until a timestamp."""
    roll_day(state, now.date())
    state["today"]["paused"] = "day" if until is None else until
    state["today"]["breakUntil"] = None
    add_event(state, "free")


def resume(state, now):
    roll_day(state, now.date())
    state["today"]["paused"] = None


def reset_today(state, now):
    state["today"] = None
    roll_day(state, now.date())


# --------------------------------------------------------------------- PIN


def hash_pin(pin, salt=None):
    salt = salt or secrets.token_hex(16)
    h = hashlib.scrypt(pin.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()
    return {"salt": salt, "hash": h}


def check_pin(state, pin, now_ts):
    """True if `pin` is right. Five wrong tries lock the PIN pad for ten minutes."""
    p = state.get("pin")
    if not p or not isinstance(pin, str) or not pin.isdigit():
        return False
    if state["pinBlockedUntil"] > now_ts:
        return False
    ok = hmac.compare_digest(hash_pin(pin, p["salt"])["hash"], p["hash"])
    if ok:
        state["pinFails"] = 0
    else:
        state["pinFails"] += 1
        if state["pinFails"] >= 5:
            state["pinFails"] = 0
            state["pinBlockedUntil"] = now_ts + 600
    return ok


# ----------------------------------------------------------------- speech
# Every line is fixed here; llama's Clock & Calendar server only reads it out
# in the tutor's voice (GET <tutor>/clock/speak?text=...). The daemon fetches
# them all while llama is reachable and keeps them, so they work offline.


def number_words(n):
    words = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight",
             "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen",
             "sixteen", "seventeen", "eighteen", "nineteen"]
    tens = {20: "twenty", 30: "thirty", 40: "forty", 50: "fifty", 60: "sixty",
            70: "seventy", 80: "eighty", 90: "ninety"}
    if n < 20:
        return words[n]
    if n < 100:
        return tens[n - n % 10] + ("" if n % 10 == 0 else "-" + words[n % 10])
    return str(n)


def minutes_phrase(n):
    if n == 1:
        return "one more minute"
    return f"{number_words(n)} more minutes"


def left_choices():
    return list(range(1, 11)) + list(range(15, 125, 5))


def phrases(cfg):
    p = {
        "done-allowance": "All done for today! The screen needs a rest now. "
                          "Let's go and play, draw, or read a book together.",
        "done-bedtime": "The screen is going to sleep now. Goodnight, and sweet dreams!",
        "done-morning": "Good morning! The screen is still asleep. It will wake up a bit later.",
        "break": "Wiggle break! Stand up, stretch up high, and wiggle like a jelly. "
                 "The screen will be back in a few minutes.",
        "break-over": "Welcome back! The screen is ready again.",
        "granted": "Hooray! A little more time.",
        "free": "No timer today. Have fun!",
        "left-lots": "There is lots of time left.",
    }
    for w in cfg["warnings"]:
        cap = minutes_phrase(w).capitalize()
        if w <= 1:
            p[f"warn-allowance-{w}"] = f"{cap}. Time to finish up and say goodbye."
            p[f"warn-bedtime-{w}"] = f"{cap}, then the screen goes to sleep. Time to say goodnight."
        else:
            p[f"warn-allowance-{w}"] = f"{cap} of screen time. Start thinking about finishing up."
            p[f"warn-bedtime-{w}"] = f"{cap}, then it's nearly bedtime and the screen goes to sleep."
    for n in left_choices():
        p[f"left-{n}"] = f"You have {minutes_phrase(n).replace('more ', '')} of screen time left."
    return p


def speech_file(key, text):
    digest = hashlib.sha256(text.encode()).hexdigest()[:10]
    return os.path.join(SPEECH_DIR, f"{key}-{digest}.mp3")


def fetch_speech(cfg):
    """Fetch every line not yet on disk. Returns how many are still missing."""
    url = cfg.get("speakUrl")
    missing = 0
    for key, text in phrases(cfg).items():
        path = speech_file(key, text)
        if os.path.exists(path):
            continue
        if not url:
            missing += 1
            continue
        try:
            q = url + ("&" if "?" in url else "?") + urllib.parse.urlencode({"text": text})
            with urllib.request.urlopen(q, timeout=60) as r:
                data = r.read()
            if not data.startswith((b"ID3", b"\xff")):
                raise ValueError("not an MP3")
            tmp = path + ".tmp"
            with open(tmp, "wb") as f:
                f.write(data)
            os.chmod(tmp, 0o644)
            os.replace(tmp, path)
        except Exception as e:  # noqa: BLE001 - offline is normal
            log.info("speech for %s not fetched yet: %s", key, e)
            missing += 1
            if isinstance(e, (urllib.error.URLError, TimeoutError, OSError)):
                return missing + 1  # llama unreachable: try again later
    return missing


def speech_index(cfg):
    out = {}
    for key, text in phrases(cfg).items():
        path = speech_file(key, text)
        if os.path.exists(path):
            out[key] = path
    return out


# -------------------------------------------------------------------- bar


def bar_markup(cfg, ev):
    """The top bar's countdown, for a child who can't read yet:
       ☀️ + five blocks for the day's time (like the volume bar), and in the
       last ten minutes a dot for every minute left: 🟡, then 🔴 for the last two.
       🌙 instead of ☀️ when screens-off is what runs out first.
       🤸 during a break, 🔓 when there is no limit today."""
    c = cfg["colours"]
    if ev["mode"] == "free":
        return "<fn=1>🔓</fn>"
    if ev["mode"] == "locked":
        icon = {"bedtime": "🌙", "morning": "🌅"}.get(ev["reason"], "😴")
        return f"<fn=1>{icon}</fn>"
    if ev["mode"] == "break":
        return "<fn=1>🤸</fn>"
    icon = "🌙" if ev["limit"] == "bedtime" else "☀️"
    left_min = ev["left"] / 60
    if left_min > 10:
        total = max(allowance_minutes(cfg, dt.date.today()), 1)
        lvl = max(1, min(5, round(left_min / total * 5)))
        return (f"<fn=1>{icon}</fn> <fc={c['mint']}>{'▮' * lvl}</fc>"
                f"<fc={c['dim']}>{'▮' * (5 - lvl)}</fc>")
    dots = max(1, int(left_min + 0.999))  # 9.2 minutes left shows 10 dots
    dot = "🔴" if dots <= 2 else "🟡"
    return f"<fn=1>{icon} {dot * dots}</fn>"


# ------------------------------------------------------------------ Clock


class Clock:
    """A wall clock that never goes backwards, so setting the time back
    can't undo bedtime or give a day's minutes again. Within a run it moves on
    with the monotonic clock even if the wall clock is wound back; across
    reboots it never goes below the last time it saw (saved in the state).
    `screen-time clock-reset` clears that if the clock was ever set far ahead
    by mistake."""

    def __init__(self, last_wall):
        self.base_wall = max(time.time(), last_wall or 0)
        self.base_mono = time.monotonic()

    def now_ts(self):
        wall = time.time()
        mono_based = self.base_wall + (time.monotonic() - self.base_mono)
        ts = max(wall, mono_based)
        if wall >= mono_based - 1:
            # The wall clock is fine (or was set forward, e.g. by NTP): follow it.
            self.base_wall, self.base_mono = wall, time.monotonic()
        return ts


# ----------------------------------------------------------------- daemon


def atomic_write(path, text, mode=0o644):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        f.write(text)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def peer_uid(conn):
    creds = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
    return struct.unpack("3i", creds)[1]


class Daemon:
    def __init__(self, cfg):
        self.cfg = cfg
        self.lock = threading.RLock()
        self.state = self.load()
        self.clock = Clock(self.state["lastWall"])
        self.last_mono = time.monotonic()
        self.last_save = 0.0
        self.idle_ms = None
        self.idle_at = 0.0
        self.agent_at = 0.0
        self.pin_request = 0
        self.suspended_idle_at = 0.0
        self.ev = None
        self.speech = {}
        self.dirty = True

    # ---- persistence
    def load(self):
        path = os.path.join(STATE_DIR, "state.json")
        try:
            with open(path) as f:
                s = json.load(f)
            base = new_state()
            base.update(s)
            return base
        except FileNotFoundError:
            return new_state()
        except (OSError, ValueError) as e:
            # A broken state file must not mean "no limits": start the day over
            # but keep the time-of-day rules.
            log.error("state unreadable (%s); starting fresh", e)
            return new_state()

    def save(self, force=False):
        mono = time.monotonic()
        if not force and mono - self.last_save < SAVE_EVERY:
            return
        self.last_save = mono
        self.state["lastWall"] = self.clock.now_ts()
        atomic_write(os.path.join(STATE_DIR, "state.json"), json.dumps(self.state), 0o600)

    def now(self):
        return dt.datetime.fromtimestamp(self.clock.now_ts())

    # ---- her session
    def session_active(self):
        user = self.cfg["user"]
        try:
            out = subprocess.run(
                ["loginctl", "show-user", user, "--property=State", "--value"],
                capture_output=True, text=True, timeout=5).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return True  # can't tell: count it
        return out == "active"

    def using(self):
        if not self.session_active():
            return False
        fresh = time.monotonic() - self.idle_at < 3 * TICK + 10
        if fresh and self.idle_ms is not None:
            return self.idle_ms < self.cfg["idleMinutes"] * 60_000
        return True  # agent not reporting: count it

    # ---- enforcement
    def close_apps(self):
        """Close her apps while the screen is locked (the overlay already
        covers them; this stops sound and works even without the overlay)."""
        user = self.cfg["user"]
        for name in self.cfg["closeApps"]:
            # CONT too: the overlay pauses them (SIGSTOP), and a paused
            # process only acts on TERM once it runs again.
            for sig in ("-TERM", "-CONT"):
                subprocess.run(["pkill", sig, "-u", user, "-x", name],
                               capture_output=True, timeout=5)

    def enforce(self, ev):
        t = self.state["today"]
        agent_ok = time.monotonic() - self.agent_at < 60
        if ev["mode"] == "locked":
            locked_for = self.clock.now_ts() - (t["lockedSince"] or self.clock.now_ts())
            # A minute for the overlay's goodbye, then close her apps.
            if locked_for >= 60 or not agent_ok:
                self.close_apps()
            sleep_after = self.cfg["sleepAfter"]
            if (sleep_after and locked_for >= sleep_after * 60 and not t["sleptForLock"]
                    and self.session_active()):
                t["sleptForLock"] = True
                self.dirty = True
                log.info("locked for %d min: suspending", sleep_after)
                self.suspended_idle_at = self.idle_at
                subprocess.run(["systemctl", "suspend"], capture_output=True, timeout=30)
        elif ev["mode"] == "break" and not agent_ok:
            self.close_apps()
        # After waking up from that suspend she gets the overlay again, and the
        # laptop sleeps again after another sleepAfter minutes.
        if ev["mode"] == "locked" and t["sleptForLock"]:
            # (an idle report from after the suspend, showing she touched it)
            if self.idle_at > self.suspended_idle_at and self.idle_ms is not None \
                    and self.idle_ms < 60_000:
                t["sleptForLock"] = False
                t["lockedSince"] = self.clock.now_ts()

    # ---- the loop
    def tick(self):
        with self.lock:
            mono = time.monotonic()
            dt_s = min(mono - self.last_mono, 3 * TICK)  # never a big jump
            self.last_mono = mono
            now = self.now()
            using = self.using()
            self.ev = step(self.cfg, self.state, now, dt_s, using)
            self.enforce(self.ev)
            self.publish()
            self.save(force=self.dirty)
            self.dirty = False

    def status(self):
        ev = self.ev or evaluate(self.cfg, self.state, self.now())
        t = self.state["today"]
        day = self.now().date()
        off = screens_off_at(self.cfg, day)
        return {
            **ev,
            "now": self.clock.now_ts(),
            "usedMinutes": round(t["used"] / 60, 1),
            "allowanceMinutes": allowance_minutes(self.cfg, day) + round(t["bonus"] / 60),
            "screensOff": (max(off.timestamp(), t["windowUntil"] or 0) if off else None),
            "events": self.state["events"],
            "pinRequest": self.pin_request,
            "pinSet": bool(self.state.get("pin")),
            "breakLength": self.cfg["breaks"]["length"] * 60,
            "speech": self.speech,
        }

    def publish(self):
        atomic_write(STATUS_FILE, json.dumps(self.status()))
        atomic_write(BAR_FILE, bar_markup(self.cfg, self.ev) + "\n")

    def speech_loop(self):
        while True:
            try:
                missing = fetch_speech(self.cfg)
            except Exception as e:  # noqa: BLE001
                log.warning("speech fetch: %s", e)
                missing = 1
            with self.lock:
                self.speech = speech_index(self.cfg)
            time.sleep(120 if missing else 6 * 3600)

    def run(self):
        os.makedirs(SPEECH_DIR, exist_ok=True)
        os.chmod(SPEECH_DIR, 0o755)
        os.makedirs(RUN_DIR, exist_ok=True)
        os.chmod(RUN_DIR, 0o755)
        self.speech = speech_index(self.cfg)
        self.tick()
        threading.Thread(target=self.speech_loop, daemon=True).start()
        threading.Thread(target=self.serve, daemon=True).start()

        def stop(*_):
            with self.lock:
                self.save(force=True)
            sys.exit(0)

        signal.signal(signal.SIGTERM, stop)
        while True:
            time.sleep(TICK)
            try:
                self.tick()
            except Exception:  # noqa: BLE001 - keep enforcing
                log.exception("tick failed")

    # ---- the socket
    def serve(self):
        try:
            os.unlink(SOCKET)
        except FileNotFoundError:
            pass
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(SOCKET)
        os.chmod(SOCKET, 0o666)  # her agent and bar buttons talk here too
        srv.listen(8)
        while True:
            conn, _ = srv.accept()
            threading.Thread(target=self.handle, args=(conn,), daemon=True).start()

    def handle(self, conn):
        with conn:
            conn.settimeout(10)
            try:
                uid = peer_uid(conn)
                data = b""
                while not data.endswith(b"\n") and len(data) < 4096:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    data += chunk
                req = json.loads(data or b"{}")
                reply = self.command(req, root=(uid == 0))
            except Exception as e:  # noqa: BLE001
                reply = {"ok": False, "error": str(e)}
            conn.sendall((json.dumps(reply) + "\n").encode())

    def command(self, req, root):
        cmd = req.get("cmd")
        with self.lock:
            now = self.now()
            # Anyone (her agent and bar buttons):
            if cmd == "status":
                return {"ok": True, **self.status()}
            if cmd == "idle":
                self.idle_ms = int(req.get("ms", 0))
                self.idle_at = self.agent_at = time.monotonic()
                return {"ok": True}
            if cmd == "history":
                h = dict(self.state["history"])
                h[self.state["today"]["day"]] = round(self.state["today"]["used"] / 60)
                return {"ok": True, "history": h}
            if cmd == "grownup":
                self.pin_request = time.time()
                self.publish()
                return {"ok": True}
            # With the parent's PIN (the overlay's grown-up pad) or as root:
            if cmd in ("pin-check", "add", "pause", "resume", "stop", "reset"):
                if not root:
                    ok = check_pin(self.state, req.get("pin"), now.timestamp())
                    self.dirty = True
                    if not ok:
                        self.save(force=True)
                        blocked = self.state["pinBlockedUntil"] > now.timestamp()
                        return {"ok": False, "error": "wrong PIN", "blocked": blocked}
                    if cmd == "pin-check":
                        return {"ok": True}
                if cmd == "add":
                    grant(self.cfg, self.state, now, int(req["minutes"]))
                elif cmd == "pause":
                    pause(self.state, now, req.get("until"))
                elif cmd == "resume":
                    resume(self.state, now)
                elif cmd == "stop":
                    stop_now(self.cfg, self.state, now)
                elif cmd == "reset":
                    reset_today(self.state, now)
                self.dirty = True
                self.tick()
                return {"ok": True, **self.status()}
            # Root only:
            if not root:
                return {"ok": False, "error": "run it with sudo"}
            if cmd == "set-pin":
                pin = str(req.get("pin", ""))
                if not (pin.isdigit() and 4 <= len(pin) <= 8):
                    return {"ok": False, "error": "the PIN must be 4 to 8 digits"}
                self.state["pin"] = hash_pin(pin)
                self.state["pinFails"] = 0
                self.state["pinBlockedUntil"] = 0.0
            elif cmd == "clear-pin":
                self.state["pin"] = None
            elif cmd == "clock-reset":
                self.state["lastWall"] = 0.0
                self.clock = Clock(0.0)
            else:
                return {"ok": False, "error": f"unknown command {cmd!r}"}
            self.dirty = True
            self.save(force=True)
            return {"ok": True}


# -------------------------------------------------------------------- CLI

USAGE = """screen-time: her daily screen time on this laptop.

  screen-time                  how much she has used and has left
  sudo screen-time add 15      15 more minutes from now (also lifts screens-off,
                               the morning rule or a break for those minutes)
  sudo screen-time pause       no limits for the rest of today
  sudo screen-time pause 2h    no limits for 2 hours (or 45m, or until 17:30)
  sudo screen-time resume      limits back on
  sudo screen-time stop        screen time is over for today, right now
  sudo screen-time reset       today starts again from zero
  sudo screen-time set-pin     the grown-up PIN for the 🔑 pad on her screen
  sudo screen-time clear-pin   turn the 🔑 pad off
  screen-time week             minutes used, day by day (last 14 days;
                               --json: every day kept, for scripts)
  sudo screen-time clock-reset forget the latest time seen (only if the
                               clock was once set far ahead by mistake)

From llama:  ssh kidbook sudo screen-time add 15
The allowance, times and breaks are in hosts/kidbook/settings.nix (screenTime).
"""


def call(req):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(15)
    try:
        s.connect(SOCKET)
    except OSError:
        sys.exit("screen-time: the screen-time service isn't running "
                 "(systemctl status screen-time)")
    with s:
        s.sendall((json.dumps(req) + "\n").encode())
        data = b""
        while not data.endswith(b"\n"):
            chunk = s.recv(65536)
            if not chunk:
                break
            data += chunk
    return json.loads(data)


def fmt_minutes(secs):
    m = int(round(secs / 60))
    h, m = divmod(m, 60)
    return f"{h} h {m:02d} min" if h else f"{m} min"


def fmt_time(ts):
    return dt.datetime.fromtimestamp(ts).strftime("%H:%M")


def print_status(r):
    mode = r["mode"]
    print(f"Used today: {fmt_minutes(r['usedMinutes'] * 60)} of {r['allowanceMinutes']} min")
    if r.get("screensOff"):
        print(f"Screens off: {fmt_time(r['screensOff'])}")
    if mode == "free":
        until = r.get("until")
        print("No limits " + (f"until {fmt_time(until)}" if until else "for the rest of today"))
    elif mode == "locked":
        why = {"morning": "too early (morning rule)", "bedtime": "after screens-off",
               "allowance": "today's minutes are used up"}[r["reason"]]
        print(f"Locked: {why}")
    elif mode == "break":
        print(f"Wiggle break until {fmt_time(r['until'])}; "
              f"{fmt_minutes(r['left'])} left after it")
    else:
        what = "until screens-off" if r["limit"] == "bedtime" else "of today's minutes"
        print(f"Left: {fmt_minutes(r['left'])} {what}")
    if r.get("windDown") is not None and mode != "locked":
        print("Winding down (warmer screen) for bedtime")
    if not r.get("pinSet"):
        print("No grown-up PIN set (sudo screen-time set-pin)")


def parse_until(arg, now):
    a = arg.strip().lower()
    if a in ("", "today"):
        return None
    if ":" in a:
        t = dt.datetime.combine(now.date(), hhmm(a))
        if t <= now:
            t += dt.timedelta(days=1)
        return t.timestamp()
    if a.endswith("h"):
        return now.timestamp() + float(a[:-1]) * 3600
    if a.endswith("m"):
        return now.timestamp() + float(a[:-1]) * 60
    return now.timestamp() + float(a) * 60


def play(path):
    mpv = os.environ.get("SCREEN_TIME_MPV", "mpv")
    subprocess.Popen([mpv, "--no-video", "--really-quiet", "--no-terminal", path],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


def say_left(r):
    """Her bar button: says how long is left (rounded the way she'd say it)."""
    speech = r.get("speech", {})
    if r["mode"] == "free":
        key = "free"
    elif r["mode"] == "locked":
        key = "done-" + r["reason"]
    elif r["mode"] == "break":
        key = "break"
    else:
        m = r["left"] / 60
        if m <= 10:
            key = f"left-{max(1, round(m))}"
        else:
            n = min(left_choices(), key=lambda c: abs(c - m))
            key = f"left-{n}" if m <= 122 else "left-lots"
    if key in speech:
        play(speech[key])
    else:
        chime = os.environ.get("SCREEN_TIME_CHIME")
        if chime:
            play(chime)


def main(argv):
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    cmd = argv[1] if len(argv) > 1 else "status"
    if cmd == "daemon":
        Daemon(load_config()).run()
        return
    if cmd in ("-h", "--help", "help"):
        print(USAGE)
        return
    if cmd == "status":
        print_status(call({"cmd": "status"}))
        return
    if cmd == "say-left":
        say_left(call({"cmd": "status"}))
        return
    if cmd == "grownup":
        call({"cmd": "grownup"})
        return
    if cmd == "week":
        r = call({"cmd": "history"})
        if not r.get("ok"):
            sys.exit(f"screen-time: {r.get('error')}")
        if "--json" in argv:  # for llama's weekly note: {"2026-12-16": 42, ...}
            print(json.dumps(dict(sorted(r["history"].items()))))
            return
        for day, mins in sorted(r["history"].items())[-14:]:
            d = dt.date.fromisoformat(day)
            print(f"{d:%a %d %b}  {mins:4d} min  {'▮' * (mins // 10)}")
        return

    req = {"cmd": cmd}
    if cmd == "add":
        if len(argv) < 3:
            sys.exit("usage: sudo screen-time add MINUTES")
        req["minutes"] = int(argv[2].rstrip("m"))
    elif cmd == "pause":
        req["until"] = parse_until(argv[2] if len(argv) > 2 else "", dt.datetime.now())
    elif cmd == "set-pin":
        pin = getpass.getpass("New PIN (4-8 digits): ")
        if getpass.getpass("Again: ") != pin:
            sys.exit("screen-time: the PINs don't match")
        req["pin"] = pin
    elif cmd not in ("resume", "stop", "reset", "clear-pin", "clock-reset"):
        print(USAGE, file=sys.stderr)
        sys.exit(2)
    if os.geteuid() != 0:
        sys.exit(f"screen-time: run it with sudo: sudo screen-time {' '.join(argv[1:])}")
    r = call(req)
    if not r.get("ok"):
        sys.exit(f"screen-time: {r.get('error')}")
    if "mode" in r:
        print_status(r)
    else:
        print("Done.")


if __name__ == "__main__":
    main(sys.argv)
