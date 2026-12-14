import json
import os
import re
import shlex
import shutil
import subprocess
import time
from collections.abc import Callable
from typing import ClassVar, cast

from .apps import AppIndex, Window
from .config import Action, Coord, Settings
from .sounds import Outcome
from .util import log

# How long background commands get to fail before they count as started.
START_WAIT_S = 1

# Limits for `say` and `confirm`: the mic is muted and nothing else runs until it's done.
ANSWER_TIMEOUT_S = 5
ANSWER_MAX_CHARS = 200


def fill(template: str, params: dict[str, str]) -> str:
    """Replace known "{name}" placeholders; other braces (awk, ${VAR}) stay."""
    return re.sub(r"\{(\w+)\}", lambda m: params.get(m[1], m[0]), template)


def fill_shell(template: str, params: dict[str, str]) -> str:
    """Like fill(), for shell commands. The values become shell variables, so
    nothing that was said can run as code."""
    values = "".join(f"{k}={shlex.quote(v)}; " for k, v in params.items())
    return values + fill(template, {k: f"${{{k}}}" for k in params})


class Executor:
    BUTTONS_YDO: ClassVar[dict[str, str]] = {
        "left": "0xC0",
        "right": "0xC1",
        "middle": "0xC2",
    }
    BUTTONS_XDO: ClassVar[dict[str, str]] = {"left": "1", "right": "3", "middle": "2"}

    def __init__(self, settings: Settings, dry_run: bool = False):
        self.screen: list[int] = settings["screen"]
        self.launcher: str = settings["launcher"]
        self.focus_command: str = settings["focus_command"]
        self.apps: AppIndex = AppIndex()
        self.dry_run: bool = dry_run
        # Set in mic mode: says a text, or returns False if it can't.
        self.speak: Callable[[str], bool] = lambda _: True
        # Since the last finish(): background processes, whether anything failed,
        # and whether speech already told the user that it worked.
        self.started: list[subprocess.Popen[bytes]] = []
        self.failed: bool = False
        self.spoke: bool = False

        wayland = os.environ.get("XDG_SESSION_TYPE") == "wayland"
        if wayland or not shutil.which("xdotool"):
            self.backend: str = "ydotool"
        else:
            self.backend = "xdotool"

        if not shutil.which(self.backend) and not dry_run:
            log(
                "ydotool (Wayland) or xdotool (X11) not found: "
                + "mouse and keyboard commands will fail"
            )

    def _run(self, *args: str | int, shell: bool = False) -> None:
        if self.dry_run:
            log(f"  (dry-run) {args[0] if shell else ' '.join(map(str, args))}")
            return

        if shell:
            # Own session, so Ctrl+C on inumaki doesn't reach it.
            self.started.append(
                subprocess.Popen(str(args[0]), shell=True, start_new_session=True)
            )
        else:
            cmd = [str(a) for a in args]
            self._check(cmd[0], subprocess.run(cmd, check=False).returncode)

    def _check(self, name: str, exit_code: int) -> None:
        if exit_code:
            log(f"  failed (exit {exit_code}): {name}")
            self.failed = True

    def finish(self) -> Outcome | None:
        """How the actions run since the last call went, as far as exit codes
        tell; None if they worked and speech already said so. A background
        command still running counts as working."""
        deadline = time.monotonic() + START_WAIT_S
        for proc in self.started:
            try:
                code = proc.wait(max(0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                continue
            self._check(str(proc.args), code)

        outcome = "failed" if self.failed else None if self.spoke else "done"
        self.started, self.failed, self.spoke = [], False, False
        return outcome

    def answer(self, cmd: str) -> None:
        """Say what a shell command prints."""
        if self.dry_run:
            log(f"  (dry-run) say output of: {cmd}")
            return

        text = self._output(cmd)
        if not text:
            return

        log(f'  answer: "{text}"')
        if self.speak(text):
            self.spoke = True
        else:
            self.failed = True

    def question(self, cmd: str, params: dict[str, str]) -> str:
        """The question a `confirm` command prints, "" if it failed."""
        cmd = fill_shell(cmd, params)
        if self.dry_run:
            log(f"  (dry-run) ask output of: {cmd}")
            return "Confirm?"
        return self._output(cmd)

    def _output(self, cmd: str) -> str:
        """What a shell command prints, as one short line. "" is a failure."""
        try:
            done = subprocess.run(
                cmd,
                shell=True,
                stdout=subprocess.PIPE,
                text=True,
                errors="replace",
                check=False,
                timeout=ANSWER_TIMEOUT_S,
            )
        except subprocess.TimeoutExpired:
            log(f"  failed (no answer in {ANSWER_TIMEOUT_S}s): {cmd}")
            self.failed = True
            return ""

        self._check(cmd, done.returncode)
        if done.returncode:
            return ""

        text = " ".join(done.stdout.split())[:ANSWER_MAX_CHARS]
        if not text:
            log(f"  failed (printed nothing): {cmd}")
            self.failed = True
        return text

    def _coord(self, value: Coord, axis: int) -> int:
        if isinstance(value, str) and value.endswith("%"):
            return int(self.screen[axis] * float(value[:-1]) / 100)
        return int(value)

    def launch(self, spoken: str) -> None:
        found = self.apps.find(spoken)
        if not found:
            self.apps.refresh()  # maybe installed since startup
            found = self.apps.find(spoken)
        if not found:
            log(f'  no installed app matches "{spoken}"')
            self.failed = True
            _ = self.speak(f"No app matches {spoken}")
            return

        app_id, name = found
        log(f"  launching {name} ({app_id})")
        cmd = [fill(part, {"id": app_id}) for part in shlex.split(self.launcher)]
        if self.dry_run:
            log(f"  (dry-run) {' '.join(cmd)}")
            return

        try:
            proc = subprocess.Popen(
                cmd,
                start_new_session=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as e:
            log(f"  failed: {e}")
            self.failed = True
            return
        self.started.append(proc)
        self.spoke = self.speak(f"Opening {name}")

    def focus(self, spoken: str) -> None:
        """Focus an open window by app name (Hyprland)."""
        try:
            windows = cast(list[Window], self._hyprctl("clients"))
            active = cast(dict[str, str], self._hyprctl("activewindow")).get("address")
            found = self.apps.find_window(spoken, windows, active)
            if not found:
                log(f'  no open window matches "{spoken}"')
                self.failed = True
                _ = self.speak(f"No open window matches {spoken}")
                return

            address, name = found
            log(f"  switching to {name} ({address})")
            self._run(
                *(fill(part, {"id": address}) for part in shlex.split(self.focus_command))
            )
        except (OSError, subprocess.SubprocessError, ValueError) as e:
            log(f"  failed: {e}")
            self.failed = True
            return

        if not self.failed and not self.dry_run:
            self.spoke = self.speak(f"Switched to {name}")

    def _hyprctl(self, query: str) -> object:
        done = subprocess.run(
            ["hyprctl", "-j", query],
            stdout=subprocess.PIPE,
            text=True,
            errors="replace",
            check=True,
            timeout=ANSWER_TIMEOUT_S,
        )
        # Not strict: window titles may contain control characters.
        return cast(object, json.loads(done.stdout, strict=False))

    def run(self, action: Action, params: dict[str, str] | None = None) -> None:
        if params:  # fill "{name}" placeholders from regex captures
            filled: dict[str, object] = {
                k: (fill_shell if k == "cmd" else fill)(v, params)
                if isinstance(v, str)
                else v
                for k, v in action.items()
            }
            # Same keys, strings stay strings: still the same kind of Action.
            action = cast(Action, cast(object, filled))
        ydo = self.backend == "ydotool"

        # Compare action["type"] directly (not via a variable) so the type
        # checker narrows `action` to the matching TypedDict in each branch.
        if action["type"] == "move":
            x, y = self._coord(action["x"], 0), self._coord(action["y"], 1)
            if ydo:
                self._run("ydotool", "mousemove", "--absolute", "-x", x, "-y", y)
            else:
                self._run("xdotool", "mousemove", x, y)

        elif action["type"] == "move_relative":
            dx, dy = int(action.get("dx", 0)), int(action.get("dy", 0))
            if ydo:
                self._run("ydotool", "mousemove", "-x", dx, "-y", dy)
            else:
                self._run("xdotool", "mousemove_relative", "--", dx, dy)

        elif action["type"] == "click":
            button = action.get("button", "left")
            count = int(action.get("count", 1))
            if ydo:
                self._run(
                    "ydotool",
                    "click",
                    "--repeat",
                    count,
                    "--next-delay",
                    80,
                    self.BUTTONS_YDO[button],
                )
            else:
                self._run(
                    "xdotool", "click", "--repeat", count, self.BUTTONS_XDO[button]
                )

        elif action["type"] == "scroll":
            amount = int(action.get("amount", 3))  # positive = down
            if ydo:
                self._run("ydotool", "mousemove", "--wheel", "-x", 0, "-y", -amount)
            else:
                btn = "5" if amount > 0 else "4"
                self._run("xdotool", "click", "--repeat", abs(amount), btn)

        elif action["type"] == "type":
            text = action["text"]
            # ydotool only has keys for ASCII, and reports success regardless.
            accents = ydo and not text.isascii()
            if accents and shutil.which("wtype"):
                self._run("wtype", "--", text)
            elif ydo:
                if accents:
                    log("  wtype not found: accents will be missing")
                    self.failed = True
                self._run("ydotool", "type", "--", text)
            else:
                self._run("xdotool", "type", "--", text)

        elif action["type"] == "key":
            # ydotool: raw "keycode:state" list, e.g. "29:1 46:1 46:0 29:0"
            # xdotool: keysym combo, e.g. "ctrl+c"
            self._run(self.backend, "key", *str(action["keys"]).split())

        elif action["type"] == "shell":
            self._run(action["cmd"], shell=True)

        elif action["type"] == "say":
            self.answer(action["cmd"])

        elif action["type"] == "launch":
            self.launch(action["app"])

        elif action["type"] == "focus":
            self.focus(action["app"])

        elif action["type"] == "sleep":
            time.sleep(float(action.get("ms", 100)) / 1000)

        # No else: load_config() rejects unknown action types at startup.
