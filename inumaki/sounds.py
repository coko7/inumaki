"""Beeps and speech that tell how a command went, for when you can't see the log."""

import math
import shutil
import subprocess
import time
from typing import Literal

import numpy as np

from .audio import SAMPLE_RATE
from .util import log

Outcome = Literal["done", "unknown", "failed", "ask"]

# (Hz, seconds) of each beep. The number of beeps differs too, so they can be
# told apart from across the room.
BEEPS: dict[Outcome, list[tuple[int, float]]] = {
    "unknown": [(520, 0.15)],
    "done": [(660, 0.08), (990, 0.12)],
    "failed": [(520, 0.12), (415, 0.12), (330, 0.2)],
    "ask": [(660, 0.08), (880, 0.08), (660, 0.08), (880, 0.12)],
}
AMPLITUDE = 0.3
FADE_S = 0.01  # at both ends of a beep, avoids clicks

# The mic still picks up the end of a sound (latency, echo) after it has played.
MUTE_TAIL_S = 0.2

# pacat is the same binary as parec, so it's there if the mic works.
PLAY_CMD = [
    "pacat",
    "--playback",
    "--format=s16le",
    f"--rate={SAMPLE_RATE}",
    "--channels=1",
    "--raw",
    "--latency-msec=30",
]


def render(beeps: list[tuple[int, float]]) -> bytes:
    """The beeps as s16le mono samples at SAMPLE_RATE."""
    pcm = b""
    for hz, seconds in beeps:
        t = np.arange(int(seconds * SAMPLE_RATE)) / SAMPLE_RATE
        fade = np.minimum(1.0, np.minimum(t, seconds - t) / FADE_S)
        wave = AMPLITUDE * 32767 * fade * np.sin(2 * np.pi * hz * t)
        pcm += wave.astype(np.int16).tobytes()
    return pcm


class Sounds:
    def __init__(self, voice: str) -> None:
        # Shell command that speaks the text on its stdin; "" = can't speak.
        self.voice: str = voice
        if voice and not shutil.which(voice.split()[0]):
            log(f"{voice.split()[0]} not found: beeps only, no spoken answers")
            self.voice = ""

        self.clips: dict[Outcome, bytes] = {k: render(v) for k, v in BEEPS.items()}
        self.muted_until: float = 0.0

    def mic_muted(self) -> bool:
        """Whether the mic may be hearing one of our sounds. Any thread."""
        return time.monotonic() < self.muted_until

    def play(self, outcome: Outcome) -> None:
        _ = self._run(PLAY_CMD, self.clips[outcome], timeout=3)

    def speak(self, text: str) -> bool:
        """Say `text`; False if that's not possible."""
        if not self.voice:
            return False
        return self._run(["sh", "-c", self.voice], text.encode(), timeout=30)

    def _run(self, cmd: list[str], data: bytes, timeout: float) -> bool:
        """Feed `data` to a player and wait for its end, muting the mic meanwhile."""
        self.muted_until = math.inf
        try:
            done = subprocess.run(cmd, input=data, check=False, timeout=timeout)
            return done.returncode == 0
        except (OSError, subprocess.TimeoutExpired) as e:
            log(f"  could not play sound: {e}")
            return False
        finally:
            self.muted_until = time.monotonic() + MUTE_TAIL_S
