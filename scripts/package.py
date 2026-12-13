"""Build a native DevTerm executable with bundled Zig or system GNU GCC."""
import argparse
import hashlib
import os
from pathlib import Path
import platform
import shutil
import stat
import subprocess
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from devterm_build import GNU_MARKER, VERSION

# The agent pane runs the codex.cpp build shipped with DevTerm, so every release
# stays a single download. Assets are pinned by tag and checked against the
# release's own SHA256SUMS file before they are embedded.
CODEX_TAG = "v2026.11.21.2"
CODEX_ASSETS = {
    "x86_64-linux": "codex-cpp-linux-x64",
    "aarch64-linux": "codex-cpp-linux-arm64",
    "x86_64-macos": "codex-cpp-macos-x64",
    "aarch64-macos": "codex-cpp-macos-arm64",
    "x86_64-windows": "codex-cpp-windows-x64.exe",
}
CODEX_DIRECTORY = "agents"

CHECKSUMS = {
    "x86_64-linux": "02aa270f183da276e5b5920b1dac44a63f1a49e55050ebde3aecc9eb82f93239",
    "aarch64-linux": "958ed7d1e00d0ea76590d27666efbf7a932281b3d7ba0c6b01b0ff26498f667f",
    "x86_64-macos": "375b6909fc1495d16fc2c7db9538f707456bfc3373b14ee83fdd3e22b3d43f7f",
    "aarch64-macos": "3cc2bab367e185cdfb27501c4b30b1b0653c28d9f73df8dc91488e66ece5fa6b",
    "x86_64-windows": "3a0ed1e8799a2f8ce2a6e6290a9ff22e6906f8227865911fb7ddedc3cc14cb0c",
}


def native_target():
    machine = platform.machine().lower()
    machine = {"amd64": "x86_64", "arm64": "aarch64"}.get(machine, machine)
    system = {"darwin": "macos", "win32": "windows"}.get(sys.platform, sys.platform)
    return f"{machine}-{system}"


def checksum(path):
    with path.open("rb") as archive:
        return hashlib.file_digest(archive, "sha256").hexdigest()


def zig_archive(cache, target, parser):
    suffix = "zip" if sys.platform == "win32" else "tar.xz"
    archive = cache / f"zig-{target}-{VERSION}.{suffix}"
    expected = CHECKSUMS[target]
    if not archive.is_file() or checksum(archive) != expected:
        incomplete = archive.with_suffix(".partial")
        url = f"https://ziglang.org/download/{VERSION}/{archive.name}"
        try:
            print(f"Downloading {url}", flush=True)
            with urllib.request.urlopen(url, timeout=60) as response, incomplete.open("wb") as output:
                shutil.copyfileobj(response, output)
            if checksum(incomplete) != expected:
                parser.error(f"SHA-256 mismatch for {archive.name}")
            incomplete.replace(archive)
        finally:
            incomplete.unlink(missing_ok=True)
    return archive


def codex_asset(cache, target):
    """Download the codex.cpp agent for target and return its path, or None."""
    name = "codex-cpp.exe" if target.endswith("windows") else "codex-cpp"
    try:
        cache.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        print(f"Could not create {cache}: {error}", flush=True)
        return None
    binary = cache / name
    if binary.is_file() and binary.stat().st_size:
        return binary
    asset = CODEX_ASSETS[target]
    base = f"https://github.com/turtlelnc/Codex.cpp/releases/download/{CODEX_TAG}"
    incomplete = cache / f"{name}.partial"
    try:
        with urllib.request.urlopen(f"{base}/SHA256SUMS.txt", timeout=60) as response:
            published = response.read().decode("utf-8", "replace")
        expected = None
        for line in published.splitlines():
            fields = line.split()
            if len(fields) == 2 and fields[1].lstrip("*") == asset:
                expected = fields[0]
                break
        if expected is None:
            print(f"No checksum published for {asset}", flush=True)
            return None
        print(f"Downloading {base}/{asset}", flush=True)
        with urllib.request.urlopen(f"{base}/{asset}", timeout=300) as response, incomplete.open("wb") as output:
            shutil.copyfileobj(response, output)
        if checksum(incomplete) != expected:
            print(f"SHA-256 mismatch for {asset}", flush=True)
            return None
        incomplete.replace(binary)
        binary.chmod(binary.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        return binary
    except (OSError, ValueError) as error:
        print(f"Could not embed the codex.cpp agent: {error}", flush=True)
        return None
    finally:
        incomplete.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=ROOT / ".release")
    parser.add_argument("--toolchain", choices=("zig", "gcc"), default="zig")
    parser.add_argument("--codex", choices=("auto", "never"), default="auto",
                        help="embed the codex.cpp agent when it can be downloaded")
    args = parser.parse_args()
    target = native_target()
    if target not in CHECKSUMS:
        parser.error(f"unsupported build host: {target}")
    cache = args.cache.resolve()
    cache.mkdir(parents=True, exist_ok=True)
    if args.toolchain == "gcc":
        payload = cache / GNU_MARKER
        payload.write_text("Use system GNU GCC/G++\n", encoding="utf-8")
        name = f"devterm-gcc-{target}"
    else:
        payload = zig_archive(cache, target, parser)
        name = f"devterm-{target}"
    extra = []
    if args.codex == "auto":
        agent = codex_asset(cache, target)
        if agent is None:
            print("The agent pane will look for codex-cpp on PATH instead.", flush=True)
        else:
            extra = ["--add-binary", f"{agent}{os.pathsep}{CODEX_DIRECTORY}"]
            print(f"Embedding {agent.name} ({agent.stat().st_size // 1024} KiB)", flush=True)
    subprocess.run(
        [sys.executable, "-m", "PyInstaller", "--noconfirm", "--onefile", "--console",
         "--name", name, "--add-data", f"{payload}:.", *extra,
         "--copy-metadata", "tree-sitter", "--copy-metadata", "tree-sitter-c",
         "--copy-metadata", "tree-sitter-cpp",
         "--distpath", str(ROOT / "dist"), "--specpath", str(cache),
         "--workpath", str(cache / "build"), str(ROOT / "devterm.py")],
        check=True,
    )


if __name__ == "__main__":
    main()
