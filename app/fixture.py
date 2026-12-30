"""Test fixture with a simulated two-state desktop."""

import threading

from models import Route
from PIL import Image, ImageDraw, ImageFont

PIXELS = Route("Example", "http://127.0.0.1:8080/v1", "demo")
NORMALIZED = Route("Example", "http://127.0.0.1:8080/v1", "demo", "normalized")


class Canvas:
    scope = "Shared"

    def __init__(self):
        self.stop = threading.Event()
        self.applied = []

    def capture(self):
        im = Image.new("RGB", (800, 500), "#f8fafb")
        draw = ImageDraw.Draw(im)
        font = ImageFont.truetype("DejaVuSans.ttf", 32)
        draw.text(
            (55, 60),
            "Saved successfully" if self.applied else "Unsaved draft",
            font=font,
            fill="#1d2541",
        )
        if not self.applied:
            draw.rounded_rectangle((420, 240, 720, 340), radius=16, fill="#3348c0")
            draw.text((570, 290), "Save", anchor="mm", font=font)
        return im

    def perform(self, a, size):

        if self.applied or a["op"] != "click" or not (420 <= a["x"] <= 720 and 240 <= a["y"] <= 340):
            raise AssertionError("Expected one click on Save")
        self.applied.append(a)

    def check(self):
        if self.stop.is_set():
            raise InterruptedError()

    def pause(self, _):
        self.check()
