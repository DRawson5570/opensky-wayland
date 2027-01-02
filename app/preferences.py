"""Owner settings. Each connection takes an immutable snapshot."""

from dataclasses import dataclass, replace
import fcntl
import json, os, tempfile, time
from pathlib import Path
import agent

PATH = Path.home() / ".config/opensky-wayland/preferences.json"
ON = {False: "Off", True: "On"}
MINUTES = {
    0: "None",
    1: "1 minute",
    3: "3 minutes",
    5: "5 minutes",
    10: "10 minutes",
    15: "15 minutes",
    30: "30 minutes",
    60: "1 hour",
    120: "2 hours",
    240: "4 hours",
    480: "8 hours",
    720: "12 hours",
    1440: "24 hours",
}
FIELDS = {
    "expiry": ("Observation expiry", MINUTES, "Ask for a new look after this interval."),
    "idle": ("Idle disconnect", MINUTES, "End an agent connection after inactivity."),
    "duration": ("Session duration", MINUTES, "End access even if active. Apps stay open."),
    "fresh": (
        "Fresh look for each input",
        ON,
        "Changes to the screen or control still require a new look.",
    ),
    "quality": (
        "Screenshot resolution",
        {"auto": "Automatic", "small": "Small", "high": "High"},
        "Choose the default size sent to the model.",
    ),
    "grid": ("Coordinate grid", ON, "Show guides on model images only."),
    "delay": (
        "Pause after input",
        {
            0: "None",
            100: "100 ms",
            250: "250 ms",
            550: "550 ms",
            1000: "1 second",
            2000: "2 seconds",
        },
        "Give apps time to respond.",
    ),
    "viewer": ("Require viewer by default", ON, "Supervised presets always start with this on."),
    "refresh": (
        "Viewer refresh",
        {100: "100 ms", 200: "200 ms", 330: "330 ms", 500: "500 ms", 1000: "1 second"},
        "Longer intervals use less CPU.",
    ),
    "lifetime": (
        "Close private desktop",
        MINUTES,
        "Closes apps on desktops launched from Settings. Unsaved work is lost.",
    ),
}
PRIVATE_ONLY = {"viewer", "refresh", "lifetime"}


@dataclass(frozen=True)
class Options:
    expiry: int = 0
    idle: int = 0
    duration: int = 0
    fresh: bool = False
    quality: str = "auto"
    grid: bool = False
    delay: int = 550
    viewer: bool = False
    refresh: int = 330
    lifetime: int = 0

    def expired(self, when):
        return bool(self.expiry and time.monotonic() - when >= 60 * self.expiry)


def defaults(private):
    return Options()


def load():
    try:
        data = json.loads(PATH.read_text())
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict):
        raise ValueError("Invalid preferences file")
    for sections in data.values():
        if not isinstance(sections, dict) or set(sections) - {"shared", "private"}:
            raise ValueError("Invalid settings section")
        for values in sections.values():
            if not isinstance(values, dict):
                raise ValueError("Invalid settings")
            for k, v in values.items():
                if k not in FIELDS or not any(type(i) is type(v) and i == v for i in FIELDS[k][1]):
                    raise ValueError("Invalid setting: " + k)
    return data


def resolve(target, private, data=None):
    if data is None:
        data = load()
    scope = "private" if private else "shared"
    result = replace(defaults(private), **data.get("*", {}).get(scope, {}))
    return replace(result, **data.get(target, {}).get(scope, {}))


def save(data):
    PATH.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=PATH.parent, delete=False) as out:
        json.dump(data, out, indent=2, sort_keys=True)
        out.write("\n")
    try:
        os.replace(out.name, PATH)
    finally:
        Path(out.name).unlink(missing_ok=True)


def register_agent(name):
    """One file per name, so two controllers can add different profiles at once."""
    name = agent.normalize(name)
    folder = PATH.parent / "agents"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=folder, delete=False) as out:
        json.dump(name, out)
    os.replace(out.name, folder / (agent.profile_key(name) + ".json"))
    return name


def agent_names():
    names = []
    for path in (PATH.parent / "agents").glob("Agent*.json"):
        try:
            name = json.loads(path.read_text())
            if isinstance(name, str) and path.stem == agent.profile_key(name):
                names.append(agent.normalize(name))
        except (ValueError, OSError):
            continue
    return sorted(names, key=lambda n: (n.casefold(), n))


def save_changes(original, edited):
    """Merge only changed settings, preserving saves from other open controllers."""
    PATH.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with PATH.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = load()
        for key in original.keys() | edited.keys():
            for scope in ("private", "shared"):
                before = original.get(key, {}).get(scope, {})
                after = edited.get(key, {}).get(scope, {})
                if before == after:
                    continue
                dest = data.setdefault(key, {}).setdefault(scope, {})
                for field in before.keys() | after.keys():
                    if field not in after:
                        dest.pop(field, None)
                    elif before.get(field) != after[field]:
                        dest[field] = after[field]
                if not dest:
                    del data[key][scope]
                if not data[key]:
                    del data[key]
        save(data)


def apply(desk, options):
    desk.options = options
    desk.deadline = time.monotonic() + options.duration * 60 if options.duration else None
    if options.quality != "auto":
        desk.compact = options.quality == "small"


def check(desk):
    deadline = getattr(desk, "deadline", None)
    if deadline is not None and time.monotonic() >= deadline:
        raise RuntimeError("Session duration reached. Connection ended.")
