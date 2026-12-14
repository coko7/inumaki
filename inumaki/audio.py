import collections
import math
import queue
import subprocess
import threading
from collections.abc import Callable
from typing import IO, cast

import numpy as np
import numpy.typing as npt

from .config import Settings
from .util import log

SAMPLE_RATE = 16000
FRAME_MS = 30
FRAME_SAMPLES = SAMPLE_RATE * FRAME_MS // 1000
FRAME_BYTES = FRAME_SAMPLES * 2  # s16le mono

# One utterance: mono float32 samples in [-1, 1] at SAMPLE_RATE.
Audio = npt.NDArray[np.float32]


def list_devices() -> None:
    out = subprocess.run(
        ["pactl", "list", "sources", "short"],
        check=False,
        capture_output=True,
        text=True,
    ).stdout

    print("Available sources:\n")
    for line in out.splitlines():
        cols = line.split("\t")
        if len(cols) >= 2 and not cols[1].endswith(".monitor"):
            print(f"  {cols[1]}")
    print("\nMonitors (system output loopback) omitted.")


def rms(frame_bytes: bytes) -> float:
    samples = np.frombuffer(frame_bytes, dtype=np.int16).astype(np.float32)
    return math.sqrt(float(np.mean(samples * samples))) if samples.size else 0.0


def capture(
    device: str,
    settings: Settings,
    out_q: queue.Queue[Audio | None],
    stop: threading.Event,
    muted: Callable[[], bool],
) -> None:
    """Read mic, push complete utterances (float32 arrays) onto out_q.

    Frames read while muted() are dropped; an utterance under way goes on after.
    What follows a too long utterance is dropped until the next pause: it's the
    end of a sentence, not a command.
    """

    cmd = [
        "parec",
        "--format=s16le",
        f"--rate={SAMPLE_RATE}",
        "--channels=1",
        "--raw",
        "--latency-msec=30",
    ]

    if device:
        cmd.append(f"--device={device}")

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    # typeshed types Popen.stdout as IO[Any]; without text=True it's bytes.
    stdout = cast(IO[bytes] | None, proc.stdout)
    assert stdout is not None  # always set with stdout=PIPE

    def read_frame() -> bytes:
        data = stdout.read(FRAME_BYTES)
        if not data or len(data) < FRAME_BYTES:
            raise RuntimeError("audio stream ended (bad device name?)")
        return data

    threshold = settings["energy_threshold"]
    if not threshold:
        log("Calibrating noise floor, stay quiet for 1s...")
        levels = [rms(read_frame()) for _ in range(1000 // FRAME_MS)]
        noise = float(np.percentile(levels, 90))
        threshold = max(noise * 3.0, 300.0)
        log(f"Noise floor {noise:.0f}, speech threshold {threshold:.0f}")

    silence_frames = settings["silence_ms"] // FRAME_MS
    min_frames = settings["min_speech_ms"] // FRAME_MS
    max_frames = settings["max_utterance_s"] * 1000 // FRAME_MS
    preroll: collections.deque[bytes] = collections.deque(maxlen=300 // FRAME_MS)

    buf: list[bytes] = []
    voiced, quiet, loud, skipping = False, 0, 0, False
    try:
        while not stop.is_set():
            frame = read_frame()
            if muted():
                continue

            is_loud = rms(frame) > threshold
            if skipping:
                quiet = 0 if is_loud else quiet + 1
                skipping = quiet < silence_frames
                continue

            if not voiced:
                preroll.append(frame)
                if is_loud:
                    voiced, buf, quiet, loud = True, list(preroll), 0, 1
                continue

            buf.append(frame)
            loud += is_loud
            quiet = 0 if is_loud else quiet + 1
            if quiet >= silence_frames or len(buf) >= max_frames:
                if loud >= min_frames:
                    if len(buf) >= max_frames:
                        log(
                            "  utterance hit max_utterance_s, ignoring the rest "
                            + "until a pause; background noise may be above "
                            + f"threshold {threshold:.0f}"
                        )
                    pcm = np.frombuffer(b"".join(buf), dtype=np.int16)
                    out_q.put(pcm.astype(np.float32) / np.float32(32768.0))
                skipping = quiet < silence_frames
                voiced = False
                preroll.clear()
    finally:
        proc.terminate()
