"""One-shot rulers for a model image. Never mutate or resize the observation."""
from functools import lru_cache

from PIL import ImageDraw, ImageFont


@lru_cache(maxsize=4)
def font(size):
    try:
        return ImageFont.truetype("DejaVuSansMono-Bold.ttf", size)
    except OSError:
        return ImageFont.load_default(size=size)


def ticks(length, normalized=False):
    """Map labels to exact samples, including the 1000 endpoint for normalized axes."""
    if normalized:
        return [(round(value * (length - 1) / 1000), value) for value in range(0, 1001, 50)]
    return [(v, v) for v in range(0, length, 50)]


def overlay(image, *, normalized=False):
    pic = image.convert("RGB")  # independent pixels, including on an RGB input
    w, h = pic.size
    draw = ImageDraw.Draw(pic, "RGBA")
    face = font(13 if min(w, h) >= 450 else 11)
    axes = (ticks(w, normalized), ticks(h, normalized))
    colors = ((93, 221, 255), (255, 200, 102))
    shadow = (5, 18, 39)

    for axis, marks in enumerate(axes):
        for pos, value in marks:
            major = value % 100 == 0
            for n, fill in ((pos+1, shadow + (75 if major else 42,)),
                            (pos, colors[axis] + (134 if major else 78,))):
                line = (n, 0, n, h-1) if axis == 0 else (0, n, w-1, n)
                draw.line(line, fill=fill)

    # Put the axis labels on opposing edges. Reserve the top left for the
    # shared origin and suppress only colliding duplicates in tight corners.
    used = []
    def label(x, y, text, color):
        left, top, right, bottom = face.getbbox(text)
        width, height = right-left+8, bottom-top+6
        if width > w or height > h:
            return
        x = max(0, min(x-width//2, w-width))
        y = max(0, min(y-height//2, h-height))
        if any(x < r and x+width > l and y < b and y+height > t for l,t,r,b in used):
            return
        used.append((x, y, x+width, y+height))
        draw.rounded_rectangle((x,y,x+width-1,y+height-1), radius=3, fill=shadow+(225,))
        draw.text((x+4-left,y+3-top), text, font=face, fill=color+(255,))

    label(0, 0, "0,0", (255,255,255))
    for opposite in (False, True):
        for axis, marks in enumerate(axes):
            for pos, value in marks:
                if value == 0 or value % 100:
                    continue
                if axis == 0:
                    label(pos, h-1 if opposite else 0, str(value), colors[axis])
                else:
                    label(w-1 if opposite else 0, pos, str(value), colors[axis])
    return pic
