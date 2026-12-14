import queue
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from inumaki import cli
from inumaki.actions import fill
from inumaki.config import load_config

EXAMPLE = Path(__file__).resolve().parent.parent / "config.example.toml"


def dispatcher(**overrides):
    settings, commands = load_config(EXAMPLE)
    settings.update(sounds=False, **overrides)
    return cli.Dispatcher(settings, commands, MagicMock()), settings, commands


def typed(dispatch):
    """Text of every "type" action that was run."""
    runs = [call.args for call in dispatch.executor.run.call_args_list]
    return [params["text"] for action, params in runs if action["type"] == "type"]


class PauseTest(unittest.TestCase):
    def test_pausing_twice_stays_paused(self):
        dispatch, _, _ = dispatcher()
        for said in ("stop listening", "stop listening", "stop listing", "top left"):
            dispatch(said)
            self.assertFalse(dispatch.listening, said)
        dispatch.executor.run.assert_not_called()

    def test_resumes_despite_extra_or_misheard_words(self):
        for said in ("start listening", "please start listening", "start listing"):
            dispatch, _, _ = dispatcher()
            dispatch("stop listening")
            dispatch(said)
            self.assertTrue(dispatch.listening, said)


class DictationTest(unittest.TestCase):
    def say_text(self, dispatch, *lines):
        with patch("builtins.input", side_effect=[*lines, EOFError]):
            cli.read_text(dispatch, "test")

    def say_mic(self, english, french, **overrides):
        """Run listen_mic on clips the two fake models hear as given."""
        dispatch, settings, commands = dispatcher(**overrides)
        clips = queue.Queue()
        for clip in (*range(len(english)), None):
            clips.put(clip)
        with (
            patch.object(cli, "Transcriber") as transcriber,
            patch.object(cli, "Dictation") as dictation,
            patch.object(cli, "start_capture") as start,
        ):
            transcriber.return_value.side_effect = lambda i: (english[i], 0.0, 1.0)
            dictation.return_value.side_effect = lambda i, language: french[i]
            start.return_value = clips, threading.Event(), [RuntimeError("done")]
            with self.assertRaises(SystemExit):
                cli.listen_mic(settings, commands, dispatch, "test")
        return dispatch

    def test_pause_phrase_cancels_pending_dictation(self):
        dispatch, _, _ = dispatcher()
        self.say_text(dispatch, "french", "stop listening")
        mic = self.say_mic(["French.", "Stop listening."], ["", "Stop listening."])
        for d in (dispatch, mic):
            self.assertFalse(d.listening)
            self.assertIsNone(d.pending)
            self.assertEqual(typed(d), [])

    def test_other_speech_is_dictated(self):
        dispatch, _, _ = dispatcher()
        self.say_text(dispatch, "french", "je dis stop listening")
        self.assertEqual(typed(dispatch), ["je dis stop listening"])
        # The English model may hear nothing in French speech.
        mic = self.say_mic(["French.", ""], ["", "Bonjour à tous."])
        self.assertEqual(typed(mic), ["Bonjour à tous"])

    def test_wake_word_is_needed_to_interrupt(self):
        dispatch, _, _ = dispatcher(wake_word="computer")
        self.assertFalse(dispatch.is_pause("stop listening"))
        self.assertTrue(dispatch.is_pause("Computer, stop listening."))


class FillTest(unittest.TestCase):
    def test_only_known_placeholders_are_replaced(self):
        self.assertEqual(
            fill("echo {w} ${HOME} | awk '{print $1}'", {"w": "{HOME} hi"}),
            "echo {HOME} hi ${HOME} | awk '{print $1}'",
        )


if __name__ == "__main__":
    unittest.main()
