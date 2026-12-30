"""Tests use disposable state, a simulated portal and synthetic monitor geometry."""

import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock

from desktop import CAST, REMOTE, Desktop
from memory import Access
from monitors import select_streams

LAYOUT = [(1920, 0), (0, 0)]
STREAMS = [(7, {"position": (1920, 0)}), (8, {"position": (0, 0)})]


class Permissions(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.access = Access(self.path)
        self.d = Desktop.__new__(Desktop)
        self.d.stop = threading.Event()
        self.d.subscribe = Mock()
        self.d.request = Mock()

    def grant(self, view, value):
        answers = [{"session_handle": "/session"}] + ([{}] if view else [{}, {}])
        self.d.request.reset_mock()
        self.d.request.side_effect = answers + [dict(devices=3, streams=STREAMS, restore_token=value)]
        self.d.authorize(view, "parent", self.access)
        return self.d.request.call_args_list

    def test_restore_is_separate_and_rotates(self):
        self.assertFalse(self.access.enabled)
        self.access.enable(True)
        calls = self.grant(False, "first")
        self.assertEqual(calls[1].args[:2], (REMOTE, "SelectDevices"))
        self.assertEqual(calls[1].kwargs["persist_mode"].unpack(), 2)
        self.assertNotIn("persist_mode", calls[2].kwargs)
        view = self.grant(True, "drawing")
        self.assertEqual(view[1].args[:2], (CAST, "SelectSources"))
        self.assertNotIn("restore_token", view[1].kwargs)
        self.access = Access(self.path)
        self.assertEqual(self.access.file.stat().st_mode & 0o777, 0o600)
        calls = self.grant(False, "second")
        self.assertEqual(calls[1].kwargs["restore_token"].unpack(), "first")
        self.assertEqual(Access(self.path).data, {"enabled": True, "control": "second", "view": "drawing"})
        self.access.enable(False)
        once = self.grant(True, "ignored")
        self.assertNotIn("persist_mode", once[1].kwargs)
        self.assertEqual(Access(self.path).data, {"enabled": False})

    def test_no_stale_token(self):
        self.access.enable(True)
        self.grant(False, "old")
        self.grant(False, None)
        self.assertNotIn("control", Access(self.path).data)

    def test_screen_selection(self):
        self.assertEqual(select_streams(STREAMS, LAYOUT, "Right"), [STREAMS[0]])
        self.assertEqual(select_streams(STREAMS, LAYOUT, "Left"), [STREAMS[1]])
        self.assertEqual(select_streams(STREAMS, LAYOUT, "Both"), STREAMS[::-1])
        with self.assertRaises(ValueError):
            select_streams(STREAMS[:1], LAYOUT, "Left")
        with self.assertRaises(ValueError):
            select_streams(STREAMS[:1], LAYOUT, "Both")

    def test_single_screen_requires_click(self):
        self.d.requires_focus = True
        self.d.press = Mock()
        with self.assertRaises(ValueError):
            self.d.perform(dict(op="type", text="Text"), (100, 100))
        self.d.press.assert_not_called()
