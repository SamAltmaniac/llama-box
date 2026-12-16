"""Tests for the screen-time rules (pure parts of screen_time.py).

Run: python3 -m unittest modules/screen-time/test_screen_time.py
"""

import datetime as dt
import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import screen_time as st  # noqa: E402

# A Wednesday and a Saturday.
WED = dt.date(2026, 12, 16)
SAT = dt.date(2026, 12, 19)


def at(day, hh, mm=0, ss=0):
    return dt.datetime.combine(day, dt.time(hh, mm, ss))


def cfg(**kw):
    c = st.load_config()
    c.update(kw)
    return c


def run(c, state, start, minutes, using=True, tick=5):
    """Step `minutes` of time from `start`; return the last result and events."""
    now = start
    ev = None
    for _ in range(int(minutes * 60 / tick)):
        now += dt.timedelta(seconds=tick)
        ev = st.step(c, state, now, tick, using)
    return ev, now


def kinds(state):
    return [(e["kind"], e.get("minutes"), e.get("limit") or e.get("reason")) for e in state["events"]]


class Allowance(unittest.TestCase):
    def test_counts_down_and_locks(self):
        c = cfg(breaks={"every": 0, "length": 5})
        s = st.new_state()
        ev, now = run(c, s, at(WED, 9), 59)
        self.assertEqual(ev["mode"], "on")
        self.assertAlmostEqual(ev["left"], 60, delta=6)
        ev, now = run(c, s, now, 1.5)
        self.assertEqual(ev["mode"], "locked")
        self.assertEqual(ev["reason"], "allowance")
        self.assertIn(("warn", 10, "allowance"), kinds(s))
        self.assertIn(("warn", 5, "allowance"), kinds(s))
        self.assertIn(("warn", 1, "allowance"), kinds(s))
        self.assertIn(("locked", None, "allowance"), kinds(s))

    def test_idle_time_not_counted(self):
        c = cfg(breaks={"every": 0, "length": 5})
        s = st.new_state()
        ev, _ = run(c, s, at(WED, 9), 120, using=False)
        self.assertEqual(ev["mode"], "on")
        self.assertEqual(s["today"]["used"], 0)

    def test_weekend_allowance(self):
        c = cfg(breaks={"every": 0, "length": 5})
        s = st.new_state()
        ev, _ = run(c, s, at(SAT, 9), 61)
        self.assertEqual(ev["mode"], "on")
        ev, _ = run(c, s, at(SAT, 10, 1), 30)
        self.assertEqual(ev["mode"], "locked")

    def test_new_day_new_minutes_and_history(self):
        c = cfg(breaks={"every": 0, "length": 5})
        s = st.new_state()
        run(c, s, at(WED, 9), 70)
        self.assertEqual(st.evaluate(c, s, at(WED, 12))["mode"], "locked")
        ev = st.step(c, s, at(WED + dt.timedelta(days=1), 9), 5, True)
        self.assertEqual(ev["mode"], "on")
        self.assertEqual(s["history"][WED.isoformat()], 60)
        # A day that starts locked (midnight, before the morning) is not announced.
        n = len(s["events"])
        st.step(c, s, at(WED + dt.timedelta(days=2), 0, 1), 5, True)
        self.assertEqual(len(s["events"]), n)


class Bedtime(unittest.TestCase):
    def test_bedtime_wins_when_sooner(self):
        c = cfg(breaks={"every": 0, "length": 5})
        s = st.new_state()
        ev = st.step(c, s, at(WED, 18, 10), 5, True)
        self.assertEqual(ev["limit"], "bedtime")
        self.assertAlmostEqual(ev["left"], 20 * 60, delta=1)
        self.assertAlmostEqual(ev["windDown"], 0.0, delta=0.01)
        ev = st.step(c, s, at(WED, 18, 20), 5, True)
        self.assertAlmostEqual(ev["windDown"], 0.5, delta=0.01)
        ev, _ = run(c, s, at(WED, 18, 20), 11)
        self.assertEqual(ev["mode"], "locked")
        self.assertEqual(ev["reason"], "bedtime")
        self.assertIn(("warn", 10, "bedtime"), kinds(s))

    def test_weekend_bedtime_later(self):
        c = cfg()
        s = st.new_state()
        st.roll_day(s, SAT)
        self.assertEqual(st.evaluate(c, s, at(SAT, 18, 45))["mode"], "on")
        self.assertEqual(st.evaluate(c, s, at(SAT, 19, 1))["mode"], "locked")

    def test_morning(self):
        c = cfg()
        s = st.new_state()
        st.roll_day(s, WED)
        ev = st.evaluate(c, s, at(WED, 6, 30))
        self.assertEqual((ev["mode"], ev["reason"]), ("locked", "morning"))
        self.assertEqual(st.evaluate(c, s, at(WED, 7, 0))["mode"], "on")

    def test_no_screens_off(self):
        c = cfg(screensOff={"weekday": None, "weekend": None}, morning=None)
        s = st.new_state()
        st.roll_day(s, WED)
        ev = st.evaluate(c, s, at(WED, 23, 30))
        self.assertEqual((ev["mode"], ev["limit"]), ("on", "allowance"))
        self.assertIsNone(ev["windDown"])


class Breaks(unittest.TestCase):
    def test_wiggle_break_after_30(self):
        c = cfg()
        s = st.new_state()
        ev, now = run(c, s, at(WED, 9), 30.1)
        self.assertEqual(ev["mode"], "break")
        used = s["today"]["used"]
        ev, now = run(c, s, now, 4.5)
        self.assertEqual(ev["mode"], "break")
        self.assertEqual(s["today"]["used"], used)  # a break isn't screen time
        ev, now = run(c, s, now, 1)
        self.assertEqual(ev["mode"], "on")
        self.assertIn(("break", 5, None), kinds(s))
        self.assertIn(("break-over", None, None), kinds(s))

    def test_rest_counts_as_break(self):
        c = cfg()
        s = st.new_state()
        _, now = run(c, s, at(WED, 9), 25)
        _, now = run(c, s, now, 6, using=False)
        ev, now = run(c, s, now, 20)
        self.assertEqual(ev["mode"], "on")  # stretch restarted after the rest

    def test_no_break_near_the_end(self):
        c = cfg(minutes={"weekday": 38, "weekend": 38})
        s = st.new_state()
        ev, _ = run(c, s, at(WED, 9), 31)
        self.assertEqual(ev["mode"], "on")


class ParentControls(unittest.TestCase):
    def test_add_after_allowance(self):
        c = cfg(breaks={"every": 0, "length": 5})
        s = st.new_state()
        ev, now = run(c, s, at(WED, 9), 61)
        self.assertEqual(ev["mode"], "locked")
        st.grant(c, s, now, 15)
        ev, now = run(c, s, now, 14)
        self.assertEqual(ev["mode"], "on")
        # Warnings come again for the extra time.
        self.assertEqual(sum(1 for k in kinds(s) if k == ("warn", 10, "allowance")), 2)
        ev, _ = run(c, s, now, 1.5)
        self.assertEqual(ev["mode"], "locked")

    def test_add_after_bedtime(self):
        c = cfg(breaks={"every": 0, "length": 5})
        s = st.new_state()
        st.roll_day(s, WED)
        now = at(WED, 18, 40)
        self.assertEqual(st.evaluate(c, s, now)["reason"], "bedtime")
        st.grant(c, s, now, 15)
        ev = st.evaluate(c, s, at(WED, 18, 50))
        self.assertEqual(ev["mode"], "on")
        self.assertEqual(st.evaluate(c, s, at(WED, 18, 56))["mode"], "locked")

    def test_add_in_the_morning(self):
        c = cfg()
        s = st.new_state()
        st.roll_day(s, WED)
        st.grant(c, s, at(WED, 6), 30)
        self.assertEqual(st.evaluate(c, s, at(WED, 6, 20))["mode"], "on")
        self.assertEqual(st.evaluate(c, s, at(WED, 6, 31))["reason"], "morning")

    def test_add_ends_break(self):
        c = cfg()
        s = st.new_state()
        ev, now = run(c, s, at(WED, 9), 30.1)
        self.assertEqual(ev["mode"], "break")
        st.grant(c, s, now, 5)
        self.assertEqual(st.evaluate(c, s, now)["mode"], "on")

    def test_pause_and_resume(self):
        c = cfg()
        s = st.new_state()
        now = at(WED, 20)
        st.pause(s, now)
        self.assertEqual(st.evaluate(c, s, now)["mode"], "free")
        st.resume(s, now)
        self.assertEqual(st.evaluate(c, s, now)["mode"], "locked")
        st.pause(s, now, (now + dt.timedelta(hours=1)).timestamp())
        self.assertEqual(st.evaluate(c, s, at(WED, 20, 30))["mode"], "free")
        self.assertEqual(st.evaluate(c, s, at(WED, 21, 1))["mode"], "locked")

    def test_stop_now(self):
        c = cfg(breaks={"every": 0, "length": 5})
        s = st.new_state()
        _, now = run(c, s, at(WED, 9), 10)
        st.stop_now(c, s, now)
        ev = st.step(c, s, now + dt.timedelta(seconds=5), 5, True)
        self.assertEqual((ev["mode"], ev["reason"]), ("locked", "allowance"))
        st.grant(c, s, now, 10)
        self.assertEqual(st.evaluate(c, s, now)["mode"], "on")

    def test_pin(self):
        s = st.new_state()
        s["pin"] = st.hash_pin("2468")
        self.assertTrue(st.check_pin(s, "2468", 0))
        self.assertFalse(st.check_pin(s, "1111", 0))
        self.assertFalse(st.check_pin(s, None, 0))
        for _ in range(4):
            st.check_pin(s, "0000", 0)
        # Five wrong: blocked for ten minutes, even with the right PIN.
        self.assertFalse(st.check_pin(s, "2468", 1))
        self.assertTrue(st.check_pin(s, "2468", 601))


class ClockTamper(unittest.TestCase):
    def test_wall_clock_wound_back_is_ignored(self):
        with mock.patch.object(st.time, "time", return_value=1_000_000.0), \
                mock.patch.object(st.time, "monotonic", return_value=50.0):
            clock = st.Clock(0)
            self.assertEqual(clock.now_ts(), 1_000_000.0)
        # An hour back on the wall clock, ten seconds later.
        with mock.patch.object(st.time, "time", return_value=996_410.0), \
                mock.patch.object(st.time, "monotonic", return_value=60.0):
            self.assertEqual(clock.now_ts(), 1_000_010.0)

    def test_after_reboot_never_before_last_seen(self):
        with mock.patch.object(st.time, "time", return_value=900_000.0):
            self.assertAlmostEqual(st.Clock(1_000_000.0).now_ts(), 1_000_000.0, delta=1)

    def test_forward_is_followed(self):
        with mock.patch.object(st.time, "time", return_value=1_000_000.0), \
                mock.patch.object(st.time, "monotonic", return_value=50.0):
            clock = st.Clock(0)
        with mock.patch.object(st.time, "time", return_value=1_003_600.0), \
                mock.patch.object(st.time, "monotonic", return_value=55.0):
            self.assertEqual(clock.now_ts(), 1_003_600.0)


class Speech(unittest.TestCase):
    def test_every_warning_and_left_has_a_line(self):
        c = cfg()
        p = st.phrases(c)
        for w in c["warnings"]:
            self.assertIn(f"warn-allowance-{w}", p)
            self.assertIn(f"warn-bedtime-{w}", p)
        for n in st.left_choices():
            self.assertIn(f"left-{n}", p)
        self.assertEqual(p["left-1"], "You have one minute of screen time left.")
        self.assertEqual(p["left-25"], "You have twenty-five minutes of screen time left.")
        self.assertTrue(p["warn-allowance-5"].startswith("Five more minutes"))


class Bar(unittest.TestCase):
    def test_bar(self):
        c = cfg()
        on = {"mode": "on", "left": 45 * 60, "limit": "allowance", "reason": None}
        self.assertIn("☀️", st.bar_markup(c, on))
        self.assertEqual(st.bar_markup(c, on).count("▮"), 5)
        last = {"mode": "on", "left": 4.2 * 60, "limit": "bedtime", "reason": None}
        self.assertIn("🌙", st.bar_markup(c, last))
        self.assertEqual(st.bar_markup(c, last).count("🟡"), 5)
        self.assertIn("😴", st.bar_markup(c, {"mode": "locked", "reason": "allowance"}))


if __name__ == "__main__":
    unittest.main()
