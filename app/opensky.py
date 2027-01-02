#!/usr/bin/python3
"""OpenSky Wayland — a GNOME palette for vision models and local agents."""

import json
import hashlib
import shlex
import agent
import private_settings
import workspace
import preferences
from preferences_ui import Preferences
from private_view import Viewer
import os
import signal
import subprocess
import sys
import threading
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
import actions
import bridge
import desktop
import ink
import models
import voice
from gi.repository import Gdk, Gio, GLib, GLibUnix, Gtk, Pango
from memory import Access
from monitors import SCOPES

MODES = ("Review", "Annotate", "Observe", "Auto")

APP_ID = "io.github.DRawson5570.OpenSkyWayland"
HERE = Path(__file__).resolve().parent
NOTES = (
    "Preview and approve each action before it runs.",
    "Draw and explain on screen without controlling apps.",
    "Answer questions about the screen. No drawing or input.",
    "Allow clicks and typing without review. Stay present and be ready to stop.",
)


def background(fn, *args):
    threading.Thread(target=fn, args=args, daemon=True).start()


def label(text="", style=""):
    obj = Gtk.Label(
        label=text, xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, max_width_chars=52
    )
    if style:
        obj.add_css_class(style)
    return obj


def row(*parts, vertical=False, space=10):
    box = Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL,
        spacing=space,
    )
    for part in parts:
        box.append(part)
    return box


def button(title, fn, style="", icon=None):
    b = Gtk.Button()
    if icon:
        b.set_icon_name(icon)
        b.set_tooltip_text(title)
    else:
        b.set_label(title)
    b.connect("clicked", lambda _: fn())
    if style:
        b.add_css_class(style)
    return b


def scroll(child, height):
    area = Gtk.ScrolledWindow(max_content_height=height, propagate_natural_height=True)
    area.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    area.set_child(child)
    return area


def new_controller():
    command = ["/usr/bin/python3", "-B", str(Path(__file__).resolve()), "--new"]
    # A child of a transient service otherwise dies when that service closes.
    if os.environ.get("INVOCATION_ID") and Path("/usr/bin/systemd-run").is_file():
        command = ["/usr/bin/systemd-run", "--user", "--quiet", "--collect", *command]
    subprocess.Popen(command, start_new_session=True)


class Palette(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(
            application=app, title="OpenSky Wayland", default_width=530, resizable=False
        )
        self.extra = app.extra
        self.set_title(app.caption)
        self.set_icon_name(APP_ID)
        self.connect("close-request", self.on_close)
        self.cancel = self.recording = self.approval = None
        self.closing = False
        self.targets = []
        self.chat = False
        self.parent_handle = None
        self.access = None if self.extra else Access()
        self.ink = None
        self.ink_timer = None
        self.clear_button = button("Clear screen markings", self.clear_ink)
        self.clear_button.set_visible(False)
        title = label(app.caption, "title")
        title.set_hexpand(True)
        logo = Gtk.Image.new_from_file(str(HERE / "icon.svg"))
        logo.set_pixel_size(32)
        bar = Gtk.WindowHandle()
        self.gear = button("Settings", self.show_preferences, icon="emblem-system-symbolic")
        self.gear.add_css_class("flat")
        self.plus = button("New controller", new_controller, icon="window-new-symbolic")
        self.plus.add_css_class("flat")
        self.minimize_button = button("Minimize", self.minimize, "frame-action",
                                      icon="window-minimize-symbolic")
        self.close_button = button("Close", self.close, "frame-action")
        self.close_button.add_css_class("close-controller")
        bar.set_child(row(logo, title, self.plus, self.gear, self.minimize_button,
                          self.close_button, space=7))
        bar.add_css_class("heading")
        self.set_titlebar(bar)
        self.prompt_tab = Gtk.ToggleButton(label="Desktop prompt", active=True, hexpand=True)
        self.chat_tab = Gtk.ToggleButton(label="Local agent", group=self.prompt_tab, hexpand=True)
        self.chat_tab.connect("toggled", self.switch)
        tabs = row(self.prompt_tab, self.chat_tab, space=3)
        tabs.add_css_class("tabs")
        self.picker = Gtk.DropDown(hexpand=True)
        self.picker.connect("notify::selected", lambda *_: self.can_start())
        self.refresh_button = button(
            "Refresh connections", self.refresh, icon="view-refresh-symbolic"
        )
        self.task = Gtk.Entry(placeholder_text="What should I do on your screen?", hexpand=True)
        self.task.connect("changed", lambda *_: self.can_start())
        self.task.connect("activate", lambda *_: self.start() if self.go.get_sensitive() else None)
        self.mic = button(
            "Dictate a task locally", self.dictate, icon="audio-input-microphone-symbolic"
        )
        self.input = row(self.task, self.mic)
        self.mic.set_visible(bool(os.environ.get("OPENSKY_VOICE_PYTHON")))
        self.input.add_css_class("prompt")
        self.guide = label(
            "Choose a profile for this agent’s files and settings. Use a separate controller and profile for each agent. All tools under the approved process share its access.",
            "muted",
        )
        self.agent_picker = Gtk.DropDown(hexpand=True, enable_search=True)
        self.agent_names = [None]
        self.agent_row = row(self.agent_picker, button("New profile…", self.add_agent),
                             button("Refresh profiles", self.reload_agents, icon="view-refresh-symbolic"))
        self.agent_row.set_visible(False)
        self.destination = label("", "muted")
        self.policy = Gtk.DropDown.new_from_strings(MODES)
        self.policy.connect(
            "notify::selected", lambda *_: self.note.set_text(NOTES[self.policy.get_selected()])
        )
        self.note = label(NOTES[0], "muted")
        self.note.set_hexpand(True)
        self.go = button("Share screen & run", self.start, "primary")
        self.scope = Gtk.DropDown.new_from_strings(SCOPES)
        self.scope.set_tooltip_text("Which monitor to use. Shared includes all approved monitors.")
        self.remember = Gtk.CheckButton(label="Remember GNOME sharing", active=bool(self.access and self.access.enabled))
        self.remember.set_tooltip_text(
            "Reuse the portal approval. Uncheck to discard saved choices."
        )
        if self.extra:
            self.remember.set_visible(False)
        else:
            self.remember.connect("toggled", lambda b: self.access.enable(b.get_active()))
        self.route_row = row(self.picker, self.refresh_button)
        self.settings = button("Edit endpoints", self.edit_config)
        self.room = self.viewer = None
        self.create_room = button("Private desktop settings", self.configure)
        self.watch = button("Open viewer", self.show_view)
        self.end = button("End private desktop", self.end_room)
        self.screen = row(self.create_room, self.watch, self.end)
        self.live_watch = button("Open viewer", self.show_view)
        self.config = row(
            tabs,
            self.route_row,
            self.agent_row,
            self.destination,
            self.input,
            self.guide,
            row(self.policy, self.note),
            row(Gtk.Label(label="Monitor"), self.scope, self.remember),
            self.screen,
            self.go,
            self.settings,
            vertical=True,
            space=12,
        )
        self.guide.set_visible(False)
        self.message = label("", "message")
        self.message.set_selectable(True)
        self.output = scroll(self.message, 160)
        self.output.set_visible(False)
        self.progress = label("", "strong")
        self.progress.set_hexpand(True)
        self.spinner = Gtk.Spinner()
        self.preview = Gtk.Picture(
            can_shrink=True, height_request=240, content_fit=Gtk.ContentFit.CONTAIN
        )
        self.detail = label()
        self.detail.set_selectable(True)
        self.approve = button("Allow once", self.allow, "primary")
        self.review_area = row(self.preview, scroll(self.detail, 110), self.approve, vertical=True)
        self.connect_button = button("Allow this agent", self.accept_pair, "primary")
        self.hint = label(
            "Restore OpenSky Wayland to stop, or end sharing from the GNOME panel.", "muted"
        )
        self.stop_button = button("Stop", self.stop, "stop")
        self.hint.set_selectable(True)
        self.live = row(
            row(self.spinner, self.progress, self.stop_button),
            self.hint,
            self.live_watch,
            self.connect_button,
            self.review_area,
            vertical=True,
            space=14,
        )
        self.live.set_visible(False)
        shell = row(self.config, self.live, self.clear_button, self.output, vertical=True, space=12)
        shell.add_css_class("body")
        self.set_child(shell)
        self.refresh()
        self.task.grab_focus()

    def selected_agent(self):
        index = self.agent_picker.get_selected()
        return self.agent_names[index] if index < len(self.agent_names) else None

    def reload_agents(self, choose=None):
        if self.room or self.cancel:
            return
        selected = choose or self.selected_agent()
        names = preferences.agent_names()
        if selected and selected not in names:
            names.append(selected)
        self.agent_names = [None, *names]
        self.agent_picker.set_model(Gtk.StringList.new(["Default (unnamed)", *["Agent · " + n for n in names]]))
        self.agent_picker.set_selected(self.agent_names.index(selected))

    def add_agent(self):
        dialog = Gtk.Dialog(title="New agent profile", transient_for=self, modal=True, destroy_with_parent=True)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Use profile", Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.OK)
        entry = Gtk.Entry(placeholder_text="Agent name", max_length=40, activates_default=True)
        note = label("Reusing a name opens its existing files and settings. Each new task requires approval.", "muted")
        content = row(entry, note, vertical=True)
        content.add_css_class("body")
        dialog.get_content_area().append(content)

        def response(window, result):
            if result == Gtk.ResponseType.OK:
                try:
                    self.reload_agents(preferences.register_agent(entry.get_text()))
                except (ValueError, OSError) as exc:
                    note.set_text(str(exc))
                    return
            window.destroy()

        dialog.connect("response", response)
        dialog.present()

    @staticmethod
    def profile_key(route, name=None):
        if route is None:
            return agent.profile_key(name)
        return hashlib.sha256(json.dumps([route.base_url,route.model,route.name]).encode()).hexdigest()[:24]

    def show_preferences(self):
        try:
            options={"Agent":"Local agent"}
            for name in preferences.agent_names():
                options[agent.profile_key(name)] = "Agent · " + name
            try:
                routes=models.routes()
            except (ValueError,OSError):
                routes=self.targets
            for route in routes:
                options[self.profile_key(route)]=str(route)
            self.preferences_window=Preferences(self,options)
            self.preferences_window.present()
        except (ValueError,OSError) as exc:
            self.report(f"Cannot open settings. {exc}")

    def configure(self):
        key=self.profile_key(None if self.chat else self.targets[self.picker.get_selected()], self.selected_agent())
        self.dialog = private_settings.Settings(self, "OpenSky", self.room_ready, key)
        if self.chat and self.selected_agent():
            self.dialog.set_title(self.selected_agent() + " · Desktop settings")
        self.dialog.present()

    def room_ready(self, room):
        self.room = room
        self.can_start()
        self.show_view()

    def show_view(self):
        if not self.room or self.room.closed:
            self.report("Desktop ended. Select End private desktop to return to normal sharing.")
            return
        if not self.viewer:
            self.viewer = Viewer(
                "OpenSky", self.room.generation, lambda _: setattr(self, "viewer", None)
            )
            if self.chat and self.selected_agent():
                self.viewer.set_title(self.selected_agent() + " · Private desktop")
        self.viewer.unminimize()
        self.viewer.present()

    def end_room(self):
        if self.room and not self.room.closed:
            confirm = Gtk.MessageDialog(
                transient_for=self,
                modal=True,
                text="Close the private desktop and its applications?",
                secondary_text="Any unsaved work will be lost.",
                buttons=Gtk.ButtonsType.OK_CANCEL,
            )

            def choice(dialog, result):
                dialog.destroy()
                if result == Gtk.ResponseType.OK:
                    self.close_room()

            confirm.connect("response", choice)
            confirm.present()
        else:
            self.close_room()

    def close_room(self):
        if self.viewer:
            self.viewer.close()
        if self.room:
            self.room.close()
        self.room = None
        self.can_start()

    def edit_config(self):
        try:
            Gio.AppInfo.launch_default_for_uri(models.CONFIG.as_uri(), None)
        except GLib.Error:
            self.report(
                "Open ~/.config/opensky-wayland/models.json in a text editor, then refresh."
            )

    def switch(self, tab):
        self.chat = tab.get_active()
        for part in (self.input, self.route_row, self.destination, self.settings):
            part.set_visible(not self.chat)
        self.guide.set_visible(self.chat)
        self.agent_row.set_visible(self.chat)
        if self.chat:
            self.reload_agents()
        self.go.set_label("Pair local agent" if self.chat else "Share screen & run")
        self.refresh()

    def can_start(self):
        i = self.picker.get_selected()
        valid = i < len(self.targets)
        if valid:
            self.destination.set_text("Screens go to " + self.targets[i].base_url)
        else:
            self.destination.set_text("")
        private = self.room is not None
        self.create_room.set_visible(not private)
        self.create_room.set_sensitive(self.chat or valid)
        self.watch.set_visible(private)
        self.end.set_visible(private)
        for widget in (
            self.picker,
            self.agent_row,
            self.prompt_tab,
            self.chat_tab,
            self.refresh_button,
            self.settings,
            self.scope,
            self.remember,
        ):
            widget.set_sensitive(not private)
        self.go.set_label(
            ("Pair in private desktop" if self.chat else "Run in private desktop")
            if private
            else ("Pair local agent" if self.chat else "Share screen & run")
        )
        self.go.set_sensitive(
            (self.chat or (valid and bool(self.task.get_text().strip())))
            and (not private or not self.room.closed)
        )

    def report(self, msg):
        self.message.set_text(msg)
        self.output.set_visible(bool(msg))

    def refresh(self):
        self.report("")
        self.targets = []
        if not self.chat:
            try:
                self.targets = models.routes()
            except ValueError as exc:
                self.report(str(exc))
        self.picker.set_model(
            Gtk.StringList.new([str(t) for t in self.targets] or ["Configure a model"])
        )
        self.picker.set_selected(0)
        self.can_start()

    def clear_ink(self):
        if self.ink_timer:
            GLib.source_remove(self.ink_timer)
            self.ink_timer = None
        if self.ink:
            self.ink.clear()
        self.clear_button.set_visible(False)

    def update_ink(self):
        self.clear_button.set_visible(bool(self.ink and self.ink.marks))

    def expire_ink(self):
        self.ink_timer = None
        self.clear_ink()

    def begin(self, text):
        self.clear_ink()
        self.report("")
        self.cancel = threading.Event()
        self.config.set_visible(False)
        self.live_watch.set_visible(False)
        self.review_area.set_visible(False)
        self.connect_button.set_visible(False)
        self.progress.set_text(text)
        self.live.set_visible(True)
        self.spinner.start()
        self.stop_button.grab_focus()
        self.hint.set_text("Restore OpenSky Wayland to stop, or end sharing from the GNOME panel.")

    def start(self):
        if self.cancel or not self.go.get_sensitive():
            return
        target = None if self.chat else self.targets[self.picker.get_selected()]
        name = self.selected_agent() if self.chat else None
        title = target or name or "Local agent"
        mode = MODES[self.policy.get_selected()]
        task = "" if self.chat else self.task.get_text().strip()
        if self.room:
            self.begin(f"{title}  ·  {mode}  ·  Private desktop")
            self.hint.set_text("Private desktop. Select Open viewer to resume supervised input.")
            self.live_watch.set_visible(True)
            self.ink = None
            background(self.work, self.cancel, target, mode, task, "Private", [], name)
            return
        scope = SCOPES[self.scope.get_selected()]
        self.begin(f"{title}  ·  {mode}  ·  {scope}")
        self.ink = ink.Layer(lambda: GLib.idle_add(self.update_ink))
        geometry = [m.get_geometry() for m in self.get_display().get_monitors()]
        layout = [(r.x, r.y) for r in geometry]

        def launch(handle):
            self.parent_handle = handle
            background(self.work, self.cancel, target, mode, task, scope, layout, name)

        if self.parent_handle is None:
            desktop.export_parent(self, launch)
        else:
            launch(self.parent_handle)

    def work(self, stop, target, mode, task, scope, layout, name=None):
        desk = None
        completed = False
        result = "Stopped."
        try:
            if scope == "Private":
                desk = workspace.Display(self.room, stop)
                self.ink = workspace.Layer(desk)
            else:
                desk = desktop.Desktop(stop)
            preferences.apply(desk, preferences.resolve(self.profile_key(target, name), scope == "Private"))

            def update(msg):
                GLib.idle_add(self.progress.set_text, msg)

            def share():
                if scope == "Private":
                    desk.check()
                    return
                desk.open(
                    mode in ("Observe", "Annotate"), self.parent_handle, self.access, scope, layout
                )
                desk.check()
                self.minimize_for_input(desk)

            controller = actions.Controller(desk, mode, self.review, update, self.ink)
            if target is None:

                def pair(peer):
                    accepted = threading.Event()
                    GLib.idle_add(self.request_pair, peer, accepted, mode, scope, name)
                    for _ in range(900):
                        desk.check()
                        if accepted.wait(0.1):
                            share()
                            return
                    raise RuntimeError("Pairing request expired.")

                result = bridge.serve(controller, pair, lambda: GLib.idle_add(self.waiting, name), name=name)
            else:
                share()
                result = actions.automate(controller, target, task)
            completed = True
        except Exception as exc:
            result = str(exc) or "Desktop session ended."
        finally:
            try:
                if desk:
                    desk.close()
            finally:
                if self.ink and (stop.is_set() or not completed):
                    self.ink.clear()
                GLib.idle_add(self.finish, "Sharing stopped." if stop.is_set() else result)

    def minimize_for_input(self, desk):
        ready = threading.Event()

        def hide():
            self.minimize()
            ready.set()

        GLib.idle_add(hide)
        while not ready.wait(0.1):
            desk.check()
        desk.pause(0.7)

    def waiting(self, name=None):
        self.progress.set_text("Waiting for " + (name or "the local agent"))
        flag = " --agent " + shlex.quote(name) if name else ""
        self.hint.set_text("Run within two minutes from the agent process.\n"
                           f"~/.local/bin/opensky-wayland-agent{flag} start")

    def request_pair(self, peer, accepted, mode, scope, name=None):
        self.pair_event = accepted
        self.progress.set_text(f"{name or 'Local agent'}  ·  {peer}  ·  {mode}  ·  {scope}")
        self.hint.set_text(
            "Check the process and PID. Allow only a request you just initiated. This includes its child processes."
        )
        self.connect_button.set_visible(True)
        self.show_palette()

    def accept_pair(self):
        self.connect_button.set_visible(False)
        self.hint.set_text("Restore OpenSky Wayland to stop or use the GNOME sharing indicator.")
        self.pair_event.set()

    def review(self, action, image):
        accepted = threading.Event()
        GLib.idle_add(self.preview_action, accepted, json.dumps(action, ensure_ascii=False), image)
        for _ in range(1200):
            if self.cancel.is_set():
                raise InterruptedError()
            if accepted.wait(0.1):
                if self.cancel.wait(0.7):
                    raise InterruptedError()
                return
        raise RuntimeError("Review expired.")

    def preview_action(self, accepted, text, image):
        self.approval = accepted
        data = GLib.Bytes.new(image.tobytes())
        texture = Gdk.MemoryTexture.new(
            image.width, image.height, Gdk.MemoryFormat.R8G8B8, data, image.width * 3
        )
        self.preview.set_paintable(texture)
        self.detail.set_text(text)
        self.review_area.set_visible(True)
        self.connect_button.set_visible(False)
        self.progress.set_text("Review next action")
        self.stop_button.grab_focus()
        self.show_palette()

    def allow(self):
        if self.approval:
            self.review_area.set_visible(False)
            self.minimize()
            self.approval.set()
            self.approval = None

    def dictate(self):
        self.begin("Listening…")
        self.ink = None
        self.recording = threading.Event()
        self.hint.set_text(
            "Speak for up to one minute. You can edit the transcript before sharing."
        )
        self.stop_button.set_label("Transcribe")
        background(self.listen, self.recording, self.cancel)

    def listen(self, done, stop):
        try:
            audio = voice.record(done, stop)
            GLib.idle_add(self.transcribing)
            text = voice.transcribe(audio, stop)
            if not stop.is_set():
                GLib.idle_add(self.task.set_text, text)
            message = ""
        except Exception as exc:
            message = "Local dictation failed. " + str(exc)
        GLib.idle_add(self.finish, message if not stop.is_set() else "Cancelled.")

    def transcribing(self):
        self.progress.set_text("Transcribing locally…")
        self.recording = None
        self.stop_button.set_label("Cancel")

    def stop(self):
        if self.recording:
            self.recording.set()
        elif self.cancel:
            self.cancel.set()
            self.progress.set_text("Stopping…")

    def finish(self, text):
        if self.ink and self.ink.marks:
            if self.cancel.is_set() or self.closing:
                self.clear_ink()
            else:
                self.ink_timer = GLib.timeout_add_seconds(90, self.expire_ink)
        self.cancel = self.approval = self.recording = self.pair_event = None
        self.spinner.stop()
        self.stop_button.set_label("Stop")
        self.preview.set_paintable(None)
        self.detail.set_text("")
        self.connect_button.set_visible(False)
        self.live.set_visible(False)
        self.config.set_visible(True)
        self.policy.set_selected(0)
        self.can_start()
        self.report(text)
        if self.closing:
            self.destroy()
        else:
            self.show_palette()
            self.stop_button.set_sensitive(True)
            self.go.grab_focus() if self.chat else self.task.grab_focus()

    def show_palette(self):
        self.unminimize()
        self.present()

    def on_close(self, *_):
        self.closing = True
        if self.room:
            self.close_room()
        self.clear_ink()
        if self.cancel:
            self.cancel.set()
            return True
        return False


class OpenSky(Gtk.Application):
    def __init__(self, extra=False):
        self.extra = extra
        self.caption = "OpenSky Wayland · New controller" if extra else "OpenSky Wayland"
        flags = Gio.ApplicationFlags.NON_UNIQUE if extra else Gio.ApplicationFlags.FLAGS_NONE
        super().__init__(application_id=APP_ID, flags=flags)

    def do_startup(self):
        Gtk.Application.do_startup(self)
        stop = Gio.SimpleAction.new("stop", None)
        stop.connect("activate", self.halt)
        self.add_action(stop)
        self.set_accels_for_action("app.stop", ["Escape"])

    def halt(self, *_):
        for window in self.get_windows():
            if window.cancel:
                window.cancel.set()
            window.clear_ink()

    def do_activate(self):
        if self.get_windows():
            self.get_windows()[0].show_palette()
            return
        css = Gtk.CssProvider()
        css.load_from_path(str(HERE / "style.css"))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, 800)
        Palette(self).present()


if __name__ == "__main__":
    os.umask(0o077)
    GLib.set_application_name("OpenSky Wayland")
    extra = sys.argv[1:] == ["--new"]
    if extra:
        sys.argv.pop()
    app = OpenSky(extra=extra)
    app.set_accels_for_action("window.close", ["<Control>w"])
    for sig in (signal.SIGINT, signal.SIGTERM):
        GLibUnix.signal_add(GLib.PRIORITY_DEFAULT, sig, lambda *_: app.get_windows()[0].close())
    sys.exit(app.run(sys.argv))
