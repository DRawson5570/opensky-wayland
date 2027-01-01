"""Input mapping and handoff on disposable private desktops."""

import os
import unittest
from unittest.mock import Mock, patch


@unittest.skipUnless(os.getenv("OPENSKY_XVFB") == "1", "use isolated Xvfb")
class Takeover(unittest.TestCase):
    def setUp(self):
        import private_view as view

        self.v = view

    def wait(self, predicate, seconds=6):
        import time

        ctx = self.v.GLib.MainContext.default()
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            ctx.iteration(False)
            if predicate():
                return
            time.sleep(0.005)
        self.fail("Viewer did not reach the expected state")

    def test_coordinates_and_keys(self):
        v = self.v
        self.assertEqual(v.desktop_point(960, 600, 480, 300), (720, 405))
        self.assertIsNone(v.desktop_point(960, 600, 480, 29))
        self.assertIsNone(v.desktop_point(1200, 540, 119, 270))
        self.assertEqual(v.desktop_point(1200, 540, 120, 0), (0, 0))
        self.assertEqual(v.desktop_point(1200, 540, 1079.99, 539.9), (1439, 809))
        self.assertIsNone(v.desktop_point(1200, 540, 1080, 63))
        g = v.Gdk
        self.assertEqual(
            v.keyboard_action(g.KEY_A, g.ModifierType.SHIFT_MASK), dict(op="type", text="A")
        )
        self.assertEqual(
            v.keyboard_action(g.KEY_w, g.ModifierType.CONTROL_MASK), dict(op="key", keys="ctrl+w")
        )
        self.assertEqual(v.keyboard_action(g.KEY_ISO_Left_Tab, 0), dict(op="key", keys="shift+Tab"))
        self.assertEqual(v.keyboard_action(g.KEY_Escape, 0), dict(op="key", keys="Escape"))
        self.assertIsNone(v.keyboard_action(g.KEY_Control_L, 0))

    @unittest.skipUnless(os.getenv("OPENSKY_GUEST_TEST") == "1", "needs installed guest packages")
    def test_desktop_handoff(self):
        import threading, tempfile
        from pathlib import Path
        import private_launch as launch

        v = self.v
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        s = v.workspace.Session(
            "OpenSky", dict(launch.DEFAULT, apps=["Notes"], mode="single"), root=Path(tmp.name)
        )
        self.addCleanup(s.close)
        v.workspace.ACTIVE[s.name] = s
        d = v.workspace.Display(s, threading.Event())
        self.addCleanup(d.stop.set)
        self.addCleanup(d.close)
        d.capture()
        d.observed()
        view = v.Viewer(s.name, s.generation, Mock())
        self.addCleanup(view.close)
        view.present()
        self.wait(lambda: view.take.get_sensitive())
        self.assertEqual(view.take.get_label(), "Take over")
        self.assertIsNone(s.owner)
        view.take.emit("clicked")
        self.wait(lambda: view.controlling)
        self.assertEqual(view.take.get_label(), "Return control")
        self.assertEqual(s.snapshot()["state"], "owner")
        with self.assertRaises(ValueError):
            s.operator(s.generation, "release", "someone-else")
        with self.assertRaises(RuntimeError):
            s.operator("old", "input", s.owner, dict(op="click", x=0, y=0))
        with self.assertRaises(ValueError):
            d.submit(dict(op="click", x=0, y=0))
        with patch.object(s, "exchange", wraps=s.exchange) as send:
            click = Mock()
            click.get_current_button.return_value = 1
            x, y = view.picture.get_width() / 2, view.picture.get_height() / 2
            view.press(click, 1, x, y)
            view.release(click, 1, x, y)
            view.input(dict(op="key", keys="Tab"))
            self.wait(lambda: not view.queued)
            self.assertEqual(
                [c.args[0] for c in send.call_args_list if c.args[0]["op"] != "watch"],
                [dict(op="click", x=720, y=405), dict(op="key", keys="Tab")],
            )
        view.take.emit("clicked")
        self.wait(lambda: not view.controlling)
        self.assertIsNone(s.owner)
        with self.assertRaises(ValueError):
            d.submit(dict(op="key", keys="Return"))
        d.capture()
        d.observed()
        d.submit(dict(op="key", keys="Tab"))
        view.take.emit("clicked")
        self.wait(lambda: view.controlling)
        view.close()
        self.wait(lambda: not s.owner)
        self.assertFalse(s.closed)

    def test_close_during_take_returns_desktop(self):
        import threading

        v = self.v
        room = Mock(closed=False, generation="ep")
        room.options.refresh = 400
        entered, release, done = threading.Event(), threading.Event(), threading.Event()

        def handoff(generation, op, lease, action):
            if op == "take":
                entered.set()
                release.wait(3)
                return "secret"
            if op == "release" and lease == "secret":
                done.set()

        room.operator.side_effect = handoff
        with patch.dict(v.workspace.ACTIVE, {"Hermes": room}):
            window = v.Viewer("Hermes", "ep", Mock())
            window.present()
            window.picture.set_paintable(
                v.Gdk.MemoryTexture.new(1, 1, v.Gdk.MemoryFormat.R8G8B8, v.GLib.Bytes.new(b"xyz"), 3)
            )
            window.toggle_control()
            self.assertTrue(entered.wait(2))
            window.close()
            release.set()
            self.assertTrue(done.wait(2))
