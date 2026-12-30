"""Per-app execution limits for the Linux amd64 guest, inherited by subprocesses."""

import ctypes as c
import os
from pathlib import Path
import sys

BROWSER = "/usr/lib/x86_64-linux-gnu/webkit2gtk-4.1"
OFFICE = "/usr/lib/libreoffice/program/oosplash"
COMMANDS = {
    "Notes": ["/usr/bin/gedit", "--standalone"],
    "Calculator": ["/usr/bin/gnome-calculator"],
    "PDF": ["/usr/bin/evince"],
    "Writer": [OFFICE, "--norestore", "--nologo", "--writer"],
    "Calc": [OFFICE, "--norestore", "--nologo", "--calc"],
    "Browser": [BROWSER + "/MiniBrowser", "--private", "about:blank"],
}


def restrict(paths):
    # LANDLOCK_ACCESS_FS_EXECUTE, LANDLOCK_RULE_PATH_BENEATH. Fail closed.
    if os.uname().machine != "x86_64":
        raise RuntimeError("Linux amd64 required")
    libc = c.CDLL(None, use_errno=True)

    def check(result):
        if result < 0:
            raise OSError(c.get_errno(), os.strerror(c.get_errno()))
        return result

    class Rule(c.Structure):
        _fields_ = [("access", c.c_uint64), ("parent", c.c_int32)]

    mask = c.c_uint64(1)
    rules = check(libc.syscall(444, c.byref(mask), c.sizeof(mask), 0))
    try:
        for path in paths:
            fd = os.open(path, os.O_PATH | os.O_CLOEXEC)
            try:
                check(libc.syscall(445, rules, 1, c.byref(Rule(1, fd)), 0))
            finally:
                os.close(fd)
        check(libc.prctl(38, 1, 0, 0, 0))
        check(libc.syscall(446, rules, 0))
    finally:
        os.close(rules)


def executables(name):
    files = [COMMANDS[name][0], "/usr/lib/x86_64-linux-gnu/ld-linux-x86-64.so.2"]
    files += ["/usr/bin/bwrap"]
    if Path("/usr/libexec/glycin-loaders").is_dir():
        files.append("/usr/libexec/glycin-loaders")
    if name == "Browser":
        files.extend(
            BROWSER + "/" + item
            for item in ("WebKitNetworkProcess", "WebKitWebProcess", "WebKitGPUProcess")
        )
        files += [
            "/usr/bin/xdg-dbus-proxy",
            "/usr/lib/x86_64-linux-gnu/gstreamer1.0/gstreamer-1.0/gst-plugin-scanner",
        ]
    if name in ("Writer", "Calc"):
        files.append("/usr/lib/libreoffice/program/soffice.bin")
    if name == "PDF":
        files.append("/usr/libexec/evinced")
    return files


if __name__ == "__main__":
    name = sys.argv[1]
    command = COMMANDS[name]
    restrict(executables(name))
    os.execv(command[0], command)
