"""Wayland desktop I/O through one temporary XDG portal session."""

import contextlib
import os
import secrets
import threading
import time
import preferences
from dataclasses import dataclass

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gst", "1.0")
gi.require_version("GstVideo", "1.0")
from actions import chord
from gi.repository import Gdk, Gio, GLib, Gst, GstVideo
from monitors import select_streams
from PIL import Image

BUS = "org.freedesktop.portal.Desktop"
ROOT = "/org/freedesktop/portal/desktop"
PORTAL = "org.freedesktop.portal."
REMOTE = PORTAL + "RemoteDesktop"
CAST = PORTAL + "ScreenCast"
V = GLib.Variant


def export_parent(window, callback):
    """Called on the GTK thread once per window, before requesting access."""
    gi.require_version("GdkWayland", "4.0")
    from gi.repository import GdkWayland

    surface = window.get_surface()
    if isinstance(surface, GdkWayland.WaylandToplevel):

        def exported(obj, handle, *args):
            callback("wayland:" + handle)

        if surface.export_handle(exported, None):
            return
    callback("")


@dataclass
class Monitor:
    node: int
    logical: tuple
    position: tuple
    video: object
    fd: int


def compose(images):
    if len(images) == 1:
        return images[0]
    combined = Image.new("RGB", (sum(im.width for im in images), max(im.height for im in images)))
    left = 0
    for im in images:
        combined.paste(im, (left, 0))
        left += im.width
    return combined


class Video:
    def __init__(self, source, limit=(1440, 1080)):
        self.limit = limit
        Gst.init(None)
        self.pipeline = Gst.parse_launch(
            source + " ! videoconvert ! video/x-raw,format=RGB "
            "! appsink name=screen sync=false drop=true max-buffers=1"
        )
        self.sink = self.pipeline.get_by_name("screen")
        self.last = None
        self.pipeline.set_state(Gst.State.PLAYING)

    def capture(self, check):
        # A static PipeWire desktop may supply a single frame until damage.
        until = time.monotonic() + 12
        while time.monotonic() < until:
            check()
            msg = self.pipeline.get_bus().pop_filtered(Gst.MessageType.ERROR | Gst.MessageType.EOS)
            if msg:
                detail = (
                    msg.parse_error()[0].message if msg.type == Gst.MessageType.ERROR else "Stream ended"
                )
                raise RuntimeError(detail)
            sample = self.sink.emit("try-pull-sample", 100 * Gst.MSECOND)
            if sample:
                info = GstVideo.VideoInfo.new_from_caps(sample.get_caps())
                buf = sample.get_buffer()
                stride = info.stride[0]
                raw = buf.extract_dup(0, buf.get_size())
                if raw:
                    frame = Image.frombytes("RGB", (info.width, info.height), raw, "raw", "RGB", stride)
                    frame.thumbnail(self.limit, Image.Resampling.LANCZOS)
                    self.last = frame
            if self.last is not None:
                return self.last
        raise RuntimeError("No video from the selected monitor.")

    def close(self):
        self.pipeline.set_state(Gst.State.NULL)
        self.last = None


def preview(image, count):
    # Keep roughly the same total pixel budget with two monitors. Each
    # monitor is resized separately so the seam stays at an exact pixel.
    result = image.copy()
    result.thumbnail((960, 540) if count == 1 else (680, 382), Image.Resampling.LANCZOS)
    return result


class Desktop:
    session = subscription = None

    def __init__(self, stop):
        self.monitors = []
        self.stop = stop
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        self.deadline = None
        self.compact = False

    def check(self):
        if self.stop.is_set():
            raise InterruptedError("Stopped")
        preferences.check(self)

    def pause(self, seconds):
        self.stop.wait(seconds)
        self.check()

    def call(self, interface, method, args=None, path=ROOT):
        return self.bus.call_sync(
            BUS, path, interface, method, args, None, Gio.DBusCallFlags.NONE, 8000, None
        ).unpack()

    def close_handle(self, kind, path):
        with contextlib.suppress(GLib.Error):
            self.call(PORTAL + kind, "Close", path=path)

    def subscribe(self, interface, event, path, callback):
        return self.bus.signal_subscribe(
            BUS, PORTAL + interface, event, path, None, Gio.DBusSignalFlags.NONE, callback
        )

    def request(self, interface, method, signature, *args, **options):
        self.check()
        token = "sky" + secrets.token_hex(10)
        sender = self.bus.get_unique_name()[1:].replace(".", "_")
        path = f"{ROOT}/request/{sender}/{token}"
        answer = threading.Event()
        responses = []

        def receive(bus, name, obj, iface, signal, values, *unused):
            responses.append(values.unpack())
            answer.set()

        sub = self.subscribe("Request", "Response", path, receive)
        options["handle_token"] = V("s", token)
        try:
            (handle,) = self.call(interface, method, V(signature, (*args, options)))
            if handle != path:
                self.close_handle("Request", handle)
                raise RuntimeError("Unexpected permission request handle.")
            while not answer.wait(0.1):
                self.check()
            code, data = responses[0]
            if code:
                raise RuntimeError("Sharing cancelled." if code == 1 else f"GNOME declined {method}.")
            return data
        finally:
            self.bus.signal_unsubscribe(sub)
            if not answer.is_set():
                self.close_handle("Request", path)

    def authorize(self, observe=False, parent="", access=None):
        interface = CAST if observe else REMOTE
        self.session = self.request(
            interface,
            "CreateSession",
            "(a{sv})",
            session_handle_token=V("s", "sky" + secrets.token_hex(12)),
        )["session_handle"]
        self.subscription = self.subscribe("Session", "Closed", self.session, lambda *_: self.stop.set())
        key = "view" if observe else "control"
        extra = {}
        if access and access.enabled:
            extra["persist_mode"] = V("u", 2)
            previous = access.take(key)
            if previous:
                extra["restore_token"] = V("s", previous)
        if not observe:
            self.request(REMOTE, "SelectDevices", "(oa{sv})", self.session, types=V("u", 3), **extra)
        self.request(
            CAST,
            "SelectSources",
            "(oa{sv})",
            self.session,
            types=V("u", 1),
            multiple=V("b", True),
            cursor_mode=V("u", 1),
            **(extra if observe else {}),
        )
        result = self.request(interface, "Start", "(osa{sv})", self.session, parent)
        if not observe and result.get("devices", 0) & 3 != 3:
            raise RuntimeError("Enable keyboard and pointer control in GNOME.")
        streams = result.get("streams", [])
        if not 1 <= len(streams) <= 2:
            raise RuntimeError("Select one or both monitors.")
        if access:
            access.store(key, result.get("restore_token"))
        return streams

    def open(self, observe=False, parent="", access=None, scope="Shared", layout=()):
        self.available = self.authorize(observe, parent, access)
        self.observe, self.layout = observe, layout
        self.select(scope)

    def select(self, scope):
        self.disconnect_video()
        self.scope = None
        self.sizes = []
        streams = select_streams(self.available, self.layout, scope)
        self.scope = scope
        self.requires_focus = len(streams) == 1 and len(self.layout) > 1 and not self.observe
        limit = (1440, 1080) if len(streams) == 1 else (1200, 900)
        for node, props in streams:
            logical = props.get("logical_size") or props.get("size")
            if not self.observe and (not logical or min(logical) <= 0):
                raise RuntimeError("GNOME did not supply monitor dimensions.")
            reply, fds = self.bus.call_with_unix_fd_list_sync(
                BUS,
                ROOT,
                CAST,
                "OpenPipeWireRemote",
                V("(oa{sv})", (self.session, {})),
                None,
                Gio.DBusCallFlags.NONE,
                8000,
                None,
                None,
            )
            fd = fds.get(reply.unpack()[0])
            try:
                video = Video(f"pipewiresrc fd={fd} path={int(node)} do-timestamp=true", limit)
            except Exception:
                os.close(fd)
                raise
            self.monitors.append(Monitor(node, logical, props.get("position"), video, fd))
        self.monitors.sort(key=lambda m: m.position or (0, 0))

    def close(self):
        if self.subscription is not None:
            self.bus.signal_unsubscribe(self.subscription)
        if self.session:
            self.close_handle("Session", self.session)
        self.disconnect_video()

    def disconnect_video(self):
        for monitor in self.monitors:
            monitor.video.close()
            with contextlib.suppress(OSError):
                os.close(monitor.fd)
        self.monitors.clear()

    def capture(self):
        if not self.monitors:
            raise ValueError("No selected screen. Choose an approved monitor first.")
        images = [m.video.capture(self.check) for m in self.monitors]
        if getattr(self,"compact",False):
            images = [preview(image, len(images)) for image in images]
        self.sizes = [im.size for im in images]
        return compose(images)

    def point(self, x, y):
        for monitor, (w, h) in zip(self.monitors, self.sizes):
            if 0 <= x < w and 0 <= y < h:
                return (
                    monitor.node,
                    (x + 0.5) * monitor.logical[0] / w,
                    (y + 0.5) * monitor.logical[1] / h,
                )
            x -= w
        raise ValueError("Target lies outside the shared screens.")

    def notify(self, name, types, *values, release=False):
        if not release:
            self.check()
        self.call(REMOTE, "Notify" + name, V("(oa{sv}" + types + ")", (self.session, {}, *values)))

    @contextlib.contextmanager
    def held(self, name, code):
        self.notify(name, "iu", code, 1)
        try:
            yield
        finally:
            self.notify(name, "iu", code, 0, release=True)

    def press(self, codes):
        with contextlib.ExitStack() as stack:
            for code in codes:
                stack.enter_context(self.held("KeyboardKeysym", code))
            self.pause(0.012)

    def perform(self, a, size):
        def move(x, y):
            self.notify("PointerMotionAbsolute", "udd", *self.point(x, y))

        op = a["op"]
        if op in ("key", "type") and getattr(self, "requires_focus", False):
            raise ValueError("Click the intended window on this monitor before typing.")
        if op == "key":
            self.press(chord(a["keys"]))
        elif op == "type":
            for char in a["text"]:
                code = {"\n": Gdk.KEY_Return, "\t": Gdk.KEY_Tab}.get(
                    char, Gdk.unicode_to_keyval(ord(char))
                )
                self.press([code])
        else:
            x, y = a["x"], a["y"]
            move(x, y)
            self.pause(0.06)
            if op == "scroll":
                self.notify("PointerAxisDiscrete", "ui", 0, a["steps"])
            elif op != "move":
                for _ in range(2 if op == "double" else 1):
                    with self.held("PointerButton", 273 if op == "right" else 272):
                        if op == "drag":
                            for i in range(1, 21):
                                move(x + (a["to_x"] - x) * i / 20, y + (a["to_y"] - y) * i / 20)
                                self.pause(0.018)
                        self.pause(0.035)
                    self.pause(0.04)
                if op in ("click", "double"):
                    self.requires_focus = False
