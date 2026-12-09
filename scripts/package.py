"""Build a native DevTerm executable with bundled Zig or system GNU GCC."""
import argparse
import hashlib
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from devterm_build import GNU_MARKER, VERSION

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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=ROOT / ".release")
    parser.add_argument("--toolchain", choices=("zig", "gcc"), default="zig")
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
    subprocess.run(
        [sys.executable, "-m", "PyInstaller", "--noconfirm", "--onefile", "--console",
         "--name", name, "--add-data", f"{payload}:.",
         "--copy-metadata", "tree-sitter", "--copy-metadata", "tree-sitter-c",
         "--copy-metadata", "tree-sitter-cpp",
         "--distpath", str(ROOT / "dist"), "--specpath", str(cache),
         "--workpath", str(cache / "build"), str(ROOT / "devterm.py")],
        check=True,
    )


if __name__ == "__main__":
    main()
