"""Process helpers shared by all games: follow a script's log, stop programs, take a screenshot."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Iterator


class LogFollower:
    """Yield lines that a script appends to any ``*.log`` in its logs folder."""

    def __init__(self, logs_dir: Path) -> None:
        self.logs_dir = logs_dir
        self.started = time.time()
        self.offsets: dict[tuple[int, int] | Path, int] = {}
        for path in self._files():
            try:
                stat = path.stat()
            except OSError:
                continue
            self.offsets[self._file_id(path, stat)] = stat.st_size

    @staticmethod
    def _file_id(path: Path, stat: os.stat_result) -> tuple[int, int] | Path:
        # A midnight rename preserves the file ID, including on Windows.
        # The new log at the original path gets its own offset.
        return (stat.st_dev, stat.st_ino) if stat.st_ino else path

    def _files(self) -> list[Path]:
        return sorted(self.logs_dir.glob("*.log")) if self.logs_dir.is_dir() else []

    def new_lines(self) -> Iterator[str]:
        for path in self._files():
            try:
                stat = path.stat()
                size = stat.st_size
                key = self._file_id(path, stat)
                if key not in self.offsets and stat.st_mtime < self.started - 2:
                    # Ignore previously unseen history that predates this run.
                    self.offsets[key] = size
                    continue
                start = self.offsets.get(key, 0)
                if size < start:  # truncated in place
                    start = 0
                if size == start:
                    continue
                with path.open("rb") as handle:
                    if self._file_id(path, os.fstat(handle.fileno())) != key:
                        # Rotation raced the open. Rescan both files on the next poll.
                        continue
                    handle.seek(start)
                    chunk = handle.read()
            except OSError:
                continue
            end = chunk.rfind(b"\n") + 1  # keep a half-written last line for next time
            self.offsets[key] = start + end
            yield from chunk[:end].decode("utf-8", errors="replace").splitlines()


def kill_images(names: tuple[str, ...]) -> None:
    """Force-close programs by image name, e.g. a game's exe files."""
    for name in names:
        run_quiet(["taskkill", "/F", "/IM", name])


def kill_python(python: str) -> None:
    """Stop every process that runs this python.exe, such as a script left over by an attempt
    that AUTO-MAS cut off at a time limit. AUTO-MAS then stops only the runner; the script would
    go on and fight the next attempt for the game.

    Skipped when it is our own Python: that would stop this run too.
    """
    if Path(python) == Path(sys.executable):
        return
    script = ("Get-Process python,pythonw -ErrorAction SilentlyContinue | "
              f"Where-Object {{ $_.Path -eq '{python}' }} | Stop-Process -Force")
    run_quiet(["powershell", "-NoProfile", "-Command", script])


def save_screenshot(path: Path) -> bool:
    """Save the whole screen as a PNG. Used on failure, for later triage."""
    path.parent.mkdir(parents=True, exist_ok=True)
    script = (  # DPI-aware first: otherwise a scaled display gives a cropped picture
        "Add-Type -Namespace W -Name U -MemberDefinition "
        "'[DllImport(\"user32.dll\")] public static extern bool SetProcessDPIAware();';"
        "[void][W.U]::SetProcessDPIAware();"
        "Add-Type -AssemblyName System.Windows.Forms,System.Drawing;"
        "$b=[System.Windows.Forms.SystemInformation]::VirtualScreen;"
        "$i=New-Object System.Drawing.Bitmap $b.Width,$b.Height;"
        "$g=[System.Drawing.Graphics]::FromImage($i);"
        "$g.CopyFromScreen($b.Left,$b.Top,0,0,$i.Size);"
        f"$i.Save('{path}')"
    )
    run_quiet(["powershell", "-NoProfile", "-Command", script])
    return path.is_file()


def run_quiet(command: list[str]) -> None:
    try:
        subprocess.run(command, capture_output=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError):
        pass
