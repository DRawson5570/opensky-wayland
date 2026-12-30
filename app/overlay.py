"""Click-through XWayland surfaces. Runs separately so GTK can stay on Wayland."""

import base64
import json
import os
import socket
import sys

from PyQt6.QtCore import QRect, QSocketNotifier, Qt
from PyQt6.QtGui import QPainter, QPixmap
from PyQt6.QtWidgets import QApplication, QWidget


class Surface(QWidget):
    def __init__(self, rect):
        flag = Qt.WindowType
        super().__init__(
            None,
            flag.Tool
            | flag.FramelessWindowHint
            | flag.WindowStaysOnTopHint
            | flag.WindowTransparentForInput
            | flag.WindowDoesNotAcceptFocus
            | flag.X11BypassWindowManagerHint,
        )
        for attr in (
            "WA_TranslucentBackground",
            "WA_TransparentForMouseEvents",
            "WA_ShowWithoutActivating",
        ):
            self.setAttribute(getattr(Qt.WidgetAttribute, attr))
        self.setWindowTitle("OpenSky Wayland Ink")
        self.setGeometry(rect)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        painter.drawPixmap(self.rect(), self.image)
        painter.end()


def serve(channel):
    os.environ["QT_QPA_PLATFORMTHEME"] = "generic"
    os.environ["QT_STYLE_OVERRIDE"] = "Fusion"
    app = QApplication(["opensky-ink", "-platform", "xcb"])
    app.setQuitOnLastWindowClosed(False)
    windows = {}
    reader = channel.makefile("rb")
    notifier = QSocketNotifier(channel.fileno(), QSocketNotifier.Type.Read)

    def redraw():
        header = reader.read(4)
        if not header:
            app.quit()
            return
        try:
            tiles = json.loads(reader.read(int.from_bytes(header, "big")))
            active = set()
            for x, y, w, h, encoded in tiles:
                rect = QRect(x, y, w, h)
                if not any(s.geometry() == rect for s in app.screens()):
                    raise ValueError("Monitor not found")
                key = (x, y, w, h)
                if key not in windows:
                    windows[key] = Surface(rect)
                win = windows[key]
                pixmap = QPixmap()
                if not pixmap.loadFromData(base64.b64decode(encoded), "PNG"):
                    raise ValueError("Bad drawing")
                win.image = pixmap
                win.show()
                win.raise_()
                win.repaint()
                active.add(key)
            for key in windows.keys() - active:
                windows.pop(key).close()
            channel.sendall(b"+")
        except Exception:
            app.quit()

    notifier.activated.connect(redraw)
    app.exec()


if __name__ == "__main__":
    with socket.socket(fileno=int(sys.argv[1])) as sock:
        serve(sock)
