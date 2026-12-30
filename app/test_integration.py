"""Synthetic model endpoint and process-bound agent pairing. No real screen or API key."""

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import actions
import agent
import bridge
import models
import preferences
from fixture import Canvas


class Endpoints(unittest.TestCase):
    def test_endpoint_validation(self):
        for url in [
            "http://example.invalid/v1",
            "ftp://127.0.0.1",
            "https://@example.invalid",
            "https://example.invalid/v1?value=1",
            "http://127.0.0.1:99999",
        ]:
            with self.subTest(url), self.assertRaises(ValueError):
                models.Route("Example", url, "vision")
        with self.assertRaises(ValueError):
            models.Route("Example", "https://example.invalid", "vision", key_env="HOME")
        example = Path(__file__).with_name("models.example.json")
        self.assertEqual(models.routes(example)[0].model, "local-vision")

    def setUp(self):
        self.calls = []
        calls = self.calls

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                calls.append((self.path, data))
                if data["model"] == "redirect":
                    self.send_response(307)
                    self.send_header("Location", "/elsewhere")
                    self.end_headers()
                    return
                action = (
                    dict(op="click", x=570, y=290)
                    if len(calls) == 1
                    else dict(op="done", message="Saved")
                )
                result = {"choices": [{"message": {"content": json.dumps(action)}}]}
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(result).encode())

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def test_http_task(self):
        desktop = Canvas()
        route = models.Route("Example", self.url, "fixture")
        controller = actions.Controller(desktop, "Auto", None, lambda _: None)
        self.assertEqual(actions.automate(controller, route, "Save"), "Saved")
        self.assertEqual(len(desktop.applied), 1)
        self.assertEqual(len(self.calls), 2)
        for path, data in self.calls:
            self.assertEqual(path, "/v1/chat/completions")
            image = data["messages"][1]["content"][1]["image_url"]["url"]
            self.assertTrue(image.startswith("data:image/png;base64,"))

    def test_no_redirect(self):
        route = models.Route("Example", self.url, "redirect")
        with self.assertRaisesRegex(RuntimeError, "307"):
            models.ask(route, "test", "test", Canvas().capture(), threading.Event())
        self.assertEqual(len(self.calls), 1)

    def test_cancel_before_send(self):
        desktop = Canvas()
        desktop.stop.set()
        with self.assertRaises(InterruptedError):
            models.ask(
                models.Route("Example", self.url, "fixture"),
                "test",
                "test",
                desktop.capture(),
                desktop.stop,
            )
        self.assertFalse(self.calls)


class LocalPairing(unittest.TestCase):
    def test_private_idle_and_peer_exit(self):
        from unittest.mock import Mock
        c = Mock(mode="Observe", frame=None, count=0, layer=None)
        c.options = preferences.defaults(True)
        c.desktop = Mock(private=True, scope="Private", network=False, workspace="/home/crew/Files")
        peer = bridge.Peer(os.getpid(), "fixture", "test")
        clock = Mock()
        clock.monotonic.return_value = 0
        conn = Mock()
        conn.__enter__ = lambda self: self
        conn.__exit__ = lambda *args: False
        conn.makefile.return_value.readline.side_effect = [b'["start"]\n', b'["status"]\n']
        def accept():
            clock.monotonic.return_value += 86400
            return conn, None
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, {"XDG_RUNTIME_DIR":root}), \
             patch.object(bridge,"directory",return_value=Path(root)), \
             patch.object(bridge, "time", clock), patch.object(bridge, "listener") as listener, \
             patch.object(bridge, "identify", return_value=peer), patch.object(bridge,"lineage",return_value=[peer]), \
             patch.object(bridge, "peer_alive", side_effect=[True,False]):
            listener.return_value.__enter__.return_value.accept.side_effect = accept
            self.assertEqual(bridge.serve(c, Mock(), Mock()), "Agent disconnected.")
            self.assertEqual(conn.sendall.call_count, 2)

    def test_one_task(self):
        desktop = Canvas()
        ready = threading.Event()
        peers = []
        result = []
        c = actions.Controller(desktop, "Auto", None, lambda _: None)

        def worker():
            result.append(bridge.serve(c, peers.append, ready.set))

        def call(*args):
            p = subprocess.run(
                [sys.executable, agent.__file__, *args],
                check=False,
                capture_output=True,
                text=True,
                timeout=5,
            )
            return json.loads(p.stdout)

        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, {"XDG_RUNTIME_DIR": root}):
            thread = threading.Thread(target=worker, daemon=True)
            thread.start()
            try:
                self.assertTrue(ready.wait(3))
                self.assertIn("error", call("look"))
                self.assertFalse(peers)
                self.assertFalse(call("start")["observed"])
                self.assertEqual(peers[0].pid, os.getpid())
                with patch.object(bridge, "lineage", return_value=iter([])):
                    self.assertIn("error", call("look"))
                path = Path(call("look")["image"])
                self.assertTrue(path.is_file())
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                self.assertEqual(call("click", "570", "290")["result"], "Applied")
                self.assertIn("error", call("click", "570", "290"))
                self.assertTrue(call("finish")["finished"])
                thread.join(3)
                self.assertFalse(path.exists())
                self.assertFalse((agent.directory() / "agent.sock").exists())
                self.assertEqual(result, ["Agent disconnected."])
            finally:
                desktop.stop.set()
                thread.join(3)
