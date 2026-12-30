"""Ink rendering and grant tests. Optional X11 test requires an isolated Xvfb."""

import base64
import io
import os
import subprocess
import unittest
from types import SimpleNamespace

import actions
import bridge
import ink
from fixture import NORMALIZED, Canvas
from PIL import Image


class Marks(unittest.TestCase):
    def setUp(self):
        self.layer = ink.Layer()
        self.addCleanup(self.layer.clear)
        self.tiles = []
        self.layer.display = lambda tiles: self.tiles.append(tiles)
        self.desk = Canvas()
        self.desk.sizes = [(400, 500), (400, 500)]
        self.desk.monitors = [SimpleNamespace(position=(x, 0), logical=(800, 1000)) for x in (0, 800)]
        self.c = actions.Controller(self.desk, "Annotate", None, lambda _: None, self.layer)

    def run_action(self, args):
        self.c.observe()
        return bridge.dispatch(self.c, args)["result"]

    def test_draw_erase(self):
        self.assertEqual(self.run_action(["circle", "blue", "100", "200", "300", "300"]), "Mark 1")
        self.assertEqual(self.run_action(["point", "red", "570", "290"]), "Mark 2")
        _left, right = self.tiles[-1]
        self.assertEqual(right[:4], [800, 0, 800, 1000])
        with Image.open(io.BytesIO(base64.b64decode(right[-1]))) as image:
            self.assertEqual(image.getpixel((340, 580)), (255, 70, 91, 255))
            self.assertEqual(image.getpixel((0, 0))[-1], 0)
        info = bridge.dispatch(self.c, ["status"])
        self.assertEqual(info["marks"], [1, 2])
        self.assertEqual(bridge.dispatch(self.c, ["erase", "1"])["result"], "Erased")
        self.assertEqual(self.tiles[-1], [right])
        with self.assertRaises(ValueError):
            bridge.dispatch(self.c, ["erase", "1"])
        bridge.dispatch(self.c, ["clear"])
        self.assertFalse(self.layer.marks)
        self.assertFalse(self.desk.applied)

    def test_parse_and_render(self):
        for op in ("label", "write", "arrow", "highlight", "circle", "pen", "point"):
            args = [op, "green", "25", "50"]
            if op in ink.BOX or op == "pen":
                args.extend(["240", "110"])
            if op in ink.TEXT:
                args.append("Start here")
            with self.subTest(op):
                a = actions.validate(ink.parse(op, args[1:]), (400, 500))
                image = ink.paint(a, (400, 500))
                self.assertTrue(image.getbbox())
                self.assertEqual(image.getpixel((799, 999))[3], 0)

    def test_invalid(self):
        for command in (
            ["pen", "1"],
            ["write", "500", "0", "a\nb"],
            ["circle", "399", "20", "420", "60"],
            ["arrow", "-1", "2", "3", "4"],
            ["point", "0", "500"],
            ["clear", "all"],
            ["pen", "400", "40", "300", "2"],
            ["key", "Super"],
            ["click", "570", "290"],
        ):
            with self.subTest(command), self.assertRaises(ValueError):
                self.run_action(command)
        self.c.mode = "Observe"
        with self.assertRaises(ValueError):
            self.run_action(["point", "200", "350"])
        self.assertFalse(self.desk.applied)
        self.assertFalse(self.tiles)

    def test_right_screen_only(self):
        self.desk.monitors.pop(0)
        self.desk.sizes = [(800, 500)]
        self.run_action(["label", "770", "494", "Edge"])
        self.assertEqual(self.tiles[-1][0][0], 800)
        self.assertEqual(self.layer.marks[1][1]["x"], 770)

    def test_automate_stroke(self):
        sequence = iter(
            [dict(op="pen", points=[[650, 300], [800, 500]]), dict(op="done", message="See mark")]
        )
        result = actions.automate(self.c, NORMALIZED, "Underline", lambda *_: next(sequence))
        self.assertEqual(result, "See mark")
        self.assertEqual(self.layer.marks[1], (1, dict(op="pen", points=[[119, 150], [239, 250]])))
        self.assertFalse(self.desk.applied)

    def test_review_preview(self):
        self.c.mode = "Review"
        frames = []
        self.c.review = lambda a, im: frames.append(im)
        self.run_action(["point", "570", "290"])
        self.assertEqual(len(frames), 1)
        self.assertGreater(frames[0].getpixel((570, 290))[0], 240)

    @unittest.skipUnless(os.environ.get("OPENSKY_XVFB") == "1", "requires a private 800x500 Xvfb")
    def test_click_through(self):
        import tkinter as tk

        app = tk.Tk()
        self.addCleanup(app.destroy)
        self.assertEqual(app.winfo_screenwidth(), 800)
        layer = ink.Layer()
        self.addCleanup(layer.clear)
        self.desk.sizes = [(800, 500)]
        self.desk.monitors = [SimpleNamespace(position=(0, 0), logical=(800, 500))]
        app.geometry("300x100+100+100")
        hits = []
        button = tk.Button(app, text="Target", command=lambda: hits.append(True))
        button.pack(expand=True, fill="both")
        app.update()
        layer.apply(dict(op="point", x=200, y=150), self.desk)
        subprocess.run(
            ["xdotool", "search", "--onlyvisible", "--name", "OpenSky Wayland Ink"], check=True
        )
        subprocess.run(["xdotool", "mousemove", "200", "150", "click", "1"], check=True)
        for _ in range(5):
            app.update()
        self.assertEqual(hits, [True])
        proc = layer.proc
        layer.clear()
        self.assertEqual(proc.returncode, 0)
