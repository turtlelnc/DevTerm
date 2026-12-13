"""The agent sidebar backend: discover codex.cpp, build its argv and stream a turn."""

import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import sys
import threading
import unicodedata

ROLES = ("you", "codex", "step", "error", "note")
PROMPT_MARK = "› "
MAX_MESSAGES = 400
MISSING = ("codex-cpp was not found. Set DEVTERM_CODEX or install it, "
           "then run chat again.")
ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*\x07")


def text_width(text):
    """Return the terminal cells occupied by text."""
    total = 0
    for character in text:
        if unicodedata.category(character) in {"Mn", "Me"}:
            continue
        total += 2 if unicodedata.east_asian_width(character) in {"W", "F"} else 1
    return total


def plain(text):
    """Remove terminal escape sequences from a line of agent output."""
    return ANSI.sub("", text).replace("\t", "    ").replace("\r", "")


def candidate_names():
    """Return the codex.cpp executable names for this platform."""
    return ("codex-cpp.exe", "codex-cpp") if os.name == "nt" else ("codex-cpp",)


def bundled_dirs():
    """Return the directories that may hold a DevTerm-bundled agent binary."""
    folders = []
    root = getattr(sys, "_MEIPASS", None)
    if root:
        folders.append(Path(root))
    if getattr(sys, "frozen", False):
        folders.append(Path(sys.executable).resolve().parent)
    folders.append(Path(__file__).resolve().parent)
    return [folder for base in folders for folder in (base / "agents", base)]


def resolve_codex():
    """Locate codex.cpp: explicit setting, bundled copy, then PATH."""
    explicit = os.environ.get("DEVTERM_CODEX")
    if explicit:
        path = Path(explicit).expanduser()
        if path.is_file():
            return str(path)
    for folder in bundled_dirs():
        for name in candidate_names():
            candidate = folder / name
            if candidate.is_file():
                return str(candidate)
    for name in candidate_names():
        found = shutil.which(name)
        if found:
            return found
    return None


def session_dir():
    """Return DevTerm's own journal directory, so agent runs never litter a project."""
    from preferences import preferences_path

    folder = preferences_path().parent / "agent"
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    return folder


def agent_argv(binary, root, prompt):
    """Return the codex.cpp argv for one non-interactive turn."""
    argv = [str(binary), "--ui", "plain", "--root", str(root)]
    journal = session_dir()
    if journal is not None:
        argv.extend(["--session-dir", str(journal)])
    argv.append(str(prompt))
    return argv


def wrap(text, width):
    """Wrap one line of agent output to width cells, breaking long words."""
    width = max(8, int(width))
    words = text.split(" ")
    rows, current = [], ""
    for word in words:
        candidate = word if not current else current + " " + word
        if text_width(candidate) <= width or not current:
            if text_width(candidate) > width:
                piece = ""
                for character in word:
                    if text_width(piece + character) > width:
                        rows.append(piece)
                        piece = character
                    else:
                        piece += character
                current = piece
                continue
            current = candidate
        else:
            rows.append(current)
            current = word
    rows.append(current)
    return rows


def transcript_rows(messages, width, rows):
    """Return the tail of the transcript as (text, style) rows that fit rows cells."""
    painted = []
    for role, text in messages:
        if painted:
            painted.append(("", None))
        style = {"you": "you", "step": "dim", "note": "dim", "error": "error"}.get(role)
        prefix = PROMPT_MARK if role == "you" else ""
        pieces = wrap(text, max(8, width - text_width(prefix))) if text else [""]
        for position, piece in enumerate(pieces):
            painted.append(((prefix if position == 0 else " " * text_width(prefix)) + piece, style))
    return painted[-rows:] if rows > 0 else []


class AgentSession:
    """One long-lived chat with the embedded codex.cpp agent."""

    def __init__(self):
        self.messages = []
        self.inbox = queue.Queue()
        self.process = None
        self.reader = None
        self.working = False
        self.binary = None
        self.root = Path.cwd()

    def add(self, role, text):
        """Append one transcript message, keeping the transcript bounded."""
        self.messages.append((role, plain(str(text))))
        del self.messages[:-MAX_MESSAGES]

    def start(self, prompt, root, binary=None):
        """Start one agent turn, returning False when the agent is unavailable."""
        if self.working:
            return False
        self.binary = binary or resolve_codex()
        self.root = Path(root)
        if not self.binary:
            self.add("error", MISSING)
            return False
        argv = agent_argv(self.binary, self.root, prompt)
        environment = dict(os.environ, NO_COLOR="1", CLICOLOR="0", FORCE_COLOR="0", TERM="dumb")
        try:
            self.process = subprocess.Popen(
                argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                errors="replace", bufsize=1, env=environment,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
            )
        except OSError as error:
            self.add("error", f"codex-cpp could not start: {error}")
            self.process = None
            return False
        self.working = True
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()
        return True

    def _read(self):
        stream = self.process.stdout if self.process else None
        if stream is not None:
            for line in stream:
                self.inbox.put(line.rstrip("\n"))
        code = self.process.wait() if self.process else -1
        self.inbox.put(("done", code))

    def poll(self):
        """Move pending agent output into the transcript; report whether it changed."""
        changed = False
        while True:
            try:
                item = self.inbox.get_nowait()
            except queue.Empty:
                break
            changed = True
            if isinstance(item, tuple) and item[0] == "done":
                code = item[1]
                self.working = False
                self.add("error" if code else "note",
                         f"Codex exited with status {code}." if code else "Codex finished.")
            elif item.strip():
                self.add("codex", item)
        return changed

    def cancel(self):
        """Stop the running turn without leaving the editor."""
        process = self.process
        if process is not None and process.poll() is None:
            try:
                process.terminate()
            except OSError:
                pass
        self.add("note", "Codex cancelled.")

    def close(self):
        """Terminate any running turn and release the child process."""
        process = self.process
        if process is not None and process.poll() is None:
            try:
                process.kill()
            except OSError:
                pass
        self.process = None
        self.working = False
