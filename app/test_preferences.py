"""Fresh user profiles and synthetic displays only."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import json
import actions
import bridge
import preferences as prefs
from test_followup import StaticDisplay


class Preferences(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "test" / "preferences.json"
        mock = patch.object(prefs, "PATH", self.path)
        mock.start()
        self.addCleanup(mock.stop)

    def test_no_timers(self):
        for private in (True, False):
            o = prefs.resolve("test", private)
            self.assertEqual((o.duration, o.idle, o.lifetime, o.expiry), (0, 0, 0, 0))
            self.assertEqual(o.fresh, not private)
            d = StaticDisplay()
            prefs.apply(d, o)
            self.assertIsNone(d.deadline)
            self.assertFalse(o.expired(-1000000))

    def test_inherit_override_and_snapshot(self):
        data = {
            "*": {"shared": {"delay": 100, "grid": True, "duration": 15}},
            "a": {"shared": {"duration": 0}},
        }
        prefs.save(data)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        saved = prefs.resolve("a", False)
        self.assertEqual(saved.duration, 0)
        self.assertTrue(saved.grid)
        self.assertEqual(saved.delay, 100)
        self.assertEqual(prefs.resolve("b", False).duration, 15)
        self.assertFalse(prefs.resolve("a", True).grid)
        prefs.save({})
        self.assertTrue(saved.grid)
        self.assertFalse(prefs.resolve("a", False).grid)

    def test_invalid_preferences(self):
        self.path.parent.mkdir()
        for row in ({"fresh": 1}, {"delay": False}, {"idle": -1}, {"extra": 1}):
            self.path.write_text(json.dumps({"*": {"private": row}}))
            with self.assertRaises(ValueError):
                prefs.load()

    def test_fresh_and_delay(self):
        d = StaticDisplay()
        pauses = []
        d.pause = pauses.append
        prefs.apply(d, prefs.Options(fresh=True, delay=250))
        c = actions.Controller(d, "Auto", None, lambda _: None)
        self.assertTrue(bridge.dispatch(c, ["status"])["fresh_look_after_input"])
        c.observe()
        c.act({"op": "key", "keys": "Tab"})
        with self.assertRaises(ValueError):
            c.act({"op": "key", "keys": "Tab"})
        self.assertEqual(pauses, [0.25])

    def test_grid_and_one_shot_clean(self):
        d = StaticDisplay()
        prefs.apply(d, prefs.Options(quality="small", grid=True))
        c = actions.Controller(d, "Observe", None, lambda _: None)
        self.assertIn("grid", bridge.dispatch(c, ["look"]))
        self.assertTrue(d.compact)
        self.assertNotIn("grid", bridge.dispatch(c, ["look", "high", "clean"]))
        self.assertFalse(d.compact)
        self.assertIn("grid", bridge.dispatch(c, ["look"]))
        self.assertTrue(d.compact)

    def test_shared_reuse_and_explicit_timeout(self):
        d = StaticDisplay()
        d.private = False
        with patch.object(prefs.time, "monotonic", return_value=50):
            prefs.apply(d, prefs.Options(fresh=False, duration=1))
        c = actions.Controller(d, "Auto", None, lambda _: None)
        c.observe()
        c.when -= 86400
        for _ in range(2):
            c.act({"op": "key", "keys": "Tab"})
        self.assertEqual(len(d.inputs), 2)
        with patch.object(prefs.time, "monotonic", return_value=111):
            with self.assertRaises(RuntimeError):
                prefs.check(d)
