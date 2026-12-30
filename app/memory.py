"""Owner-only state for GNOME-issued single-use restore tokens."""

import json
import os
import stat
import tempfile
from pathlib import Path


class Access:
    def __init__(self, folder=None):
        self.folder = folder or Path.home() / ".local/state/opensky-wayland"
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = self.folder.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise PermissionError("OpenSky Wayland requires an owner-only state directory.")
        self.file = self.folder / "access.json"
        self.data = {}
        if self.file.exists():
            self.data = json.loads(self.file.read_text())

    @property
    def enabled(self):
        return self.data.get("enabled", False)

    def save(self):
        with tempfile.NamedTemporaryFile(mode="w", dir=self.folder, delete=False) as f:
            json.dump(self.data, f)
        os.replace(f.name, self.file)

    def enable(self, enabled):
        self.data = {"enabled": bool(enabled)}
        self.save()

    def take(self, key):
        token = self.data.pop(key, None)
        if token:
            self.save()
        return token

    def store(self, key, token):
        if self.enabled and token:
            self.data[key] = token
            self.save()
