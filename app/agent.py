"""Client for a one-task OpenSky Wayland pairing. Only Python's standard library is needed."""

import hashlib
import json
import os
import socket
import sys
import unicodedata
from pathlib import Path


def normalize(name):
    name = unicodedata.normalize("NFC", name.strip())
    if not name or len(name) > 40 or not name.isprintable():
        raise ValueError("Enter an agent name of 1 to 40 printable characters.")
    return name


def profile_key(name):
    if name is None:
        return "Agent"
    return "Agent" + hashlib.sha256(normalize(name).encode()).hexdigest()[:24]


def directory(name=None):
    root = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
    return root / ("opensky-wayland" if name is None else "opensky-" + profile_key(name))


def send(args, name=None):
    if args[:1] == ["type"] and args[1:] == ["-"]:
        args = ["type", sys.stdin.read(2001)]
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as channel:
        channel.settimeout(230)
        channel.connect(str(directory(name) / "agent.sock"))
        channel.sendall(json.dumps(args).encode() + b"\n")
        return json.loads(channel.makefile("rb").readline(65536))


if __name__ == "__main__":
    args = sys.argv[1:]
    name = None
    if args[:1] == ["--agent"]:
        if len(args) < 3:
            sys.exit("Use opensky-wayland-agent --agent NAME COMMAND [arguments].")
        try:
            name = normalize(args[1])
        except ValueError as exc:
            sys.exit(str(exc))
        args = args[2:]
    if not args or args == ["--help"]:
        print("Choose Local agent, then run opensky-wayland-agent [--agent NAME] start [PID]. "
              "Use the same --agent NAME on every command, including status and finish.")
        sys.exit(0 if args else 1)
    try:
        reply = send(args, name)
    except (ValueError, OSError):
        sys.exit("No response. Check the OpenSky Wayland window before retrying.")
    print(json.dumps(reply, ensure_ascii=False))
    sys.exit(int("error" in reply))
