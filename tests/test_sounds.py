import io
import queue
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np

from inumaki import audio, cli, sounds
from inumaki.actions import Executor
from inumaki.config import DEFAULT_SETTINGS, load_config

EXAMPLE = Path(__file__).resolve().parent.parent / "config.example.toml"


def executor(**overrides):
    with patch("shutil.which", return_value="/usr/bin/tool"):
        return Executor({**DEFAULT_SETTINGS, **overrides})


class OutcomeTest(unittest.TestCase):
    def outcomes(self, *said, worked=True):
        settings, commands = load_config(EXAMPLE)
        dispatch = cli.Dispatcher(settings, commands, MagicMock())
        dispatch.executor.finish.return_value = worked
        played = []
        dispatch.play = played.append
        with patch("builtins.input", side_effect=[*said, EOFError]):
            cli.read_text(dispatch, "test")
        return played

    def test_one_sound_per_command(self):
        self.assertEqual(self.outcomes("top left", "again"), ["done", "done"])
        self.assertEqual(self.outcomes("top left", worked=False), ["failed"])
        self.assertEqual(self.outcomes("again"), ["failed"])
        self.assertEqual(self.outcomes("nice weather today"), ["unknown"])
        self.assertEqual(self.outcomes("french", "bonjour"), ["done", "done"])

    def test_paused_is_silent(self):
        said = "stop listening", "nice weather today", "top left", "start listening"
        self.assertEqual(self.outcomes(*said), ["done", "done"])


class FinishTest(unittest.TestCase):
    def finish(self, *cmds):
        ex = executor()
        for cmd in cmds:
            ex.run({"type": "shell", "cmd": cmd})
        return ex.finish()

    def test_shell_exit_codes(self):
        self.assertTrue(self.finish("true"))
        self.assertFalse(self.finish("exit 3", "true"))
        self.assertFalse(self.finish("no-such-command-here 2>/dev/null"))

    def test_still_running_counts_as_started(self):
        started = time.monotonic()
        self.assertTrue(self.finish("sleep 1.5", "sleep 1.5"))
        self.assertLess(time.monotonic() - started, 1.4)

    def test_failure_does_not_stick(self):
        ex = executor()
        ex.run({"type": "shell", "cmd": "false"})
        self.assertFalse(ex.finish())
        self.assertTrue(ex.finish())

    def test_mouse_tool_failure(self):
        ex = executor()
        with patch("subprocess.run", return_value=MagicMock(returncode=2)):
            ex.run({"type": "click"})
        self.assertFalse(ex.finish())

    def test_launch_failures(self):
        for launcher, found in (
            ("no-such-launcher {id}", ("firefox", "Firefox")),
            ("false {id}", ("firefox", "Firefox")),
            ("true {id}", None),
        ):
            ex = executor(launcher=launcher)
            with patch.object(ex.apps, "find", return_value=found):
                ex.run({"type": "launch", "app": "firefox"})
            self.assertFalse(ex.finish(), launcher)


class MuteTest(unittest.TestCase):
    def test_mic_is_muted_during_and_shortly_after_a_sound(self):
        player = sounds.Sounds()
        self.assertFalse(player.mic_muted())
        during = []

        def run(*_args, **_kwargs):
            during.append(player.mic_muted())

        with patch("subprocess.run", side_effect=run):
            player.play("done")
        self.assertEqual(during, [True])
        self.assertTrue(player.mic_muted())
        time.sleep(sounds.MUTE_TAIL_S + 0.05)
        self.assertFalse(player.mic_muted())

    def test_missing_player_does_not_leave_the_mic_muted(self):
        player = sounds.Sounds()
        with patch("subprocess.run", side_effect=FileNotFoundError("pacat")):
            player.play("failed")
        self.assertLess(player.muted_until, time.monotonic() + 1)

    def capture(self, frames):
        """Utterance lengths in frames, from (loudness, muted) per frame."""
        stream = b"".join(
            np.full(audio.FRAME_SAMPLES, level, dtype=np.int16).tobytes()
            for level, _ in frames
        )
        muted = iter([m for _, m in frames])
        settings = {**DEFAULT_SETTINGS, "energy_threshold": 500}
        out = queue.Queue()
        with patch("subprocess.Popen") as popen:
            popen.return_value.stdout = io.BytesIO(stream)
            with self.assertRaises(RuntimeError):  # end of stream
                audio.capture("", settings, out, threading.Event(), lambda: next(muted))
        return [len(a) // audio.FRAME_SAMPLES for a in out.queue]

    def test_capture_drops_muted_frames(self):
        quiet = [(0, False)] * 30
        speech, beep = [(3000, False)] * 10, [(3000, True)] * 20
        self.assertEqual(self.capture(quiet + beep + quiet), [])
        heard = self.capture(quiet + speech + speech + quiet)
        self.assertEqual(len(heard), 1)
        # A beep in the middle of a sentence is cut out; the sentence goes on.
        self.assertEqual(self.capture(quiet + speech + beep + speech + quiet), heard)


class RenderTest(unittest.TestCase):
    def test_beeps_have_no_clipping_or_clicks(self):
        for name, clip in sounds.Sounds().clips.items():
            pcm = np.frombuffer(clip, dtype=np.int16)
            seconds = sum(s for _, s in sounds.BEEPS[name])
            self.assertAlmostEqual(len(pcm) / audio.SAMPLE_RATE, seconds, places=2)
            self.assertLess(abs(pcm).max(), 32767 * sounds.AMPLITUDE + 1)
            self.assertGreater(abs(pcm).max(), 5000)
            self.assertLess(max(abs(pcm[0]), abs(pcm[-1])), 500)


if __name__ == "__main__":
    unittest.main()
