"""Click feedback and single-use close-ups for a single authorized controller."""
from dataclasses import dataclass
from PIL import Image, ImageChops

CLICKS = ("click", "right", "double")


def visibly_changed(before, after, point):
    """Ignore tiny animations away from the click. This is not proof of success."""
    if before.size != after.size:
        return True
    diff = ImageChops.difference(before, after)
    r, g, b = diff.split()
    delta = ImageChops.lighter(r, ImageChops.lighter(g, b))
    x, y = point
    near = delta.crop((x - 36, y - 36, x + 37, y + 37))
    return sum(near.histogram()[32:]) >= 24 or sum(delta.histogram()[32:]) >= max(120, delta.width * delta.height // 1200)


@dataclass(frozen=True)
class Zoom:
    rect: tuple
    box: tuple
    image: Image.Image
    sizes: tuple
    automatic: bool
    overview: Image.Image
    overview_sizes: tuple
    compact: bool

    def translate(self, action):
        if action.get("op") not in CLICKS:
            raise ValueError("Use a click, right or double inside the detail, or look again.")
        left, top, right, bottom = self.box
        return dict(action,
                    x=left + (2 * action["x"] + 1) * (right - left) // (2 * self.image.width),
                    y=top + (2 * action["y"] + 1) * (bottom - top) // (2 * self.image.height))


def source_images(desk):
    if getattr(desk, "monitors", None):
        return [m.video.last for m in desk.monitors]
    return [getattr(desk, "last", None)]


def closeup(c, rect, automatic=False):
    """Use the full capture behind the preview, keeping the original age and lease."""
    from desktop import compose

    desk = c.desktop
    if c.frame is None or c.input_only or c.zoom or c.options.expired(c.when):
        raise ValueError("detail requires a fresh preview. Run 'look small' first.")
    if not automatic and not desk.compact:
        raise ValueError("This image is already high resolution. Run 'look small' before detail.")
    if hasattr(desk, "check"):
        desk.check()
    if getattr(desk, "seen", None) != getattr(desk, "epoch", None) and hasattr(desk, "seen"):
        raise ValueError("Control changed. Look again.")
    sources = source_images(desk)
    sizes = getattr(desk, "sizes", ())
    if len(sources) != len(sizes) or any(im is None for im in sources):
        raise ValueError("No cached full image. Look again.")
    x, y, w, h = rect
    if min(x, y) < 0 or min(w, h) <= 0:
        raise ValueError("Expected a positive rectangle inside one monitor.")
    offset = 0
    for im, (pw, ph) in zip(sources, sizes):
        if x >= pw:
            x -= pw
            offset += im.width
            continue
        if x + w > pw or y + h > ph:
            break
        left, top = x * im.width // pw, y * im.height // ph
        right = ((x + w) * im.width + pw - 1) // pw
        bottom = ((y + h) * im.height + ph - 1) // ph
        image = im.crop((left, top, right, bottom))
        if automatic:
            image = image.resize((image.width * 2, image.height * 2), Image.Resampling.LANCZOS)
        image.thumbnail((960, 540), Image.Resampling.LANCZOS)
        zoom = Zoom(tuple(rect), (offset + left, top, offset + right, bottom),
                    image, tuple(s.size for s in sources), automatic, c.frame, tuple(sizes), desk.compact)
        c.miss = None
        if c.mode in ("Auto", "Review"):
            # Approval and the last-minute screen check both use the original full image.
            c.frame = compose(sources)
            c.zoom = zoom
            desk.compact = False
            desk.sizes = list(zoom.sizes)
        else:
            c.frame = None
        return zoom
    raise ValueError("Keep the detail rectangle within one monitor.")


@dataclass
class Miss:
    op: str
    point: tuple
    image: Image.Image
    epoch: object
    repeated: bool

    def matches(self, c, frame):
        return (self.epoch == getattr(c.desktop, "epoch", None) and
                not visibly_changed(self.image, frame, self.point))


def feedback(c, action, before, previous):
    """Observe once after the configured input delay. Never retry a click."""
    c.miss = None
    try:
        after = c.desktop.capture()
    except (OSError, RuntimeError, ValueError):
        c.feedback = {"visual_change": "unknown", "hint": "Check the screen before retrying."}
        return
    if after.size != before.size or (hasattr(c.desktop, "seen") and
            c.desktop.seen != getattr(c.desktop, "epoch", None)):
        c.feedback = {"visual_change": "unknown"}
        return
    pt = action["x"], action["y"]
    if visibly_changed(before, after, pt):
        c.feedback = {"visual_change": "changed"}
        return
    repeated = (previous is not None and previous.op == action["op"] and
                max(abs(a-b) for a,b in zip(pt, previous.point)) <= 12 and
                previous.matches(c, before))
    c.miss = Miss(action["op"], pt, after, getattr(c.desktop, "epoch", None), repeated)
    c.feedback = {"visual_change": "unchanged", "hint": "Check the result before repeating. A click can work silently."}
    if repeated:
        c.feedback["next_look"] = "Close-up if still unchanged. Use look high for the full view."


def adaptive(c):
    """Only zoom a fresh observation if the same area is still unchanged."""
    miss = c.miss
    if miss is None:
        return None
    if not miss.matches(c, c.frame):
        c.miss = None
        return None
    if not miss.repeated:
        return None
    c.miss = None
    x, y = miss.point
    offset = 0
    for pw, ph in getattr(c.desktop, "sizes", ()):
        if offset <= x < offset + pw and y < ph:
            w, h = min(pw, 240), min(ph, 144)
            rect = (max(offset, min(x - w//2, offset + pw - w)), max(0, min(y - h//2, ph - h)), w, h)
            return closeup(c, rect, automatic=True)
        offset += pw
    return None
