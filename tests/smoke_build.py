"""Test single and mixed-language builds using the CLI or a release executable."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def main():
    command = sys.argv[1:]
    if not command:
        command = [sys.executable, str(Path(__file__).resolve().parents[1] / "devterm.py")]
    check_gnu = ""
    if os.environ.get("DEVTERM_EXPECT_GNU") == "1":
        check_gnu = '#if !defined(__GNUC__) || defined(__clang__)\n#error Expected GNU GCC\n#endif\n'
    with tempfile.TemporaryDirectory(prefix="devterm smoke ") as folder:
        folder = Path(folder)
        env = dict(os.environ, XDG_CACHE_HOME=str(folder / "cache"), LOCALAPPDATA=str(folder / "cache"))
        c = folder / "main.c"
        c.write_text(check_gnu + '#include <stdio.h>\nint main(void) { puts("DEVTERM-C-OK"); }\n', encoding="utf-8")
        result = subprocess.run([*command, "--run", str(c)], cwd=folder, env=env,
                                capture_output=True, text=True, timeout=600)
        assert result.returncode == 0 and "DEVTERM-C-OK" in result.stdout, result
        source = folder / "source files"
        source.mkdir()
        c.unlink()
        (source / "helper.c").write_text(
            "int helper(void) { return 42; }\n", encoding="utf-8")
        cpp = source / "main.cpp"
        cpp.write_text(
            check_gnu + '#include <iostream>\nextern "C" int helper(void);\n'
            'int main() { int n; std::cin >> n; std::cout << "DEVTERM-MIXED-" << (helper()+n); }\n',
            encoding="utf-8")
        config = folder / "devterm.json"
        config.write_text(json.dumps({
            "name": "smoke",
            "sources": ["source files/helper.c", "source files/main.cpp"],
            "cpp_flags": ["-std=c++17", "-Wall"],
        }), encoding="utf-8")
        result = subprocess.run([*command, "--run", str(cpp)], cwd=folder, env=env,
                                input="1\n", capture_output=True, text=True, timeout=600)
        assert result.returncode == 0 and "DEVTERM-MIXED-43" in result.stdout, result
        executable = folder / ".devterm" / "build" / ("smoke.exe" if os.name == "nt" else "smoke")
        assert executable.is_file()
        standalone_dir = folder / "Downloads" / "tx"
        standalone_dir.mkdir(parents=True)
        standalone = standalone_dir / "codex_sig_fixed.cpp"
        standalone.write_text('#include <cstdio>\nint main() { std::puts("STANDALONE-OK"); }\n',
                              encoding="utf-8")
        result = subprocess.run([*command, "--run", str(standalone)], cwd=folder, env=env,
                                capture_output=True, text=True, timeout=600, input="1\n")
        assert result.returncode == 0 and "STANDALONE-OK" in result.stdout, result
        assert "DEVTERM-MIXED" not in result.stdout and str(standalone.resolve()) in result.stdout, result
        filename = standalone.stem + (".exe" if os.name == "nt" else "")
        assert (standalone_dir / ".devterm" / "build" / filename).is_file()
        cpp.write_text("this will not compile\n", encoding="utf-8")
        failure = subprocess.run([*command, "--run", str(config)], cwd=folder, env=env,
                                 capture_output=True, text=True, timeout=600)
        assert failure.returncode != 0 and "DEVTERM-MIXED" not in failure.stdout, failure
        assert executable.is_file()
    print("Single C, mixed C/C++, interactive input, and build failure checks passed.")


if __name__ == "__main__":
    main()
