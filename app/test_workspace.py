"""Private desktops tested only with disposable files and display servers."""

import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
import private_launch as config
import workspace


class Profiles(unittest.TestCase):
    def test_validation(self):
        self.assertFalse(config.DEFAULT["network"])
        for args in [
            dict(terminal=True),
            dict(mode="single"),
            dict(files="home"),
            dict(network="yes"),
            dict(files="folders", folders=["/"]),
            dict(files="folders", folders=["/etc"]),
            dict(apps=["unknown"]),
            dict(apps=[]),
        ]:
            with self.assertRaises(ValueError):
                config.validate(dict(config.DEFAULT, **args))

    def test_supervision(self):
        session = workspace.Session.__new__(workspace.Session)
        session.profile = dict(config.DEFAULT, viewer=True)
        session.epoch = 0
        session.last_frame = 0
        session.closed = False
        session.bound = threading.Lock()
        session.lock = threading.RLock()
        session.network = False
        session.workspace = "/home/crew/Files"
        session.exchange = lambda cmd: "OK"
        d = workspace.Display(session, threading.Event())
        self.assertFalse(session.watching())
        session.visible(True)
        d.seen = session.epoch
        self.assertEqual(d.submit({}), "OK")
        session.visible(False)
        with self.assertRaises(ValueError):
            d.submit({})
        session.visible(True)
        with self.assertRaises(ValueError):
            d.submit({})
        d.seen = session.epoch
        session.last_frame = time.monotonic() - 3
        with self.assertRaises(ValueError):
            d.submit({})
        d.close()

    @unittest.skipUnless(
        os.getenv("OPENSKY_GUEST_TEST") == "1", "optional installed desktop dependencies"
    )
    def test_exec_filter(self):
        code = """import private_exec as pe, subprocess
pe.restrict(pe.executables('Notes')+['/usr/bin/true'])
subprocess.run(['/usr/bin/true'],check=True)
try: subprocess.run(['/usr/bin/false'])
except PermissionError: pass
else: raise AssertionError('unexpected execution')"""
        subprocess.run([sys.executable, "-B", "-c", code], cwd=Path(__file__).parent, check=True)

    @unittest.skipUnless(
        os.getenv("OPENSKY_GUEST_TEST") == "1", "optional installed desktop dependencies"
    )
    def test_live(self):
        with tempfile.TemporaryDirectory() as folder:
            session = workspace.Session(
                config.NAMES[0],
                dict(config.DEFAULT, apps=["Notes"], mode="single"),
                root=Path(folder),
            )
            try:
                with self.assertRaises(ValueError):
                    session.exchange(dict(op="app", name="Terminal"))
                with self.assertRaises(ValueError):
                    session.exchange(dict(op="app", name="Calculator"))
                self.assertTrue(session.frame().startswith(b"\xff\xd8"))
                d = workspace.Display(session, threading.Event())
                self.assertEqual(d.capture().size, config.SIZE)
                d.close()
            finally:
                session.close()
            self.assertFalse(session.frame())

    @unittest.skipUnless(
        os.getenv("OPENSKY_GUEST_TEST") == "1", "optional installed desktop dependencies"
    )
    def test_full_toolbar_visible_at_ready(self):
        import io
        from PIL import Image

        with tempfile.TemporaryDirectory() as folder:
            session = workspace.Session(
                config.NAMES[0], dict(config.FULL, files="private", network=False), root=Path(folder)
            )
            try:
                with Image.open(io.BytesIO(session.frame())) as frame:
                    # A blank X root window is a valid JPEG of the correct size.
                    for box in [(8, 4, 220, 50), (400, 300, 1040, 510)]:
                        low, high = frame.crop(box).convert("L").getextrema()
                        self.assertGreater(high - low, 32)
            finally:
                session.close()
