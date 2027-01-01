"""Session-scoped desktop worker. No inbound ports or control sockets."""

import base64
import fcntl
import io
import json
import os
import secrets
import select
import subprocess
import threading
import time
import preferences
from pathlib import Path
from PIL import Image
import private_launch as launch

ACTIVE = {}


class Session:
    owner = None

    def __init__(self, name, profile, *, root=launch.BASE, wm=launch.WM, options=None):
        self.name = name
        self.options = options or preferences.defaults(True)
        self.timer = None
        self.profile = launch.validate(profile)
        self.generation = secrets.token_hex(12)
        self.lock = threading.RLock()
        self.bound = threading.Lock()
        self.closed = False
        self.epoch = 0
        self.last_frame = 0
        self.process = self.lease = None
        self.home = profile["files"] == "home"
        self.network = profile["network"]
        self.workspace = str(Path.home()) if self.home else "/home/crew/Files"
        self.directory = root / name
        cmd = launch.build(name, root, wm, settings=profile)
        try:
            self.lease = (self.directory / "route.lock").open("a")
            try:
                fcntl.flock(self.lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError("End the current desktop connection first.")
            (self.directory / "private").touch(mode=0o600)
            self.process = subprocess.Popen(
                cmd, stdin=-1, stdout=-1, stderr=subprocess.DEVNULL, env={}, start_new_session=True
            )
            if not self.exchange(None).get("ready"):
                raise RuntimeError("Desktop setup failed.")
            if self.options.lifetime:
                self.timer = threading.Timer(self.options.lifetime * 60, self.close)
                self.timer.daemon = True
                self.timer.start()
        except BaseException:
            self.close()
            raise

    def close(self):
        with self.lock:
            if self.closed:
                return
            self.closed = True
            self.owner = None
            if self.timer:
                self.timer.cancel()
            if self.process:
                self.process.stdin.close()
                try:
                    self.process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(timeout=3)
                self.process.stdout.close()
            if self.lease:
                self.lease.close()
            if ACTIVE.get(self.name) is self:
                ACTIVE.pop(self.name, None)

    def exchange(self, cmd):
        with self.lock:
            if self.closed:
                raise RuntimeError("Desktop ended.")
            try:
                p = self.process
                if cmd is not None:
                    p.stdin.write(json.dumps(cmd).encode() + b"\n")
                    p.stdin.flush()
                if not select.select([p.stdout], [], [], 12)[0]:
                    raise TimeoutError()
                reply = json.loads(p.stdout.readline(12 << 20))
            except (OSError, ValueError) as exc:
                self.close()
                raise RuntimeError(
                    "Desktop disconnected. Check the installed desktop packages."
                ) from exc
            if "error" in reply:
                raise ValueError("Action unavailable in this desktop profile.")
            return reply

    def operator(self, generation, op, lease=None, action=None):
        """Serialize the viewer handoff with model actions on this display."""
        with self.lock:
            if self.closed or self.generation != generation:
                raise RuntimeError("This desktop ended.")
            if op == "take":
                if self.owner is not None:
                    raise ValueError("Another view already has control.")
                self.owner = secrets.token_urlsafe(24)
                self.epoch += 1
                return self.owner
            if not self.owner or lease != self.owner:
                raise ValueError("Control has changed.")
            if op == "release":
                self.epoch += 1
                self.owner = None
            elif op == "input" and action and action.get("op") in (
                "click", "right", "double", "key", "type", "drag", "scroll"
            ):
                self.exchange(action)
            else:
                raise ValueError("Unsupported viewer action.")

    def watching(self):
        if self.closed:
            return False
        return not self.profile["viewer"] or (
            self.last_frame and time.monotonic() - self.last_frame < 2
        )

    def visible(self, seen):
        if not self.profile["viewer"]:
            return
        if not seen or not self.watching():
            self.epoch += 1
        self.last_frame = time.monotonic() if seen else 0

    def frame(self):
        if self.closed:
            return None
        return base64.b64decode(self.exchange({"op": "watch"})["image"], validate=True)

    def snapshot(self):
        return dict(
            name=self.name,
            state="owner" if self.owner else "live",
            private=True,
            modelConnected=self.bound.locked(),
            generation=self.generation,
            local=True,
            supervised=self.profile["viewer"],
        )


class Display:
    scope = "Private"
    private = True
    requires_focus = False

    def __init__(self, session, stop, compact=False):
        self.session = session
        self.stop = stop
        self.network = session.network
        self.workspace = session.workspace
        self.compact = compact
        self.last = self.seen = None
        self.sizes = []
        self.closed = False
        if session.closed or not session.bound.acquire(False):
            raise RuntimeError("Desktop unavailable or occupied.")

    def close(self):
        if not self.closed:
            self.closed = True
            self.session.bound.release()

    def select(self, scope):
        raise ValueError("One private screen is available.")

    def check(self):
        if self.stop.is_set():
            raise InterruptedError("Stopped")
        preferences.check(self)
        if self.closed or self.session.closed:
            raise RuntimeError("Desktop ended.")

    def pause(self, seconds):
        self.stop.wait(seconds)
        self.check()

    def capture(self):
        import desktop

        while True:
            self.check()
            with self.session.lock:
                if not getattr(self.session, "owner", None) and self.session.watching():
                    self.epoch = self.session.epoch
                    capture = self.session.exchange(dict(op="capture"))
                    break
            self.stop.wait(0.2)
        image = capture["image"]
        with Image.open(io.BytesIO(base64.b64decode(image, validate=True))) as im:
            if im.size != launch.SIZE:
                raise RuntimeError("Unexpected display size.")
            self.last = im.convert("RGB")
        frame = desktop.preview(self.last, 1) if self.compact else self.last
        self.sizes = [frame.size]
        return frame

    def observed(self):
        self.seen = self.epoch

    def submit(self, cmd):
        with self.session.lock:
            self.check()
            if getattr(self.session, "owner", None):
                raise ValueError("Operator has control. Wait for release and request a fresh view.")
            if not self.session.watching() or self.seen != self.session.epoch:
                raise ValueError("Viewer paused or changed. Request a fresh view.")
            return self.session.exchange(cmd)

    def perform(self, action, size):
        if not self.sizes or self.sizes[0] != size:
            raise ValueError("Request a fresh view.")
        native = dict(action)
        for axis, dim in (("x", 0), ("y", 1)):
            for k in (axis, "to_" + axis):
                if k in native:
                    native[k] = int((native[k] + 0.5) * launch.SIZE[dim] / size[dim])
        self.submit(native)


class Layer:
    def __init__(self, display):
        self.display = display
        self.marks = []

    def clear(self):
        if self.marks and not self.display.session.closed:
            try:
                with self.display.session.lock:
                    if not getattr(self.display.session, "owner", None):
                        self.display.session.exchange({"op": "reset"})
            except (ValueError, RuntimeError):
                pass
        self.marks = []

    def apply(self, a, desktop):
        if a["op"] == "clear":
            self.clear()
            return "Cleared"
        result = desktop.submit(
            dict(op="ink", shape=a, size=desktop.sizes[0] if desktop.sizes else launch.SIZE)
        )
        self.marks = result["marks"]
        return "Updated"
