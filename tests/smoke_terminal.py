"""Exercise editing, shortcut handling, settings, and compilation in a PTY."""
import os
from pathlib import Path
import sys
import tempfile

import pexpect

# The packaged compiler can build its runtime libraries on the first invocation.
BUILD_TIMEOUT = 180


def main():
    command = sys.argv[1:] or [
        sys.executable, str(Path(__file__).resolve().parents[1] / "devterm.py"),
    ]
    env = dict(os.environ, TERM="xterm-256color")
    env.pop("DISPLAY", None)
    env.pop("WAYLAND_DISPLAY", None)
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / "hello.c"
        with pexpect.spawn(command[0], [*command[1:], str(source)],
                           env=env, encoding="utf-8", timeout=120) as app:
            app.expect_exact("New file")
            app.send('#include <stdio.h>\rint main(void) { puts("TERMINAL-OK"); }\r')
            app.send("\x1bs")
            app.expect_exact("Saved")
            assert "puts" in source.read_text()
            app.send("\x1b,")
            app.expect_exact("Compiler flags")
            app.sendline("")
            app.expect_exact("Extra compiler flags")
            app.sendline("-O1")
            app.expect_exact("Build settings saved")
            assert "-O1" in (source.parent / ".devterm" / "hello.c.json").read_text()
            app.send("\x1bb")
            app.expect_exact("Build succeeded", timeout=BUILD_TIMEOUT)
            app.expect_exact("Press Enter")
            app.sendline("")
            app.expect_exact("Build succeeded")
            app.send("\x1br")
            app.expect_exact("TERMINAL-OK")
            app.expect_exact("Press Enter")
            app.sendline("")
            app.expect_exact("Program exited (0)")
            app.send("broken")
            app.sendcontrol("q")
            app.expect_exact("Unsaved changes")
            app.sendline("n")
            app.expect(pexpect.EOF)
            app.close()
            assert app.exitstatus == 0
            assert "broken" not in source.read_text()
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / "pairs.cpp"
        with pexpect.spawn(command[0], [*command[1:], str(source)],
                           env=env, encoding="utf-8", timeout=120) as app:
            app.expect_exact("New file")
            app.send("if(x){\rwchar_\t value;")
            app.sendcontrol("s")
            app.expect_exact("Saved")
            assert source.read_text() == "if(x){\n    wchar_t value;\n}"
            app.send("\r// { pairs?\r")
            app.send("\x1b[200~int k[] = {\n  42,\n};\x1b[201~")
            app.sendcontrol("s")
            app.expect_exact("Saved")
            assert source.read_text() == "if(x){\n    wchar_t value;\n    // { pairs?\n    int k[] = {\n  42,\n};\n}"
            app.sendcontrol("q")
            app.expect(pexpect.EOF)
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / "menu.cpp"
        source.write_text("int calculate();\nint capacity;\n", encoding="utf-8")
        with pexpect.spawn(command[0], [*command[1:], str(source)],
                           env=env, encoding="utf-8", timeout=10) as app:
            app.expect_exact("Opened")
            app.send("\x1bOB\x1bOBca")
            app.expect_exact("fn  calculate")
            app.expect_exact("var  capacity")
            app.send("\x1b")
            app.expect(pexpect.TIMEOUT, timeout=0.3)
            app.send("\t")
            app.sendcontrol("s")
            app.expect_exact("Saved")
            assert source.read_text().endswith("\nca\t")
            app.send("\x7fp")
            app.expect_exact("var  capacity")
            app.send("\t\r#incl")
            app.expect_exact("pp  include <header>")
            app.send("\x1bOB\t")
            app.sendcontrol("s")
            app.expect_exact("Saved")
            assert source.read_text().endswith('capacity\n#include ""')
            app.sendcontrol("q")
            app.expect(pexpect.EOF)
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / "selection.txt"
        source.write_text("alpha\nbeta", encoding="utf-8")
        with pexpect.spawn(command[0], [*command[1:], str(source)],
                           env=env, encoding="utf-8", timeout=10) as app:
            app.expect_exact("Opened")
            app.sendcontrol("c")
            app.expect_exact("\x1b]52;c;YWxwaGEK\x07")
            app.send("\x1bOB")
            app.sendcontrol("c")
            app.expect_exact("\x1b]52;c;YmV0YQ==\x07")
            app.send("\x1bOA")
            app.send("\x1b[F\x1b[1;2D\x1b[1;2D")
            app.send("XX")
            app.send("\x1b[1;9D\x1b[1;2F\x7f")
            app.send("\x1b[1;2C\x1b[1;2C")
            app.send("\x1b[200~Z\x1b[201~")
            app.send("\x1b[1;9C!")
            app.sendcontrol("s")
            app.expect_exact("Saved")
            assert source.read_text() == "Zeta!"
            app.send("\x1b[1;10D?")
            app.sendcontrol("s")
            app.expect_exact("Saved")
            assert source.read_text() == "?"
            app.send("\x1b[200~\r    code\x1b[201~")
            app.send("\x1b[1;9D!")
            app.send("\x1b[1;9D\x1b[1;9D>")
            app.sendcontrol("s")
            app.expect_exact("Saved")
            assert source.read_text() == "?\n>    !code"
            app.sendcontrol("q")
            app.expect(pexpect.EOF)
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / "enhanced.c"
        with pexpect.spawn(command[0], [*command[1:], str(source)],
                           env=env, encoding="utf-8", timeout=10) as app:
            app.expect_exact("\x1b[?u")
            app.send("\x1b[?0u")
            app.expect_exact("\x1b[>1u")
            app.send("int main(void) { return 0; }")
            app.send("\x1b[115;9u")
            app.expect_exact("Saved")
            assert source.read_text() == "int main(void) { return 0; }"
            app.send("\x1b[98;9u")
            app.expect_exact("\x1b[<1u")
            app.expect_exact("Build succeeded", timeout=BUILD_TIMEOUT)
            app.expect_exact("Press Enter")
            app.sendline("")
            app.expect_exact("\x1b[>1u")
            target = Path(directory) / "source file.cpp"
            target.write_text("int answer = 42;\n", encoding="utf-8")
            app.send("\x1b[111;9u")
            app.expect_exact("Open file")
            app.sendline(str(target).replace(" ", "\\ "))
            app.expect_exact("Opened")
            app.send("\x1bo")
            app.expect_exact("Open file")
            app.sendline(str(target.with_name("typo.cpp")))
            app.expect_exact("File not found")
            app.sendline("n")
            app.sendcontrol("f")
            app.expect_exact("Find in this file")
            app.sendline("answer")
            app.expect_exact("F3 next match")
            assert not target.with_name("typo.cpp").exists()
            app.send("\x1b[113;5u")
            app.expect_exact("\x1b[<1u")
            app.expect(pexpect.EOF)
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / "imports.cpp"
        header = source.with_name("acme.hpp")
        nested = source.with_name("nested.hpp")
        header.write_text('#include "nested.hpp"\nint acme_call();\n', encoding="utf-8")
        nested.write_text("int acme_count;\n", encoding="utf-8")
        with pexpect.spawn(command[0], [*command[1:], str(source)],
                           env=env, encoding="utf-8", timeout=15) as app:
            app.expect_exact("New file")
            app.send('#include "acme.hpp"\racme_')
            app.expect_exact("fn  acme_call")
            app.expect_exact("var  acme_count")
            app.send("\t")
            app.send("\x1b[1;10D")
            app.send("\x1bc")
            app.expect_exact("\x1b]52;c;YWNtZV9jYWxs\x07")
            app.sendcontrol("s")
            app.expect_exact("aved")
            assert source.read_text() == '#include "acme.hpp"\nacme_call'
            app.sendcontrol("q")
            app.expect(pexpect.EOF)
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        first = root / "first.cpp"
        second = root / "second.cpp"
        first.write_text("    alpha beta\n", encoding="utf-8")
        second.write_text('#include <cstdio>\nint main() { puts("ACTIVE-ONLY"); }', encoding="utf-8")
        (root / "devterm.json").write_text('{"sources":["first.cpp","second.cpp"]}', encoding="utf-8")
        with pexpect.spawn(command[0], [*command[1:], str(first)],
                           env=env, encoding="utf-8", timeout=25) as app:
            app.expect_exact("Opened")
            app.send("\x1b[F\x1b[1;10:1D\x1b[57350;10uX")
            app.sendcontrol("o")
            app.expect_exact("Open file")
            app.sendline(str(second))
            app.expect_exact("Opened")
            app.sendcontrol("f")
            app.expect_exact("Find in this file")
            app.sendline("ACTIVE-ONLY")
            app.expect_exact("F3 next match")
            app.sendcontrol("r")
            app.expect_exact("Running", timeout=BUILD_TIMEOUT)
            app.expect_exact("ACTIVE-ONLY")
            app.expect_exact("Press Enter")
            app.sendline("")
            app.expect_exact("Program exited (0)")
            app.sendcontrol("p")
            app.expect_exact("Opened")
            app.sendcontrol("s")
            app.expect_exact("Saved")
            assert first.read_text() == "X\n"
            app.sendcontrol("q")
            app.expect(pexpect.EOF)
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        source = root / "mouse.txt"
        source.write_text("first\nsecond", encoding="utf-8")
        prefs = root / "preferences"
        with pexpect.spawn(command[0], [*command[1:], str(source)], env=dict(env, XDG_CONFIG_HOME=str(prefs)),
                           encoding="utf-8", timeout=12) as app:
            app.expect_exact("Opened")
            app.send("\x1b[<0;8;3M\x1b[<0;8;3m")
            app.send("X")
            app.sendcontrol("s")
            app.expect_exact("Saved")
            assert source.read_text() == "first\nsecXond"
            app.send("\x1b[97;9u")
            app.sendcontrol("c")
            app.expect_exact("\x1b]52;c;Zmlyc3QKc2VjWG9uZA==\x07")
            app.send("\x1b,")
            app.expect_exact("Compiler flags")
            app.expect_exact("Line numbers [On]")
            app.expect_exact("Mouse clicks move the cursor [On]")
            app.send("\x1b[<0;5;4M")
            app.expect_exact("Line numbers [Off]")
            assert '"line_numbers": false' in (prefs / "devterm" / "editor.json").read_text()
            app.send("\x1b")
            app.expect(pexpect.TIMEOUT, timeout=0.3)
            app.sendcontrol("q")
            app.expect(pexpect.EOF)
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "main.cpp").write_text("existing content", encoding="utf-8")
        target = root / "new source.cpp"
        with pexpect.spawn(command[0], command[1:], cwd=directory, env=env,
                           encoding="utf-8", timeout=15) as app:
            app.expect_exact("Untitled-1.cpp")
            app.expect_exact("New file")
            app.send("first")
            app.send("\x1b[110;9u")
            app.expect_exact("New file")
            app.send("second")
            app.sendcontrol("s")
            app.expect_exact("Save as:")
            app.sendcontrol("u")
            app.sendline(str(target))
            app.expect_exact("Saved")
            assert target.read_text() == "second"
            assert (root / "main.cpp").read_text() == "existing content"
            app.sendcontrol("p")
            app.sendcontrol("c")
            app.expect_exact("\x1b]52;c;Zmlyc3Q=\x07")
            app.sendcontrol("q")
            app.expect_exact("Unsaved changes")
            app.sendline("n")
            app.expect(pexpect.EOF)
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / "drag.txt"
        source.write_text("alpha\nbeta", encoding="utf-8")
        with pexpect.spawn(command[0], [*command[1:], str(source)],
                           env=env, encoding="utf-8", timeout=12) as app:
            app.expect_exact("Opened")
            app.send("\x1b[<0;7;2M\x1b[<32;7;3M")
            app.sendcontrol("c")
            app.expect_exact("\x1b]52;c;cGhhCmJl\x07")
            app.send("\x1b[<0;8;3m")
            app.send("X")
            app.sendcontrol("s")
            app.expect_exact("Saved")
            assert source.read_text() == "alXa"
            app.sendcontrol("q")
            app.expect(pexpect.EOF)
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / "types.cpp"
        with pexpect.spawn(command[0], [*command[1:], str(source)],
                           env=env, encoding="utf-8", timeout=12) as app:
            app.expect_exact("New file")
            app.send("struct Widget {\rint value;")
            app.send("\x1bOB\x1b[F\r")
            app.send("enum class State : int {Ready};\r")
            app.send("void check() {}\r")
            app.send("typedef struct Legacy {} Legacy;")
            app.sendcontrol("s")
            app.expect_exact("Saved")
            actual = source.read_text()
            assert actual == ("struct Widget {\n    int value;\n};\n"
                              "enum class State : int {Ready};\n"
                              "void check() {}\ntypedef struct Legacy {} Legacy;"), actual
            app.sendcontrol("q")
            app.expect(pexpect.EOF)
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / "declarators.cpp"
        # The packaged build includes the AST parser and must handle declarations across lines.
        declaration = "int inta,\n    intb;" if sys.argv[1:] else "int inta, intb;"
        source.write_text(declaration + "\nint value = pick(1, 2), *pointer = &value;\n", encoding="utf-8")
        with pexpect.spawn(command[0], [*command[1:], str(source)],
                           env=env, encoding="utf-8", timeout=12) as app:
            app.expect_exact("Opened")
            app.send("\x1bOB" * (declaration.count("\n") + 2) + "if(int")
            app.expect_exact("var  intb" if sys.argv[1:] else "var  inta")
            app.expect_exact("var  inta" if sys.argv[1:] else "var  intb")
            app.send("\t" if sys.argv[1:] else "\x1bOB\t")
            app.sendcontrol("s")
            app.expect_exact("Saved")
            assert source.read_text().endswith("if(intb)")
            app.sendcontrol("q")
            app.expect(pexpect.EOF)
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / "scroll.txt"
        source.write_text("\n".join(f"line {n:02d}" for n in range(40)), encoding="utf-8")
        with pexpect.spawn(command[0], [*command[1:], str(source)],
                           env=env, encoding="utf-8", timeout=12) as app:
            app.expect_exact("Opened")
            app.send("\x1b[<65;6;7M")
            app.send("\x1b[<0;5;2M")
            app.send("\x1b[<0;5;2m")
            app.send("X")
            app.sendcontrol("s")
            app.expect_exact("Saved")
            # One wheel event scrolls one line, so the click lands on line 01.
            actual = source.read_text().splitlines()
            assert actual[1] == "Xline 01", actual[:6]
            app.sendcontrol("q")
            app.expect(pexpect.EOF)
    print("Terminal shortcuts, editing, paste, settings, build, and run checks passed.")


if __name__ == "__main__":
    main()
