"""Desktop file dialogs for Windows and Linux."""
import os
from pathlib import Path
import shutil
import subprocess


def desktop_dialog(folder, filename, save):
    options = {"stdin": subprocess.DEVNULL, "capture_output": True, "text": True, "encoding": "utf-8"}
    if os.name == "nt":
        kind = "SaveFileDialog" if save else "OpenFileDialog"
        script = f"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Windows.Forms
$picker = New-Object System.Windows.Forms.{kind}
$picker.InitialDirectory = $env:DEVTERM_PICKER_FOLDER
$picker.Filter = 'All files (*.*)|*.*'
if ($env:DEVTERM_PICKER_NAME) {{ $picker.FileName = $env:DEVTERM_PICKER_NAME }}
try {{
    if ($picker.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) {{
        [Console]::WriteLine($picker.FileName)
    }}
}} finally {{ $picker.Dispose() }}
"""
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-STA", "-Command", script],
            env=dict(os.environ, DEVTERM_PICKER_FOLDER=str(folder),
                     DEVTERM_PICKER_NAME=filename if save else ""),
            check=True, **options,
        )
    else:
        if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            raise OSError("No desktop session")
        start = str(folder / filename) if save else str(folder) + "/"
        zenity, kdialog = shutil.which("zenity"), shutil.which("kdialog")
        if kdialog and ("KDE" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper() or not zenity):
            command = [kdialog, "--getsavefilename" if save else "--getopenfilename", start]
        elif zenity:
            command = [zenity, "--file-selection", f"--filename={start}"]
            if save:
                command.extend(("--save", "--confirm-overwrite"))
        else:
            raise OSError("No desktop file chooser")
        result = subprocess.run(command, **options)
        if result.returncode == 1 and not result.stderr.strip() and not result.stdout:
            return None
        result.check_returncode()
    name = result.stdout.removesuffix("\n")
    return Path(name) if name else None
