import queue
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from inumaki import cli
from inumaki.actions import Executor
from inumaki.config import DEFAULT_SETTINGS


class ConfirmTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.window = Path(tmp.name) / "window"
        self.closed = Path(tmp.name) / "closed"
        self.window.write_text("firefox")
        self.closed.touch()
        self.dispatch = self.make()

    def make(self, can_speak=True, **overrides):
        commands = [
            {
                "phrases": ["close window"],
                "confirm": f"sed 's/.*/Close &?/' {self.window}",
                "actions": [
                    {"type": "shell", "cmd": f"cat {self.window} >> {self.closed}"}
                ],
            },
            {"phrases": ["hello"], "actions": [{"type": "sleep", "ms": 0}]},
            {"phrases": ["again"], "actions": [{"type": "repeat"}]},
            {
                "phrases": ["stop listening"],
                "actions": [{"type": "listening", "enabled": False}],
            },
        ]
        settings = {**DEFAULT_SETTINGS, **overrides}
        with patch("shutil.which", return_value="/usr/bin/tool"):
            ex = Executor(settings)
        # Speech and beeps, in order.
        self.heard = []
        ex.speak = lambda text: can_speak and not self.heard.append(text)
        dispatch = cli.Dispatcher(settings, commands, ex)
        dispatch.play = self.heard.append
        return dispatch

    def say(self, *said):
        for raw in said:
            self.dispatch(raw)

    def check(self, heard, closed=""):
        self.assertEqual(self.heard, heard)
        self.assertEqual(self.closed.read_text(), closed)

    def test_runs_only_after_yes(self):
        self.say("close window")
        self.check(["Close firefox?"])
        self.say("Yes.")
        self.check(["Close firefox?", "done"], closed="firefox")
        self.say("yes")  # counts once
        self.check(["Close firefox?", "done", "unknown"], closed="firefox")

    def test_anything_else_cancels(self):
        for reply in "no", "yes I saw that film", "yet":
            self.dispatch = self.make()
            self.say("close window", reply, "yes")
            self.check(["Close firefox?", "unknown", "unknown"])

    def test_another_command_cancels_and_runs(self):
        self.say("close window", "hello", "yes")
        self.check(["Close firefox?", "done", "unknown"])
        self.say("close window", "stop listening")
        self.assertFalse(self.dispatch.listening)

    def test_yes_comes_too_late(self):
        with patch.object(cli, "CONFIRM_WAIT_S", -1):
            self.say("close window", "yes")
        self.check(["Close firefox?", "unknown"])

    def test_asks_again_if_the_question_changed(self):
        self.say("close window")
        self.window.write_text("kitty")
        self.say("yes")
        self.check(["Close firefox?", "Close kitty?"])
        self.say("yes")
        self.check(["Close firefox?", "Close kitty?", "done"], closed="kitty")

    def test_nothing_to_ask_is_a_failure(self):
        self.window.write_text("")
        self.say("close window", "yes")
        self.check(["failed", "unknown"])

    def test_window_gone_before_yes(self):
        self.say("close window")
        self.window.unlink()
        self.say("yes")
        self.check(["Close firefox?", "failed"])

    def test_repeat_asks_again(self):
        self.say("close window", "yes", "again")
        self.check(["Close firefox?", "done", "Close firefox?"], closed="firefox")
        self.say("yes")
        self.assertEqual(self.closed.read_text(), "firefoxfirefox")

    def test_repeat_skips_a_refused_command(self):
        self.say("hello", "close window", "no", "again")
        self.check(["done", "Close firefox?", "unknown", "done"])

    def test_beeps_if_it_cannot_speak(self):
        self.dispatch = self.make(can_speak=False)
        self.say("close window", "yes")
        self.check(["ask", "done"], closed="firefox")

    def test_yes_said_before_the_question_does_not_count(self):
        said = ["close window", "yes"]
        clips = queue.Queue()
        for clip in 0, 1, None:
            clips.put(clip)
        settings = {**DEFAULT_SETTINGS, "sounds": False}
        with (
            patch.object(cli, "Transcriber") as transcriber,
            patch.object(cli, "start_capture") as start,
        ):
            transcriber.return_value.side_effect = lambda i: (said[i], 0.0, 1.0)
            start.return_value = clips, threading.Event(), [RuntimeError("done")]
            with self.assertRaises(SystemExit):
                cli.listen_mic(settings, [], self.dispatch, "test")
        self.check(["Close firefox?"])

    def test_wake_word(self):
        self.dispatch = self.make(wake_word="computer")
        self.say("computer close window", "nice weather", "yes")
        self.check(["Close firefox?", "unknown"])
        self.say("computer close window", "computer yes")
        self.assertEqual(self.closed.read_text(), "firefox")
        self.say("computer close window", "yes")
        self.assertEqual(self.closed.read_text(), "firefoxfirefox")


if __name__ == "__main__":
    unittest.main()
