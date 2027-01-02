"""Independent local agent slots, using temporary profiles and runtime files."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import actions
import agent
import bridge
from fixture import Canvas
import preferences
import private_launch
import workspace


class NamedAgents(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.dict(os.environ, XDG_RUNTIME_DIR=tmp.name))
        self.enterContext(patch.object(preferences, "PATH", self.root / "preferences.json"))

    def test_profiles_and_independent_settings(self):
        self.assertEqual(agent.profile_key(None), "Agent")
        self.assertEqual(agent.directory(), self.root / "opensky-wayland")
        for name in ("", "   ", "a\nb", "a"*41):
            with self.assertRaises(ValueError):
                agent.profile_key(name)
        names = ["Astra", "Evening Star", "../not/a/path"]
        for name in names:
            preferences.register_agent(name)
            self.assertEqual(agent.directory(name).parent, self.root)
            self.assertTrue(agent.profile_key(name).isalnum())
        self.assertCountEqual(preferences.agent_names(), names)
        a, b = map(agent.profile_key, names[:2])
        preferences.save_changes({}, {a: {"private": {"grid": True}}})
        preferences.save_changes({}, {b: {"private": {"duration": 15}}})
        self.assertTrue(preferences.resolve(a, True).grid)
        self.assertEqual(preferences.resolve(b, True).duration, 15)
        self.assertFalse(preferences.resolve(b, True).grid)
        self.assertEqual(preferences.resolve(a, True).duration, 0)

    def run_pair(self, name, desk):
        ready = threading.Event()
        ctrl = actions.Controller(desk, "Observe", None, lambda _: None)
        def serve():
            bridge.serve(ctrl, lambda _: None, ready.set, name=name)
        worker = threading.Thread(target=serve, daemon=True)
        worker.start()
        self.addCleanup(worker.join, 4)
        self.addCleanup(desk.stop.set)
        self.assertTrue(ready.wait(3))
        def call(*args):
            result = subprocess.check_output(
                [sys.executable, "-B", agent.__file__, "--agent", name, *args], timeout=6
            )
            return json.loads(result)
        self.assertEqual(call("start")["agent"], name)
        return call, worker

    def test_concurrent_cli_and_cleanup(self):
        a, first = self.run_pair("Evening Star", Canvas())
        b, second = self.run_pair("Astra", Canvas())
        with self.assertRaisesRegex(RuntimeError, "already in use"):
            with bridge.listener(agent.directory("Astra")):
                self.fail("Second listener was admitted")
        with self.assertRaises(OSError):
            agent.send(["status"], "Other")
        with self.assertRaises(OSError):
            agent.send(["status"])
        path = Path(a("look")["image"])
        self.assertFalse(b("status")["observed"])
        self.assertTrue(a("finish")["finished"])
        first.join(4)
        self.assertFalse(path.exists())
        self.assertEqual(b("status")["agent"], "Astra")
        self.assertTrue(b("finish")["finished"])
        second.join(4)
        self.assertFalse(second.is_alive())

    @unittest.skipUnless(os.getenv("OPENSKY_GUEST_TEST") == "1", "disposable guest screens")
    def test_simultaneous_private_desktops(self):
        rooms = []
        for name in ("Evening Star", "Astra"):
            root = self.root / agent.profile_key(name)
            room = workspace.Session("OpenSky", dict(private_launch.DEFAULT, apps=["Notes"], mode="single"), root=root)
            rooms.append(room)
            self.addCleanup(room.close)
        (rooms[0].directory / "Files" / "first").touch()
        self.assertFalse((rooms[1].directory / "Files" / "first").exists())
        pairs = []
        for name, room in zip(("Evening Star", "Astra"), rooms):
            desk = workspace.Display(room, threading.Event())
            self.addCleanup(desk.close)
            call, worker = self.run_pair(name, desk)
            pairs.append((call, worker))
        for call, worker in pairs:
            self.assertEqual(call("status")["desktop"], "Private")
            self.assertTrue(Path(call("look")["image"]).is_file())
            call("finish")
            worker.join(4)
            self.assertFalse(worker.is_alive())

    @unittest.skipUnless(os.getenv("OPENSKY_XVFB") == "1", "isolated display")
    def test_controller_selects_and_locks_profile(self):
        import opensky as ui
        with patch.object(ui.models, "routes", return_value=[]):
            app = ui.OpenSky(extra=True)
            app.set_application_id("io.github.OpenSky.TestNamedAgent")
            self.assertTrue(app.register())
            app.activate()
            panel, = app.get_windows()
            self.addCleanup(panel.close)
            panel.chat_tab.set_active(True)
            self.assertIsNone(panel.selected_agent())
            panel.reload_agents(preferences.register_agent("Evening Star"))
            with patch.object(ui.private_settings, "Settings") as settings:
                panel.configure()
                self.assertEqual(settings.call_args.args[-1], agent.profile_key("Evening Star"))
            with patch.object(ui, "Viewer"), patch.object(ui, "background") as work:
                from unittest.mock import Mock
                panel.room_ready(Mock(closed=False, generation="first"))
                self.assertFalse(panel.agent_row.get_sensitive())
                panel.start()
                self.assertEqual(work.call_args.args[-1], "Evening Star")
                panel.waiting("Evening Star")
                self.assertIn("--agent 'Evening Star' start", panel.hint.get_text())
                panel.finish("Finished")
