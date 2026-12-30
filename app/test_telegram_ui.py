"""Test the pairing panel against a simulated display without starting SSH."""
import base64
import io
import os
import threading
import unittest
from unittest.mock import Mock, patch


@unittest.skipUnless(os.getenv("OPENSKY_XVFB") == "1", "isolated Xvfb only")
class PairingPanel(unittest.TestCase):
    def test_refresh_keeps_choice_and_next_pair_defaults_to_review(self):
        from PIL import Image
        import telegram_panel
        import preferences
        import private_launch
        from test_telegram import FakeSession

        room = FakeSession()
        room.profile = dict(private_launch.DEFAULT, viewer=True)
        room.lock = threading.RLock()
        png = io.BytesIO()
        Image.new("RGB", private_launch.SIZE, "white").save(png, "PNG")
        frame = base64.b64encode(png.getvalue()).decode()
        inputs = []

        def exchange(cmd):
            if cmd["op"] == "capture":
                return {"image": frame}
            inputs.append(cmd["op"])
            return {"ok": True}

        room.exchange = exchange
        app = telegram_panel.App()
        app.set_application_id("io.github.DRawson5570.OpenSkyWayland.TestHermes")
        app.register()
        app.activate()
        panel = app.panel
        self.addCleanup(panel.close)
        panel.configure()
        self.assertTrue(panel.dialog.profile()["viewer"])
        self.assertFalse(panel.dialog.viewer.get_sensitive())
        panel.dialog.close()
        self.addCleanup(setattr, panel, "session", None)
        review = Mock()
        panel.session = room
        panel.link = link = telegram_panel.Connection(room, panel.update, review)
        panel.sync()

        def request(*args):
            return link.handle(dict(owner="a" * 64, suffix="1234", command=list(args)))

        with patch.object(preferences, "resolve", return_value=preferences.defaults(True)):
            request("start")
            self.assertEqual(panel.approve.get_label(), "Allow session · Review")
            panel.mode.set_selected(telegram_panel.MODES.index("Auto"))
            panel.update(link)
            self.assertEqual(panel.approve.get_label(), "Allow session · Auto")
            self.assertTrue(request("status")["pending"])
            panel.approve.emit("clicked")
            self.assertEqual(request("status")["mode"], "Auto")
            self.assertEqual(panel.state.get_text(), "Telegram connected · Auto  ·  Local")
            self.assertIn("detail", request("look", "small"))
            self.assertEqual(request("detail", "0", "0", "100", "100")["width"], 150)
            with self.assertRaises(ValueError):
                request("click", "50", "60")
            request("look")
            request("click", "50", "60")
            request("look")
            request("type", "test")
            review.assert_not_called()
            self.assertEqual(inputs, ["click", "type"])
            request("finish")
            request("start")
            self.assertEqual(panel.approve.get_label(), "Allow session · Review")
            panel.approve.emit("clicked")
            self.assertEqual(request("status")["mode"], "Review")
            request("look")
            request("click", "50", "60")
            review.assert_called_once()
            request("finish")
