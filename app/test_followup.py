"""Reuse private observations for input while the original frame is valid."""
import unittest

from PIL import Image

import actions
import preferences
import bridge


class StaticDisplay:
    private = True
    compact = False
    scope = "Private"
    workspace = "/home/crew/Files"
    network = False

    def __init__(self):
        self.image = Image.new("RGB", (320, 180), "white")
        self.inputs = []
        self.epoch = 1

    def capture(self):
        return self.image.copy()

    def observed(self):
        self.seen = self.epoch

    def perform(self, action, size):
        if self.private and self.seen != self.epoch:
            raise ValueError("Viewer changed")
        self.inputs.append(action["op"])

    def pause(self, seconds):
        pass


class FollowUp(unittest.TestCase):
    def setUp(self):
        self.screen = StaticDisplay()
        self.approved = []
        self.c = actions.Controller(self.screen, "Auto",
                                    lambda a, preview: self.approved.append(a["op"]),
                                    lambda _: None)

    def send(self, *args):
        return bridge.dispatch(self.c, list(args))

    def test_private_sequence(self):
        with self.assertRaises(ValueError):
            self.send("type", "hello")
        self.send("look")
        before = self.c.when
        self.send("click", "60", "45")
        self.send("type", "hello")
        self.send("key", "Return")
        self.assertEqual(self.screen.inputs, ["click", "type", "key"])
        self.assertEqual(self.c.when, before)

    def test_shared_still_consumes_frame(self):
        self.screen.private = False
        self.c.options = preferences.defaults(False)
        self.send("look")
        self.send("click", "60", "45")
        with self.assertRaises(ValueError):
            self.send("key", "Tab")
        self.assertEqual(self.screen.inputs, ["click"])

    def test_changed_region_invalidates_followup(self):
        self.send("look")
        self.send("move", "10", "10")
        self.screen.image.paste("black", (40, 25, 81, 66))
        self.assertIn("No input sent", self.send("click", "60", "45")["result"])
        with self.assertRaises(ValueError):
            self.send("type", "hello")
        self.assertEqual(self.screen.inputs, ["move"])

    def test_review_still_approves_each(self):
        self.c.mode = "Review"
        self.send("look")
        self.send("type", "hello")
        self.send("key", "Tab")
        self.assertEqual(self.approved, ["type", "key"])

    def test_optional_expiry(self):
        self.screen.private = False
        self.c.options = preferences.Options(expiry=3)
        self.send("look")
        self.c.when -= 181
        self.assertIn("No input sent", self.send("key", "Tab")["result"])
        self.screen.private = True
        self.c.options = preferences.defaults(True)
        self.send("look")
        self.c.when -= 24 * 3600
        self.send("move", "1", "1")
        self.send("key", "Tab")
        self.assertEqual(self.screen.inputs, ["move", "key"])
        self.screen.image.paste("black", (0, 0, 320, 180))
        self.assertIn("No input sent", self.send("key", "Tab")["result"])

    def test_takeover(self):
        self.send("look")
        self.send("type", "hello")
        self.screen.epoch += 1
        with self.assertRaisesRegex(ValueError, "Viewer changed"):
            self.send("key", "Return")
        self.assertIsNone(self.c.frame)
        self.assertEqual(self.screen.inputs, ["type"])

    def test_observe_stays_read_only(self):
        self.c.mode = "Observe"
        self.send("look")
        with self.assertRaises(ValueError):
            self.send("type", "hello")
        self.assertFalse(self.screen.inputs)
