"""Build an explicit display profile. The default workspace stays isolated."""

import json
import os
from pathlib import Path
import pwd
import secrets
import stat

SIZE = (1440, 810)
NAMES = ("OpenSky", "Hermes")
HERE = Path(__file__).resolve().parent
BASE = Path.home() / ".local/share/opensky-desktops"
WM = Path("/usr") if Path("/usr/bin/openbox").is_file() else BASE / "openbox/usr"
APPS = ("Notes", "Calculator", "Writer", "Calc", "PDF", "Browser")
DEFAULT = dict(
    mode="selected",
    apps=list(APPS[:-1]),
    network=False,
    files="private",
    folders=[],
    terminal=False,
    viewer=False,
)
FULL = dict(
    DEFAULT, mode="full", apps=list(APPS), files="home", network=True, terminal=True, viewer=True
)


def validate(p):
    if not isinstance(p, dict) or p.keys() != DEFAULT.keys():
        raise ValueError("Invalid desktop settings.")
    if p["mode"] not in ("single", "selected", "full") or p["files"] not in (
        "private",
        "folders",
        "home",
    ):
        raise ValueError("Unknown desktop mode.")
    if any(type(p[k]) is not bool for k in ("terminal", "network", "viewer")):
        raise ValueError("Invalid permission.")
    apps = p["apps"]
    if (
        not isinstance(apps, list)
        or not apps
        or any(a not in APPS for a in apps)
        or len(set(apps)) != len(apps)
    ):
        raise ValueError("Choose at least one application.")
    if p["mode"] == "single" and len(apps) != 1:
        raise ValueError("Choose exactly one app.")
    if p["mode"] != "full" and p["terminal"]:
        raise ValueError("Terminal requires Full desktop.")
    if p["mode"] != "full" and p["files"] == "home":
        raise ValueError(
            "Use selected folders in restricted modes. Home access requires Full desktop."
        )
    folders = p["folders"]
    if (
        not isinstance(folders, list)
        or len(folders) > 12
        or bool(folders) != (p["files"] == "folders")
    ):
        raise ValueError("Select one to twelve folders.")
    home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    for f in folders:
        if not isinstance(f, str) or not f or len(f) > 2048 or "\x00" in f:
            raise ValueError("Invalid folder.")
        path = Path(f)
        if (
            not path.is_absolute()
            or path.resolve() != path
            or home not in path.parents
            or any(part.startswith(".") for part in path.relative_to(home).parts)
            or not path.is_dir()
        ):
            raise ValueError("Choose an existing, non-hidden subfolder of your home directory.")
    if len(set(folders)) != len(folders):
        raise ValueError("Remove duplicate folders.")
    return p


def build(name, root=BASE, wm=WM, *, settings=None):
    if name not in NAMES:
        raise ValueError("Unknown desktop profile")
    p = validate(DEFAULT if settings is None else settings)
    folder = root / name / "Files"
    if not (wm / "bin/openbox").is_file():
        raise ValueError("Install Openbox or run install-private.sh first.")
    for path in (root, root / name, folder):
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        s = path.lstat()
        if (
            not stat.S_ISDIR(s.st_mode)
            or s.st_uid != os.getuid()
            or s.st_mode & 0o077
            or path.resolve() != path
        ):
            raise ValueError("Unsafe private desktop directory.")
    account = root / name / "passwd"
    if not account.exists():
        with account.open("x") as f:
            f.write(f"crew:x:{os.getuid()}:{os.getgid()}:Crew:/home/crew:/bin/false\n")
    if account.resolve() != account or not account.is_file():
        raise ValueError("Invalid desktop profile")
    args = [
        "/usr/bin/bwrap",
        "--unshare-all",
        "--die-with-parent",
        "--new-session",
        "--cap-drop",
        "ALL",
        "--clearenv",
        "--ro-bind",
        "/usr",
        "/usr",
        "--symlink",
        "usr/bin",
        "/bin",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--dir",
        "/tmp/.X11-unix",
        "--tmpfs",
        "/run",
        "--dir",
        "/run/crew",
        "--ro-bind",
        str(account),
        "/run/sky-guest",
        "--ro-bind",
        str(wm),
        "/run/sky-wm",
    ]
    home = "/home/crew"
    user = "crew"
    if p["files"] == "home":
        owner = pwd.getpwuid(os.getuid())
        home, user = owner.pw_dir, owner.pw_name
        if not os.getuid() or not home.startswith("/home/"):
            raise ValueError("Use a regular desktop account.")
        args += ["--bind", home, home, "--ro-bind", "/etc/passwd", "/etc/passwd"]
    else:
        args += [
            "--ro-bind",
            str(account),
            "/etc/passwd",
            "--bind",
            str(folder),
            "/home/crew/Files",
        ]
        for i, src in enumerate(p["folders"], 1):
            args += ["--bind", src, f"/home/crew/Shared/{i}-{Path(src).name}"]
    if p["mode"] == "full":
        args += ["--ro-bind", "/opt", "/opt"]
    for f in ("private_worker.py", "private_exec.py", "rc.xml", "ink.py"):
        args += ["--ro-bind", str(HERE / f), "/run/sky-app/" + f]
    for path in (
        "/etc/localtime",
        "/etc/ld.so.cache",
        "/etc/gtk-3.0",
        "/etc/libreoffice",
        "/etc/alternatives",
        "/etc/X11/xkb",
        "/etc/mime.types",
        "/etc/fonts",
        "/etc/ssl/certs",
        "/etc/ca-certificates.conf",
        "/etc/ssl/openssl.cnf",
        "/etc/os-release",
    ):
        if Path(path).exists():
            args += ["--ro-bind", path, path]
    display = 87
    if p["network"]:
        display = 3000 + secrets.randbelow(20000)
        args += [
            "--share-net",
            "--ro-bind",
            str(Path("/etc/resolv.conf").resolve()),
            "/etc/resolv.conf",
        ]
        for path in ("/etc/hosts", "/etc/nsswitch.conf"):
            if Path(path).is_file():
                args += ["--ro-bind", path, path]
    work = home if p["files"] == "home" else "/home/crew/Files"
    args += ["--chdir", work]
    env = dict(
        HOME=home,
        USER=user,
        LOGNAME=user,
        LANG="C.UTF-8",
        PATH="/usr/local/bin:/usr/bin:/bin",
        XDG_RUNTIME_DIR="/run/crew",
        GSETTINGS_BACKEND="keyfile",
        GIO_USE_VFS="local",
        GTK_USE_PORTAL="0",
        NO_AT_BRIDGE="1",
        GDK_BACKEND="x11",
        QT_QPA_PLATFORM="xcb",
        XDG_CONFIG_HOME="/tmp/session-config",
        XDG_CACHE_HOME="/tmp/session-cache",
        XDG_DATA_HOME="/tmp/session-data",
        XDG_STATE_HOME="/tmp/session-state",
        SHELL="/bin/bash",
        WEBKIT_DISABLE_DMABUF_RENDERER="1",
        LIBGL_ALWAYS_SOFTWARE="1",
        GSK_RENDERER="cairo",
        __EGL_VENDOR_LIBRARY_FILENAMES="/usr/share/glvnd/egl_vendor.d/50_mesa.json",
        SAL_USE_VCLPLUGIN="gtk3",
        OMP_NUM_THREADS="1",
        OPENBLAS_NUM_THREADS="1",
    )
    for k, v in env.items():
        args += ["--setenv", k, v]
    return args + [
        "/usr/bin/xvfb-run",
        "-e",
        "/dev/stderr",
        "-n",
        str(display),
        "-s",
        "-screen 0 1440x810x24 -nolisten tcp -noreset -extension GLX",
        "/usr/bin/python3",
        "-IBu",
        "/run/sky-app/private_worker.py",
        name,
        str(display),
        json.dumps(p),
    ]
