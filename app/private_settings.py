"""Owner-only local settings for one desktop at a time."""

import json
import os
import tempfile
from pathlib import Path
import threading
import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, GLib
import private_launch as config
import workspace
import preferences


def presets(name):
    if not name.isalnum() or len(name) > 48:
        raise ValueError("Invalid profile")
    path = config.BASE / "settings" / (name + ".json")
    try:
        saved = json.loads(path.read_text())
        if not isinstance(saved, dict):
            raise ValueError()
    except FileNotFoundError:
        saved = {}
    return path, saved


def save(name, key, profile):
    path, saved = presets(name)
    if not key or len(key) > 48 or not key.isprintable():
        raise ValueError("Enter a short preset name.")
    if profile is None:
        saved.pop(key, None)
    else:
        saved[key] = config.validate(profile)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as f:
        json.dump(saved, f, indent=2)
    os.replace(f.name, path)


def line(*children, vertical=False):
    box = Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL, spacing=9
    )
    for child in children:
        box.append(child)
    return box


def action(title, fn, style=""):
    btn = Gtk.Button(label=title)
    if style:
        btn.add_css_class(style)
    btn.connect("clicked", lambda *_: fn())
    return btn


def text(title):
    return Gtk.Label(label=title, wrap=True, xalign=0, hexpand=True, max_width_chars=49)


class Settings(Gtk.Window):
    def __init__(self, parent, name, started, profile_key):
        self.profile_key = profile_key
        super().__init__(
            title=name + " · Desktop settings",
            modal=True,
            transient_for=parent,
            destroy_with_parent=True,
            default_width=535,
            default_height=605,
        )
        self.name, self.started = name, started
        self.options = preferences.resolve(profile_key,True)
        self.busy = False
        self.connect("close-request", lambda *_: self.busy)
        self.picker = Gtk.DropDown(hexpand=True)
        self.picker.connect("notify::selected", self.choose)
        self.preset = Gtk.Entry(placeholder_text="Preset name", hexpand=True, max_length=48)
        self.mode = Gtk.DropDown.new_from_strings(["Single app", "Selected apps", "Full desktop"])
        self.single = Gtk.DropDown.new_from_strings(config.APPS)
        self.apps = {a: Gtk.CheckButton(label=a) for a in config.APPS}
        boxes = list(self.apps.values())
        self.choices = line(line(*boxes[:3]), line(*boxes[3:]), vertical=True)
        self.access = Gtk.DropDown.new_from_strings(
            ["Private folder", "Selected folders", "Home directory"]
        )
        self.folders = []
        self.folder_box = line(vertical=True)
        self.shared = line(self.folder_box, action("Add folder…", self.add), vertical=True)
        self.network = Gtk.CheckButton(label="Network access including local network")
        self.terminal = Gtk.CheckButton(label="Terminal shortcut (Full desktop)")
        self.viewer = Gtk.CheckButton(label="Require live viewer for model input")
        self.note = text("")
        self.note.add_css_class("muted")
        self.message = text("")
        self.message.add_css_class("strong")
        self.mode.connect("notify::selected", self.sync)
        self.access.connect("notify::selected", self.sync)
        for toggle in (self.terminal, self.network, self.viewer):
            toggle.connect("toggled", self.sync)
        self.remove = action("Delete", self.delete)
        self.start_button = action("Start & watch", self.launch, "primary")
        self.body = line(
            text("Choose a preset or adjust access for this session."),
            line(self.picker, self.remove),
            line(self.preset, action("Save preset", self.store)),
            Gtk.Separator(),
            line(text("Applications"), self.mode),
            self.single,
            self.choices,
            line(text("File access"), self.access),
            self.shared,
            self.network,
            self.terminal,
            self.viewer,
            self.note,
            self.message,
            line(action("Cancel", self.close), self.start_button),
            vertical=True,
        )
        self.body.add_css_class("body")
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_child(self.body)
        self.set_child(scroll)
        self.reload()

    def reload(self, pick=None):
        self.builtin = {
            "Isolated workspace": config.DEFAULT,
            "Notes only": dict(config.DEFAULT, mode="single", apps=["Notes"], viewer=True),
            "Browser only · online": dict(
                config.DEFAULT, mode="single", apps=["Browser"], network=True, viewer=True
            ),
            "Full desktop · supervised": config.FULL,
        }
        self.data = {**self.builtin, **presets(self.profile_key)[1]}
        self.keys = list(self.data)
        self.picker.set_model(Gtk.StringList.new(self.keys))
        self.picker.set_selected(self.keys.index(pick) if pick else 0)
        self.choose()

    def choose(self, *_):
        index = self.picker.get_selected()
        if index >= len(self.keys):
            return
        key = self.keys[index]
        p = self.data[key]
        self.preset.set_text("" if key in self.builtin else key)
        self.remove.set_sensitive(key not in self.builtin)
        self.mode.set_selected(("single", "selected", "full").index(p["mode"]))
        self.single.set_selected(config.APPS.index(p["apps"][0]))
        for name, check in self.apps.items():
            check.set_active(name in p["apps"])
        self.access.set_selected(("private", "folders", "home").index(p["files"]))
        self.network.set_active(p["network"])
        self.terminal.set_active(p["terminal"])
        self.viewer.set_active(self.name == "Hermes" or p["viewer"] or self.options.viewer)
        self.viewer.set_sensitive(self.name != "Hermes")
        self.folders = list(p["folders"])
        self.draw_folders()
        self.sync()

    def sync(self, *_):
        full = self.mode.get_selected() == 2
        self.single.set_visible(self.mode.get_selected() == 0)
        self.choices.set_visible(self.mode.get_selected() == 1)
        self.terminal.set_sensitive(full)
        if not full:
            self.terminal.set_active(False)
            if self.access.get_selected() == 2:
                self.access.set_selected(0)
                self.message.set_text("Home access requires Full desktop.")
                return
        self.shared.set_visible(self.access.get_selected() == 1)
        notes = []
        if full:
            notes.append(
                "Full desktop allows other programs to run, even with the Terminal shortcut off."
            )
        if self.access.get_selected():
            notes.append("Shared files can be changed or deleted.")
        if self.network.get_active():
            notes.append("Apps can send data over the network.")
        if self.options.lifetime:
            notes.append(f"This desktop will close after {self.options.lifetime} minutes. Save before it closes.")
        if self.viewer.get_active():
            notes.append("Closing the viewer pauses new input. Running processes continue.")
        else:
            notes.append("Input can continue with the viewer closed.")
        self.note.set_text(" ".join(notes))
        self.message.set_text("")

    def draw_folders(self):
        while child := self.folder_box.get_first_child():
            self.folder_box.remove(child)
        for path in self.folders:

            def drop(p=path):
                self.folders.remove(p)
                self.draw_folders()

            self.folder_box.append(line(text(path), action("Remove", drop)))

    def add(self):
        picker = Gtk.FileChooserNative.new(
            "Share a folder", self, Gtk.FileChooserAction.SELECT_FOLDER, "Share", "Cancel"
        )

        def done(dialog, result):
            if result == Gtk.ResponseType.ACCEPT:
                path = dialog.get_file().get_path()
                if path and path not in self.folders:
                    self.folders.append(path)
                    self.draw_folders()
            dialog.destroy()

        picker.connect("response", done)
        self.folder_picker = picker
        picker.show()

    def profile(self):
        mode = ("single", "selected", "full")[self.mode.get_selected()]
        access = ("private", "folders", "home")[self.access.get_selected()]
        apps = [a for a, c in self.apps.items() if c.get_active()]
        if mode == "single":
            apps = [config.APPS[self.single.get_selected()]]
        if mode == "full":
            apps = list(config.APPS)
        return config.validate(
            dict(
                mode=mode,
                apps=apps,
                files=access,
                folders=list(self.folders) if access == "folders" else [],
                terminal=self.terminal.get_active(),
                network=self.network.get_active(),
                viewer=self.viewer.get_active(),
            )
        )

    def store(self):
        try:
            key = self.preset.get_text().strip()
            if key in self.builtin:
                raise ValueError("Choose a different name for your preset.")
            save(self.profile_key, key, self.profile())
            self.reload(key)
            self.message.set_text("Saved. Settings apply when you start the desktop.")
        except (OSError, ValueError) as exc:
            self.message.set_text(str(exc))

    def delete(self):
        key = self.keys[self.picker.get_selected()]
        if key not in self.builtin:
            save(self.profile_key, key, None)
            self.reload()

    def launch(self):
        try:
            p = self.profile()
        except ValueError as exc:
            self.message.set_text(str(exc))
            return
        self.busy = True
        self.body.set_sensitive(False)
        self.message.set_text("Starting desktop…")

        def worker():
            try:
                session = workspace.Session(
                    self.name, p, root=config.BASE / "profiles" / self.profile_key, options=self.options
                )
            except Exception as exc:
                GLib.idle_add(self.finish, None, str(exc))
                return
            GLib.idle_add(self.finish, session, "")
            # Linux parent-death notifications follow the spawning thread.
            # Keep it alive until this specific desktop exits.
            session.process.wait()
            session.close()

        threading.Thread(target=worker, daemon=True).start()

    def finish(self, session, error):
        self.busy = False
        if not self.get_visible():
            if session:
                session.close()
        elif session:
            workspace.ACTIVE[self.name] = session
            self.started(session)
            self.close()
        else:
            self.body.set_sensitive(True)
            self.message.set_text(error)
