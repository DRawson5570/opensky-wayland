#!/usr/bin/python3
"""Opt-in GNOME smoke test. No inference, screen storage or network connection."""

import sys
import threading
import time
import traceback

import gi

gi.require_version("Gtk", "4.0")
import ink
from desktop import Desktop, export_parent
from gi.repository import Gdk, GLib, Gtk
from PIL import ImageChops, ImageFilter

SAMPLE = "Test 42!"


def locate(image):
    # Two wide, vertically adjacent colour strips unique to the test button.
    r, g, b = image.split()

    def region(colors):
        masks = [
            band.point([255 if abs(i - c) <= 16 else 0 for i in range(256)])
            for band, c in zip((r, g, b), colors)
        ]
        mask = ImageChops.multiply(ImageChops.multiply(*masks[:2]), masks[2])
        mask = mask.filter(ImageFilter.MinFilter(5))
        box = mask.getbbox()
        if not box:
            raise RuntimeError("Test target not visible. Select the monitor showing the test.")
        x0, y0, x1, y1 = box
        if x1 - x0 < 55 or y1 - y0 < 7 or mask.crop(box).getextrema()[0] == 0:
            raise RuntimeError("Test target is obscured or ambiguous. No click.")
        return (x0 + x1) // 2, (y0 + y1) // 2, x1 - x0, y1 - y0

    x, y, w, h = region((12, 202, 151))
    u, v, a, bheight = region((91, 45, 207))
    if abs(x - u) > 3 or abs(a - w) > 4 or not 0 < v - y < h + bheight + 16:
        raise RuntimeError("Could not confirm the target.")
    return x, y


class Test:
    def __init__(self):
        self.stop = threading.Event()
        self.clicked = threading.Event()
        self.passed = False
        self.monitor = None
        self.loop = GLib.MainLoop()
        self.win = Gtk.Window(title="OpenSky Wayland  ·  Local test", default_width=540)
        self.win.connect("close-request", self.cancel)
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.box.add_css_class("test")
        self.win.set_child(self.box)
        self.message = Gtk.Label(
            label="Share this monitor or both and enable remote control.\nPlease leave this window in front."
        )
        self.box.append(self.message)
        target = Gtk.Button()
        target.add_css_class("target")
        target.connect("clicked", self.hit)
        self.box.append(target)
        self.field = Gtk.Entry(placeholder_text="Waiting for a test click…")
        self.box.append(self.field)
        self.focus = threading.Event()
        css = Gtk.CssProvider()
        css.load_from_string("""
          .test { padding: 32px; }
          .target, .target:hover, .target:active, .target:backdrop {
            min-height: 150px; padding: 0; border: none; border-radius: 0;
            background: linear-gradient(to bottom, #0cca97 50%, #5b2dcf 50%);
          }""")
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, 850)
        self.win.present()
        GLib.timeout_add(30, self.track)
        GLib.timeout_add_seconds(180, self.stop.set)

    def cancel(self, *_):
        self.stop.set()
        return True

    def track(self):
        monitor = self.win.get_display().get_monitor_at_surface(self.win.get_surface())
        if monitor:
            geom = monitor.get_geometry()
            self.monitor = (geom.x, geom.y)
        if self.win.is_active() and (
            not self.clicked.is_set()
            or self.field.is_focus()
            or self.field.get_focus_child() is not None
        ):
            self.focus.set()
        else:
            self.focus.clear()
        return True

    def hit(self, *_):
        self.field.grab_focus()
        self.clicked.set()

    def check_field(self):
        self.passed = self.field.get_text() == SAMPLE and self.clicked.is_set()
        print("Received exact test string:", self.passed)
        self.message.set_text("Desktop test passed" if self.passed else "Test did not complete")
        GLib.timeout_add(1200, self.loop.quit)

    def work(self, handle):
        d = Desktop(self.stop)
        layer = ink.Layer()
        try:
            print("Requesting access. Parent attached:", bool(handle))
            d.open(parent=handle)
            positions = [m.position for m in d.monitors]
            print("Shared monitors", positions, "Window origin", self.monitor)
            GLib.idle_add(self.win.present)
            d.pause(1)
            end = time.monotonic() + 45
            while True:
                try:
                    if None not in positions and self.monitor not in positions:
                        raise RuntimeError("Move this window to the shared screen.")
                    if not self.focus.is_set():
                        raise RuntimeError("Click this title bar to focus the test.")
                    frame = d.capture()
                    target = locate(frame)
                    if self.focus.is_set() and locate(d.capture()) == target:
                        break
                except RuntimeError as exc:
                    if time.monotonic() >= end:
                        raise
                    GLib.idle_add(self.message.set_text, str(exc))
                    print(str(exc), self.monitor)
                d.pause(0.5)
            print("Target confirmed", target)
            left = 0
            centers = []
            for n, (width, height) in enumerate(d.sizes):
                px, py = left + width // 2, height // 4
                layer.apply(
                    dict(
                        op="write",
                        color="yellow",
                        text=f"Hello from OpenSky Wayland!   {n + 1}",
                        x=px - 152,
                        y=py - 75,
                    ),
                    d,
                )
                layer.apply(dict(op="point", color="red", x=px, y=py), d)
                centers.append((px, py))
                left += width
            x, y = target
            layer.apply(dict(op="arrow", color="blue", x=x + 95, y=y - 80, to_x=x + 18, to_y=y - 14), d)
            layer.apply(dict(op="point", color="red", x=x, y=y), d)
            d.pause(1.2)
            marked = d.capture()
            for px, py in centers + [target]:
                r, g, b = marked.getpixel((px, py))
                if not (r > 220 and g < 110 and b < 140):
                    raise RuntimeError("Overlay did not align with the test point.")
            print("Ink verified on", len(centers), "monitor(s)")
            if not self.focus.is_set() or any(
                not (g > 165 and r < 60 and b > 100)
                for r, g, b in (marked.getpixel((x + dx, y)) for dx in (-45, 45))
            ):
                raise RuntimeError("Test window moved or lost focus.")
            d.perform(dict(op="click", x=x, y=y), frame.size)
            if not self.clicked.wait(2):
                raise RuntimeError("Test button did not receive a click.")
            print("Click received")
            for char in SAMPLE:
                d.pause(0.06)
                if not self.focus.is_set():
                    raise RuntimeError("Test lost focus.")
                d.perform(dict(op="type", text=char), frame.size)
            d.pause(1.4)
        except Exception:
            traceback.print_exc()
        finally:
            layer.clear()
            d.close()
            GLib.idle_add(self.check_field)


if __name__ == "__main__":
    Gtk.init()
    GLib.set_application_name("OpenSky Wayland Test")
    test = Test()
    export_parent(
        test.win, lambda handle: threading.Thread(target=test.work, args=(handle,), daemon=True).start()
    )
    test.loop.run()
    sys.exit(0 if test.passed else 1)
