import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from inumaki.audio import SAMPLE_RATE
from inumaki.config import DEFAULT_SETTINGS
from inumaki.transcribe import Transcriber


class CutAfterTest(unittest.TestCase):
    def cut(self, after, *segments):
        """Second at which the audio after `after` starts, None if not found.

        Each word of the segments takes one second.
        """
        end = 0
        timed = []
        for segment in segments:
            words = []
            for word in segment.split():
                end += 1
                words.append(SimpleNamespace(word=f" {word}", end=float(end)))
            timed.append(SimpleNamespace(words=words or None))

        with patch("inumaki.transcribe.load_model") as load:
            load.return_value.transcribe.return_value = timed, None
            transcriber = Transcriber(DEFAULT_SETTINGS, [])
        # Each sample's value is its own position.
        rest = transcriber.cut_after(np.arange(10 * SAMPLE_RATE), after)
        return None if rest is None else rest[0] / SAMPLE_RATE

    def test_starts_right_after_the_trigger(self):
        self.assertEqual(self.cut("french", "French, bonjour à tous."), 1)
        self.assertEqual(self.cut("french", "Type in French: bonjour"), 3)
        self.assertEqual(self.cut("french", "", "French", "bonjour french"), 1)

    def test_trigger_of_several_words(self):
        self.assertEqual(self.cut("in german", "Write in, in German. Hallo"), 4)
        self.assertEqual(self.cut("in german", "write in", "German hallo"), 3)

    def test_trigger_not_found(self):
        self.assertIsNone(self.cut("french", "Fresh bonjour"))
        self.assertIsNone(self.cut("in german", "hallo in"))
        self.assertIsNone(self.cut("french", ""))


if __name__ == "__main__":
    unittest.main()
