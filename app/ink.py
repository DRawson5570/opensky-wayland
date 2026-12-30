"""Shared drawing commands and transparent artwork in screenshot coordinates."""

import io
import json
import math
import socket
import subprocess
import threading
from pathlib import Path

from PIL import Image, ImageColor, ImageDraw, ImageFont

COLORS = {
    "red": "#ff465b",
    "blue": "#478cff",
    "yellow": "#ffda36",
    "green": "#24d9a5",
    "pink": "#ff64c2",
    "white": "#ffffff",
    "orange": "#ff923c",
    "purple": "#a181ff",
}
BOX = {"arrow", "circle", "highlight"}
TEXT = {"label", "write"}
DRAW = BOX | TEXT | {"point", "pen"}
OPS = DRAW | {"erase", "clear"}
PROMPT = """For drawing ON TOP of the screen, use these overlay actions. They never type into apps.
{"op":"circle","x":10,"y":20,"to_x":170,"to_y":90} (opposite corners, also highlight)
{"op":"arrow","x":40,"y":80,"to_x":100,"to_y":140} (tail to tip)
{"op":"point","x":160,"y":120} (a visible pointer without moving the mouse)
{"op":"label","x":120,"y":50,"text":"Start here"} (top left, up to 120 characters, write for handwriting)
{"op":"pen","points":[[50,80],[60,70],[70,80]]} (freehand stroke, 2 to 256 points)
Optional color for each drawing: red, blue, yellow, green, pink, white, orange or purple.
{"op":"erase","id":1} or {"op":"clear"}. Use returned IDs. Keep each shape within one monitor.
Leave requested markings visible when done. For an explanation use done.message to explain them.
Do not repeat successful marks. They may already be in the next screenshot."""


def validate(a, size):
    op = a["op"]
    fields = {"op"}

    def point(x, y):
        if type(x) is not int or type(y) is not int or not (0 <= x < size[0] and 0 <= y < size[1]):
            raise ValueError("Drawing coordinates must be integers within the image.")

    if op in DRAW and "color" in a:
        fields.add("color")
        if not isinstance(a["color"], str) or a["color"] not in COLORS:
            raise ValueError("Unknown ink color.")
    if op == "erase":
        fields.add("id")
        if type(a.get("id")) is not int or a["id"] <= 0:
            raise ValueError("Use a positive mark ID.")
    elif op == "pen":
        fields.add("points")
        path = a.get("points")
        if not isinstance(path, list) or not 2 <= len(path) <= 256:
            raise ValueError("Provide 2 to 256 points.")
        for pair in path:
            if not isinstance(pair, list) or len(pair) != 2:
                raise ValueError("Use [x,y] pairs.")
            point(*pair)
    elif op in DRAW:
        fields.update(("x", "y"))
        point(a.get("x"), a.get("y"))
        if op in BOX:
            fields.update(("to_x", "to_y"))
            point(a.get("to_x"), a.get("to_y"))
            if op != "arrow" and (a["x"] == a["to_x"] or a["y"] == a["to_y"]):
                raise ValueError("Choose opposite corners of a nonempty area.")
            if (a["x"], a["y"]) == (a["to_x"], a["to_y"]):
                raise ValueError("Arrow needs a direction.")
        if op in TEXT:
            fields.add("text")
            text = a.get("text")
            if (
                not isinstance(text, str)
                or not text.strip()
                or not text.isprintable()
                or len(text) > 120
            ):
                raise ValueError("Use a single line of 1–120 printable characters.")
    if set(a) != fields:
        raise ValueError("Unexpected drawing fields.")
    return a


def parse(op, args):
    args = list(args)
    item = {"op": op}
    if op in DRAW and args and args[0] in COLORS:
        item["color"] = args.pop(0)
    if op == "pen" and len(args) % 2 == 0:
        item["points"] = [[int(x), int(y)] for x, y in zip(args[::2], args[1::2])]
        return item
    if op == "clear":
        fields = []
    elif op == "erase":
        fields = ["id"]
    else:
        fields = ["x", "y"]
        if op in BOX:
            fields += ["to_x", "to_y"]
        if op in TEXT:
            fields.append("text")
    if len(args) != len(fields) or op == "pen":
        raise ValueError("Check the drawing arguments in SKILL.md.")
    for key, val in zip(fields, args):
        item[key] = val if key == "text" else int(val)
    return item


def localize(a, sizes):
    """Choose one tile and subtract its left edge, including single-screen grants."""
    left = 0
    points = a.get("points") or [[a["x"], a["y"]]]
    if a["op"] in BOX:
        points.append([a["to_x"], a["to_y"]])
    for index, (width, height) in enumerate(sizes):
        if all(left <= x < left + width and 0 <= y < height for x, y in points):
            result = dict(a)
            for key in ("x", "to_x"):
                if key in result:
                    result[key] -= left
            if "points" in result:
                result["points"] = [[x - left, y] for x, y in points]
            return index, left, result
        left += width
    raise ValueError("Place each mark on a single shared monitor.")


def draw_text(draw, a, x, y, w, h, color):
    script = a["op"] == "write"
    face = (
        "/usr/share/fonts/opentype/urw-base35/Z003-MediumItalic.otf" if script else "DejaVuSans-Bold.ttf"
    )
    try:
        font = ImageFont.truetype(face, 80 if script else 41)
    except OSError:
        font = ImageFont.truetype("DejaVuSans.ttf", 44)
    lines = [""]
    for char in a["text"]:
        if font.getlength(lines[-1] + char) > min(w - 100, 950):
            lines.append("")
        lines[-1] += char
    text = "\n".join(lines)
    box = draw.multiline_textbbox((0, 0), text, font=font, spacing=12)
    tw, th = box[2] - box[0], box[3] - box[1]
    x = max(0, min(x, w - tw - 60))
    y = max(0, min(y, h - th - 44))
    if not script:
        draw.rounded_rectangle(
            (x, y, x + tw + 54, y + th + 40), radius=20, fill=(17, 23, 45, 245), outline=color, width=5
        )
    draw.multiline_text(
        (x + 27 - box[0], y + 20 - box[1]),
        text,
        fill=color if script else "white",
        font=font,
        spacing=12,
        stroke_width=4 if script else 0,
        stroke_fill="#14192b",
    )
    if script:
        draw.multiline_text(
            (x + 27 - box[0], y + 20 - box[1]),
            text,
            fill=color,
            font=font,
            spacing=12,
            stroke_width=1,
            stroke_fill=color,
        )


def paint(a, size):
    """Draw at double resolution. Only transparent artwork reaches the display helper."""
    w, h = (2 * n for n in size)
    im = Image.new("RGBA", (w, h))
    d = ImageDraw.Draw(im)
    op = a["op"]
    color = COLORS[a.get("color", "yellow" if op == "highlight" else "red")]
    edge = (16, 22, 42, 215)
    x, y = 2 * a.get("x", 0), 2 * a.get("y", 0)
    if op in BOX:
        u, v = 2 * a["to_x"], 2 * a["to_y"]
        bounds = (min(x, u), min(y, v), max(x, u), max(y, v))
    if op == "highlight":
        d.rounded_rectangle(
            bounds,
            radius=10,
            fill=ImageColor.getrgb(color) + (84,),
            outline=ImageColor.getrgb(color) + (220,),
            width=4,
        )
    elif op in TEXT:
        draw_text(d, a, x, y, w, h, color)
    elif op == "point":
        for r, c, thick in ((35, edge, 14), (32, color, 8), (10, "white", 11), (7, color, 8)):
            d.ellipse((x - r, y - r, x + r, y + r), outline=c, width=thick)
    elif op == "circle":
        d.ellipse(bounds, outline=edge, width=15)
        x1, y1, x2, y2 = bounds
        if min(x2 - x1, y2 - y1) > 8:
            d.ellipse((x1 + 3, y1 + 3, x2 - 3, y2 - 3), outline=color, width=9)
        else:
            d.ellipse(bounds, outline=color, width=4)
    else:
        if op == "pen":
            paths = [[(2 * px, 2 * py) for px, py in a["points"]]]
        else:
            angle = math.atan2(v - y, u - x)
            length = min(46, math.hypot(u - x, v - y) * 0.48)

            def wing(t):
                return (u - length * math.cos(t), v - length * math.sin(t))

            paths = [[(x, y), (u, v)], [wing(angle - 0.53), (u, v), wing(angle + 0.53)]]
        for width, fill in ((15, edge), (9, color)):
            for path in paths:
                d.line(path, fill=fill, width=width, joint="curve")
                for px, py in (path[0], path[-1]):
                    r = width // 2
                    d.ellipse((px - r, py - r, px + r, py + r), fill=fill)
    return im


class Layer:
    """One grant's vector marks. Never keep the user's image or portal session."""

    def __init__(self, changed=lambda: None):
        self.changed = changed
        self.lock = threading.RLock()
        self.marks = {}
        self.serial = 0
        self.proc = self.channel = None

    def clear(self):
        with self.lock:
            self.marks.clear()
            if self.proc:
                self.channel.close()
                try:
                    self.proc.wait(0.35)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    self.proc.wait()
                self.proc = self.channel = None
            self.changed()

    def display(self, tiles):
        if not self.proc:
            self.channel, child = socket.socketpair()
            self.channel.settimeout(5)
            with child:
                self.proc = subprocess.Popen(
                    [
                        "/usr/bin/python3",
                        "-IB",
                        str(Path(__file__).with_name("overlay.py")),
                        str(child.fileno()),
                    ],
                    pass_fds=[child.fileno()],
                )
        packet = json.dumps(tiles).encode()
        self.channel.sendall(len(packet).to_bytes(4, "big") + packet)
        if self.channel.recv(1) != b"+":
            raise RuntimeError("Display layout changed or overlay unavailable. Check XWayland.")

    def apply(self, a, desktop):
        import base64

        with self.lock:
            desktop.check()
            if a["op"] == "clear":
                self.clear()
                return "Cleared"
            if a["op"] == "erase":
                if not self.marks.pop(a["id"], None):
                    raise ValueError("Unknown mark ID.")
                result = "Erased"
            else:
                if len(self.marks) >= 48:
                    raise ValueError("Clear some marks before adding more.")
                index, _, local = localize(a, desktop.sizes)
                self.serial += 1
                self.marks[self.serial] = (index, local)
                result = f"Mark {self.serial}"
            if not self.marks:
                self.clear()
                return result
            tiles = []
            for i, monitor in enumerate(desktop.monitors):
                art = None
                for index, shape in self.marks.values():
                    if i == index:
                        part = paint(shape, desktop.sizes[i])
                        if art is None:
                            art = part
                        else:
                            art.alpha_composite(part)
                if art is None:
                    continue
                if monitor.position is None or not monitor.logical:
                    self.clear()
                    raise RuntimeError("GNOME did not report the screen layout.")
                out = io.BytesIO()
                art.resize(monitor.logical, Image.Resampling.LANCZOS).save(out, "PNG", compress_level=1)
                tiles.append(
                    [*monitor.position, *monitor.logical, base64.b64encode(out.getvalue()).decode()]
                )
            desktop.check()
            self.display(tiles)
            self.changed()
            return result
