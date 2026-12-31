#!/usr/bin/env python3
"""Sketchbook: a plain pen-and-paper drawing app for a young child.

One white page fills the window. A row of big buttons along the top picks a
colour, a pen size or the rubber, undoes the last line, and turns pages.
Pressing harder with a tablet pen draws a thicker line; the pen's rubber end
rubs out. There are no menus, dialogs or file names: every page is saved by
itself as a PNG in ~/Pictures/Sketchbook (or $SKETCHBOOK_DIR), a few seconds
after each line and whenever the page is turned or the app is closed.

Buttons, left to right:
  8 colours | small, medium, big pen | rubber | undo |
  show and tell | ◀ page n/N ▶ | new page

"Show and tell" (a speech bubble with a star) saves the page, notes which
page it is in .show-and-tell next to the pages, and opens the tutor's Show and
Tell mode ($SKETCHBOOK_SHOW_URL) in the kiosk browser. There the tutor fetches
this page from the laptop (modules/kid-remote), she tells it about her
picture, and the picture and her words go in her diary. Without
$SKETCHBOOK_SHOW_URL the button isn't shown.

The book opens at the newest page. "New page" starts a blank one after the
last page; a blank page is only saved once something is drawn on it.
"""

import datetime
import json
import math
import os
import signal
import subprocess
import sys
import time

import cairo
import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

try:  # PyGObject >= 3.52 moved Unix signals to GLibUnix
    gi.require_version("GLibUnix", "2.0")
    from gi.repository import GLibUnix  # noqa: E402
except (ImportError, ValueError):
    GLibUnix = None

GLib.set_prgname("sketchbook")  # WM_CLASS, used by the dock to raise it
GLib.set_application_name("Sketchbook")

PAPER = (1.0, 1.0, 1.0)

# Crayon box. Name, then the colour as "#rrggbb".
COLOURS = [
    ("black", "#1e1a22"),
    ("red", "#e8312f"),
    ("orange", "#ff8a1f"),
    ("yellow", "#ffd400"),
    ("green", "#2fb14a"),
    ("blue", "#2f7de1"),
    ("purple", "#9b4fd1"),
    ("pink", "#ff6fb5"),
]

# Pen widths in screen points at full pressure.
SIZES = [4, 12, 32]
RUBBER_SCALE = 2.5  # the rubber is wider than the pen
MIN_PRESSURE_SHARE = 0.25  # a feather-light touch still draws a quarter width
UNDO_STEPS = 30
SAVE_DELAY_S = 3
SHOW_URL = os.environ.get("SKETCHBOOK_SHOW_URL", "")
SHOW_MARK = ".show-and-tell"  # read by modules/kid-remote

LASERWAVE_BG = "#27212e"

CSS = f"""
window, .toolbar {{ background: {LASERWAVE_BG}; }}
.toolbar {{ padding: 8px; }}
.toolbar button {{
  min-width: 52px; min-height: 52px; padding: 0; margin: 0 2px;
  border-radius: 999px; border: 4px solid transparent;
  background: #3e3549; box-shadow: none; background-image: none;
}}
.toolbar button.picked {{ border-color: #ffffff; }}
.toolbar button:disabled {{ opacity: 0.35; }}
.toolbar label.page {{ color: #ffffff; font-size: 22px; font-weight: bold; margin: 0 6px; }}
.toolbar .gap {{ min-width: 18px; }}
"""


def hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i : i + 2], 16) / 255 for i in (0, 2, 4))


def pages_dir():
    d = os.environ.get("SKETCHBOOK_DIR")
    if not d:
        pics = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_PICTURES)
        if not pics or pics == GLib.get_home_dir():
            pics = os.path.join(GLib.get_home_dir(), "Pictures")
        d = os.path.join(pics, "Sketchbook")
    os.makedirs(d, exist_ok=True)
    return d


class Page:
    """The bitmap of one page, at the screen's real pixel density."""

    def __init__(self, width, height, scale, path=None):
        self.width, self.height, self.scale = width, height, scale
        self.path = path  # None until first saved
        self.dirty = False
        self.blank = True
        self.undo = []  # (x, y, surface) device-pixel patches, newest last
        self.surface = cairo.ImageSurface(
            cairo.FORMAT_RGB24, int(width * scale), int(height * scale)
        )
        self.surface.set_device_scale(scale, scale)
        cr = cairo.Context(self.surface)
        cr.set_source_rgb(*PAPER)
        cr.paint()
        if path:
            self._load(path)

    def _load(self, path):
        try:
            img = cairo.ImageSurface.create_from_png(path)
        except (cairo.Error, OSError) as e:
            print(f"sketchbook: can't read {path}: {e}", file=sys.stderr)
            return
        cr = cairo.Context(self.surface)
        # Drawn on a different screen size: fit it, keep its shape.
        dw, dh = self.width * self.scale, self.height * self.scale
        f = min(1.0, dw / img.get_width(), dh / img.get_height())
        cr.scale(1 / self.scale, 1 / self.scale)  # back to device pixels
        cr.scale(f, f)
        cr.set_source_surface(img, 0, 0)
        cr.paint()
        self.blank = False

    def grow(self, width, height):
        """The window got bigger (e.g. it went full screen): more paper."""
        if width <= self.width and height <= self.height:
            return
        old = self.surface
        self.width, self.height = max(width, self.width), max(height, self.height)
        s = self.scale
        self.surface = cairo.ImageSurface(cairo.FORMAT_RGB24, int(self.width * s), int(self.height * s))
        self.surface.set_device_scale(s, s)
        cr = cairo.Context(self.surface)
        cr.set_source_rgb(*PAPER)
        cr.paint()
        cr.set_source_surface(old, 0, 0)
        cr.paint()

    def save(self, directory):
        if not self.dirty or self.blank:
            return
        if not self.path:
            stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
            self.path = os.path.join(directory, f"page-{stamp}.png")
        tmp = self.path + ".tmp"
        try:
            self.surface.flush()
            self.surface.write_to_png(tmp)
            os.replace(tmp, self.path)
            self.dirty = False
        except (cairo.Error, OSError) as e:
            print(f"sketchbook: can't save {self.path}: {e}", file=sys.stderr)

    # Undo keeps only the rectangle each line touched, so 30 steps stay small.
    def snapshot(self):
        """A plain device-pixel copy of the page, taken as a line starts."""
        self.surface.flush()
        w, h = self.surface.get_width(), self.surface.get_height()
        stride = self.surface.get_stride()
        data = bytearray(self.surface.get_data())
        return cairo.ImageSurface.create_for_data(data, cairo.FORMAT_RGB24, w, h, stride)

    def push_undo(self, before, box):
        x0, y0, x1, y1 = (int(v * self.scale) for v in box)
        x0, y0 = max(0, x0 - 2), max(0, y0 - 2)
        x1 = min(self.surface.get_width(), x1 + 2)
        y1 = min(self.surface.get_height(), y1 + 2)
        if x1 <= x0 or y1 <= y0:
            return
        patch = cairo.ImageSurface(cairo.FORMAT_RGB24, x1 - x0, y1 - y0)
        cr = cairo.Context(patch)
        cr.set_source_surface(before, -x0, -y0)
        cr.paint()
        self.undo.append((x0, y0, patch, self.blank))
        del self.undo[:-UNDO_STEPS]

    def pop_undo(self):
        if not self.undo:
            return None
        x0, y0, patch, was_blank = self.undo.pop()
        s = self.scale
        patch.set_device_scale(s, s)
        cr = cairo.Context(self.surface)
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_surface(patch, x0 / s, y0 / s)
        cr.rectangle(x0 / s, y0 / s, patch.get_width() / s, patch.get_height() / s)
        cr.fill()  # SOURCE + paint() would wipe the rest of the page
        self.blank = was_blank
        self.dirty = True
        return (x0 / s, y0 / s, patch.get_width() / s, patch.get_height() / s)


class Sketchbook(Gtk.Window):
    def __init__(self):
        super().__init__(title="Sketchbook")
        self.dir = pages_dir()
        self.files = self._list_pages()
        self.index = len(self.files) - 1  # newest page; -1 = none yet
        self.page = None
        self.colour = hex_rgb(COLOURS[0][1])
        self.size = SIZES[1]
        self.rubber = False
        self.stroke = None  # dict while a line is being drawn
        self.save_timer = 0

        css = Gtk.CssProvider()
        css.load_from_data(CSS.encode())
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.add(box)
        box.pack_start(self._toolbar(), False, False, 0)

        self.area = Gtk.DrawingArea()
        self.area.set_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
            | Gdk.EventMask.ENTER_NOTIFY_MASK
        )
        self.area.connect("draw", self.on_draw)
        self.area.connect("size-allocate", self.on_size)
        self.area.connect("button-press-event", self.on_press)
        self.area.connect("motion-notify-event", self.on_motion)
        self.area.connect("button-release-event", self.on_release)
        self.area.connect("enter-notify-event", lambda *_: self._set_cursor())
        box.pack_start(self.area, True, True, 0)

        self.connect("delete-event", self.on_quit)
        add_signal = GLibUnix.signal_add if GLibUnix else GLib.unix_signal_add
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            add_signal(GLib.PRIORITY_DEFAULT, sig, self.on_quit)
        self.set_default_size(1200, 800)

    # ------------------------------------------------------------ toolbar
    def _button(self, child, handler, *args):
        b = Gtk.Button()
        b.set_can_focus(False)
        b.set_relief(Gtk.ReliefStyle.NONE)
        if isinstance(child, str):
            child = Gtk.Label(label=child)
        b.add(child)
        b.connect("clicked", lambda _b: handler(*args))
        return b

    def _dot(self, rgb, radius):
        d = Gtk.DrawingArea()
        d.set_size_request(36, 36)

        def draw(w, cr):
            a = w.get_allocation()
            cr.arc(a.width / 2, a.height / 2, radius, 0, 2 * math.pi)
            cr.set_source_rgb(*rgb)
            cr.fill()

        d.connect("draw", draw)
        return d

    def _icon(self, kind):
        """Toolbar pictures drawn with cairo, so no icon or emoji font is needed."""
        d = Gtk.DrawingArea()
        d.set_size_request(40, 40)

        def draw(w, cr):
            a = w.get_allocation()
            cr.translate(a.width / 2, a.height / 2)
            cr.set_line_join(cairo.LINE_JOIN_ROUND)
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            if kind == "rubber":
                cr.rotate(-math.pi / 5)
                cr.rectangle(-15, -8, 30, 16)
                cr.set_source_rgb(*hex_rgb("#ff9ec8"))
                cr.fill()
                cr.rectangle(-15, -8, 10, 16)
                cr.set_source_rgb(*hex_rgb("#40b4c4"))
                cr.fill()
            elif kind == "undo":
                cr.set_source_rgb(1, 1, 1)
                cr.set_line_width(4.5)
                cr.arc(2, 2, 10, math.pi, 2.6 * math.pi)
                cr.stroke()
                cr.move_to(-15, -4)
                cr.line_to(-8, 7)
                cr.line_to(-1, -3)
                cr.close_path()
                cr.fill()
            elif kind in ("prev", "next"):
                f = -1 if kind == "prev" else 1
                cr.move_to(-8 * f, -13)
                cr.line_to(12 * f, 0)
                cr.line_to(-8 * f, 13)
                cr.close_path()
                cr.set_source_rgb(*hex_rgb("#ffe261"))
                cr.fill()
            elif kind == "show":
                # A speech bubble with a star in it: "tell about this picture".
                cr.move_to(-16, -9)
                cr.curve_to(-16, -17, -10, -17, 0, -17)
                cr.curve_to(10, -17, 16, -17, 16, -9)
                cr.line_to(16, 4)
                cr.curve_to(16, 10, 12, 11, 6, 11)
                cr.line_to(-2, 11)
                cr.line_to(-11, 18)
                cr.line_to(-9, 11)
                cr.curve_to(-14, 11, -16, 9, -16, 4)
                cr.close_path()
                cr.set_source_rgb(1, 1, 1)
                cr.fill()
                cr.set_source_rgb(*hex_rgb("#ffb300"))
                for i in range(10):
                    a = -math.pi / 2 + i * math.pi / 5
                    r = 9 if i % 2 == 0 else 3.8
                    (cr.move_to if i == 0 else cr.line_to)(r * math.cos(a), -3 + r * math.sin(a))
                cr.close_path()
                cr.fill()
            elif kind == "new":
                cr.move_to(-12, -16)
                cr.line_to(5, -16)
                cr.line_to(12, -9)
                cr.line_to(12, 16)
                cr.line_to(-12, 16)
                cr.close_path()
                cr.set_source_rgb(1, 1, 1)
                cr.fill()
                cr.set_source_rgb(*hex_rgb("#2fb14a"))
                cr.set_line_width(4)
                cr.move_to(0, -4)
                cr.line_to(0, 10)
                cr.move_to(-7, 3)
                cr.line_to(7, 3)
                cr.stroke()

        d.connect("draw", draw)
        return d

    def _toolbar(self):
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        bar.get_style_context().add_class("toolbar")
        self.colour_buttons = []
        for _name, hx in COLOURS:
            rgb = hex_rgb(hx)
            b = self._button(self._dot(rgb, 16), self.pick_colour, rgb)
            self.colour_buttons.append((rgb, b))
            bar.pack_start(b, False, False, 0)
        bar.pack_start(self._gap(), False, False, 0)
        self.size_buttons = []
        for i, s in enumerate(SIZES):
            b = self._button(self._dot((1, 1, 1), 4 + 12 * i / (len(SIZES) - 1)), self.pick_size, s)
            self.size_buttons.append((s, b))
            bar.pack_start(b, False, False, 0)
        bar.pack_start(self._gap(), False, False, 0)
        self.rubber_button = self._button(self._icon("rubber"), self.pick_rubber)
        bar.pack_start(self.rubber_button, False, False, 0)
        self.undo_button = self._button(self._icon("undo"), self.do_undo)
        bar.pack_start(self.undo_button, False, False, 0)

        # Pages, on the right.
        self.new_button = self._button(self._icon("new"), self.new_page)
        bar.pack_end(self.new_button, False, False, 0)
        bar.pack_end(self._gap(), False, False, 0)
        self.next_button = self._button(self._icon("next"), self.turn, 1)
        bar.pack_end(self.next_button, False, False, 0)
        self.page_label = Gtk.Label()
        self.page_label.get_style_context().add_class("page")
        bar.pack_end(self.page_label, False, False, 0)
        self.prev_button = self._button(self._icon("prev"), self.turn, -1)
        bar.pack_end(self.prev_button, False, False, 0)
        self.show_button = None
        if SHOW_URL:
            bar.pack_end(self._gap(), False, False, 0)
            self.show_button = self._button(self._icon("show"), self.show_and_tell)
            bar.pack_end(self.show_button, False, False, 0)
        self._show_picks()
        return bar

    def _gap(self):
        g = Gtk.Box()
        g.get_style_context().add_class("gap")
        return g

    def _show_picks(self):
        def mark(b, on):
            ctx = b.get_style_context()
            (ctx.add_class if on else ctx.remove_class)("picked")

        for rgb, b in self.colour_buttons:
            mark(b, not self.rubber and rgb == self.colour)
        for s, b in self.size_buttons:
            mark(b, s == self.size)
        mark(self.rubber_button, self.rubber)

    def _update_page_buttons(self):
        n = len(self.files) + (1 if self.page and not self.page.path else 0)
        here = self.index + 1 if self.page and self.page.path else n
        self.page_label.set_text(f"{here} / {max(n, 1)}")
        self.prev_button.set_sensitive(here > 1)
        self.next_button.set_sensitive(here < n)
        self.new_button.set_sensitive(not (self.page and self.page.blank))
        self.undo_button.set_sensitive(bool(self.page and self.page.undo))
        if self.show_button:
            self.show_button.set_sensitive(bool(self.page and not self.page.blank))

    # -------------------------------------------------------------- picks
    def pick_colour(self, rgb):
        self.colour, self.rubber = rgb, False
        self._show_picks()
        self._set_cursor()

    def pick_size(self, s):
        self.size = s
        self._show_picks()
        self._set_cursor()

    def pick_rubber(self):
        self.rubber = True
        self._show_picks()
        self._set_cursor()

    def _set_cursor(self):
        # A ring the size and colour of the pen, so she sees what she'll draw.
        win = self.area.get_window()
        if not win:
            return
        scale = self.area.get_scale_factor()
        r = max(3, self.size * (RUBBER_SCALE if self.rubber else 1) / 2)
        side = int(2 * r + 8)
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, side * scale, side * scale)
        surf.set_device_scale(scale, scale)
        cr = cairo.Context(surf)
        cr.arc(side / 2, side / 2, r, 0, 2 * math.pi)
        cr.set_source_rgba(0, 0, 0, 0.6)
        cr.set_line_width(2.5)
        cr.stroke_preserve()
        if self.rubber:
            cr.set_source_rgb(1, 1, 1)
        else:
            cr.set_source_rgb(*self.colour)
        cr.set_line_width(1.2)
        cr.stroke()
        cursor = Gdk.Cursor.new_from_surface(win.get_display(), surf, side / 2, side / 2)
        win.set_cursor(cursor)

    # -------------------------------------------------------------- pages
    def _list_pages(self):
        return sorted(
            os.path.join(self.dir, f)
            for f in os.listdir(self.dir)
            if f.startswith("page-") and f.endswith(".png")
        )

    def _open(self, path):
        a = self.area.get_allocation()
        self.page = Page(a.width, a.height, self.area.get_scale_factor(), path)
        self._update_page_buttons()
        self.area.queue_draw()

    def _save_now(self):
        if self.save_timer:
            GLib.source_remove(self.save_timer)
            self.save_timer = 0
        if self.page:
            was_new = not self.page.path
            self.page.save(self.dir)
            if was_new and self.page.path:
                self.files = self._list_pages()
                self.index = self.files.index(self.page.path)
                self._update_page_buttons()
        return False

    def _save_soon(self):
        if self.save_timer:
            GLib.source_remove(self.save_timer)
        self.save_timer = GLib.timeout_add_seconds(SAVE_DELAY_S, self._save_now)

    def turn(self, step):
        self._save_now()
        if self.page and not self.page.path:  # leaving an unsaved blank page
            self.index = len(self.files)
        self.index = max(0, min(len(self.files) - 1, self.index + step))
        self._open(self.files[self.index])

    def new_page(self):
        self._save_now()
        self.index = len(self.files)
        self._open(None)

    def show_and_tell(self):
        """Save this page, mark it, and open the tutor's Show and Tell."""
        if not self.page or self.page.blank:
            return
        if not self.page.path:
            self.page.dirty = True  # drawn but not yet saved: save it now
        self._save_now()
        if not self.page.path or self.page.dirty:
            return  # couldn't save (message on stderr)
        mark = os.path.join(self.dir, SHOW_MARK)
        try:
            with open(mark + ".tmp", "w") as f:
                json.dump({"page": os.path.basename(self.page.path), "at": time.time()}, f)
            os.replace(mark + ".tmp", mark)
        except OSError as e:
            print(f"sketchbook: can't write {mark}: {e}", file=sys.stderr)
            return
        try:
            # The kiosk Firefox: loads it in her one browser window.
            subprocess.Popen(["firefox", "--kiosk", SHOW_URL], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as e:
            print(f"sketchbook: can't open the tutor: {e}", file=sys.stderr)

    def do_undo(self):
        if self.page:
            r = self.page.pop_undo()
            if r:
                self.area.queue_draw()
                self._save_soon()
            self._update_page_buttons()

    def on_size(self, _w, alloc):
        if self.page is not None:
            if not self.stroke:
                self.page.grow(alloc.width, alloc.height)
        elif alloc.width > 1 and alloc.height > 1:
            self._open(self.files[self.index] if self.index >= 0 else None)
            self._set_cursor()

    def on_quit(self, *_):
        self._save_now()
        Gtk.main_quit()
        return True

    # ------------------------------------------------------------ drawing
    def on_draw(self, _w, cr):
        cr.set_source_rgb(*PAPER)
        cr.paint()
        if self.page:
            cr.set_source_surface(self.page.surface, 0, 0)
            cr.paint()
        return False

    def _pressure(self, ev):
        r = ev.get_axis(Gdk.AxisUse.PRESSURE)
        # PyGObject gives (found, value), or just the value / None.
        p = r[1] if isinstance(r, tuple) and r[0] else r if isinstance(r, float) else None
        if p is None:
            return 1.0  # mouse or trackpad: full width
        return MIN_PRESSURE_SHARE + (1 - MIN_PRESSURE_SHARE) * max(0.0, min(1.0, p))

    def _is_rubber(self, ev):
        dev = ev.get_source_device()
        return self.rubber or (
            dev is not None and dev.get_source() == Gdk.InputSource.ERASER
        )

    def on_press(self, _w, ev):
        if ev.button != 1 or ev.type != Gdk.EventType.BUTTON_PRESS or not self.page:
            return True
        rubber = self._is_rubber(ev)
        width = self.size * (RUBBER_SCALE if rubber else 1)
        self.stroke = {
            "before": self.page.snapshot(),
            "rubber": rubber,
            "width": width,
            "last": (ev.x, ev.y, self._pressure(ev)),
            "box": [ev.x, ev.y, ev.x, ev.y],
        }
        self._segment(ev.x, ev.y, self.stroke["last"][2])  # a dot for a tap
        return True

    def on_motion(self, _w, ev):
        if self.stroke:
            self._segment(ev.x, ev.y, self._pressure(ev))
        return True

    def on_release(self, _w, ev):
        if ev.button != 1 or not self.stroke:
            return True
        s, self.stroke = self.stroke, None
        self.page.push_undo(s["before"], s["box"])
        self.page.blank = False
        self.page.dirty = True
        self._update_page_buttons()
        self._save_soon()
        return True

    def _segment(self, x, y, p):
        s = self.stroke
        x0, y0, p0 = s["last"]
        w = s["width"] * (p0 + p) / 2
        cr = cairo.Context(self.page.surface)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        cr.set_line_width(max(1.0, w))
        if s["rubber"]:
            cr.set_source_rgb(*PAPER)
        else:
            cr.set_source_rgb(*self.colour)
        cr.move_to(x0, y0)
        cr.line_to(x, y)
        cr.stroke()
        s["last"] = (x, y, p)
        pad = w / 2 + 2
        b = s["box"]
        b[0], b[1] = min(b[0], x - pad, x0 - pad), min(b[1], y - pad, y0 - pad)
        b[2], b[3] = max(b[2], x + pad, x0 + pad), max(b[3], y + pad, y0 + pad)
        rx, ry = min(x, x0) - pad, min(y, y0) - pad
        self.area.queue_draw_area(
            int(rx), int(ry), int(abs(x - x0) + 2 * pad + 1), int(abs(y - y0) + 2 * pad + 1)
        )


def main():
    win = Sketchbook()
    win.show_all()
    Gtk.main()


if __name__ == "__main__":
    main()
