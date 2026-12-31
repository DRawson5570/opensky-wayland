"""Isolated controller test. No portal connection or model request."""
import os
import unittest
from unittest.mock import patch


@unittest.skipUnless(os.getenv("OPENSKY_XVFB") == "1", "isolated display only")
class Controllers(unittest.TestCase):
    def test_extra_is_independent(self):
        import opensky as ui

        with patch.object(ui.models, "routes", return_value=[]), patch.object(ui, "Access") as access:
            app = ui.OpenSky(extra=True)
            self.assertTrue(app.get_flags() & ui.Gio.ApplicationFlags.NON_UNIQUE)
            self.assertTrue(app.register())
            app.activate()
            panel, = app.get_windows()
            self.addCleanup(panel.close)
            self.assertFalse(panel.remember.get_visible())
            self.assertIsNone(panel.cancel)
            self.assertIsNone(panel.room)
            access.assert_not_called()
            self.assertEqual(panel.close_button.get_label(), "Close")
            self.assertTrue(panel.close_button.get_visible())
            panel.close_button.emit("clicked")
            self.assertTrue(panel.closing)
            self.assertFalse(panel.get_visible())
