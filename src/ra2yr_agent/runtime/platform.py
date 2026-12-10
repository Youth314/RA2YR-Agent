"""Platform-specific Windows interop used by process management and preparation.

The same Python package runs in WSL (calling Windows tools through interop) and
on native Windows (calling them directly).  Everything that differs between
those modes belongs here so callers never hard-code ``/mnt/c`` paths or assume
``wslpath`` exists.
"""
from __future__ import annotations

import base64
import os
from pathlib import Path, PureWindowsPath
import shutil
import subprocess

from ra2yr_agent.paths import subprocess_environment

REPO_ROOT = Path(__file__).resolve().parents[3]
NO_STDIN = subprocess.DEVNULL
WSL_POWERSHELL = "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
WSL_TASKKILL = "/mnt/c/Windows/System32/taskkill.exe"


def is_windows() -> bool:
    """Whether this process is native Windows rather than WSL."""
    return os.name == "nt"


def powershell_executable() -> str:
    """The PowerShell command, resolved on PATH for native Windows."""
    if is_windows():
        return shutil.which("powershell.exe") or "powershell.exe"
    return WSL_POWERSHELL


def taskkill_executable() -> str:
    """The taskkill command, resolved on PATH for native Windows."""
    if is_windows():
        return shutil.which("taskkill.exe") or "taskkill.exe"
    return WSL_TASKKILL


def powershell_available() -> bool:
    executable = powershell_executable()
    if os.path.isabs(executable):
        return Path(executable).is_file()
    return shutil.which(executable) is not None


def is_absolute_path(value: str | os.PathLike[str]) -> bool:
    """Absolute for the current platform; Windows paths stay Windows paths."""
    if is_windows():
        return PureWindowsPath(str(value)).is_absolute()
    return Path(value).is_absolute()


def windows_path(path: str | os.PathLike[str]) -> str:
    """Translate a WSL path for a Windows tool; native Windows is identity."""
    if is_windows():
        return str(path)
    return subprocess.check_output(["wslpath", "-w", str(path)], text=True,
                                   stdin=NO_STDIN).strip()


def powershell(command: str, timeout: float = 60, *, cwd: Path | None = None):
    """Run one PowerShell command with the pinned Windows environment."""
    encoded = base64.b64encode(command.encode("utf-16le")).decode()
    return subprocess.run(
        [powershell_executable(), "-NoProfile", "-NonInteractive",
         "-EncodedCommand", encoded],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=timeout, check=True, cwd=cwd or REPO_ROOT, stdin=NO_STDIN,
        env=subprocess_environment(windows=True))
