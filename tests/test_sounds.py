import io
import os
import queue
import tempfile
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
    def outcomes(self, *said):
        settings, commands = load_config(EXAMPLE)
        ex = Executor(settings, dry_run=True)
        ex.apps.apps = []
        dispatch = cli.Dispatcher(settings, commands, ex)
        played = []
        dispatch.play = played.append
        with patch("builtins.input", side_effect=[*said, EOFError]):
            cli.read_text(dispatch, "test")
        return played

    def test_one_sound_per_command(self):
        self.assertEqual(self.outcomes("top left", "again"), ["done", "done"])
        self.assertEqual(self.outcomes("open firefox"), ["failed"])
        self.assertEqual(self.outcomes("again"), ["failed"])
        self.assertEqual(self.outcomes("nice weather today"), ["unknown"])
        self.assertEqual(self.outcomes("french", "bonjour"), ["done", "done"])

    def test_bad_config_value_does_not_stop_inumaki(self):
        commands = [
            {"phrases": ["go"], "actions": [{"type": "click", "button": "centre"}]},
            {"phrases": ["hello"], "actions": [{"type": "sleep", "ms": 0}]},
        ]
        played = []
        dispatch = cli.Dispatcher(DEFAULT_SETTINGS, commands, executor())
        dispatch.play = played.append
        for said in "go", "hello":
            dispatch(said)
        self.assertEqual(played, ["failed", "done"])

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
        self.assertEqual(self.finish("true"), "done")
        self.assertEqual(self.finish("exit 3", "true"), "failed")
        self.assertEqual(self.finish("no-such-command-here 2>/dev/null"), "failed")

    def test_shell_command_survives_ctrl_c(self):
        ex = executor()
        ex.run({"type": "shell", "cmd": "exec sleep 5"})
        proc = ex.started[0]
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        # Ctrl+C goes to the terminal's whole foreground process group.
        self.assertNotEqual(os.getpgid(proc.pid), os.getpgid(0))

    def test_accents_need_wtype_on_wayland(self):
        for text, tools, ran, outcome in (
            ("hello", ["ydotool", "wtype"], "ydotool", "done"),
            ("à tous", ["ydotool", "wtype"], "wtype", "done"),
            ("à tous", ["ydotool"], "ydotool", "failed"),
        ):
            with (
                patch("shutil.which", side_effect=lambda t: t if t in tools else None),
                patch("subprocess.run", return_value=MagicMock(returncode=0)) as run,
            ):
                ex = Executor(DEFAULT_SETTINGS)
                ex.run({"type": "type", "text": "{text}"}, {"text": text})
            cmd = run.call_args.args[0]
            self.assertEqual((cmd[0], cmd[-1]), (ran, text))
            self.assertEqual(ex.finish(), outcome)

    def test_still_running_counts_as_started(self):
        started = time.monotonic()
        self.assertEqual(self.finish("sleep 1.5", "sleep 1.5"), "done")
        self.assertLess(time.monotonic() - started, 1.4)

    def test_failure_does_not_stick(self):
        ex = executor()
        ex.run({"type": "shell", "cmd": "false"})
        self.assertEqual(ex.finish(), "failed")
        self.assertEqual(ex.finish(), "done")

    def test_mouse_tool_failure(self):
        ex = executor()
        with patch("subprocess.run", return_value=MagicMock(returncode=2)):
            ex.run({"type": "click"})
        self.assertEqual(ex.finish(), "failed")

    def test_starts_without_a_mouse_tool(self):
        with patch("shutil.which", return_value=None):
            ex = Executor(DEFAULT_SETTINGS)
        commands = [
            {"phrases": ["click"], "actions": [{"type": "click"}]},
            {"phrases": ["hello"], "actions": [{"type": "shell", "cmd": "true"}]},
        ]
        played = []
        dispatch = cli.Dispatcher(DEFAULT_SETTINGS, commands, ex)
        dispatch.play = played.append
        with patch("subprocess.run", side_effect=FileNotFoundError("ydotool")):
            dispatch("click")
        dispatch("hello")
        self.assertEqual(played, ["failed", "done"])

    def test_launch_failures(self):
        for launcher, found in (
            ("no-such-launcher {id}", ("firefox", "Firefox")),
            ("false {id}", ("firefox", "Firefox")),
            ("true {id}", None),
        ):
            ex = executor(launcher=launcher)
            with patch.object(ex.apps, "find", return_value=found):
                ex.run({"type": "launch", "app": "firefox"})
            self.assertEqual(ex.finish(), "failed", launcher)


class SpeechTest(unittest.TestCase):
    def run_action(self, action, can_speak=True, found=None, **settings):
        """(what was said, outcome to beep)"""
        ex = executor(**settings)
        said = []
        ex.speak = lambda text: can_speak and not said.append(text)
        with patch.object(ex.apps, "find", return_value=found):
            ex.run(action)
        return said, ex.finish()

    def test_answer_replaces_the_beep(self):
        say = {"type": "say", "cmd": "printf 'two\\n  lines\\n'"}
        self.assertEqual(self.run_action(say), (["two lines"], None))
        self.assertEqual(self.run_action(say, can_speak=False), ([], "failed"))

    def test_no_answer_is_a_failure(self):
        for cmd in "true", "echo partial; exit 1":
            say = {"type": "say", "cmd": cmd}
            self.assertEqual(self.run_action(say), ([], "failed"), cmd)
        with patch("inumaki.actions.ANSWER_TIMEOUT_S", 0.1):
            say = {"type": "say", "cmd": "exec sleep 5"}
            self.assertEqual(self.run_action(say), ([], "failed"))

    def test_long_answers_are_cut(self):
        said, _ = self.run_action({"type": "say", "cmd": "yes word | head -n 500"})
        self.assertEqual(len(said[0]), 200)

    def test_launch_says_which_app(self):
        launch = {"type": "launch", "app": "fire fox"}
        ok = {"found": ("firefox", "Firefox"), "launcher": "true {id}"}
        self.assertEqual(self.run_action(launch, **ok), (["Opening Firefox"], None))
        self.assertEqual(self.run_action(launch, can_speak=False, **ok), ([], "done"))
        self.assertEqual(
            self.run_action(launch), (["No app matches fire fox"], "failed")
        )

    def test_voice_gets_text_on_stdin_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "said"
            title = "$(touch x) `id` -- 'café'"
            self.assertTrue(sounds.Sounds(f"cat > {out}").speak(title))
            self.assertEqual(out.read_text(), title)

    def test_missing_or_failing_voice(self):
        for voice in "", "no-such-voice-here", "false":
            self.assertFalse(sounds.Sounds(voice).speak("hi"), voice)


class MuteTest(unittest.TestCase):
    def test_mic_is_muted_during_and_shortly_after_a_sound(self):
        player = sounds.Sounds("cat")
        self.assertFalse(player.mic_muted())
        during = []

        def run(*_args, **_kwargs):
            during.append(player.mic_muted())
            return MagicMock(returncode=0)

        with patch("subprocess.run", side_effect=run):
            player.play("done")
            self.assertTrue(player.speak("hi"))
        self.assertEqual(during, [True, True])
        self.assertTrue(player.mic_muted())
        time.sleep(sounds.MUTE_TAIL_S + 0.05)
        self.assertFalse(player.mic_muted())

    def test_missing_player_does_not_leave_the_mic_muted(self):
        player = sounds.Sounds("")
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


    def test_rest_of_a_too_long_utterance_is_dropped(self):
        longest = DEFAULT_SETTINGS["max_utterance_s"] * 1000 // audio.FRAME_MS
        quiet, speech = [(0, False)] * 30, [(3000, False)] * 10
        too_long = [(3000, False)] * (longest + 100)
        self.assertEqual(self.capture(quiet + too_long + quiet), [longest])
        # Listens again after the pause.
        heard = self.capture(quiet + too_long + quiet + speech + quiet)
        self.assertEqual(len(heard), 2)


class RenderTest(unittest.TestCase):
    def test_beeps_have_no_clipping_or_clicks(self):
        for name, clip in sounds.Sounds("").clips.items():
            pcm = np.frombuffer(clip, dtype=np.int16)
            seconds = sum(s for _, s in sounds.BEEPS[name])
            self.assertAlmostEqual(len(pcm) / audio.SAMPLE_RATE, seconds, places=2)
            self.assertLess(abs(pcm).max(), 32767 * sounds.AMPLITUDE + 1)
            self.assertGreater(abs(pcm).max(), 5000)
            self.assertLess(max(abs(pcm[0]), abs(pcm[-1])), 500)


if __name__ == "__main__":
    unittest.main()
