"""Project configuration, bundled toolchain, and shared build command."""
from functools import lru_cache
import json
import os
import platform
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile

CONFIG = "devterm.json"
VERSION = "0.15.2"
GNU_MARKER = "devterm-gnu-toolchain"
C_SOURCES = {".c"}
CPP_SOURCES = {".C", ".cpp", ".cc", ".cxx"}
HEADERS = {".h", ".hh", ".hpp", ".hxx"}
FIELDS = {"sources", "name", "c_flags", "cpp_flags", "link_flags"}


class BuildError(Exception):
    pass


def project_file(source):
    for folder in (source.parent, *source.parent.parents):
        candidate = folder / CONFIG
        if candidate.is_file():
            return candidate
    return source.parent / CONFIG


def default_config(source):
    return {
        "name": source.stem if re.fullmatch(r"[\w-]+", source.stem) else "program",
        "sources": [source.name],
        "c_flags": ["-std=c17", "-Wall", "-Wextra", "-g"],
        "cpp_flags": ["-std=c++17", "-Wall", "-Wextra", "-g"],
        "link_flags": [],
    }


def read_config(source):
    explicit = source.name == CONFIG
    config_path = source if explicit else project_file(source)
    root = source.parent
    sources = [source.resolve()]
    settings = default_config(source)
    if config_path.exists():
        try:
            loaded = json.loads(config_path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as error:
            raise BuildError(f"{config_path}: {error}") from error
        if not isinstance(loaded, dict) or loaded.keys() - FIELDS or "sources" not in loaded:
            raise BuildError(f"{config_path}: expected sources and optional name, c_flags, cpp_flags, link_flags")
        entries = loaded["sources"]
        if not isinstance(entries, list) or not all(
            isinstance(entry, str) and entry and "\0" not in entry for entry in entries
        ):
            raise BuildError(f"{config_path}: sources must be an array of nonempty strings")
        listed = [(config_path.parent / entry).resolve() for entry in entries]
        if explicit or source.suffix in HEADERS or sources[0] in listed:
            settings.update(loaded)
            root = config_path.parent
            sources = listed
    elif explicit:
        raise BuildError(f"Save {config_path} before building")
    name = settings["name"]
    if not isinstance(name, str) or not re.fullmatch(r"[\w-]+", name):
        raise BuildError("Project name must contain only letters, numbers, underscores or hyphens")
    for field in ("c_flags", "cpp_flags", "link_flags"):
        values = settings[field]
        if not isinstance(values, list) or not all(isinstance(v, str) and v and "\0" not in v for v in values):
            raise BuildError(f"{field} must be an array of nonempty strings")
    if not sources or len(sources) != len(set(sources)):
        raise BuildError("List at least one source file and list each file once")
    for entry in sources:
        if entry.suffix not in C_SOURCES | CPP_SOURCES or not entry.is_file():
            raise BuildError(f"Expected an existing C or C++ source file: {entry}")
    return root, settings, sources


def file_options_path(source):
    return source.parent / ".devterm" / f"{source.name}.json"


def file_build_options(source):
    path = file_options_path(source)
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise BuildError(f"{path}: {error}") from error
    if not isinstance(settings, dict) or settings.keys() - {"compile_flags", "link_flags"}:
        raise BuildError(f"Invalid build settings in {path}")
    for flags in settings.values():
        if not isinstance(flags, list) or not all(isinstance(arg, str) and arg and "\0" not in arg for arg in flags):
            raise BuildError(f"Invalid compiler or linker flags in {path}")
    return settings


def save_file_build_options(source, settings):
    path = file_options_path(source)
    path.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as staging:
        temporary = Path(staging) / path.name
        temporary.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
        temporary.replace(path)


def bundled_compiler(*, quiet=False):
    bundle = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
    if getattr(sys, "frozen", False) and (bundle / GNU_MARKER).is_file():
        return None
    archives = list(bundle.glob("zig-*" + VERSION + ".*")) if getattr(sys, "frozen", False) else []
    if not archives:
        if getattr(sys, "frozen", False):
            raise BuildError("The bundled Zig compiler is missing")
        return None
    archive = archives[0]
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Caches"
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    cache = base / "devterm" / "toolchains"
    folder = archive.name.removesuffix(".tar.xz").removesuffix(".zip")
    destination = cache / folder
    executable = "zig.exe" if os.name == "nt" else "zig"
    if not (destination / executable).is_file():
        cache.mkdir(parents=True, exist_ok=True)
        if not quiet:
            print(f"Installing the bundled Zig {VERSION} toolchain into {cache}…", flush=True)
        with tempfile.TemporaryDirectory(dir=cache) as staging:
            if archive.suffix == ".zip":
                with zipfile.ZipFile(archive) as package:
                    package.extractall(staging)
            else:
                with tarfile.open(archive) as package:
                    package.extractall(staging, filter="data")
            extracted = Path(staging) / folder
            if not (extracted / executable).is_file() or not (extracted / "lib").is_dir():
                raise BuildError("The bundled toolchain archive is incomplete")
            try:
                extracted.rename(destination)
            except OSError:
                if not (destination / executable).is_file():
                    raise
    return str(destination / executable)


def is_gnu_compiler(executable, cpp):
    try:
        result = subprocess.run(
            [executable, "-dM", "-E", "-x", "c++" if cpp else "c", "-"], input="",
            capture_output=True, text=True, errors="replace", timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    macros = result.stdout
    return result.returncode == 0 and "#define __GNUC__ " in macros and "#define __clang__ " not in macros


@lru_cache(maxsize=2)
def gnu_compiler(cpp):
    name, variable = ("g++", "DEVTERM_GXX") if cpp else ("gcc", "DEVTERM_GCC")
    override = os.environ.get(variable)
    if override:
        candidate = shutil.which(override)
        if candidate and is_gnu_compiler(candidate, cpp):
            return candidate
        raise BuildError(f"{variable} must point to a working GNU {name} executable")

    candidate = shutil.which(name)
    if candidate and is_gnu_compiler(candidate, cpp):
        return candidate
    folders = [Path(folder) for folder in os.get_exec_path()]
    if sys.platform == "darwin":
        folders.extend((Path("/opt/homebrew/bin"), Path("/usr/local/bin")))
    for folder in dict.fromkeys(folders):
        versioned = []
        for entry in folder.glob(f"{name}-*"):
            version = re.fullmatch(rf"{re.escape(name)}-(\d+)(?:\.exe)?", entry.name)
            if version:
                versioned.append((int(version[1]), entry))
        for _, entry in sorted(versioned, reverse=True):
            if is_gnu_compiler(str(entry), cpp):
                return str(entry)
    raise BuildError(f"GNU {name} was not found. Install GCC or set {variable} to the GNU executable.")


def driver(zig, cpp):
    if zig:
        target = []
        if sys.platform == "darwin":
            # Use the deployment target covered by Zig's bundled macOS system libraries.
            architecture = {"arm64": "aarch64", "x86_64": "x86_64"}[platform.machine()]
            target = ["-target", f"{architecture}-macos.15.0"]
        elif os.name == "nt":
            target = ["-target", "x86_64-windows-gnu"]
        return [zig, "c++" if cpp else "cc", *target]
    return [gnu_compiler(cpp)]


def invoke(command, root):
    result = subprocess.run(command, cwd=root)
    if result.returncode:
        raise BuildError(f"Build failed (exit {result.returncode})")


def build(source, *, single_file=False):
    source = source.absolute()
    if single_file:
        if source.suffix not in C_SOURCES | CPP_SOURCES or not source.is_file():
            raise BuildError(f"Expected an existing C or C++ source file: {source}")
        root, sources = source.parent, [source]
        settings = default_config(source)
        options = file_build_options(source)
        flag_key = "c_flags" if source.suffix in C_SOURCES else "cpp_flags"
        settings[flag_key] += options.get("compile_flags", [])
        settings["link_flags"] = options.get("link_flags", [])
    else:
        root, settings, sources = read_config(source)
    zig = bundled_compiler()
    output = root / ".devterm" / "build"
    output.mkdir(parents=True, exist_ok=True)
    filename = settings["name"] + (".exe" if os.name == "nt" else "")
    executable = output / filename
    print(f"Building {settings['name']} ({len(sources)} source file(s))…")
    print("Sources:", *(str(entry) for entry in sources), sep="\n  ", flush=True)
    with tempfile.TemporaryDirectory(dir=output) as work:
        objects = []
        uses_cpp = False
        for index, entry in enumerate(sources):
            cpp = entry.suffix in CPP_SOURCES
            uses_cpp |= cpp
            obj = Path(work) / f"{index}.o"
            flags = settings["cpp_flags" if cpp else "c_flags"]
            compiler = driver(zig, cpp)
            print(f"Compiler: {' '.join(compiler)}", flush=True)
            invoke([*compiler, *flags, "-c", str(entry), "-o", str(obj)], root)
            objects.append(str(obj))
        staged = Path(work) / filename
        invoke([*driver(zig, uses_cpp), *objects, *settings["link_flags"], "-o", str(staged)], root)
        staged.replace(executable)
    print(f"Built {executable}", flush=True)
    return executable, root


def run(source, *, single_file=False):
    executable, root = build(source, single_file=single_file)
    print("\nRunning…\n", flush=True)
    return subprocess.run([str(executable)], cwd=root).returncode
