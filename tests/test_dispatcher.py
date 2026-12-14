import queue
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from inumaki import cli
from inumaki.actions import Executor, fill
from inumaki.config import DEFAULT_SETTINGS, load_config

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
        for said in (
            "stop listening",
            "stop listening",
            "stop listing",
            "top left",
            "I wake up at six",
        ):
            dispatch(said)
            self.assertFalse(dispatch.listening, said)
        dispatch.executor.run.assert_not_called()

    def test_resumes_despite_extra_or_misheard_words(self):
        for said in ("start listening", "please start listening", "start listing"):
            dispatch, _, _ = dispatcher()
            dispatch("stop listening")
            dispatch(said)
            self.assertTrue(dispatch.listening, said)


class WakeWordTest(unittest.TestCase):
    def test_must_be_a_whole_word(self):
        dispatch, _, _ = dispatcher(wake_word="computer")
        dispatch("Computers click a lot.")
        dispatch.executor.run.assert_not_called()
        dispatch("Computer, click.")
        dispatch.executor.run.assert_called_once()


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

    def test_spoken_text_never_runs_as_shell_code(self):
        with patch("shutil.which", return_value="/usr/bin/tool"):
            ex = Executor(DEFAULT_SETTINGS)
        answers = []
        ex.speak = lambda text: not answers.append(text)
        for said in "don't forget", "a; echo b", '$(echo b) `echo c` "':
            for cmd in 'echo "{t}"', "echo {t}":
                ex.run({"type": "say", "cmd": cmd}, {"t": said})
                self.assertEqual(answers.pop(), said, cmd)
                self.assertEqual(ex.question(cmd, {"t": said}), said, cmd)


class ConfigTest(unittest.TestCase):
    def load(self, toml):
        with tempfile.NamedTemporaryFile("w", suffix=".toml") as f:
            f.write(toml)
            f.flush()
            return load_config(f.name)

    def test_typos_stop_at_startup(self):
        go = '[[command]]\nphrases = ["go"]\n'
        ls = 'actions = [{ type = "shell", cmd = "ls" }]\n'
        self.assertEqual(len(self.load(go + ls)[1]), 1)
        for toml, problem in {
            '[settings]\nwake_wrd = "x"\n' + go + ls: "unknown key 'wake_wrd'",
            '[setting]\nwake_word = "x"\n' + go + ls: "unknown key 'setting'",
            go + 'confrim = "echo Sure?"\n' + ls: "unknown key 'confrim'",
            go + 'dictate = { language = "fr" }\n' + ls: "missing key 'after'",
            go: "missing key 'actions'",
            go + 'actions = [{ type = "shell" }]': "missing key 'cmd'",
            go + 'actions = [{ type = "click", buton = "left" }]': "'buton'",
            go + 'actions = [{ type = "clik" }]': "Unknown action type 'clik'",
            go + 'actions = [{ cmd = "ls" }]': "Unknown action type None",
        }.items():
            with self.assertRaises(SystemExit) as stop:
                self.load(toml)
            self.assertIn(problem, str(stop.exception))


if __name__ == "__main__":
    unittest.main()
