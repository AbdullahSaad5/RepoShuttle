"""Cross-platform working-folder selection."""

from __future__ import annotations

import platform
import shutil
import subprocess
from pathlib import Path

from .errors import CopierError


def select_working_directory() -> Path | None:
    """Open the platform's local folder picker."""
    system = platform.system()
    if system == "Darwin":
        command = [
            "osascript",
            "-e",
            (
                'POSIX path of (choose folder with prompt '
                '"Choose a RepoShuttle working folder")'
            ),
        ]
    elif system == "Windows":
        powershell = shutil.which("powershell.exe") or shutil.which("powershell")
        if not powershell:
            raise CopierError(
                "the Windows folder picker is unavailable; enter a path manually"
            )
        command = [
            powershell,
            "-NoProfile",
            "-Command",
            (
                "Add-Type -AssemblyName System.Windows.Forms; "
                "$picker = New-Object System.Windows.Forms.FolderBrowserDialog; "
                "$picker.Description = 'Choose a RepoShuttle working folder'; "
                "if ($picker.ShowDialog() -eq "
                "[System.Windows.Forms.DialogResult]::OK) "
                "{ $picker.SelectedPath }"
            ),
        ]
    elif shutil.which("zenity"):
        command = [
            "zenity",
            "--file-selection",
            "--directory",
            "--title=Choose a RepoShuttle working folder",
        ]
    elif shutil.which("kdialog"):
        command = [
            "kdialog",
            "--getexistingdirectory",
            str(Path.home()),
            "--title",
            "Choose a RepoShuttle working folder",
        ]
    else:
        raise CopierError(
            "no supported folder picker is installed; enter a path manually"
        )

    try:
        result = subprocess.run(
            command,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
    except OSError as error:
        raise CopierError(
            "the folder picker could not be opened; enter a path manually"
        ) from error
    if result.returncode != 0:
        return None
    selected = result.stdout.strip()
    return Path(selected).expanduser().resolve() if selected else None
