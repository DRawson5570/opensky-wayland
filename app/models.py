"""One OpenAI-compatible vision endpoint per user-selected route."""

import base64
import http.client
import io
import json
import os
import queue
import re
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

CONFIG = Path.home() / ".config/opensky-wayland/models.json"


@dataclass(frozen=True)
class Route:
    name: str
    base_url: str
    model: str
    coordinates: str = "pixels"
    key_env: str = ""
    json_mode: bool = False

    def __post_init__(self):
        for value in (self.name, self.base_url, self.model):
            if not isinstance(value, str) or not value.strip() or not value.isprintable():
                raise ValueError("Check name, base_url and model.")
        if self.coordinates not in ("pixels", "normalized") or type(self.json_mode) is not bool:
            raise ValueError("Check coordinates and json_mode.")
        if not isinstance(self.key_env, str) or (
            self.key_env and not re.fullmatch("OPENSKY_[A-Z0-9_]+_KEY", self.key_env)
        ):
            raise ValueError("Supply an environment variable name such as OPENSKY_VISION_KEY.")
        url = urlsplit(self.base_url)
        local = url.hostname in ("127.0.0.1", "localhost", "::1")
        if url.scheme != "https" and not (local and url.scheme == "http"):
            raise ValueError("Use HTTPS or a loopback HTTP endpoint.")
        if (
            not url.hostname
            or url.username is not None
            or url.query
            or url.fragment
            or url.port == 0
            or "\\" in self.base_url
            or " " in self.base_url
        ):
            raise ValueError("Invalid base URL. Omit credentials, query and fragment.")

    def __str__(self):
        return f"{self.name}  ·  {self.model}"


def routes(path=CONFIG):
    try:
        entries = json.loads(path.read_text())
        if not isinstance(entries, list) or not entries:
            raise ValueError()
        return [Route(**entry) for entry in entries]
    except (TypeError, ValueError, OSError):
        raise ValueError(
            "Check ~/.config/opensky-wayland/models.json and reload. See models.example.json."
        ) from None


def run(cmd, data, timeout, stop):
    with subprocess.Popen(
        cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
    ) as proc:
        end = time.monotonic() + timeout
        try:
            while time.monotonic() < end and not stop.is_set():
                try:
                    out, _ = proc.communicate(data, timeout=0.2)
                    if proc.returncode:
                        raise RuntimeError("Local tool unavailable. Check the installation.")
                    return out
                except subprocess.TimeoutExpired:
                    data = None
            raise RuntimeError("Local task stopped or timed out.")
        finally:
            if proc.poll() is None:
                proc.kill()


def picture(image):
    data = io.BytesIO()
    image.save(data, "PNG")
    return base64.b64encode(data.getvalue()).decode("ascii")


def ask(route, system, prompt, image, stop):
    """Allow Stop to close the portal even when the endpoint has not responded."""
    result = queue.Queue()

    def send():
        try:
            result.put(_request(route, system, prompt, image, stop))
        except Exception as exc:
            result.put(exc)

    threading.Thread(target=send, daemon=True).start()
    while not stop.is_set():
        try:
            value = result.get(timeout=0.15)
        except queue.Empty:
            continue
        if isinstance(value, Exception):
            raise value
        return value
    raise InterruptedError("Stopped.")


def _request(route, system, prompt, image, stop):
    url = urlsplit(route.base_url)
    headers = {"Content-Type": "application/json"}
    if route.key_env:
        key = os.environ.get(route.key_env)
        if not key or not key.isascii() or not key.isprintable():
            raise RuntimeError("Set the configured key environment variable before launching OpenSky Wayland.")
        headers["Authorization"] = "Bearer " + key
    content = [
        {"type": "text", "text": prompt},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64," + picture(image)}},
    ]
    body = dict(
        model=route.model,
        stream=False,
        messages=[dict(role="system", content=system), dict(role="user", content=content)],
    )
    if route.json_mode:
        body["response_format"] = {"type": "json_object"}
    if stop.is_set():
        raise InterruptedError()
    # Direct connection only. Never forward a screen or authorization header on redirects.
    client = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
    conn = client(url.hostname, url.port, timeout=90)
    try:
        conn.request("POST", url.path.rstrip("/") + "/chat/completions", json.dumps(body), headers)
        res = conn.getresponse()
        if res.status != 200:
            raise RuntimeError(f"Endpoint returned HTTP {res.status}. Check the model configuration.")
        raw = res.read(1_048_577)
        if len(raw) > 1_048_576:
            raise ValueError()
        item = json.loads(raw)["choices"][0]
        if item.get("finish_reason") == "length":
            raise ValueError()
        return json.loads(item["message"]["content"])
    except (KeyError, ValueError, TypeError, IndexError, RecursionError):
        raise ValueError("The model did not return a complete JSON action.") from None
    except (OSError, http.client.HTTPException):
        raise RuntimeError("Could not reach the selected model endpoint.") from None
    finally:
        conn.close()
