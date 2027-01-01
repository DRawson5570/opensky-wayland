"""Synthetic click feedback, stale-input checks and exact native point mapping."""
import threading
import unittest
from types import SimpleNamespace
from PIL import Image
import actions
import bridge
import desktop
import preferences


class Screen:
    scope = "Private"
    private = True
    network = False
    workspace = "/tmp"
    epoch = 1
    compact = True

    def __init__(self):
        self.stop = threading.Event()
        self.image = Image.new("RGB", (1440, 810), "white")
        self.inputs = []
        self.paint = False

    def capture(self):
        self.last = self.image.copy()
        frame = desktop.preview(self.last, 1) if self.compact else self.last
        self.sizes = [frame.size]
        return frame

    def observed(self):
        self.seen = self.epoch

    def perform(self, action, size):
        if self.private and self.seen != self.epoch:
            raise ValueError("Control changed")
        self.inputs.append((action, size))
        if self.paint:
            self.image.paste("black", (10, 10, 360, 280))

    def check(self):
        pass

    def pause(self, seconds):
        pass


class Targeting(unittest.TestCase):
    def setUp(self):
        self.d = Screen()
        self.reviews = []
        self.c = actions.Controller(self.d, "Auto", lambda a, frame: self.reviews.append(a), lambda _: None)

    def send(self, *args):
        return bridge.dispatch(self.c, list(map(str, args)))

    def zoom(self):
        self.send("look", "small", "grid")
        return self.send("detail", 101, 105, 200, 30)

    def test_exact_edges_single_use_and_review(self):
        self.c.mode = "Review"
        r = self.zoom()
        self.assertFalse(r["fresh_look_required"])
        self.assertEqual((r["width"], r["height"]), (301, 46))
        with self.assertRaises(ValueError):
            self.send("click", 150, 24)
        with self.assertRaises(ValueError):
            self.send("detail", "click", 301, 20)
        reply = self.send("detail", "click", 300, 45)
        expected = dict(op="click", x=451, y=202)
        self.assertEqual(self.reviews, [expected])
        self.assertEqual(self.d.inputs, [(expected, (1440, 810))])
        self.assertEqual(reply["visual_change"], "unchanged")
        self.assertFalse(reply["detail_active"])
        with self.assertRaises(ValueError):
            self.send("detail", "click", 20, 20)
        self.assertEqual(self.send("key", "Tab")["result"], "Applied")
        self.assertEqual(self.d.inputs[-1][1], (960, 540))
        self.assertEqual(len(self.reviews), 2)

    def test_click_checks_and_no_retry(self):
        self.d.paint = True
        self.send("look", "small")
        self.assertEqual(self.send("click", 40, 45)["visual_change"], "changed")
        reply = self.send("key", "Return")
        self.assertIn("No input sent", reply["error"])
        self.assertEqual(len(self.d.inputs), 1)

    def test_repeated_nearby_unchanged_and_clock(self):
        for x in (150, 154):
            self.send("look", "small", "grid")
            reply = self.send("click", x, 100)
            self.assertEqual(reply["visual_change"], "unchanged")
            self.assertEqual("next_look" in reply, x == 154)
            self.d.image.paste("black", (1400, 8, 1412, 18))
        r = self.send("look", "small", "grid")
        self.assertTrue(r["automatic"])
        self.assertIn("grid", r)
        self.assertEqual((r["width"], r["height"]), (720, 432))
        self.assertEqual(len(self.d.inputs), 2)
        self.send("detail", "double", 360, 216)
        self.assertEqual(self.d.inputs[-1][0], dict(op="double", x=231, y=150))
        self.assertEqual(self.send("look", "small")["quality"], "small")

    def test_delayed_change_and_explicit_high_cancel_zoom(self):
        for target in ("delayed", "high", "handoff"):
            for _ in range(2):
                self.send("look", "small")
                self.send("right", 300, 250)
            if target == "delayed":
                self.d.image.paste("blue", (410, 320, 560, 420))
            if target == "handoff":
                self.d.epoch += 1
            quality = "high" if target == "high" else "small"
            self.assertEqual(self.send("look", quality)["quality"], quality)

    def test_zoom_read_only_stale_expired_takeover(self):
        for mode in ("Observe", "Annotate"):
            self.c.mode = mode
            self.assertTrue(self.zoom()["fresh_look_required"])
            with self.assertRaises(ValueError):
                self.send("detail", "click", 1, 1)
        self.c.mode = "Auto"
        self.zoom()
        self.d.image.paste("black", (100, 100, 200, 200))
        self.assertIn("error", self.send("detail", "click", 6, 8))
        self.zoom()
        self.d.epoch += 1
        with self.assertRaises(ValueError):
            self.send("detail", "click", 1, 1)
        self.c.options = preferences.Options(expiry=3)
        self.zoom()
        self.c.when -= 180
        self.assertIn("error", self.send("detail", "click", 1, 1))
        self.assertEqual(self.d.inputs, [])

    def test_second_monitor_seam_and_downsampling(self):
        self.d.private = False
        self.d.monitors = [SimpleNamespace(video=SimpleNamespace(last=Image.new("RGB", size)))
                           for size in [(1200, 675), (1600, 900)]]
        def capture():
            ims = [m.video.last for m in self.d.monitors]
            if self.d.compact:
                ims = [desktop.preview(im, 2) for im in ims]
            self.d.sizes = [im.size for im in ims]
            return desktop.compose(ims)
        self.d.capture = capture
        self.send("look", "small")
        seam = self.d.sizes[0][0]
        with self.assertRaises(ValueError):
            self.send("detail", seam-1, 0, 2, 10)
        r = self.send("detail", seam, 0, *self.d.sizes[1])
        self.assertEqual(r["width"], 960)
        self.send("detail", "right", 959, 539)
        self.assertEqual(self.d.inputs[-1], (dict(op="right", x=2799, y=899), (2800, 900)))

    def test_direct_model(self):
        seen = []
        self.c.options = preferences.Options(quality="small")
        def ask(route, system, prompt, frame, stop):
            seen.append(frame.size)
            if len(seen) == 3:
                self.assertIn("Automatic close-up", prompt)
                self.assertIn("unchanged", prompt)
                return dict(op="click", x=360, y=216)
            if len(seen) == 4:
                return dict(op="done", message="OK")
            return dict(op="click", x=200, y=200)
        route = SimpleNamespace(name="Local", coordinates="pixels")
        self.assertEqual(actions.automate(self.c, route, "test", ask), "OK")
        self.assertEqual(seen[2], (720, 432))
        self.assertEqual(self.d.inputs[-1][0], dict(op="click", x=300, y=300))


if __name__ == "__main__":
    unittest.main()
