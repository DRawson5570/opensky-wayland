"""Global and per-model desktop preferences."""

from copy import deepcopy
import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk
import preferences as prefs


def text(value, style=None):
    item = Gtk.Label(label=value, xalign=0, wrap=True, max_width_chars=46, hexpand=True)
    if style:
        item.add_css_class(style)
    return item


def row(*items):
    line = Gtk.Box(spacing=9)
    for item in items:
        line.append(item)
    return line


class Preferences(Gtk.Window):
    def __init__(self, parent, models):
        super().__init__(
            title="Settings",
            transient_for=parent,
            modal=True,
            destroy_with_parent=True,
            default_width=590,
            default_height=724,
        )
        self.data = prefs.load()
        self.original = deepcopy(self.data)
        self.targets = ["*", *models]
        self.target = Gtk.DropDown.new_from_strings(["Global defaults", *models.values()])
        self.private = Gtk.ToggleButton(label="Private desktop", active=True, hexpand=True)
        shared = Gtk.ToggleButton(label="Shared desktop", group=self.private, hexpand=True)
        main = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        main.add_css_class("body")
        main.append(row(text("Settings", "settings-title"), self.target))
        tabs = row(self.private, shared)
        tabs.add_css_class("tabs")
        main.append(tabs)
        self.hint = text("", "muted")
        main.append(self.hint)
        self.scroll = Gtk.ScrolledWindow(vexpand=True, min_content_height=220)
        self.scroll.set_overlay_scrolling(False)
        self.scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        main.append(self.scroll)
        main.append(Gtk.Separator())
        self.note = text("", "muted")
        main.append(self.note)
        self.reset = Gtk.Button()
        self.reset.connect("clicked", self.restore)
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda *_: self.close())
        self.commit = Gtk.Button(label="Save settings")
        self.commit.add_css_class("primary")
        self.commit.connect("clicked", self.store)
        main.append(row(self.reset, Gtk.Box(hexpand=True), cancel, self.commit))
        self.set_child(main)
        self.target.connect("notify::selected", self.render)
        self.private.connect("toggled", self.render)
        self.render()

    def render(self, *_):
        key = self.targets[self.target.get_selected()]
        private = self.private.get_active()
        scope = "private" if private else "shared"
        self.values = self.data.setdefault(key, {}).setdefault(scope, {})
        self.reset.set_label("Reset this tab" if key == "*" else "Use global defaults")
        self.hint.set_text(
            "Applies to new sessions. None disables the corresponding timer."
            if key == "*"
            else "Global follows the current default. Choose a different value to override it."
        )
        rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.controls = {}
        rows.set_margin_end(8)
        self.scroll.set_child(rows)
        for field, (title, choices, help_text) in prefs.FIELDS.items():
            if not private and field in prefs.PRIVATE_ONLY:
                continue
            if field in ("expiry", "fresh", "viewer"):
                if field != "expiry":
                    rows.append(Gtk.Separator())
                rows.append(
                    text(
                        {
                            "expiry": "TIME LIMITS",
                            "fresh": "OBSERVATION & INPUT",
                            "viewer": "PRIVATE DESKTOP",
                        }[field],
                        "settings-section",
                    )
                )
            values = list(choices)
            labels = list(choices.values())
            if key != "*":
                v = getattr(prefs.resolve("*", private, self.data), field)
                labels.insert(0, "Global · " + choices[v])
                values.insert(0, None)
            current = self.values.get(
                field, None if key != "*" else getattr(prefs.defaults(private), field)
            )
            selector = Gtk.DropDown.new_from_strings(labels)
            selector.set_selected(values.index(current))
            selector.set_valign(Gtk.Align.CENTER)
            selector.set_size_request(185, -1)
            selector.set_tooltip_text(help_text)
            selector.update_property([Gtk.AccessibleProperty.LABEL], [title])
            selector.connect("notify::selected", self.change, field, values, self.values)
            self.controls[field] = selector
            desc = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
            desc.append(text(title, "strong"))
            desc.append(text(help_text, "muted"))
            rows.append(row(desc, selector))
        self.scroll.get_vadjustment().set_value(0)
        self.describe()

    def describe(self):
        private = self.private.get_active()
        o = prefs.resolve(self.targets[self.target.get_selected()], private, self.data)
        if private and o.lifetime:
            message = "Timed closure discards unsaved work and private temporary files."
        elif not private and not o.fresh:
            message = "Multiple inputs can use one view. Small focus changes can go undetected."
        elif not o.duration and not o.idle:
            message = "No automatic disconnect. Use Stop when finished."
        else:
            message = "Connection limits leave open applications running."
        self.note.set_text(message)

    def change(self, selector, _, field, values, section):
        index = selector.get_selected()
        if index >= len(values):
            return
        value = values[index]
        if value is None:
            section.pop(field, None)
        else:
            section[field] = value
        self.describe()

    def restore(self, *_):
        self.values.clear()
        self.render()

    def store(self, *_):
        data = {
            k: {scope: vals for scope, vals in sections.items() if vals}
            for k, sections in self.data.items()
            if any(sections.values())
        }
        try:
            prefs.save_changes(self.original, data)
        except (OSError, ValueError) as exc:
            self.note.set_text(f"Cannot save settings. {exc}")
            return
        self.close()
