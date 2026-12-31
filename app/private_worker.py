"""Private display worker for a separate desktop."""

import base64
import io
import json
import os
from pathlib import Path
import re
import subprocess as sp
import sys
import time

# This file is mounted only in the guest. Never infer a display from a desktop session.
USER = sys.argv[1]
DISPLAY = ":" + sys.argv[2]
PROFILE = json.loads(sys.argv[3])
FULL = PROFILE["mode"] == "full"
HOME = PROFILE["files"] == "home"
if (
    not Path("/run/sky-guest").is_file()
    or os.environ.get("DISPLAY") != DISPLAY
    or os.environ.get("WAYLAND_DISPLAY")
    or (not HOME and os.environ.get("HOME") != "/home/crew")
):
    sys.exit("Private desktop boundary missing")
os.chmod("/run/crew", 0o700)
# Keep child application output away from the display protocol.
control_in = os.fdopen(os.dup(0), "rb")
control_out = os.fdopen(os.dup(1), "w")
with open(os.devnull, "r+b") as null:
    os.dup2(null.fileno(), 0)
    os.dup2(null.fileno(), 1)
# Restricted apps must not auto-start arbitrary desktop services.
bus_config = "--session"
if not FULL:
    conf = Path("/run/crew/bus.conf")
    conf.write_text(
        "<busconfig><type>session</type><listen>unix:tmpdir=/run/crew</listen>"
        '<policy context="default"><allow send_destination="*" eavesdrop="true"/>'
        '<allow receive_sender="*"/><allow own="*"/></policy></busconfig>'
    )
    bus_config = "--config-file=" + str(conf)
bus = sp.Popen(
    ["/usr/bin/dbus-daemon", bus_config, "--nofork", "--print-address=1"],
    stdin=sp.DEVNULL,
    stdout=sp.PIPE,
    stderr=sp.DEVNULL,
)
address = bus.stdout.readline().decode().strip()
if not address.startswith("unix:"):
    sys.exit("Private session bus unavailable")
os.environ["DBUS_SESSION_BUS_ADDRESS"] = address
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkX11", "3.0")
from gi.repository import Gtk, Gdk, GLib, GdkX11
from PIL import Image, ImageGrab, ImageDraw

sys.path.insert(0, "/run/sky-app")
import ink

W, H = 1440, 810
from private_exec import COMMANDS

files = Path.home() if HOME else Path("/home/crew/Files")
APPS = {
    name: cmd if FULL else ["/usr/bin/python3", "-IB", "/run/sky-app/private_exec.py", name]
    for name, cmd in COMMANDS.items()
    if name in PROFILE["apps"]
}
if FULL and PROFILE["terminal"]:
    APPS["Terminal"] = [
        "gnome-terminal",
        "--wait",
        "--working-directory=" + str(files),
        "--",
        "/bin/bash",
        "--noprofile",
        "--norc",
    ]
children = []
marks = {}
serial = 0


def program(args, **opts):
    return sp.Popen(args, stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL, **opts)


def start(name):
    children[:] = [p for p in children if p.poll() is None]
    if name not in APPS or len(children) >= 12:
        raise ValueError("Cannot start application")
    # Already-open documents remain accessible through the window switcher.
    children.append(program(APPS[name], cwd=files))


def tool(*args, data=None):
    return sp.check_output(
        ["/usr/bin/xdotool", *map(str, args)],
        input=data,
        stderr=sp.DEVNULL,
        timeout=9,
        env=dict(os.environ, DISPLAY=DISPLAY),
    )


def require(test):
    if not test:
        raise ValueError("Invalid private display request")


def point(a, prefix=""):
    x, y = a[prefix + "x"], a[prefix + "y"]
    require(type(x) is int and type(y) is int and 0 <= x < W and 0 <= y < H)
    return x, y


def act(a):
    op = a["op"]
    if op in ("move", "click", "right", "double", "scroll", "drag"):
        x, y = point(a)
        if op == "drag":
            tx, ty = point(a, "to_")
            try:
                tool(
                    "mousemove",
                    x,
                    y,
                    "mousedown",
                    1,
                    "sleep",
                    "0.06",
                    "mousemove",
                    tx,
                    ty,
                    "sleep",
                    "0.08",
                )
            finally:
                tool("mouseup", 1)
        elif op == "scroll":
            n = a["steps"]
            require(type(n) is int and 1 <= abs(n) <= 20)
            tool("mousemove", x, y, "click", "--repeat", abs(n), "--delay", 20, 5 if n > 0 else 4)
        else:
            tail = {
                "move": [],
                "click": ["click", 1],
                "right": ["click", 3],
                "double": ["click", "--repeat", 2, "--delay", 80, 1],
            }[op]
            tool("mousemove", x, y, *tail)
    elif op == "type":
        s = a["text"]
        require(
            isinstance(s, str)
            and 0 < len(s) <= 2000
            and all(c.isprintable() or c in "\n\t" for c in s)
        )
        tool("type", "--clearmodifiers", "--delay", 1, "--file", "-", data=s.encode())
    elif op == "key":
        require(
            isinstance(a["keys"], str)
            and re.fullmatch(
                r"(?:(?:ctrl|alt|shift|super|control)\+){0,4}(?:[a-z0-9]|F[1-9]|F1[0-2]|Return|Enter|Tab|Escape|Esc|BackSpace|Delete|Insert|Home|End|Left|Right|Up|Down|Page_Up|Page_Down|space|minus|equal|slash|period|comma|bracketleft|bracketright|semicolon|apostrophe|backslash|grave)",
                a["keys"],
                re.I,
            )
        )
        keys = a["keys"].split("+")
        names = {"enter": "Return", "esc": "Escape", "control": "ctrl"}
        tool("key", "--clearmodifiers", "+".join(names.get(k.lower(), k) for k in keys))
    elif op == "app":
        start(a["name"])
    else:
        raise ValueError("Unsupported input")


def shot(owner):
    # Explicit X display. Pillow cannot use a Wayland screenshot fallback here.
    frame = ImageGrab.grab(xdisplay=DISPLAY)
    require(frame.size == (W, H))
    for a, size in marks.values():
        art = ink.paint(a, size).resize((W, H), Image.Resampling.LANCZOS)
        frame.paste(art, (0, 0), art)
    out = io.BytesIO()
    if owner:
        result = tool("getmouselocation", "--shell").decode()
        x, y = [int(re.search("^" + k + "=([0-9]+)", result, re.M)[1]) for k in ("X", "Y")]
        pts = [
            (x + i, y + j)
            for i, j in ((0, 0), (0, 20), (5, 15), (10, 24), (14, 22), (9, 13), (17, 13), (0, 0))
        ]
        ImageDraw.Draw(frame).polygon(pts, fill="white", outline="#172139")
        frame.save(out, format="JPEG", quality=82, subsampling=0)
    else:
        frame.save(out, format="PNG", compress_level=2)
    return dict(image=base64.b64encode(out.getvalue()).decode("ascii"))


def handle(cmd):
    global serial
    op = cmd["op"]
    if op in ("watch", "capture"):
        return shot(op == "watch")
    if op == "ink":
        a = cmd["shape"]
        size = tuple(cmd["size"])
        require(len(size) == 2 and all(type(k) is int and 0 < k <= 1440 for k in size))
        ink.validate(a, size)
        if a["op"] == "clear":
            marks.clear()
        elif a["op"] == "erase":
            del marks[a["id"]]
        else:
            require(len(marks) < 48)
            serial += 1
            marks[serial] = (a, size)
        return dict(marks=list(marks), id=serial)
    if op == "reset":
        marks.clear()
    else:
        act(cmd)
    return dict(ok=True)


def reply(data):
    print(json.dumps(data, separators=(",", ":")), file=control_out, flush=True)


def receive(fd, condition):
    if condition & (GLib.IO_HUP | GLib.IO_ERR):
        Gtk.main_quit()
        return False
    line = control_in.readline(65537)
    if not line or not line.endswith(b"\n"):
        Gtk.main_quit()
        return False
    try:
        reply(handle(json.loads(line)))
    except Exception:
        reply(dict(error="The private desktop rejected that action."))
    return True


def choose_app(button):
    if not FULL:
        return
    picker = Gtk.AppChooserDialog.new_for_content_type(
        panel, Gtk.DialogFlags.MODAL, "application/octet-stream"
    )
    picker.set_title("Open an installed desktop application")
    chooser = picker.get_widget()
    chooser.set_show_all(True)

    def response(dialog, result):
        item = dialog.get_app_info()
        dialog.destroy()
        if result == Gtk.ResponseType.OK and item:
            # GIO runs the desktop entry in the guest session.
            item.launch([], None)

    picker.connect("response", response)
    picker.show_all()


def dashboard():
    # A private dock stays above maximized applications and exposes only fixed app shortcuts.
    win = Gtk.Window()
    win.set_type_hint(Gdk.WindowTypeHint.DOCK)
    win.set_decorated(False)
    win.set_accept_focus(False)
    win.set_keep_above(True)
    win.set_default_size(W, 54)
    win.move(0, 0)
    bar = Gtk.Box(spacing=7)
    win.add(bar)
    title = Gtk.Label(label="◆   " + USER + "    /    Private desktop")
    title.set_margin_start(16)
    title.set_margin_end(16)
    bar.pack_start(title, False, False, 0)
    for name in APPS:
        button = Gtk.Button(label=name)
        button.connect("clicked", lambda btn, n=name: start(n))
        bar.pack_start(button, False, False, 0)
    if FULL:
        other = Gtk.Button(label="More apps")
        other.connect("clicked", choose_app)
        bar.pack_start(other, False, False, 0)
    clock = Gtk.Label()
    clock.set_margin_end(20)
    bar.pack_end(clock, False, False, 0)

    def tick():
        state = ("Network enabled" if PROFILE["network"] else "Network isolated") + (
            "  ·  Home access" if HOME else ""
        )
        clock.set_text(state + "    ·    " + time.strftime("%H:%M"))
        if wm.poll() is not None or bus.poll() is not None:
            Gtk.main_quit()
        return True

    tick()
    GLib.timeout_add_seconds(2, tick)
    css = Gtk.CssProvider()
    css.load_from_data(
        b"window {background:#15223b;} label {color:#edf4ff; font-weight:600;} "
        b"button {background:#253858;box-shadow:none;color:white;border:0;border-radius:7px;margin:9px 0;padding:0 16px;} "
        b"button:hover {background:#365787;}"
    )
    win.get_style_context().add_provider_for_screen(
        win.get_screen(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )
    win.show_all()
    return win


def wallpaper():
    bg = Gtk.Window()
    bg.set_type_hint(Gdk.WindowTypeHint.DESKTOP)
    bg.set_decorated(False)
    bg.set_keep_below(True)
    bg.set_accept_focus(False)
    bg.set_default_size(W, H)
    bg.move(0, 0)
    bg.set_name("workspace")
    body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
    body.set_halign(Gtk.Align.CENTER)
    body.set_valign(Gtk.Align.CENTER)
    bg.add(body)
    title = Gtk.Label()
    title.set_markup('<span size="xx-large"><b>' + USER + "’s workspace</b></span>")
    body.pack_start(title, False, False, 0)
    body.pack_start(
        Gtk.Label(label="Open an app above. Use Alt + Tab to switch windows."), False, False, 0
    )
    if PROFILE["folders"]:
        body.pack_start(Gtk.Label(label="Shared folders in /home/crew/Shared"), False, False, 0)
    body.pack_start(
        Gtk.Label(
            label="Home access  ·  " + str(files) if HOME else "Save your work in /home/crew/Files"
        ),
        False,
        False,
        0,
    )
    css = Gtk.CssProvider()
    css.load_from_data(
        b"#workspace {background-image:linear-gradient(135deg,#14223a,#204967);} "
        b"#workspace label {color:#e0edff; font-size:16px; font-weight:400;}"
    )
    bg.get_style_context().add_provider_for_screen(
        bg.get_screen(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1
    )
    bg.show_all()
    return bg


def startup_expired():
    if wm.poll() is not None or bus.poll() is not None or time.monotonic() >= deadline:
        Gtk.main_quit()
        return True
    return False


def start_desktop():
    global background, panel
    if startup_expired():
        return False
    # Mapping the desktop and dock during Openbox startup can leave both
    # hidden, even when GTK reports that their windows are mapped.
    if screen.get_window_manager_name() != "Openbox":
        return True
    background = wallpaper()
    panel = dashboard()
    GLib.timeout_add(150, ready)
    return False


def ready():
    if startup_expired():
        return False
    # Check the window manager's actual stack. A redraw cannot repair an
    # unmapped window. Remap only our own two windows, before any app runs.
    stack = {win.get_xid() for win in screen.get_window_stack() or ()}
    missing = [win for win in (background, panel) if win.get_window().get_xid() not in stack]
    if missing:
        for win in missing:
            win.hide()
            win.show_all()
        return True
    # Verify the title area on the actual private display before any app
    # opens. A uniform root window must never count as a working desktop.
    title = ImageGrab.grab(xdisplay=DISPLAY, bbox=(8, 4, 220, 50)).convert("L")
    low, high = title.getextrema()
    if high - low < 32:
        panel.queue_draw()
        return True
    if PROFILE["mode"] == "single":
        start(PROFILE["apps"][0])
    reply(dict(ready=True, width=W, height=H))
    GLib.io_add_watch(
        control_in.fileno(), GLib.PRIORITY_DEFAULT, GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR, receive
    )
    return False


rect = Gdk.Display.get_default().get_monitor(0).get_geometry()
require((rect.width, rect.height) == (W, H))
wm = program(
    ["/run/sky-wm/bin/openbox", "--config-file", "/run/sky-app/rc.xml"],
    env=dict(
        os.environ,
        LD_LIBRARY_PATH="/run/sky-wm/lib/x86_64-linux-gnu",
        XDG_DATA_DIRS="/run/sky-wm/share:/usr/share",
    ),
)
program(["/usr/bin/xsetroot", "-solid", "#243d5c"])
program(["/usr/bin/xset", "s", "off"])
screen = Gdk.Screen.get_default()
deadline = time.monotonic() + 8
GLib.timeout_add(25, start_desktop)
Gtk.main()
