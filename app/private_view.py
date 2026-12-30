"""Independent, view-only GTK windows for existing OpenSky private displays."""

from concurrent.futures import ThreadPoolExecutor

import gi

gi.require_version("Gtk", "4.0")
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


class Viewer(Gtk.Window):
    """Keep the palette's actions and keyboard shortcuts out of the viewer."""

    def __init__(self, name, generation, on_close):
        super().__init__(title=f"{name} · Private desktop", default_width=970, default_height=596)
        self.name, self.generation = name, generation
        self.session = workspace.ACTIVE.get(name)
        if self.session and self.session.generation != generation:
            self.session = None
        self.interval = (self.session.options if self.session else preferences.resolve(name, True)).refresh
        self.closed = False
        self.timer = self.pending = None
        self.on_close = on_close
        self.add_css_class("private-view")
        bar = Gtk.HeaderBar()
        title = Gtk.Label(label=self.get_title())
        title.add_css_class("title")
        bar.set_title_widget(title)
        badge = Gtk.Label(label="View only", valign=Gtk.Align.CENTER)
        badge.add_css_class("view-badge")
        bar.pack_start(badge)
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
        self.set_child(stage)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.key)
        self.add_controller(keys)
        self.connect("close-request", self.stop)
        self.connect("unmap", lambda *_: self.pause_view())
        self.timer = GLib.idle_add(self.refresh)

    def pause_view(self):
        if self.session:
            self.session.visible(False)

    def visible_now(self):
        return (
            self.get_mapped() and not self.get_surface().get_state() & Gdk.ToplevelState.MINIMIZED
        )

    def toggle_full(self):
        if self.is_fullscreen():
            self.unfullscreen()
        else:
            self.fullscreen()

    def key(self, _, key, code, mods):
        if key == Gdk.KEY_F11:
            self.toggle_full()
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
        if texture is None:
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
        if self.timer:
            GLib.source_remove(self.timer)
        if self.pending:
            self.pending.cancel()
        self.picture.set_paintable(None)
        self.on_close(self)
        return False
