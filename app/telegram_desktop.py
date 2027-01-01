"""OpenSky owns the display, approval and revocation. No physical desktop fallback."""

import json
from pathlib import Path
import re
import secrets
import select
import subprocess
import threading
import time

import actions
import bridge
import ink
import models
import preferences
import workspace

# Fixed remote command, no interpolation of session data or tool arguments.
SSH = [
    "/usr/bin/ssh",
    "-T",
    "-oBatchMode=yes",
    "-oConnectTimeout=6",
    "-oForwardAgent=no",
    "-oClearAllForwardings=yes",
    "-oServerAliveInterval=10",
    "-oServerAliveCountMax=2",
    "--",
]
MODES = ("Review", "Observe", "Annotate", "Auto")
COMMANDS = set(bridge.COMMANDS) | ink.OPS | {"status", "look", "read", "detail", "start", "finish"}


def relay_command():
    """Only the local operator can select a gateway, before a pairing exists."""
    config = preferences.PATH.with_name("hermes-host")
    relay = ".hermes/plugins/opensky-telegram/relay.py"
    try:
        host = config.read_text().strip()
    except FileNotFoundError:
        if config.is_symlink():
            raise
        return "Local", ["/usr/bin/python3", "-IBu", str(Path.home() / relay)]
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}", host):
        raise ValueError("Expected one SSH host alias.")
    return host, [*SSH, host, f'/usr/bin/python3 -IBu "$HOME/{relay}"']


def dispatch(controller, cmd):
    if cmd[0] != "detail":
        reply = bridge.dispatch(controller, cmd)
        if cmd[0] == "look" and controller.desktop.compact:
            reply["detail"] = "Use detail X Y WIDTH HEIGHT for small text, then look again."
        return reply

    # Crop only the previously observed image. Never use crop coordinates for input.
    if len(cmd) != 5 or not all(re.fullmatch("[0-9]{1,5}", v) for v in cmd[1:]):
        raise ValueError("Expected detail X Y WIDTH HEIGHT in preview pixels.")
    if (controller.frame is None or controller.input_only or not controller.desktop.compact
            or controller.options.expired(controller.when)):
        raise ValueError("Request a fresh small preview before detail.")
    x, y, width, height = map(int, cmd[1:])
    w, h = controller.frame.size
    if not width or not height or x + width > w or y + height > h:
        raise ValueError("Keep the rectangle inside the preview.")
    source = controller.desktop.last
    crop = source.crop((
        x * source.width // w, y * source.height // h,
        ((x + width) * source.width + w - 1) // w,
        ((y + height) * source.height + h - 1) // h,
    ))
    controller.frame = None
    return dict(width=crop.width, height=crop.height, png=models.picture(crop),
                detail=[x, y, width, height], fresh_look_required=True)


class WatchedDisplay(workspace.Display):
    def check(self):
        super().check()
        if not self.session.watching():
            raise ValueError("Private viewer is paused. Wait for the owner to resume viewing.")


class Connection:
    def __init__(self, session, notify, review):
        if session.name != "Hermes" or not session.profile["viewer"]:
            raise ValueError("A supervised Hermes desktop is required.")
        self.session = session
        self.notify = notify
        self.review = review
        self.stop = threading.Event()
        self.guard = threading.RLock()
        self.owner = self.ctrl = self.code = None
        self.last = 0
        self.state = "Connecting to Hermes…"
        self.proc = None

    def update(self, text):
        self.state = text
        self.notify(self)

    def reset(self, reason):
        with self.guard:
            if self.ctrl:
                self.ctrl.desktop.stop.set()
                self.ctrl.desktop.close()
            self.owner = self.ctrl = self.code = None
            self.update(reason)

    def disconnect(self):
        self.stop.set()
        self.reset("Telegram disconnected")

    def check(self):
        with self.guard:
            if self.session.closed or self.stop.is_set():
                raise InterruptedError
            if self.code and time.monotonic() - self.last >= 120:
                self.reset("Pairing expired. Request again from Telegram.")
            if self.ctrl:
                limit = self.ctrl.options.idle
                try:
                    preferences.check(self.ctrl.desktop)
                except RuntimeError:
                    self.reset("Session duration reached.")
                if limit and time.monotonic() - self.last >= limit * 60:
                    self.reset("Idle limit reached.")

    def decide(self, code, mode):
        with self.guard:
            if self.stop.is_set() or self.session.closed:
                return
            self.check()
            if not code or code != self.code:
                return
            if mode not in MODES:
                self.reset("Pairing declined")
                return
            if not self.session.watching():
                self.reset("Reopen the viewer and request a new pairing.")
                return
            options = preferences.resolve("Hermes", True)
            desk = WatchedDisplay(self.session, threading.Event(), compact=True)
            preferences.apply(desk, options)
            self.ctrl = actions.Controller(
                desk, mode, self.review, lambda _: None, workspace.Layer(desk)
            )
            self.code = None
            self.last = time.monotonic()
            self.update("Telegram connected · " + mode)

    def handle(self, obj):
        if not isinstance(obj, dict):
            raise ValueError("Invalid request.")
        owner = obj.get("owner")
        cmd = obj.get("command")
        if (
            not isinstance(owner, str)
            or not re.fullmatch("[0-9a-f]{64}", owner)
            or not isinstance(cmd, list)
            or not 1 <= len(cmd) <= 133
            or not all(isinstance(arg, str) for arg in cmd)
            or cmd[0] not in COMMANDS
        ):
            raise ValueError("Unsupported private display request.")
        with self.guard:
            self.check()
            if self.owner and owner != self.owner:
                raise ValueError("The desktop is reserved for another session.")
            if not self.owner:
                if cmd != ["start"]:
                    raise ValueError("Request pairing first.")
                if not self.session.watching():
                    raise ValueError("Open the viewer on the desktop first.")
                suffix = obj.get("suffix", "")
                if not isinstance(suffix, str) or not re.fullmatch(r"[0-9]{1,4}", suffix):
                    raise ValueError("Invalid Telegram identity.")
                self.owner = owner
                self.code = f"{secrets.randbelow(1000000):06d}"
                self.last = time.monotonic()
                self.update("Telegram DM ending " + suffix)
            if cmd == ["finish"]:
                self.reset("Desktop released. Waiting for Telegram.")
                return {"finished": True}
            if self.code:
                return {
                    "pending": True,
                    "code": self.code,
                    "message": "Show the user this code and wait for approval in OpenSky. Then check status.",
                }
            controller = self.ctrl
            if cmd == ["start"]:
                cmd = ["status"]
            self.last = time.monotonic()
        if cmd != ["status"]:
            controller.desktop.check()
        reply = dispatch(controller, cmd)
        with self.guard:
            if controller is not self.ctrl or self.session.closed or self.stop.is_set():
                raise ValueError("Pairing ended.")
            self.last = time.monotonic()
            if cmd == ["status"]:
                reply["watching"] = bool(self.session.watching())
            return reply

    def run(self, command):
        proc = None
        try:
            proc = self.proc = subprocess.Popen(
                command, stdin=-1, stdout=-1, stderr=subprocess.DEVNULL
            )
            until = time.monotonic() + 12
            ready = False
            while True:
                self.check()
                if not ready and time.monotonic() > until:
                    raise TimeoutError
                if not select.select([proc.stdout], [], [], 0.25)[0]:
                    continue
                line = proc.stdout.readline(32769)
                if not line.endswith(b"\n"):
                    break
                obj = json.loads(line)
                if not ready:
                    if obj != {"ready": True}:
                        break
                    ready = True
                    self.update("Ready · Request access from Telegram")
                    continue
                try:
                    reply = self.handle(obj)
                except (ValueError, RuntimeError) as exc:
                    reply = {"error": str(exc)[:160]}
                except InterruptedError:
                    if self.stop.is_set():
                        break
                    reply = {"error": "Request cancelled."}
                proc.stdin.write(json.dumps(reply).encode() + b"\n")
                proc.stdin.flush()
        except (OSError, ValueError, RuntimeError):
            pass
        finally:
            if proc:
                proc.stdin.close()
                try:
                    proc.wait(2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                proc.stdout.close()
            self.disconnect()
