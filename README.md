<div align="center">

# 🗣️  Inumaki (狗巻)

Inumaki allows you to control your Linux desktop with your voice.

<img alt="project logo showing a white hair boy yelling arch, neovim and hyprland" src="assets/logo.png" />

</div>

> [!NOTE]
> I was chopping onions and I wanted to use my computer at the same time.
>
> `Onion 🧅 + Computer 🖥️ = Inumaki 🗣️`

## How does it work?

- Inumaki listens to a microphone continuously
- Transcribes what you say locally with [faster-whisper](https://github.com/SYSTRAN/faster-whisper)
- Performs actions based on commands defined in `config.toml`

### Supported actions

For now, these are the supported actions:

- move/click the mouse
- type text, press keys
- launch apps, run shell commands
- Hyprland only: switch workspaces

>[!NOTE]
> Everything runs offline on your machine.
> You can even turn off your Internet access if you are not convinced.

```
[12:48:09] heard: "workspace one" (1.4s audio, transcribed in 0.6s, 0 queued)
[12:48:09]   -> "workspace one"
```

## Requirements

- Linux with PipeWire or PulseAudio (`parec` and `pacat` must be available;
  they come in the same package)
- Python 3.11+
- **Optional:** `gtk-launch` (for "open X"), `hyprctl` (for the Hyprland
  window and workspace commands), `playerctl` and `wpctl` (for the media
  and volume commands), `espeak-ng` (for spoken answers), `wtype` (to type
  accents and other non-ASCII text on Wayland, which `ydotool` can't)

### For Wayland users only

If you want to control your mouse/keyboard, you will need to have
[`ydotool`](https://github.com/ReimuNotMoe/ydotool) with its daemon running:

```bash
# starts the daemon
systemctl --user enable --now ydotool
```

You will also need write access to `/dev/uinput` (usually via adding your current user to the `input` group).

### For X11 users only

If you are using X11, install `xdotool`. Then, in `config.toml`, replace the
`keys` of "space", "submit" and "new line" with the xdotool ones given in the
comments next to them: the default ones are ydotool key codes.

## Quick start

1. To start using **Inumaki**, clone this repo and open it locally:

    ```bash
    git clone https://github.com/coko7/inumaki && cd inumaki
    ```

2. Then, you will need to pick the microphone you want to use.
You can list all your audio input devices with this:

    ```bash
    ./run.sh --list-devices
    ```

    Take note of the mic your want to use, you will need it after.

3. Start `run.sh` with no argument:

    ```bash
    ./run.sh  # first run creates .venv and config.toml
    ```

    The first run will download a Whisper model (~500 MB for `small.en`).
    Stay quiet for the first second while it measures background noise.

4. Set your mic in `config.toml` (`device = "..."`) or pass it each time:

    ```bash
    ./run.sh -d alsa_input.usb-<vendor>_<model>-00.analog-stereo
    ```

### Options

| Flag | Effect |
| --- | --- |
| `-c, --config PATH` | Use another config file (default: `config.toml`) |
| `-d, --device NAME` | Override the microphone |
| `-m, --model NAME` | Override the Whisper model |
| `--list-devices` | List microphones and exit |
| `--dry-run` | Print actions instead of performing them |
| `-t, --text` | Type what you'd say instead of using the mic (no Whisper model loaded) |

To try out your commands without speaking, combine the last two:

```bash
./run.sh --text --dry-run
> open firefox
```

## Default commands

`config.example.toml` ships with:

| Say | Does |
| --- | --- |
| "stop listening", "go to sleep" | Pause: ignore everything until "start listening" |
| "start listening", "resume listening" | Resume acting on what you say |
| "top left", "bottom right", "center", ... | Move the mouse there |
| "move up/down/left/right" | Nudge the mouse 100 px |
| "click", "double click", "right click" | Click |
| "scroll up/down" | Scroll |
| "open terminal" | Open a terminal |
| "open Firefox", "launch the file manager" | Launch the closest matching installed app |
| "switch to Firefox", "focus the file manager" | Focus an open window of that app, on any workspace (Hyprland). Say it again for its next window |
| "type Hello, world" | Type `Hello, world` |
| "french, bonjour à tous" | Type `bonjour à tous` (dictated in French, see below) |
| "submit", "press enter" | Press Enter |
| "space" | Press Space |
| "new line" | Press Shift+Enter (line break without sending in chat apps) |
| "again", "repeat that" | Run the previous command again |
| "close window", "close this window" | Close the focused window, after you say "yes" (Hyprland) |
| "fullscreen", "exit fullscreen" | Toggle fullscreen on the focused window (Hyprland) |
| "play", "pause", "next song", "previous track", "stop music" | Control the active media player (`playerctl`) |
| "volume up/down", "louder", "quieter", "mute", "unmute" | Change output volume (`wpctl`) |
| "volume 50", "set volume to 30%" | Set output volume to that level (max 100) |
| "what time is it" | Say the time |
| "what's playing" | Say the current track (`playerctl`) |
| "which window" | Say the title of the focused window (Hyprland) |
| "workspace 3" | Switch Hyprland workspace (1-10) |

The Hyprland commands use its Lua dispatch syntax. For older versions with
a `hyprland.conf`, the old syntax is in the comments of
`config.example.toml`.

Commands match anywhere in the sentence, so "move the mouse to the top
left" works too, and close mishearings like "top lift" still match.

## Configuration

`config.toml` has a `[settings]` table and any number of `[[command]]`
entries. It is git-ignored; `config.example.toml` is the template.

### Settings

| Key | Default | Meaning |
| --- | --- | --- |
| `device` | `""` | Source name from `--list-devices`; empty = system default |
| `model` | `small.en` | `tiny.en`, `base.en`, `small.en`, `medium.en`, `large-v3`, `distil-large-v3` |
| `compute_type` | `int8` | `int8` for CPU, `float16` for a CUDA GPU |
| `language` | `en` | Transcription language |
| `wake_word` | `""` | If set, only sentences starting with it are acted on |
| `silence_ms` | `700` | Pause length that ends a sentence |
| `max_utterance_s` | `10` | Longest sentence, in seconds; the rest is ignored until you pause |
| `energy_threshold` | `0` | Speech loudness threshold; `0` = auto-calibrate |
| `fuzzy_cutoff` | `0.8` | How close a mishearing must be to count (0-1) |
| `screen` | `[1920, 1080]` | Resolution, used for `"50%"` coordinates |
| `launcher` | `gtk-launch {id}` | Command used by `launch`; `{id}` is the desktop file id |
| `focus_command` | Hyprland, Lua syntax | Command used by `focus`; `{id}` is the window address |
| `beam_size` | `1` | Whisper beam size; higher is slower, slightly more accurate |
| `prompt` | `auto` | Words that bias recognition; `auto` uses your command words |
| `dictation_model` | `small` | Multilingual model for `dictate` commands; `medium` is more accurate, slower |
| `sounds` | `true` | Beep to tell how a command went (see below) |
| `voice` | `espeak-ng` | Shell command that speaks the text on its stdin; empty = never speak |
| `confirm_words` | `["yes", "yes please", "confirm"]` | What confirms a command with `confirm` (see below) |

### Sounds

So you know how a command went without seeing the log:

| Beeps | Meaning |
| --- | --- |
| 2, rising | Done. After "french" alone: speak now |
| 1 | Heard you, but no command matched |
| 4, alternating | Say "yes" to confirm (only if it can't speak the question) |
| 3, falling | Failed: no such app, or a command exited with an error |
| None | Not heard, paused, or said without the `wake_word` |

- "Done" means the command ran without an error, not that a click landed
  where you wanted. `shell` and `launch` commands still running after one
  second count as done.
- Some tools report success even when there was nothing to do. Make `cmd`
  check first, like "close window" does in `config.example.toml`.
- The mic is ignored while a sound plays and for 0.2 s after, so Inumaki
  doesn't hear itself. Wait for the beep before the next command.
- Without a `wake_word`, any speech that isn't a command beeps once. Set a
  `wake_word`, or `sounds = false` to turn all sounds off, speech included.

### Spoken answers

With `espeak-ng` installed, Inumaki also speaks:

- **Answers.** A `say` action runs a command and speaks what it prints, up
  to 200 characters. It beeps "failed" if the command fails, prints
  nothing or takes over 5 seconds.

  ```toml
  [[command]]
  phrases = ["how much battery"]
  actions = [{ type = "say", cmd = "cat /sys/class/power_supply/BAT0/capacity" }]
  ```

- **Apps.** "Opening Firefox" or "Switched to Firefox", or "No app matches
  ..." with what it heard, so you notice when it picked the wrong app.

Speech replaces the "done" beep. The mic is ignored while it speaks, so an
answer can't be interrupted.

For another voice, set `voice` to any shell command that reads text on
stdin, plays it and exits when done. Without one, you only get beeps.

### Commands

```toml
# Fixed phrases
[[command]]
phrases = ["top left", "mouse top left"]
actions = [{ type = "move", x = "1%", y = "1%" }]

# Regex with a captured placeholder
[[command]]
pattern = '^(?:open|launch|start) (?:the )?(?P<app>.+)$'
actions = [{ type = "launch", app = "{app}" }]

# Several actions in a row
[[command]]
phrases = ["copy that"]
actions = [
  { type = "click", button = "left", count = 2 },
  { type = "key", keys = "29:1 46:1 46:0 29:0" },  # Ctrl+C
]
```

- `phrases` match anywhere in what you said; `pattern` is a Python regex
  on the lowercased, punctuation-free transcript. Add `raw = true` to match
  Whisper's original text instead (keeps casing and punctuation).
- Named groups like `(?P<app>...)` fill `{app}` in the actions. Any other
  braces are left as they are.
- In shell commands (`cmd`, `confirm`), write `"{text}"` with double quotes
  to keep it as one argument. It becomes a shell variable there, so what you
  say never runs as code, but it doesn't work inside single quotes.
- Priority: a phrase equal to the whole sentence, then patterns, then
  phrases contained in the sentence, then fuzzy matches.

### Confirming risky commands

Add `confirm` to a command that does damage when misheard:

```toml
[[command]]
phrases = ["shut down the computer"]
confirm = "echo 'Shut down?'"
actions = [{ type = "shell", cmd = "systemctl poweroff" }]
```

- `confirm` is a shell command. Inumaki speaks what it prints, then runs
  the actions only if the next thing you say, within 10 seconds, is exactly
  one of the `confirm_words`. No `wake_word` is needed for that answer.
- Anything else cancels, and is handled as a normal command.
- The question can say what is at stake: "close window" asks "Close
  firefox?". It is checked again after your "yes", and if it has changed,
  for example because another window got focus, Inumaki asks again.
- If `confirm` fails or prints nothing, the command does not run and beeps
  "failed".
- "again" asks again too.

### Dictating in another language

English models (`*.en`) can't write French, but they do hear a trigger
word like "french". A command with `dictate` uses it as a trigger, then
transcribes the rest of what you said again with `dictation_model`:

```toml
[[command]]
pattern = '^\W*(?:(?:type|write)\W+)?(?:in\W+)?french\b\W*(?P<text>.*?)\.?$'
raw = true
dictate = { language = "fr", after = "french" }
actions = [{ type = "type", text = "{text}" }]
```

Say it in one breath ("french, bonjour à tous"), or say "french",
pause, then speak: if nothing follows the trigger, your next sentence
(within 15 seconds) is transcribed in French as a whole. Saying only a
pause phrase ("stop listening") instead cancels the dictation and pauses.
"in french ..." and "type french ..." work too; keep this command above
the plain "type" one so it matches first.

Pick a trigger the English model knows well: a French word like
"baguette" gets misheard. Trigger words are added to the recognition
hint automatically.

- `language`: Whisper language code (`fr`, `de`, `es`, ...).
- `after`: the trigger word(s); only speech after them is re-transcribed.
- `into`: the placeholder to replace (default `text`).

The second model loads at startup when a `dictate` command exists (about
500 MB more RAM for `small`), and each dictation takes a second or so
longer than English typing. In `--text` mode there is no audio, so the
text is typed as you wrote it.

### Actions

| Type | Fields | Notes |
| --- | --- | --- |
| `move` | `x`, `y` | Absolute; pixels or `"50%"` |
| `move_relative` | `dx`, `dy` | |
| `click` | `button`, `count` | `left`, `right`, `middle` |
| `scroll` | `amount` | Positive scrolls down |
| `type` | `text` | |
| `key` | `keys` | ydotool: `"28:1 28:0"` (keycode:state); xdotool: `"Return"` |
| `shell` | `cmd` | Runs in the background via `sh` |
| `say` | `cmd` | Runs it via `sh` and speaks what it prints |
| `launch` | `app` | Fuzzy-matched against installed `.desktop` files |
| `focus` | `app` | Fuzzy-matched against the apps of open windows (Hyprland) |
| `sleep` | `ms` | |
| `repeat` | | Runs the previous command again, with the same captured text |
| `listening` | `enabled` | `false` pauses: only commands with `enabled = true` still match |

Key codes for ydotool are Linux input event codes, listed in
`/usr/include/linux/input-event-codes.h`.

An unknown action `type`, or an unknown or missing key, stops the script at
startup, so typos in `config.toml` show up immediately.

## Troubleshooting

- **Long delay before commands run.** Check the timing in the log. If
  clips hit `max_utterance_s`, background noise is above the threshold:
  raise `energy_threshold`. If transcription itself is slow, use a smaller
  model (`base.en`).
- **Commands fire during normal conversation.** Say "stop listening"
  before a call or video and "start listening" after, or set a
  `wake_word` so only sentences starting with it count.
- **Absolute mouse moves land in the wrong place (Wayland).** ydotool
  moves the pointer relatively, so pointer acceleration distorts it. Use a
  flat acceleration profile for the ydotool virtual device.
- **"open X" picks the wrong app or none.** Whisper may mishear unusual
  names; add a `phrases` command with a `shell` action for that app.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for how the code is organised.

## License

MIT, see [LICENSE](LICENSE).
