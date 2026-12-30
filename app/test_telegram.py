"""No external connections or model calls."""

import threading
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
import telegram_desktop as td
import preferences


class FakeSession:
    name = "Hermes"
    network = False
    profile = {"viewer": True}
    workspace = "/home/crew/Files"
    closed = False
    visible = True
    epoch = 1

    def __init__(self):
        self.bound = threading.Lock()

    def watching(self):
        return self.visible


class Pairing(unittest.TestCase):
    def test_gateway_selection(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "preferences.json"
            host = config.with_name("hermes-host")
            with patch.object(preferences, "PATH", config):
                label, cmd = td.relay_command()
                self.assertEqual(label, "Local")
                self.assertEqual(cmd[0], "/usr/bin/python3")
                host.write_text("my-gateway\n")
                label, cmd = td.relay_command()
                self.assertEqual(label, "my-gateway")
                self.assertEqual(cmd[-3:-1], ["--", label])
                for invalid in ("", "-bad", "bad host", "host\nother"):
                    host.write_text(invalid)
                    with self.assertRaises(ValueError):
                        td.relay_command()

    def setUp(self):
        self.room = FakeSession()
        self.link = td.Connection(self.room, lambda _: None, None)
        self.addCleanup(self.link.disconnect)
        prefs = patch.object(td.preferences, "resolve", return_value=preferences.defaults(True))
        prefs.start()
        self.addCleanup(prefs.stop)

    def call(self, action, owner="a"):
        return self.link.handle(dict(owner=owner * 64, suffix="1111", command=[action]))

    def test_approval_scoped_release(self):
        with self.assertRaises(ValueError):
            self.call("look")
        code = self.call("start")["code"]
        self.assertEqual(len(code), 6)
        self.link.decide("bad", "Review")
        self.assertTrue(self.call("status")["pending"])
        self.assertFalse(self.room.bound.locked())
        self.link.decide(code, "Observe")
        self.assertTrue(self.room.bound.locked())
        self.assertEqual(self.call("status")["desktop"], "Private")
        for cmd in ("start", "status", "look", "finish"):
            with self.assertRaises(ValueError):
                self.call(cmd, "b")
        self.assertTrue(self.call("finish")["finished"])
        self.assertFalse(self.room.bound.locked())
        with self.assertRaises(ValueError):
            self.call("status")
        self.assertTrue(self.call("start", "b")["pending"])

    def test_decline_expiry_and_disconnect(self):
        code = self.call("start")["code"]
        self.link.decide(code, None)
        with self.assertRaises(ValueError):
            self.call("look")
        code = self.call("start")["code"]
        self.link.last -= 121
        self.link.decide(code, "Auto")
        self.assertIsNone(self.link.ctrl)
        code = self.call("start")["code"]
        self.link.decide(code, "Review")
        self.link.disconnect()
        with self.assertRaises(InterruptedError):
            self.call("start")

    def test_requires_private_watched_session(self):
        self.room.profile = {"viewer": False}
        with self.assertRaises(ValueError):
            td.Connection(self.room, None, None)
        self.room.profile = {"viewer": True}
        self.room.name = "Somebody"
        with self.assertRaises(ValueError):
            td.Connection(self.room, None, None)

    def test_pause_denies_access(self):
        self.room.visible = False
        with self.assertRaises(ValueError):
            self.call("start")
        self.room.visible = True
        self.link.decide(self.call("start")["code"], "Review")
        self.room.visible = False
        self.assertFalse(self.call("status")["watching"])
        with self.assertRaises(ValueError):
            self.call("look")
        for op in ("monitor", "shell", "app", "launch", "settings"):
            with self.assertRaises(ValueError):
                self.call(op)
