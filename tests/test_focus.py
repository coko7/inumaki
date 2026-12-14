import subprocess
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from inumaki.actions import Executor
from inumaki.apps import AppIndex
from inumaki.config import DEFAULT_SETTINGS, load_config
from inumaki.matching import Matcher
from inumaki.util import normalize

EXAMPLE = Path(__file__).resolve().parent.parent / "config.example.toml"

INSTALLED = [
    ("firefox", "Firefox", ["firefox", "web browser", "browser"]),
    ("org.gnome.Nautilus", "Files", ["files", "nautilus", "file manager"]),
    ("obsidian", "Obsidian", ["obsidian"]),
]


def window(address, window_class, history):
    return {"address": address, "class": window_class, "focusHistoryID": history}


class FindWindowTest(unittest.TestCase):
    def setUp(self):
        self.index = AppIndex()
        self.index.apps = INSTALLED

    def find(self, spoken, windows, active=None):
        return self.index.find_window(spoken, windows, active)

    def test_names(self):
        windows = [
            window("0x1", "Firefox", 0),
            window("0x2", "org.gnome.Nautilus", 1),
            window("0x3", "com.mitchellh.ghostty", 2),
        ]
        for spoken, found in {
            "fire fox": ("0x1", "Firefox"),
            "browser": ("0x1", "Firefox"),
            "file manager": ("0x2", "Files"),
            "ghosty": ("0x3", "ghostty"),  # no .desktop file: uses the class
            "obsidian": None,  # installed, but not open
            "banana": None,
        }.items():
            self.assertEqual(self.find(spoken, windows), found, spoken)
        self.assertIsNone(self.find("firefox", []))

    def test_last_used_window_unless_it_has_focus(self):
        windows = [
            window("0xold", "firefox", 3),
            window("0xnever", "firefox", -1),
            window("0xlast", "firefox", 1),
            window("0xother", "obsidian", 0),
        ]
        self.assertEqual(self.find("firefox", windows, "0xother")[0], "0xlast")

        windows[3]["focusHistoryID"], windows[2]["focusHistoryID"] = 1, 0
        self.assertEqual(self.find("firefox", windows, "0xlast")[0], "0xnever")
        # On an empty workspace nothing has focus.
        self.assertEqual(self.find("firefox", windows)[0], "0xlast")

    def test_repeating_visits_every_window(self):
        history = ["0xa", "0xb", "0xc"]  # last used first
        visited = []
        for _ in range(3):
            windows = [window(a, "firefox", i) for i, a in enumerate(history)]
            address, _ = self.find("firefox", windows, active=history[0])
            history.remove(address)
            history.insert(0, address)
            visited.append(address)
        self.assertEqual(sorted(visited), ["0xa", "0xb", "0xc"])


class FocusActionTest(unittest.TestCase):
    def focus(self, app, hyprctl, dispatch_exit=0):
        """(what was said, outcome, dispatch command)"""
        with patch("shutil.which", return_value="/usr/bin/tool"):
            ex = Executor(DEFAULT_SETTINGS)
        ex.apps.apps = INSTALLED
        said, dispatched = [], []
        ex.speak = lambda text: not said.append(text)

        def run(cmd, **_):
            if cmd[1] == "-j":
                out = hyprctl(cmd[2])
                return MagicMock(stdout=out)
            dispatched.append(cmd)
            return MagicMock(returncode=dispatch_exit)

        with patch("subprocess.run", side_effect=run):
            ex.run({"type": "focus", "app": "{app}"}, {"app": app})
        return said, ex.finish(), dispatched

    def one_window(self, query):
        if query == "activewindow":
            return "{}"
        # A title with a raw control character, as a web page could set.
        return (
            '[{"address": "0x5f", "class": "firefox", "title": "a\tb", '
            '"focusHistoryID": 0}]'
        )

    def test_focuses_and_says_so(self):
        call = 'hl.dsp.focus({ window = "address:0x5f" })'
        self.assertEqual(
            self.focus("firefox", self.one_window),
            (["Switched to Firefox"], None, [["hyprctl", "dispatch", call]]),
        )

    def test_failures(self):
        said, outcome, dispatched = self.focus("obsidian", self.one_window)
        self.assertEqual(said, ["No open window matches obsidian"])
        self.assertEqual((outcome, dispatched), ("failed", []))

        said, outcome, _ = self.focus("firefox", self.one_window, dispatch_exit=7)
        self.assertEqual((said, outcome), ([], "failed"))

        for error in (
            FileNotFoundError("hyprctl"),
            subprocess.CalledProcessError(1, "hyprctl"),
        ):
            result = self.focus("firefox", MagicMock(side_effect=error))
            self.assertEqual(result, ([], "failed", []))
        self.assertEqual(self.focus("firefox", lambda _: "oops")[1], "failed")


class PhrasesTest(unittest.TestCase):
    def test_default_config(self):
        settings, commands = load_config(EXAMPLE)
        matcher = Matcher(commands, settings["fuzzy_cutoff"])

        def match(raw):
            _, cmd, params = matcher.match(normalize(raw), raw)
            return cmd["actions"][0], params

        for raw, app in {
            "Switch to Firefox.": "firefox",
            "Please focus on the file manager": "file manager",
            "switch to the kitty window please": "kitty",
        }.items():
            action, params = match(raw)
            self.assertEqual((action["type"], params["app"]), ("focus", app), raw)

        for raw, cmd in {
            "switch to workspace three": "workspace = 3",
            "switch to the workspace 3": "workspace = 3",
            "switch to the next song": "playerctl next",
            "switch to full screen": "window.fullscreen",
        }.items():
            self.assertIn(cmd, match(raw)[0].get("cmd", ""), raw)


if __name__ == "__main__":
    unittest.main()
