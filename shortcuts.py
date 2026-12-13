"""Start menu and desktop shortcuts on Windows: made if an install left none, and given Roostfile's icon.

install.ps1 makes them, but not every install runs it to the end: an assistant may unzip the download
itself, or run the installer in a shell that has no desktop folder. And copies installed before 0.3.1
made shortcuts with no icon, which then showed the console's, since they point at start.cmd. So the
first time a copy opens, it checks once (KEY in ui-state.json, with REVISION) in a hidden PowerShell:
a missing shortcut is made, and one that opens this copy gets the icon. A shortcut the person changed
to open something else is left alone. Nothing runs again until REVISION changes.
"""
from __future__ import annotations

import base64
import os
from pathlib import Path
import subprocess

KEY = "shortcuts_checked"
REVISION = 1
NAMES = ("栖档 Roostfile.lnk", "Roostfile.lnk")


def _quoted(text) -> str:
    return "'" + str(text).replace("'", "''") + "'"


def script(base, chinese: bool) -> str:
    """The PowerShell, with this copy's folder written in. Passed encoded, so 栖档 survives any code page."""
    base = Path(base)
    name = NAMES[0] if chinese else NAMES[1]
    names = ", ".join(_quoted(item) for item in NAMES)
    describe = "栖档：你电脑上的资料库" if chinese else "Roostfile: the archive on your computer"
    return f"""
$ErrorActionPreference = 'Stop'
$shell = New-Object -ComObject WScript.Shell
$target = {_quoted(base)}
$start = Join-Path $target 'start.cmd'
$icon = Join-Path $target 'assets\\roostfile.ico'
$desktop = [Environment]::GetFolderPath('Desktop')
if (-not $desktop) {{ $desktop = Join-Path $env:USERPROFILE 'Desktop' }}
foreach ($folder in @([Environment]::GetFolderPath('Programs'), $desktop)) {{
    if (-not $folder -or -not (Test-Path -LiteralPath $folder)) {{ continue }}
    # WScript.Shell saves through the ANSI code page, so the shortcut is edited under a plain name and renamed.
    $temp = Join-Path $folder 'Roostfile-new.lnk'
    try {{
        $existing = @({names}) | ForEach-Object {{ Join-Path $folder $_ }} | Where-Object {{ Test-Path -LiteralPath $_ }} | Select-Object -First 1
        if ($existing) {{
            Copy-Item -LiteralPath $existing -Destination $temp -Force
            $link = $shell.CreateShortcut($temp)
            if ($link.TargetPath -ne $start -or $link.IconLocation -like "$icon*") {{ Remove-Item -LiteralPath $temp -Force; continue }}
            $link.IconLocation = "$icon,0"
            $link.Save()
            Move-Item -LiteralPath $temp -Destination $existing -Force
        }} else {{
            $link = $shell.CreateShortcut($temp)
            $link.TargetPath = $start
            $link.WorkingDirectory = $target
            $link.WindowStyle = 7
            $link.IconLocation = "$icon,0"
            $link.Description = {_quoted(describe)}
            $link.Save()
            Move-Item -LiteralPath $temp -Destination (Join-Path $folder {_quoted(name)}) -Force
        }}
    }} catch {{
        if (Test-Path -LiteralPath $temp) {{ Remove-Item -LiteralPath $temp -Force -ErrorAction SilentlyContinue }}
    }}
}}
"""


def ensure(base, config, save, chinese: bool, run=None, system=None) -> bool:
    """Starts the check if this copy has not done it yet. True when it started. Never waits for it."""
    if (system or os.name) != "nt" or config.get(KEY) == REVISION:
        return False
    base = Path(base)
    if not (base / "start.cmd").is_file() or not (base / "assets" / "roostfile.ico").is_file():
        return False  # Run from source: there is nothing a shortcut should open.
    save(KEY, REVISION)  # Once, even if PowerShell fails: a missing shortcut is not worth a try at every start.
    encoded = base64.b64encode(script(base, chinese).encode("utf-16-le")).decode("ascii")
    command = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
               "-EncodedCommand", encoded]
    try:
        (run or _hidden)(command)
    except OSError:
        return False
    return True


def _hidden(command):
    subprocess.Popen(command, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), close_fds=True)
