"""Isolated controller test. No portal connection or model request."""
import os
import unittest
from unittest.mock import Mock, patch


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
            room = Mock(closed=False, generation="display1")
            with patch.object(ui, "Viewer") as create:
                panel.room_ready(room)
                self.assertTrue(panel.watch.get_visible())
                self.assertEqual(panel.watch.get_label(), "Open viewer")
                self.assertEqual(panel.live_watch.get_label(), "Open viewer")
                panel.watch.emit("clicked")
                panel.live_watch.emit("clicked")
                create.assert_called_once()
                self.assertEqual(create.return_value.present.call_count, 3)
                self.assertEqual(create.call_args.args[:2], ("OpenSky", "display1"))
                create.call_args.args[2](create.return_value)
                self.assertIsNone(panel.viewer)
                room.close.assert_not_called()
                panel.watch.emit("clicked")
                self.assertEqual(create.call_count, 2)
                panel.close_room()
            panel.close_button.emit("clicked")
            self.assertTrue(panel.closing)
            self.assertFalse(panel.get_visible())
