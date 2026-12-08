"""User-wide editor preferences."""
import json
import os
from pathlib import Path
import sys
import tempfile

OPTIONS = {
    "line_numbers": ("Line numbers", True),
    "completion": ("Show completions while typing", True),
    "pairs": ("Pair brackets and quotes", True),
    "indent": ("Auto-indent new lines", True),
    "indent_width": ("Spaces per indentation level", 4),
    "soft_tabs": ("Insert spaces when pressing Tab", False),
    "highlight": ("Syntax colors", True),
    "mouse": ("Mouse clicks move the cursor", True),
}


def preferences_path():
    if os.environ.get("XDG_CONFIG_HOME"):
        base = Path(os.environ["XDG_CONFIG_HOME"])
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    elif os.name == "nt":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    else:
        base = Path.home() / ".config"
    return base / "devterm" / "editor.json"


def load_preferences():
    try:
        saved = json.loads(preferences_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    if not isinstance(saved, dict):
        saved = {}
    options = {}
    for name, (_, default) in OPTIONS.items():
        value = saved.get(name, default)
        valid = isinstance(value, bool) if isinstance(default, bool) else type(value) is int and 1 <= value <= 8
        options[name] = value if valid else default
    return options


def save_preferences(options):
    path = preferences_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as staging:
        temporary = Path(staging) / path.name
        temporary.write_text(json.dumps(options, indent=2) + "\n", encoding="utf-8")
        temporary.replace(path)
