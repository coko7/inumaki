"""Sounds that tell how a command went, for when you can't see the log."""

import math
import subprocess
import time
from typing import Literal

import numpy as np

from .audio import SAMPLE_RATE
from .util import log

Outcome = Literal["done", "unknown", "failed"]

# (Hz, seconds) of each beep. The number of beeps differs too, so they can be
# told apart from across the room.
BEEPS: dict[Outcome, list[tuple[int, float]]] = {
    "unknown": [(520, 0.15)],
    "done": [(660, 0.08), (990, 0.12)],
    "failed": [(520, 0.12), (415, 0.12), (330, 0.2)],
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
    def __init__(self) -> None:
        self.clips: dict[Outcome, bytes] = {k: render(v) for k, v in BEEPS.items()}
        self.muted_until: float = 0.0

    def mic_muted(self) -> bool:
        """Whether the mic may be hearing one of our sounds. Any thread."""
        return time.monotonic() < self.muted_until

    def play(self, outcome: Outcome) -> None:
        """Play a sound to its end, muting the mic meanwhile."""
        self.muted_until = math.inf
        try:
            _ = subprocess.run(
                PLAY_CMD, input=self.clips[outcome], check=False, timeout=3
            )
        except (OSError, subprocess.TimeoutExpired) as e:
            log(f"  could not play sound: {e}")
        finally:
            self.muted_until = time.monotonic() + MUTE_TAIL_S
