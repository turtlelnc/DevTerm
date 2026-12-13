"""Exercise the command palette, bracketed paste, reading mode and the agent pane."""
import os
from pathlib import Path
import sys
import tempfile

import pexpect

TIMEOUT = 120


def spawn(command, arguments, env):
    return pexpect.spawn(command[0], [*command[1:], *arguments], env=env,
                         encoding="utf-8", timeout=TIMEOUT, dimensions=(30, 100))


def environment():
    env = dict(os.environ, TERM="xterm-256color")
    env.pop("DISPLAY", None)
    env.pop("WAYLAND_DISPLAY", None)
    env.pop("DEVTERM_CODEX", None)
    return env


def palette(command, env):
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "palette.c"
        with spawn(command, [str(source)], env) as app:
            app.expect_exact("New file")
            app.send("\x1b[112;6u")
            app.expect_exact("New file")
            app.expect_exact("Settings")
            app.send("settings")
            app.send("\r")
            app.expect_exact("Compiler flags")
            app.send("\x1b")
            app.expect_exact("Commands")
            app.sendcontrol("q")
            app.expect(pexpect.EOF)
            app.close()
            assert app.exitstatus == 0, app.exitstatus


def bracketed_paste(command, env):
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "paste.c"
        with spawn(command, [str(source)], env) as app:
            app.expect_exact("New file")
            app.send("\x1b[200~int first;\nint second;\x1b[201~")
            app.sendcontrol("s")
            app.expect_exact("Saved")
            app.sendcontrol("q")
            app.expect(pexpect.EOF)
            app.close()
            assert app.exitstatus == 0, app.exitstatus
        text = source.read_text()
        assert text == "int first;\nint second;", repr(text)


def clipboard_key(command, env):
    if any(os.environ.get(name) for name in ("WAYLAND_DISPLAY", "DISPLAY")):
        return
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "clip.c"
        with spawn(command, [str(source)], env) as app:
            app.expect_exact("New file")
            app.send("\x16")
            app.expect_exact("Clipboard unavailable")
            app.sendcontrol("q")
            app.expect(pexpect.EOF)
            app.close()
            assert app.exitstatus == 0, app.exitstatus


def reading(command, env):
    with tempfile.TemporaryDirectory() as folder:
        notes = Path(folder) / "notes.md"
        notes.write_text("# Preview title\n\n- first\n- second\n", encoding="utf-8")
        with spawn(command, ["--reading", str(notes)], env) as app:
            app.expect_exact("notes.md")
            app.expect_exact("Preview title")
            app.send("\x1b")
            app.expect_exact("[notes.md]")
            app.sendcontrol("q")
            app.expect(pexpect.EOF)
            app.close()
            assert app.exitstatus == 0, app.exitstatus


def sidebar(command, env):
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "chat.c"
        with spawn(command, ["--chat", str(source)], env) as app:
            app.expect_exact("Agent")
            app.expect_exact("Working in")
            app.send("\x1b")
            app.expect_exact("Commands")
            app.sendcontrol("q")
            app.expect(pexpect.EOF)
            app.close()
            assert app.exitstatus == 0, app.exitstatus


def main():
    command = sys.argv[1:] or [sys.executable, str(Path(__file__).resolve().parents[1] / "devterm.py")]
    env = environment()
    for scenario in (palette, bracketed_paste, clipboard_key, reading, sidebar):
        print(f"{scenario.__name__}", flush=True)
        scenario(command, env)
    print("FEATURES-OK")


if __name__ == "__main__":
    main()
