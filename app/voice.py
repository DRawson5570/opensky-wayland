"""Optional, user-started local dictation. Raw PCM stays in pipes."""

import os
import subprocess
import time
from pathlib import Path

from models import run

TRANSCRIBE = """
import sys
import numpy as np
from faster_whisper import WhisperModel
data = np.frombuffer(sys.stdin.buffer.read(), dtype="<i2").astype("float32") / 32768
model = WhisperModel("base.en", device="cpu", compute_type="int8", local_files_only=True)
segments, _ = model.transcribe(data, language="en", beam_size=3, vad_filter=True)
print(" ".join(s.text.strip() for s in segments))
"""


def transcribe(audio, stop):
    python = Path(os.environ.get("OPENSKY_VOICE_PYTHON", "/usr/bin/python3"))
    text = run([str(python), "-I", "-c", TRANSCRIBE], audio, 90, stop).decode().strip()
    if not text:
        raise ValueError("No speech detected. Try again.")
    return text


def record(done, stop):
    with subprocess.Popen(
        ["/usr/bin/pw-record", "--raw", "--format=s16", "--rate=16000", "--channels=1", "-"],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as p:
        end = time.monotonic() + 60
        while not stop.is_set() and not done.is_set() and time.monotonic() < end:
            try:
                p.communicate(timeout=0.1)
                raise RuntimeError("Microphone unavailable.")
            except subprocess.TimeoutExpired:
                pass
        p.terminate()
        audio, _ = p.communicate()
        if len(audio) < 8000:
            raise ValueError("Recording too short.")
        return audio
