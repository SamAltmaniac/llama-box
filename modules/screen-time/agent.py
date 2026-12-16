#!/usr/bin/env python3
"""The child's side of screen time: runs in her desktop session and follows
the root daemon's status (/run/screen-time/status.json). It decides nothing
itself; if it stops, the daemon still closes her apps when time is up.

  - the overlay: a full-screen picture page when time is up, at bedtime,
    before the morning, and during wiggle breaks (with a shrinking timer)
  - the small "grown-ups" button on that page: a PIN, then +15 / +30 / +60 minutes,
    no limit today, or stop for today
  - a little reminder card under the top bar for each warning, with a chime
    and the tutor's voice ("Five more minutes...")
  - the wind-down: the screen gets warmer (less blue) before screens-off
  - pauses her apps (SIGSTOP) during a break, so videos and voices stop and
    carry on where they were afterwards
  - tells the daemon how long since she last touched anything (idle time)
"""

import json
import os
import signal
import socket
import subprocess
import sys
import time

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

RUN_DIR = os.environ.get("SCREEN_TIME_RUN", "/run/screen-time")
STATUS_FILE = os.path.join(RUN_DIR, "status.json")
SOCKET = os.path.join(RUN_DIR, "sock")
MPV = os.environ.get("SCREEN_TIME_MPV", "mpv")
SCT = os.environ.get("SCREEN_TIME_SCT", "sct")
XPRINTIDLE = os.environ.get("SCREEN_TIME_XPRINTIDLE", "xprintidle")
CHIME = os.environ.get("SCREEN_TIME_CHIME", "")
APPS = os.environ.get("SCREEN_TIME_APPS", "firefox tuxpaint gcompris-qt sketchbook zathura mpv").split()
ON_UNLOCK = os.environ.get("SCREEN_TIME_ON_UNLOCK", "")
WARM_K = int(os.environ.get("SCREEN_TIME_WARM_K", "3400"))
COLOURS = json.loads(os.environ.get("SCREEN_TIME_COLOURS", "{}"))

C = {"bg": "#27212e", "card": "#3e3549", "fg": "#ffffff", "gray": "#91889b",
     "pink": "#eb64b9", "blue": "#40b4c4", "mint": "#74dfc4", "purple": "#b381c5",
     "yellow": "#ffe261", "red": "#ff3e7b", "night": "#1b1530", "dim": "#3e3549"}
C.update(COLOURS)

CSS = f"""
* {{ font-family: Andika, "Noto Color Emoji", sans-serif; }}
window.overlay {{ background: {C['bg']}; }}
window.overlay.night {{ background: {C['night']}; }}
window.card, window.pad {{ background: {C['card']}; }}
label {{ color: {C['fg']}; }}
.huge {{ font-size: 150px; }}
.title {{ font-size: 46px; font-weight: bold; }}
.sub {{ font-size: 26px; color: {C['gray']}; }}
.ideas {{ font-size: 64px; }}
.dots {{ font-size: 40px; color: {C['yellow']}; }}
.toast-icon {{ font-size: 64px; }}
button {{
  background: {C['card']}; background-image: none; box-shadow: none;
  border: 3px solid {C['gray']}; border-radius: 22px; color: {C['fg']};
  font-size: 30px; min-width: 96px; min-height: 80px;
}}
button.key {{ border: none; background: transparent; color: {C['gray']};
  font-size: 18px; min-width: 0; min-height: 0; opacity: 0.6; }}
.pad button {{ min-height: 58px; font-size: 26px; }}
.pad button.action {{ min-width: 260px; min-height: 52px; font-size: 22px; }}
.pad .title {{ font-size: 30px; }}
.pin {{ font-size: 30px; min-height: 40px; }}
.msg {{ font-size: 22px; color: {C['yellow']}; }}
"""


def call(req):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(10)
    try:
        s.connect(SOCKET)
        s.sendall((json.dumps(req) + "\n").encode())
        data = b""
        while not data.endswith(b"\n"):
            chunk = s.recv(65536)
            if not chunk:
                break
            data += chunk
        return json.loads(data or b"{}")
    except (OSError, ValueError) as e:
        return {"ok": False, "error": str(e)}
    finally:
        s.close()


def play(*paths):
    paths = [p for p in paths if p]
    if not paths:
        return
    subprocess.Popen([MPV, "--no-video", "--really-quiet", "--no-terminal", *paths],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


# ------------------------------------------------------------ pausing apps


def my_app_pids():
    """Her apps and every process they started (Firefox has many)."""
    uid = os.getuid()
    procs = {}
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        try:
            if os.stat(f"/proc/{d}").st_uid != uid:
                continue
            with open(f"/proc/{d}/stat") as f:
                stat = f.read()
            comm = stat[stat.index("(") + 1: stat.rindex(")")]
            ppid = int(stat[stat.rindex(")") + 2:].split()[1])
            procs[int(d)] = (comm, ppid)
        except (OSError, ValueError):
            continue
    def with_children(roots):
        found = set(roots)
        changed = True
        while changed:
            changed = False
            for p, (_, ppid) in procs.items():
                if ppid in found and p not in found:
                    found.add(p)
                    changed = True
        return found

    mine = with_children({os.getpid()})  # our own chimes play in mpv too
    roots = {p for p, (comm, _) in procs.items() if comm in APPS and p not in mine}
    return with_children(roots) - mine


def signal_apps(sig):
    for p in my_app_pids():
        try:
            os.kill(p, sig)
        except OSError:
            pass


def apps_running():
    return bool(my_app_pids())


# -------------------------------------------------------------------- UI


def label(text, *classes, markup=False):
    lb = Gtk.Label()
    if markup:
        lb.set_markup(text)
    else:
        lb.set_text(text)
    lb.set_line_wrap(True)
    lb.set_max_width_chars(40)
    lb.set_justify(Gtk.Justification.CENTER)
    for c in classes:
        lb.get_style_context().add_class(c)
    return lb


def popup(cls):
    w = Gtk.Window(type=Gtk.WindowType.POPUP)  # override-redirect: above the bars and apps
    w.get_style_context().add_class(cls)
    w.set_app_paintable(False)
    return w


def screen_rect():
    display = Gdk.Display.get_default()
    mon = display.get_primary_monitor() or display.get_monitor(0)
    return mon.get_geometry()


class Timer(Gtk.DrawingArea):
    """A pie that shrinks as the break runs out: she can watch it go."""

    def __init__(self):
        super().__init__()
        self.set_size_request(260, 260)
        self.fraction = 1.0
        self.connect("draw", self.draw)

    def draw(self, _w, cr):
        a = self.get_allocation()
        r = min(a.width, a.height) / 2 - 8
        cx, cy = a.width / 2, a.height / 2
        rgb = Gdk.RGBA()
        rgb.parse(C["card"])
        cr.set_source_rgb(rgb.red, rgb.green, rgb.blue)
        cr.arc(cx, cy, r, 0, 6.2832)
        cr.fill()
        rgb.parse(C["mint"])
        cr.set_source_rgb(rgb.red, rgb.green, rgb.blue)
        start = -1.5708
        cr.move_to(cx, cy)
        cr.arc(cx, cy, r, start, start + 6.2832 * max(0.0, min(1.0, self.fraction)))
        cr.close_path()
        cr.fill()


PAGES = {
    # reason: (emoji, title, words for a grown-up, ideas, night?)
    "allowance": ("😴", "All done for today!", "The screen is having a rest.", "🧸 📚 🖍️ ⚽ 🧩", False),
    "bedtime": ("🌙", "Goodnight!", "The screen is asleep until the morning.", "⭐ 🛁 📖 🧸 ⭐", True),
    "morning": ("🌅", "Too early!", "The screen is still asleep.", "🥣 👕 🪥 🧦", True),
    "break": ("🤸", "Wiggle break!", "Stand up, stretch high, and wiggle!", "", False),
}


class Overlay:
    def __init__(self, app):
        self.app = app
        self.win = popup("overlay")
        self.reason = None
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        box.set_valign(Gtk.Align.CENTER)
        box.set_halign(Gtk.Align.CENTER)
        self.icon = label("", "huge")
        self.title = label("", "title")
        self.sub = label("", "sub")
        self.ideas = label("", "ideas")
        self.timer = Timer()
        self.dots = label("", "dots")
        for w in (self.icon, self.title, self.timer, self.dots, self.ideas, self.sub):
            box.pack_start(w, False, False, 0)
        # Small and grey: for grown-ups, not an inviting button for her.
        key = Gtk.Button(label="grown-ups")
        key.get_style_context().add_class("key")
        key.set_halign(Gtk.Align.END)
        key.set_valign(Gtk.Align.END)
        key.set_margin_end(24)
        key.set_margin_bottom(20)
        key.connect("clicked", lambda *_: app.pad.show())
        lay = Gtk.Overlay()
        lay.add(box)
        lay.add_overlay(key)
        self.win.add(lay)

    def show(self, st):
        reason = st["reason"] if st["mode"] == "locked" else "break"
        emoji, title, sub, ideas, night = PAGES[reason]
        ctx = self.win.get_style_context()
        (ctx.add_class if night else ctx.remove_class)("night")
        self.icon.set_text(emoji)
        self.title.set_text(title)
        self.sub.set_text(sub)
        self.ideas.set_text(ideas)
        self.ideas.set_visible(bool(ideas))
        is_break = reason == "break"
        self.timer.set_visible(is_break)
        self.dots.set_visible(is_break)
        if is_break:
            left = max(0, st["until"] - st["now"])
            total = st.get("breakLength", 300) or 300
            self.timer.fraction = left / total
            self.timer.queue_draw()
            self.dots.set_text("🟢" * max(1, int(left / 60 + 0.999)))
        r = screen_rect()
        self.win.set_size_request(r.width, r.height)
        self.win.move(r.x, r.y)
        self.win.resize(r.width, r.height)
        if not self.win.get_visible():
            self.win.show_all()
            self.ideas.set_visible(bool(ideas))
            self.timer.set_visible(is_break)
            self.dots.set_visible(is_break)
        self.reason = reason
        self.raise_()

    def raise_(self):
        gw = self.win.get_window()
        if gw:
            gw.raise_()

    def hide(self):
        if self.win.get_visible():
            self.win.hide()
        self.reason = None


class Toast:
    """A small card under the top bar: an icon and a dot per minute left."""

    def __init__(self):
        self.win = popup("card")
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=20)
        box.set_margin_start(36)
        box.set_margin_end(36)
        box.set_margin_top(18)
        box.set_margin_bottom(18)
        self.icon = label("", "toast-icon")
        self.dots = label("", "dots")
        box.pack_start(self.icon, False, False, 0)
        box.pack_start(self.dots, False, False, 0)
        self.win.add(box)
        self.timeout = None

    def show(self, minutes, limit):
        self.icon.set_text("🌙" if limit == "bedtime" else "⏳")
        dot = "🔴" if minutes <= 2 else "🟡"
        self.dots.set_text(dot * minutes if minutes <= 10 else f"{minutes} min")
        self.win.show_all()
        r = screen_rect()
        w, _h = self.win.get_size()
        self.win.move(r.x + (r.width - w) // 2, r.y + 70)
        gw = self.win.get_window()
        if gw:
            gw.raise_()
        if self.timeout:
            GLib.source_remove(self.timeout)
        self.timeout = GLib.timeout_add_seconds(9, self.hide)

    def hide(self):
        self.win.hide()
        self.timeout = None
        return False


class Pad:
    """The grown-up pad: a PIN, then what to do."""

    def __init__(self, app):
        self.app = app
        self.pin = ""
        self.ok_pin = None
        self.win = popup("pad")
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for m in ("start", "end", "top", "bottom"):
            getattr(outer, f"set_margin_{m}")(24)
        self.display = label("", "pin")
        self.msg = label("", "msg")
        outer.pack_start(label("Grown-ups", "title"), False, False, 0)
        outer.pack_start(self.display, False, False, 0)
        outer.pack_start(self.msg, False, False, 0)

        self.digits = Gtk.Grid(row_spacing=8, column_spacing=8)
        self.digits.set_halign(Gtk.Align.CENTER)
        keys = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "Clear", "0", "Back"]
        for i, k in enumerate(keys):
            b = Gtk.Button(label=k)
            b.connect("clicked", self.digit, k)
            self.digits.attach(b, i % 3, i // 3, 1, 1)
        ok = Gtk.Button(label="OK")
        ok.connect("clicked", self.check)
        self.digits.attach(ok, 0, 4, 3, 1)
        outer.pack_start(self.digits, False, False, 0)

        self.actions = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for text, req in [
            ("+15 minutes", {"cmd": "add", "minutes": 15}),
            ("+30 minutes", {"cmd": "add", "minutes": 30}),
            ("+1 hour", {"cmd": "add", "minutes": 60}),
            ("No limit today", {"cmd": "pause"}),
            ("Limits back on", {"cmd": "resume"}),
            ("Stop for today", {"cmd": "stop"}),
        ]:
            b = Gtk.Button(label=text)
            b.get_style_context().add_class("action")
            b.connect("clicked", self.act, req)
            self.actions.pack_start(b, False, False, 0)
        outer.pack_start(self.actions, False, False, 0)
        close = Gtk.Button(label="Close")
        close.connect("clicked", lambda *_: self.hide())
        outer.pack_start(close, False, False, 0)
        self.win.add(outer)

    def show(self):
        self.pin, self.ok_pin = "", None
        self.msg.set_text("")
        st = self.app.status or {}
        self.win.show_all()
        self.actions.hide()
        if not st.get("pinSet"):
            self.digits.hide()
            self.msg.set_text("No PIN yet. Set one with:\nsudo screen-time set-pin")
        self.update()
        self.place()

    def place(self):
        r = screen_rect()
        # Fit what is shown now (digits or actions), centred.
        _min, nat = self.win.get_preferred_size()
        w, h = nat.width, nat.height
        self.win.resize(w, h)
        self.win.move(r.x + (r.width - w) // 2, r.y + max(0, (r.height - h) // 2))
        gw = self.win.get_window()
        if gw:
            gw.raise_()

    def hide(self):
        self.pin, self.ok_pin = "", None
        self.win.hide()

    def visible(self):
        return self.win.get_visible()

    def update(self):
        self.display.set_text("*" * len(self.pin) if self.pin else " ")

    def digit(self, _b, k):
        if k == "Back":
            self.pin = self.pin[:-1]
        elif k == "Clear":
            self.pin = ""
        elif len(self.pin) < 8:
            self.pin += k
        self.msg.set_text("")
        self.update()

    def check(self, *_):
        r = call({"cmd": "pin-check", "pin": self.pin})
        if r.get("ok"):
            self.ok_pin = self.pin
            self.digits.hide()
            self.display.set_text("PIN OK")
            self.actions.show_all()
        else:
            self.msg.set_text("Locked for 10 minutes" if r.get("blocked") else "Wrong PIN")
            self.pin = ""
            self.update()
        self.place()

    def act(self, _b, req):
        r = call({**req, "pin": self.ok_pin})
        if r.get("ok"):
            self.hide()
            self.app.refresh()
        else:
            self.msg.set_text(r.get("error", "Didn't work"))


class App:
    def __init__(self):
        css = Gtk.CssProvider()
        css.load_from_data(CSS.encode())
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.status = None
        self.last_event = None
        self.pin_request = None
        self.frozen = False
        self.warm = None
        self.overlay = Overlay(self)
        self.toast = Toast()
        self.pad = Pad(self)
        signal_apps(signal.SIGCONT)  # in case an earlier run left them paused
        self.set_warmth(None)
        GLib.timeout_add_seconds(1, self.refresh)
        GLib.timeout_add_seconds(10, self.report_idle)
        self.report_idle()

    # ---- status
    def read_status(self):
        try:
            with open(STATUS_FILE) as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def refresh(self):
        st = self.read_status()
        if st is None:
            return True
        self.status = st
        ids = [e["id"] for e in st.get("events", [])]
        if self.last_event is None:
            self.last_event = max(ids, default=0)  # don't replay old news at login
        for e in st.get("events", []):
            if e["id"] > self.last_event:
                self.last_event = e["id"]
                self.on_event(e, st)
        # The bar's right-click asks for the pad (a fresh request only, so a
        # restart of either side never pops it up by itself).
        req = st.get("pinRequest", 0)
        if self.pin_request is None:
            self.pin_request = req
        elif req > self.pin_request:
            self.pin_request = req
            if time.time() - req < 15:
                self.pad.show()

        if st["mode"] in ("locked", "break"):
            self.overlay.show(st)
            if not self.frozen:
                signal_apps(signal.SIGSTOP)
                self.frozen = True
            if self.pad.visible():
                self.pad.place()
        else:
            was_locked = self.overlay.reason not in (None, "break")
            self.overlay.hide()
            if self.frozen:
                signal_apps(signal.SIGCONT)
                self.frozen = False
            if was_locked and ON_UNLOCK and not apps_running():
                subprocess.Popen(ON_UNLOCK, shell=True, start_new_session=True)
        self.set_warmth(st.get("windDown") if st["mode"] != "free" else None)
        return True

    def on_event(self, e, st):
        speech = st.get("speech", {})
        k = e["kind"]
        if k == "warn":
            left = st.get("left") or e["minutes"] * 60
            self.toast.show(max(1, int(left / 60 + 0.999)), e["limit"])
            play(CHIME, speech.get(f"warn-{e['limit']}-{e['minutes']}"))
        elif k == "locked":
            play(CHIME, speech.get(f"done-{e['reason']}"))
        elif k == "break":
            play(CHIME, speech.get("break"))
        elif k == "break-over":
            play(CHIME, speech.get("break-over"))
        elif k == "granted":
            play(speech.get("granted") or CHIME)
        elif k == "free":
            play(speech.get("free") or CHIME)

    # ---- wind-down: warmer colours as screens-off comes closer
    def set_warmth(self, f):
        k = 6500 if f is None else int(6500 - (6500 - WARM_K) * min(1.0, max(0.0, f)))
        k = round(k / 100) * 100
        if k == self.warm:
            return
        self.warm = k
        subprocess.run([SCT] if k >= 6500 else [SCT, str(k)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    # ---- idle time for the daemon
    def report_idle(self):
        try:
            ms = int(subprocess.run([XPRINTIDLE], capture_output=True, text=True,
                                    timeout=5).stdout.strip())
            call({"cmd": "idle", "ms": ms})
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        return True


def main():
    app = App()

    def bye(*_):
        signal_apps(signal.SIGCONT)
        app.set_warmth(None)
        Gtk.main_quit()

    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, bye)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, bye)
    Gtk.main()


if __name__ == "__main__":
    sys.exit(main())
