"""GTK viewers with explicit operator takeover for existing OpenSky private displays."""

from concurrent.futures import ThreadPoolExecutor

import math

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk

from private_launch import NAMES, SIZE
import workspace
import preferences


_workers = ThreadPoolExecutor(max_workers=len(NAMES), thread_name_prefix="preview")


def fetch_frame(name, generation):
    """A viewer follows one display lifetime. Never follow a replacement."""
    if name not in NAMES or not generation:
        return None
    local = workspace.ACTIVE.get(name)
    if local:
        if local.generation != generation:
            return None
        data = local.frame()
        return Gdk.Texture.new_from_bytes(GLib.Bytes.new(data)) if data else None
    return None


def desktop_point(width, height, x, y):
    """Map logical GTK coordinates to the guest, excluding the letterbox."""
    if width <= 0 or height <= 0:
        return None
    w, h = SIZE
    scale = min(width / w, height / h)
    u = (x - (width - w * scale) / 2) / scale
    v = (y - (height - h * scale) / 2) / scale
    if 0 <= u < w and 0 <= v < h:
        return int(u), int(v)
    return None


def keyboard_action(key, mods):
    ctrl = bool(mods & Gdk.ModifierType.CONTROL_MASK)
    alt = bool(mods & Gdk.ModifierType.ALT_MASK)
    shift = bool(mods & Gdk.ModifierType.SHIFT_MASK)
    if mods & (Gdk.ModifierType.SUPER_MASK | Gdk.ModifierType.META_MASK):
        return None
    codepoint = Gdk.keyval_to_unicode(key)
    if codepoint and not (ctrl or alt) and chr(codepoint).isprintable():
        return {"op": "type", "text": chr(codepoint)}
    symbol = Gdk.keyval_name(Gdk.keyval_to_lower(key))
    if not symbol:
        return None
    if symbol == "ISO_Left_Tab":
        symbol, shift = "Tab", True
    if symbol.startswith("KP_"):
        symbol = symbol[3:]
    if not (len(symbol) == 1 and symbol.isascii() and symbol.isalnum()) and symbol not in (
        "Return",
        "Enter",
        "Tab",
        "Escape",
        "BackSpace",
        "Delete",
        "Insert",
        "Home",
        "End",
        "Left",
        "Right",
        "Up",
        "Down",
        "Page_Up",
        "Page_Down",
        "space",
        "minus",
        "equal",
        "slash",
        "period",
        "comma",
        "bracketleft",
        "bracketright",
        "semicolon",
        "apostrophe",
        "backslash",
        "grave",
        *(f"F{i}" for i in range(1, 13)),
    ):
        return None
    keys = [k for k, on in (("ctrl", ctrl), ("shift", shift), ("alt", alt)) if on]
    return {"op": "key", "keys": "+".join([*keys, symbol])}


class Control:
    """One ordered input stream for this exact display lifetime."""

    def __init__(self, session, generation):
        self.session = session
        self.generation = generation
        self.lease = None

    def request(self, op, action=None):
        if op == "release" and not self.lease:
            return
        if not self.session:
            raise RuntimeError("This desktop ended.")
        token = self.session.operator(self.generation, op, self.lease, action)
        if op == "take":
            self.lease = token
        elif op == "release":
            self.lease = None


class Viewer(Gtk.Window):
    """Keep the palette's actions and keyboard shortcuts out of the viewer."""

    def __init__(self, name, generation, on_close):
        super().__init__(title=f"{name} · Private desktop", default_width=970, default_height=596)
        self.name, self.generation = name, generation
        self.session = workspace.ACTIVE.get(name)
        if self.session and self.session.generation != generation:
            self.session = None
        self.interval = (
            self.session.options if self.session else preferences.resolve(name, True)
        ).refresh
        self.closed = False
        self.timer = self.pending = None
        self.on_close = on_close
        self.add_css_class("private-view")
        self.controlling = self.switching = False
        self.down = self.pointer = None
        self.queued = 0
        self.control = Control(self.session, generation)
        self.inputs = ThreadPoolExecutor(max_workers=1, thread_name_prefix="viewer-input")
        self.bar = bar = Gtk.HeaderBar()
        title = Gtk.Label(label=self.get_title())
        title.add_css_class("title")
        self.connect("notify::title", lambda window, _: title.set_text(window.get_title()))
        bar.set_title_widget(title)
        self.badge = badge = Gtk.Label(label="Watching", valign=Gtk.Align.CENTER)
        badge.add_css_class("view-badge")
        self.take = Gtk.Button(
            label="Take over", sensitive=False, tooltip_text="Pause model input and use this desktop"
        )
        self.take.add_css_class("suggested-action")
        self.take.connect("clicked", self.toggle_control)
        bar.pack_start(self.take)
        bar.pack_end(badge)
        full = Gtk.Button(icon_name="view-fullscreen-symbolic", tooltip_text="Full screen (F11)")
        full.connect("clicked", lambda *_: self.toggle_full())
        bar.pack_end(full)
        self.set_titlebar(bar)
        self.picture = Gtk.Picture(can_shrink=True, content_fit=Gtk.ContentFit.CONTAIN)
        self.info = Gtk.Label(label="Connecting…", wrap=True, justify=Gtk.Justification.CENTER)
        self.info.add_css_class("view-message")
        stage = Gtk.Overlay()
        stage.set_child(self.info)
        stage.add_overlay(self.picture)
        self.fullbar = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, halign=Gtk.Align.CENTER, visible=False
        )
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        body.append(self.fullbar)
        stage.set_vexpand(True)
        body.append(stage)
        self.set_child(body)
        self.connect("notify::fullscreened", self.fullscreen_changed)
        self.picture.set_focusable(True)
        click = Gtk.GestureClick(button=0)
        click.connect("pressed", self.press)
        click.connect("released", self.release)
        self.picture.add_controller(click)
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self.motion)
        motion.connect("enter", self.motion)
        motion.connect("leave", lambda *_: setattr(self, "pointer", None))
        self.picture.add_controller(motion)
        flags = Gtk.EventControllerScrollFlags
        scroll = Gtk.EventControllerScroll.new(flags.VERTICAL | flags.DISCRETE)
        scroll.connect("scroll", self.scroll)
        self.picture.add_controller(scroll)
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.key)
        self.add_controller(keys)
        self.connect("close-request", self.stop)
        self.connect("unmap", lambda *_: self.pause_view())
        self.timer = GLib.idle_add(self.refresh)

    def toggle_control(self, *_):
        if self.closed or self.switching or not (self.controlling or self.picture.get_paintable()):
            return
        self.switching = True
        self.take.set_sensitive(False)
        self.down = None
        self.send("release" if self.controlling else "take")

    def send(self, op, action=None):
        # Never wait for guest input on the GTK thread.
        task = self.inputs.submit(self.control.request, op, action)
        task.add_done_callback(lambda future: GLib.idle_add(self.finished, op, future))

    def finished(self, op, task):
        if self.closed:
            return
        if op == "input":
            self.queued -= 1
        else:
            self.switching = False
        error = task.exception()
        if op != "input" or error:
            self.controlling = bool(self.control.lease)
            self.take.set_label("Return control" if self.controlling else "Take over")
            self.take.set_sensitive(bool(self.picture.get_paintable()) or self.controlling)
            self.picture.set_cursor_from_name("crosshair" if self.controlling else "default")
            if self.controlling:
                self.picture.grab_focus()
            self.badge.set_text("You have control" if self.controlling else "Watching")
        if error:
            self.badge.set_text("Action failed" if self.controlling else "Watching")
            self.badge.set_tooltip_text(str(error))
            self.take.set_tooltip_text(str(error))
        elif op != "input":
            self.badge.set_tooltip_text(None)
            self.take.set_tooltip_text(
                "Resume model input" if self.controlling else "Pause model input and use this desktop"
            )
        if op == "take" and self.controlling and not self.visible_now():
            self.pause_view()

    def input(self, action):
        if self.closed or self.switching or not self.controlling or not self.picture.get_paintable():
            return
        if self.queued >= 64:
            self.badge.set_text("Input queue full")
            return
        self.queued += 1
        self.send("input", action)

    def point(self, x, y):
        return desktop_point(self.picture.get_width(), self.picture.get_height(), x, y)

    def press(self, click, count, x, y):
        self.down = None
        point = self.point(x, y)
        if (
            not self.controlling
            or self.switching
            or not point
            or click.get_current_button() not in (1, 3)
        ):
            return
        self.picture.grab_focus()
        self.down = point, click.get_current_button()

    def release(self, click, count, x, y):
        down, self.down = self.down, None
        end = self.point(x, y)
        if not down or not end or click.get_current_button() != down[1]:
            return
        (px, py), button = down
        if button == 1 and math.dist((px, py), end) > 5:
            self.input(dict(op="drag", x=px, y=py, to_x=end[0], to_y=end[1]))
        else:
            # Forward each press once. Two consecutive clicks form a guest double click.
            self.input(dict(op="right" if button == 3 else "click", x=px, y=py))

    def motion(self, _, x, y):
        self.pointer = (x, y)

    def scroll(self, _, dx, dy):
        if not self.controlling or not dy or self.pointer is None:
            return False
        point = self.point(*self.pointer)
        if point:
            self.input(
                dict(
                    op="scroll",
                    x=point[0],
                    y=point[1],
                    steps=(1 if dy > 0 else -1) * min(5, math.ceil(abs(dy))),
                )
            )
        return True

    def fullscreen_changed(self, *_):
        # The window manager hides the titlebar in full screen.
        if self.is_fullscreen() and self.take.get_parent() != self.fullbar:
            self.bar.remove(self.take)
            self.fullbar.append(self.take)
        elif not self.is_fullscreen() and self.take.get_parent() == self.fullbar:
            self.fullbar.remove(self.take)
            self.bar.pack_start(self.take)
        self.fullbar.set_visible(self.is_fullscreen())

    def pause_view(self):
        self.down = self.pointer = None
        if self.controlling and not self.switching and not self.closed:
            self.toggle_control()
        if self.session:
            self.session.visible(False)

    def visible_now(self):
        return self.get_mapped() and not self.get_surface().get_state() & Gdk.ToplevelState.MINIMIZED

    def toggle_full(self):
        if self.is_fullscreen():
            self.unfullscreen()
        else:
            self.fullscreen()

    def key(self, _, key, code, mods):
        if key == Gdk.KEY_F11:
            self.toggle_full()
        elif self.controlling and self.picture.has_focus():
            action = keyboard_action(key, mods)
            if action:
                self.input(action)
            return True
        elif key == Gdk.KEY_Escape and self.is_fullscreen():
            self.unfullscreen()
        elif key == Gdk.KEY_Escape or (key == Gdk.KEY_w and mods & Gdk.ModifierType.CONTROL_MASK):
            self.close()
        else:
            return False
        return True

    def refresh(self):
        self.timer = None
        if self.closed:
            return
        if self.session and self.session.closed:
            self.picture.set_paintable(None)
            self.take.set_sensitive(False)
            self.info.set_text("This desktop ended.")
            return
        if not self.visible_now():
            self.pause_view()
            self.timer = GLib.timeout_add(500, self.refresh)
            return
        self.pending = _workers.submit(fetch_frame, self.name, self.generation)
        self.pending.add_done_callback(lambda task: GLib.idle_add(self.deliver, task))

    def deliver(self, task):
        if self.closed:
            return
        self.pending = None
        try:
            texture = task.result()
        except Exception:
            self.pause_view()
            self.picture.set_paintable(None)
            self.info.set_text("Connection interrupted. Reconnecting…")
            self.timer = GLib.timeout_add(1500, self.refresh)
            return
        self.picture.set_paintable(texture)
        self.take.set_sensitive(texture is not None and not self.switching)
        if texture is None:
            self.pause_view()
            self.info.set_text("This desktop ended. Refresh the desktop list in OpenSky.")
            return
        if self.session:
            self.session.visible(self.visible_now())
        self.info.set_text("")
        self.timer = GLib.timeout_add(self.interval, self.refresh)

    def stop(self, *_):
        if self.closed:
            return False
        self.closed = True
        self.pause_view()
        # Ordered after an in-flight take even if the GTK loop has already exited.
        self.inputs.submit(self.control.request, "release")
        self.inputs.shutdown(wait=False)
        if self.timer:
            GLib.source_remove(self.timer)
        if self.pending:
            self.pending.cancel()
        self.picture.set_paintable(None)
        self.on_close(self)
        return False
