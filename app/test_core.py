"""No access to the user's desktop or running models."""

import threading
import unittest

import actions
import bridge
import desktop
from fixture import NORMALIZED, PIXELS, Canvas
from PIL import Image


class Actions(unittest.TestCase):
    def setUp(self):
        self.d = Canvas()
        self.c = actions.Controller(self.d, "Auto", None, lambda _: None)

    def test_two_coordinate_systems(self):
        for r, x, y in [(NORMALIZED, 712, 581), (PIXELS, 570, 290)]:
            self.d.applied.clear()
            replies = iter([dict(op="click", x=x, y=y), dict(op="done", message="Saved")])
            self.assertEqual(
                actions.automate(self.c, r, "Save", lambda *_, items=replies: next(items)), "Saved"
            )
            self.assertAlmostEqual(self.d.applied[0]["x"], 570, delta=1)
            self.assertEqual(self.d.applied[0]["y"], 290)

    def test_strict(self):
        for command in (
            None,
            [],
            {},
            dict(op="click", x=True, y=5),
            dict(op="move", x=-1, y=0),
            dict(op="scroll", x=0, y=0, steps=21),
            dict(op="key", keys="Ctrl+NoKey"),
            dict(op="click", x=800, y=0),
            dict(op="key", keys="Return", extra=0),
            dict(op="type", text="\x1b"),
            dict(op="shell", text="echo"),
        ):
            with self.subTest(command), self.assertRaises(ValueError):
                actions.validate(command, (800, 500))

    def test_review(self):
        approved = []
        self.c.mode = "Review"
        self.c.review = lambda a, im: approved.append(im)
        self.c.observe()
        self.c.act(dict(op="click", x=570, y=290))
        self.assertEqual(len(approved), 1)
        self.assertEqual(approved[0].getpixel((570, 290)), (229, 45, 55))

    def test_stale_and_view_only(self):
        a = dict(op="click", x=570, y=290)
        self.c.observe()
        self.d.capture = lambda: Image.new("RGB", (800, 500), "black")
        self.assertIn("No input sent", self.c.act(a))
        self.c.mode = "Observe"
        self.c.observe()
        with self.assertRaises(ValueError):
            self.c.act(a)
        self.assertFalse(self.d.applied)

    def test_stop_during_inference(self):
        def slow(*args):
            self.d.stop.set()
            return dict(op="click", x=570, y=290)

        with self.assertRaises(InterruptedError):
            actions.automate(self.c, PIXELS, "Save", slow)
        self.assertFalse(self.d.applied)

    def test_chat(self):
        with self.assertRaises(ValueError):
            bridge.dispatch(self.c, ["click", "570", "290"])
        self.assertIn("png", bridge.dispatch(self.c, ["look"]))
        self.assertEqual(bridge.dispatch(self.c, ["click", "570", "290"]), {"result": "Applied", "visual_change": "changed"})
        refused = bridge.dispatch(self.c, ["click", "570", "290"])
        self.assertIn("No input sent", refused["error"])
        self.assertIn("Saved", bridge.dispatch(self.c, ["read"])["words"])


class Portal(unittest.TestCase):
    def setUp(self):
        self.d = desktop.Desktop.__new__(desktop.Desktop)
        self.d.stop = threading.Event()
        self.d.deadline = float("inf")
        self.d.monitors = [desktop.Monitor(42, (1600, 1000), (0, 0), None, -1)]
        self.d.sizes = [(800, 500)]
        self.d.session = "/test"
        self.events = []
        self.d.call = lambda iface, method, params: self.events.append((method, params.unpack()))

    def test_keys_and_coordinates(self):
        self.d.perform(dict(op="click", x=570, y=290), (800, 500))
        self.assertEqual(
            self.events[0], ("NotifyPointerMotionAbsolute", ("/test", {}, 42, 1141.0, 581.0))
        )
        self.assertEqual([args[-2:] for name, args in self.events[1:]], [(272, 1), (272, 0)])
        self.d.perform(dict(op="key", keys="Ctrl+s"), (800, 500))
        self.assertEqual(
            [args[-2:] for name, args in self.events[-4:]], [(65507, 1), (115, 1), (115, 0), (65507, 0)]
        )
        self.d.perform(dict(op="type", text="Ab!"), (800, 500))
        self.assertEqual([args[-2] for name, args in self.events[-6::2]], [65, 98, 33])

    def test_second_monitor(self):
        self.d.monitors.append(desktop.Monitor(43, (1920, 1080), (1600, 0), None, -1))
        self.d.sizes.append((1200, 675))
        a, b = [Image.new("RGB", wh, color) for wh, color in zip(self.d.sizes, ("red", "blue"))]
        combined = desktop.compose([a, b])
        self.assertEqual(combined.size, (2000, 675))
        self.assertEqual(combined.getpixel((800, 20)), (0, 0, 255))
        self.assertEqual(self.d.point(800, 0), (43, 0.8, 0.8))
        self.assertEqual(self.d.point(799, 0), (42, 1599.0, 1.0))
        with self.assertRaises(ValueError):
            self.d.point(500, 600)

    def test_cancel_releases_button(self):
        def cancel(_):
            if len(self.events) > 1:
                self.d.stop.set()
                self.d.check()

        self.d.pause = cancel
        with self.assertRaises(InterruptedError):
            self.d.perform(dict(op="drag", x=1, y=2, to_x=5, to_y=6), (800, 500))
        self.assertEqual(self.events[-1][1][-2:], (272, 0))

    def test_gstreamer_stride(self):
        v = desktop.Video("videotestsrc is-live=true pattern=green ! video/x-raw,width=803,height=481")
        try:
            frame = v.capture(self.d.check)
            self.assertEqual(frame.size, (803, 481))
            self.assertEqual(frame.getpixel((200, 351)), (0, 255, 0))
        finally:
            v.close()


if __name__ == "__main__":
    unittest.main()
