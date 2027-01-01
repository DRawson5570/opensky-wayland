#!/usr/bin/python3
"""OpenSky's local approval window for a single Telegram DM."""
from pathlib import Path
import json
import os
import sys
import signal
import threading
import time
import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, Gdk, GLib, GLibUnix
from opensky import label, row, button, background, Viewer, Preferences, private_settings
from telegram_desktop import Connection, MODES, relay_command

HERE = Path(__file__).resolve().parent
APP_ID = "io.github.DRawson5570.OpenSkyWayland.Hermes"
MODE_HINTS = {
    "Review": "Each action needs your approval with Allow once.",
    "Observe": "Hermes can see the desktop but cannot interact with it.",
    "Annotate": "Hermes can see and draw on the desktop. Clicks and typing are disabled.",
    "Auto": "Hermes can click, type and draw without asking again while the viewer is visible.",
}


class Panel(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(
            application=app, title="Hermes · OpenSky", default_width=500, resizable=False
        )
        self.session = self.link = self.viewer = self.review_pending = None
        self.closing = False
        self.set_icon_name("io.github.DRawson5570.OpenSkyWayland")
        heading = label("Hermes", "settings-title")
        heading.set_hexpand(True)
        self.state = label("Private desktop stopped", "message")
        self.setup = button("Desktop settings…", self.configure, "primary")
        self.watch_button = button("Open viewer", self.watch, "primary")
        self.end_button = button("Stop desktop", self.confirm_end, "stop")
        self.relay = button("Connect Telegram", self.toggle)
        self.code = label("", "strong")
        self.shown_code = None
        self.destination = "Local"
        self.mode = Gtk.DropDown.new_from_strings(MODES)
        self.mode_hint = label("", "muted")
        self.approve = button(
            "", lambda: self.decide(MODES[self.mode.get_selected()]), "primary"
        )
        self.mode.connect("notify::selected", self.mode_changed)
        self.mode_changed()
        self.pairing = row(
            self.code,
            label(
                "Match the code with the one Hermes returns in your Telegram DM. Only approve a request you initiated. The gateway and model provider can receive images and text.",
                "muted",
            ),
            row(label("Control mode", "strong"), self.mode),
            self.mode_hint,
            row(button("Decline", lambda: self.decide(None)), self.approve),
            vertical=True,
        )
        self.preview = Gtk.Picture(
            can_shrink=True, height_request=210, content_fit=Gtk.ContentFit.CONTAIN
        )
        self.action = label()
        self.action.set_selectable(True)
        self.review_box = row(
            self.preview,
            self.action,
            row(
                button("Reject", lambda: self.review_answer(False)),
                button("Allow once", lambda: self.review_answer(True), "primary"),
            ),
            vertical=True,
        )
        self.tip = label("", "muted")
        self.details = label("", "muted")
        box = row(
            row(
                heading,
                label("Telegram", "muted"),
                button("Settings", self.preferences, icon="emblem-system-symbolic"),
            ),
            self.state,
            self.tip,
            self.details,
            self.pairing,
            self.review_box,
            row(self.setup, self.watch_button, self.relay, self.end_button),
            vertical=True,
            space=14,
        )
        box.add_css_class("body")
        self.set_child(box)
        self.connect("close-request", self.on_close)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.key)
        self.add_controller(keys)
        self.sync()
        GLib.timeout_add_seconds(1, self.poll)

    def key(self, _, key, *args):
        if key == Gdk.KEY_Escape:
            self.disconnect()
            return True
        return False

    def poll(self):
        if self.closing:
            return False
        if self.session and self.session.closed:
            self.end()
        return True

    def sync(self):
        live = self.session is not None and not self.session.closed
        for w in (self.watch_button, self.relay, self.end_button, self.details):
            w.set_visible(live)
        self.setup.set_visible(not live)
        self.relay.set_label("Disconnect" if self.link else "Connect Telegram")
        self.pairing.set_visible(False)
        self.review_box.set_visible(False)
        self.tip.set_text(
            "Keep the viewer visible during access." if live else
            "Choose a desktop, then ask Hermes in a Telegram DM to use OpenSky."
        )
        if live:
            p = self.session.profile
            self.details.set_text(
                " · ".join(
                    [
                        {
                            "home": "Home access",
                            "folders": "Shared folders",
                            "private": "Private files",
                        }[p["files"]],
                        "Network enabled" if p["network"] else "Network isolated",
                        "Viewer required",
                    ]
                )
            )
        else:
            self.state.set_text("Private desktop stopped")

    def preferences(self):
        self.dialog = Preferences(self, {"Hermes": "Hermes"})
        self.dialog.present()

    def configure(self):
        self.dialog = private_settings.Settings(self, "Hermes", self.started, "Hermes")
        self.dialog.present()

    def started(self, session):
        if self.closing:
            session.close()
            return
        self.session = session
        self.sync()
        self.watch()
        self.toggle()

    def watch(self):
        if not self.viewer:
            self.viewer = Viewer("Hermes", self.session.generation, self.forget)
        self.viewer.unminimize()
        self.viewer.present()

    def forget(self, viewer):
        if viewer is self.viewer:
            self.viewer = None
            self.review_answer(False)
            self.disconnect()

    def toggle(self):
        if self.link:
            self.disconnect()
            return
        try:
            destination, command = relay_command()
        except (OSError, ValueError):
            self.state.set_text("Check hermes-host. Use one SSH alias or remove the file for local use.")
            return
        self.watch()
        link = Connection(
            self.session, lambda event: GLib.idle_add(self.update, event), self.review
        )
        self.destination = destination
        self.link = link
        self.sync()
        self.update(link)
        background(link.run, command)

    def mode_changed(self, *_):
        mode = MODES[self.mode.get_selected()]
        self.mode_hint.set_text(MODE_HINTS[mode])
        self.approve.set_label("Allow session · " + mode)

    def update(self, link):
        if self.closing or link is not self.link:
            return
        if link.stop.is_set():
            self.disconnect()
            return
        self.state.set_text(link.state + "  ·  " + self.destination)
        code = link.code
        if code:
            if self.shown_code != code:
                self.mode.set_selected(MODES.index("Review"))
                self.shown_code = code
            self.code.set_text("Pairing code   " + code)
            self.pairing.set_visible(True)
            self.unminimize()
            self.present()
        else:
            self.shown_code = None
            self.pairing.set_visible(False)
        controller = link.ctrl
        if controller and controller.mode == "Review":
            self.tip.set_text(
                "Review asks before each action. To change modes, Disconnect and "
                "Connect Telegram again. Your desktop stays open."
            )
        else:
            self.tip.set_text("Keep the viewer visible during access.")

    def decide(self, mode):
        if not self.link:
            return
        try:
            self.link.decide(self.shown_code, mode)
        except (ValueError, OSError, RuntimeError) as exc:
            self.disconnect()
            self.state.set_text(str(exc))

    def review(self, action, image):
        ticket = {"done": threading.Event(), "allow": False}
        link = self.link
        GLib.idle_add(self.show_review, link, ticket, action, image)
        until = time.monotonic() + 120
        while not ticket["done"].wait(0.1):
            if (
                not link
                or link.stop.is_set()
                or not link.session.watching()
                or time.monotonic() > until
            ):
                ticket["done"].set()
                GLib.idle_add(self.expire, ticket)
                break
        if not ticket["allow"]:
            raise ValueError("Input was not approved.")

    def show_review(self, link, ticket, action, image):
        if not link or link is not self.link or ticket["done"].is_set():
            return
        self.review_pending = ticket
        data = GLib.Bytes.new(image.tobytes())
        self.preview.set_paintable(
            Gdk.MemoryTexture.new(
                image.width, image.height, Gdk.MemoryFormat.R8G8B8, data, image.width * 3
            )
        )
        self.action.set_text(json.dumps(action, ensure_ascii=False)[:500])
        self.review_box.set_visible(True)
        self.unminimize()
        self.present()

    def expire(self, ticket):
        if self.review_pending is ticket:
            self.review_answer(False)

    def review_answer(self, approve):
        ticket, self.review_pending = self.review_pending, None
        if ticket and not ticket["done"].is_set():
            ticket["allow"] = approve
            ticket["done"].set()
        self.review_box.set_visible(False)
        self.preview.set_paintable(None)
        self.action.set_text("")

    def disconnect(self):
        self.review_answer(False)
        self.shown_code = None
        link, self.link = self.link, None
        if link:
            link.disconnect()
        self.state.set_text("Telegram disconnected. Use Connect Telegram for a new pairing.")
        self.sync()

    def confirm_end(self, quit_after=False):
        dialog = Gtk.MessageDialog(
            transient_for=self,
            modal=True,
            text="Stop Hermes’s private desktop?",
            secondary_text="Unsaved work and private temporary files will be lost.",
            buttons=Gtk.ButtonsType.OK_CANCEL,
        )

        def reply(d, response):
            d.destroy()
            if response == Gtk.ResponseType.OK:
                self.end()
                if quit_after:
                    self.close()

        dialog.connect("response", reply)
        dialog.present()

    def end(self):
        self.disconnect()
        if self.viewer:
            self.viewer.close()
        if self.session:
            self.session.close()
        self.session = None
        self.sync()

    def on_close(self, *_):
        if self.session and not self.session.closed:
            self.disconnect()
            self.confirm_end(True)
            return True
        self.closing = True
        self.end()
        return False


class App(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID)
        self.panel = None

    def do_activate(self):
        if not self.panel:
            css = Gtk.CssProvider()
            css.load_from_path(str(HERE / "style.css"))
            Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, 800)
            self.panel = Panel(self)
        self.panel.unminimize()
        self.panel.present()

    def quit_now(self):
        if self.panel:
            self.panel.end()
        self.quit()
        return False


if __name__ == "__main__":
    os.umask(0o077)
    app = App()
    for sig in (signal.SIGTERM, signal.SIGINT):
        GLibUnix.signal_add(GLib.PRIORITY_DEFAULT, sig, app.quit_now)
    sys.exit(app.run(sys.argv))
