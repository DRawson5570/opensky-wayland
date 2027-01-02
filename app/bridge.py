"""One supervised pairing per local profile. No network listeners or saved grants."""

import base64
import contextlib
import fcntl
import io
import json
import re
import os
import socket
import stat
import struct
import tempfile
import time
import preferences
import pixel_grid
import targeting
from dataclasses import dataclass
from pathlib import Path

import ink
import models
from agent import directory

COMMANDS = {
    "click": "x y",
    "right": "x y",
    "double": "x y",
    "move": "x y",
    "drag": "x y to_x to_y",
    "scroll": "x y steps",
    "key": "keys",
    "type": "text",
}


@dataclass(frozen=True)
class Peer:
    pid: int
    birth: str
    program: str

    def __str__(self):
        return f"{self.program}  ·  PID {self.pid}"


def lineage(conn):
    pid, uid, _ = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    if uid != os.getuid():
        return
    for depth in range(40):
        if pid <= 1:
            return
        root = Path("/proc") / str(pid)
        try:
            if root.stat().st_uid != uid:
                return
            fields = (root / "stat").read_text().rsplit(")", 1)[1].split()
            if depth:
                name = (root / "exe").resolve(strict=True).name
                yield Peer(pid, fields[19], "".join(c for c in name if c.isprintable())[:64])
            pid = int(fields[1])
        except (OSError, ValueError, IndexError):
            return


def identify(conn, args):
    if args == ["start"]:
        selected = next(lineage(conn), None)
    elif len(args) == 2 and args[0] == "start" and args[1].isdigit():
        selected = next((p for p in lineage(conn) if p.pid == int(args[1])), None)
    else:
        raise ValueError("Run opensky-wayland-agent start [PID].")
    if not selected:
        raise ValueError("Choose the persistent agent process that launched this command.")
    return selected


def ocr(image, stop):
    file = io.BytesIO()
    image.save(file, "PNG")
    data = models.run(
        ["/usr/bin/tesseract", "stdin", "stdout", "--psm", "11", "tsv"], file.getvalue(), 20, stop
    )
    words = []
    for line in data.decode().splitlines()[1:]:
        row = line.split("\t", 11)
        if len(row) == 12 and row[-1].strip():
            x, y, w, h = map(int, row[6:10])
            words.append(f"{x + w // 2},{y + h // 2} {row[-1]}")
    return "\n".join(words)[:6000]


def input_reply(c, action, *, detail=False):
    result = c.act(action, detail=detail)
    reply = {"result": result, **c.feedback}
    # The CLI exits nonzero on "error", so a refused input stops a shell && chain.
    if result != "Applied":
        reply["error"] = result
    if detail and result == "Applied":
        reply["detail_active"] = False
        if c.frame is not None:
            reply["coordinates"] = "Original full view"
    if c.frame is None:
        reply["fresh_look_required"] = True
    return reply


def zoom_reply(c, zoom, grid=False):
    image = zoom.image
    result = dict(width=image.width, height=image.height, detail=list(zoom.rect),
                  quality="detail", automatic=zoom.automatic, fresh_look_required=c.zoom is None)
    if c.zoom:
        result["input"] = "Use detail click X Y, detail right X Y or detail double X Y in this image. A new look cancels zoom."
    if grid:
        image = pixel_grid.overlay(image)
        result["grid"] = {"units": "pixels", "step": 50, "labels": 100, "origin": [0, 0]}
    result["png"] = models.picture(image)
    return result


def dispatch(c, request):
    if not isinstance(request, list) or not request or not all(isinstance(s, str) for s in request):
        raise ValueError("Expected one command.")
    op, *args = request
    if op == "status" and not args:
        return {
            "mode": c.mode,
            "actions": c.count,
            "observed": c.frame is not None,
            "fresh_look_after_input": c.options.fresh,
            "interactive_detail": c.mode in ("Auto", "Review"),
            "detail_active": c.zoom is not None,
            "default_grid": c.options.grid,
            "monitor": c.desktop.scope,
            **({"desktop":"Private","network":c.desktop.network,"workspace":c.desktop.workspace}
               if getattr(c.desktop,"private",False) else {}),
            "marks": list(c.layer.marks) if c.layer else [],
        }
    if op in ink.OPS:
        return {"result": c.act(ink.parse(op, args))}
    if op == "detail":
        if len(args) == 3 and args[0] in targeting.CLICKS and all(re.fullmatch("[0-9]{1,5}", v) for v in args[1:]):
            action = dict(op=args[0], x=int(args[1]), y=int(args[2]))
            return input_reply(c, action, detail=True)
        if len(args) != 4 or not all(re.fullmatch("[0-9]{1,5}", v) for v in args):
            raise ValueError("Expected detail X Y WIDTH HEIGHT in preview pixels or detail click X Y.")
        return zoom_reply(c, targeting.closeup(c, tuple(map(int, args))))
    grid = False
    if op == "look":
        grid = c.options.grid
        if args[-1:] in (["grid"], ["clean"]):
            grid = args.pop() == "grid"
    if (op == "look" and len(args) <= 1) or (op == "read" and not args):
        image = c.observe(args[0] if args else None)
        if op == "read" or args == ["high"]:
            c.miss = None
        elif zoom := targeting.adaptive(c):
            return zoom_reply(c, zoom, grid)
        result = dict(width=image.width, height=image.height)
        if op == "look":
            result["quality"] = "small" if c.desktop.compact else "high"
            if c.desktop.compact:
                result["detail"] = "Use detail X Y WIDTH HEIGHT on one monitor. Follow the returned input instructions."
            if grid:
                result["grid"] = {"units": "pixels", "step": 50, "labels": 100}
            result["png"] = models.picture(pixel_grid.overlay(image) if grid else image)
        else:
            result["words"] = ocr(image, c.desktop.stop)
        return result
    if op == "finish" and not args:
        return {"finished": True}
    if op not in COMMANDS or len(args) != len(COMMANDS[op].split()):
        raise ValueError("Unknown command or wrong number of arguments.")
    if op not in ("type", "key"):
        args = [int(v) for v in args]
    action = dict(zip(COMMANDS[op].split(), args), op=op)
    return input_reply(c, action)


@contextlib.contextmanager
def listener(root):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = root.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise PermissionError("A private runtime directory is required.")
    path = root / "agent.sock"
    with (root / "lock").open("a") as lock, socket.socket(socket.AF_UNIX) as server:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("This agent profile is already in use. Choose another profile or end its pairing.") from None
        path.unlink(missing_ok=True)
        server.bind(str(path))
        try:
            server.listen(3)
            server.settimeout(0.25)
            yield server
        finally:
            path.unlink(missing_ok=True)


def peer_alive(peer):
    """An idle private pairing ends when its original process exits."""
    try:
        root = Path("/proc") / str(peer.pid)
        fields = (root / "stat").read_text().rsplit(")", 1)[1].split()
        return (root.stat().st_uid == os.getuid() and fields[0] not in ("Z", "X")
                and fields[19] == peer.birth and (root / "exe").exists())
    except (OSError, IndexError):
        return False


def serve(c, pair, ready, *, name=None):
    """Pair before starting the portal. Each subsequent command rechecks the caller."""
    peer = None
    deadline = time.monotonic() + 120
    root = directory(name)
    with listener(root) as server, tempfile.TemporaryDirectory(dir=root) as workspace:
        image = Path(workspace) / "view.png"
        ready()
        while deadline is None or time.monotonic() < deadline:
            c.desktop.check()
            if deadline is None and not peer_alive(peer):
                return "Agent disconnected."
            try:
                conn, _ = server.accept()
            except TimeoutError:
                continue
            with conn:
                conn.settimeout(3)
                try:
                    raw = conn.makefile("rb").readline(32000)
                    if not raw.endswith(b"\n"):
                        raise ValueError("Invalid command length.")
                    args = json.loads(raw)
                    if not isinstance(args, list) or not all(isinstance(x, str) for x in args):
                        raise ValueError("Invalid request.")
                    if peer is None:
                        candidate = identify(conn, args)
                        try:
                            pair(candidate)
                        except ValueError:
                            raise RuntimeError("Pairing failed.") from None
                        if candidate not in lineage(conn):
                            raise RuntimeError("The agent exited while connecting.")
                        peer = candidate
                        reply = dispatch(c, ["status"])
                    elif peer not in lineage(conn):
                        raise ValueError("Another process owns this pairing.")
                    else:
                        reply = dispatch(c, args)
                    c.desktop.check()
                    if name is not None and args[:1] in (["status"], ["start"]):
                        reply["agent"] = name
                    if "png" in reply:
                        with tempfile.NamedTemporaryFile(dir=workspace, delete=False) as tmp:
                            tmp.write(base64.b64decode(reply.pop("png"), validate=True))
                        os.replace(tmp.name, image)
                        reply["image"] = str(image)
                    deadline = time.monotonic() + 60 * c.options.idle if c.options.idle else None
                except (ValueError, RecursionError):
                    reply = {
                        "error": "Action rejected. Check mode, pairing, arguments and screen state."
                    }
                conn.sendall(json.dumps(reply, ensure_ascii=False).encode() + b"\n")
                if reply.get("finished"):
                    return "Agent disconnected."
    raise RuntimeError("Agent pairing expired.")
