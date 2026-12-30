"""Client for a one-task OpenSky Wayland pairing. Only Python's standard library is needed."""

import json
import os
import socket
import sys
from pathlib import Path


def directory():
    return Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "opensky-wayland"


def send(args):
    if args[:1] == ["type"] and args[1:] == ["-"]:
        args = ["type", sys.stdin.read(2001)]
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as channel:
        channel.settimeout(230)
        channel.connect(str(directory() / "agent.sock"))
        channel.sendall(json.dumps(args).encode() + b"\n")
        return json.loads(channel.makefile("rb").readline(65536))


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] == "--help":
        sys.exit(
            "Choose Agent in OpenSky Wayland, then run opensky-wayland-agent start [PID]. See skills/opensky-wayland/SKILL.md."
        )
    try:
        reply = send(sys.argv[1:])
    except (ValueError, OSError):
        sys.exit("No response. Check the OpenSky Wayland window before retrying.")
    print(json.dumps(reply, ensure_ascii=False))
    sys.exit(int("error" in reply))
