"""Owner-only local Hermes socket bridged to one desktop-initiated local or SSH stream."""

import fcntl
import os
from pathlib import Path
import select
import socket
import struct
import subprocess
import sys


def gateway_pid():
    return int(
        subprocess.check_output(
            [
                "/usr/bin/systemctl",
                "--user",
                "show",
                "-p",
                "MainPID",
                "--value",
                "hermes-gateway.service",
            ],
            timeout=5,
        )
    )


def allowed(conn, pid):
    sender, uid, _ = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    return uid == os.getuid() and sender == pid and pid > 1


def serve(root, pid, death):
    os.umask(0o077)
    root.mkdir(mode=0o700, exist_ok=True)
    if root.resolve() != root or root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077:
        raise PermissionError("Invalid runtime directory")
    endpoint = root / "desktop.sock"
    with (root / "lock").open("a") as lock, socket.socket(socket.AF_UNIX) as server:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if endpoint.is_socket():
            endpoint.unlink()
        server.bind(str(endpoint))
        try:
            server.listen(2)
            print('{"ready":true}', flush=True)
            while True:
                ready = select.select([server, sys.stdin, death], [], [], 2)[0]
                if sys.stdin in ready or death in ready:
                    return
                if server not in ready:
                    continue
                with server.accept()[0] as client:
                    client.settimeout(5)
                    if not allowed(client, pid):
                        continue
                    with client.makefile("rb") as incoming:
                        line = incoming.readline(32769)
                    if len(line) > 32768 or not line.endswith(b"\n"):
                        continue
                    sys.stdout.buffer.write(line)
                    sys.stdout.buffer.flush()
                    if not select.select([sys.stdin], [], [], 140)[0]:
                        return
                    response = sys.stdin.buffer.readline(12 << 20)
                    if not response.endswith(b"\n"):
                        return
                    client.sendall(response)
        finally:
            endpoint.unlink(missing_ok=True)


if __name__ == "__main__":
    pid = gateway_pid()
    if pid <= 1:
        sys.exit("Hermes gateway is not active.")
    # A restart invalidates the connection, even if a PID is later reused.
    death = os.pidfd_open(pid)
    if pid != gateway_pid():
        sys.exit("Hermes gateway changed.")
    serve(Path("/run/user") / str(os.getuid()) / "opensky-hermes", pid, death)
