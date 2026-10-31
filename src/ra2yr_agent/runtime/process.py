"""Windows process plumbing for the prepared game directory.

Only processes whose executable path matches the configured launcher exactly are
attributed to this project; namesakes elsewhere are never touched.
"""

from __future__ import annotations

import base64
import json
import socket
import subprocess
import time
from pathlib import Path

from ra2yr_agent.paths import subprocess_environment

POWERSHELL = "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
#: Windows tools cannot start from a directory WSL does not share, such as /tmp.
#: Every call pins this directory instead of inheriting the caller's working directory.
WORKDIR = Path(__file__).resolve().parents[3]
TASKKILL = "/mnt/c/Windows/System32/taskkill.exe"
EXE = "gamemd-spawn-ra2yrcpp.exe"
ARGUMENT = "-SPAWN"
#: The service starts listening about three seconds after launch in practice.
STARTUP_GRACE = 60.0
POLL_INTERVAL = 2.0
#: How long the game's own close path may take before the caller terminates it.
#: SC_CLOSE only queues an in-game quit event, which the game loop services in
#: roughly 3-4 seconds; a shorter wait would always fall through to a kill.
STOP_GRACE = 5.0


def powershell(command, timeout=60):
    encoded = base64.b64encode(command.encode("utf-16le")).decode()
    # Windows tools answer in the console encoding; decoding must not fail the run.
    return subprocess.run(
        [POWERSHELL, "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=timeout, check=True, cwd=WORKDIR,
        env=subprocess_environment(windows=True))


def windows_path(path):
    return subprocess.check_output(["wslpath", "-w", str(path)], text=True).strip()


def normalize(path):
    return str(path).replace("/", "\\").rstrip("\\").lower()


def parse_processes(text, executable, *, require_paths=False):
    """``(pid, creation time)`` pairs whose executable path is exactly ``executable``.

    Lines are ``pid|path`` or ``pid|path|creation time``; a missing third field
    yields an empty creation time.
    """
    wanted = normalize(executable)
    found = []
    for line in (text or "").splitlines():
        if require_paths and "\ufffd" in line:
            raise ValueError("Cannot decode game process paths; refusing file deployment")
        pid, separator, rest = line.strip().partition("|")
        if not separator or not pid.strip().isdigit():
            if require_paths and line.strip():
                raise ValueError("Cannot verify game process paths from Windows process output")
            continue
        path, third, created = rest.rpartition("|")
        if not third:
            path, created = rest, ""
        if require_paths and not path.strip():
            raise ValueError("Cannot inspect a game process executable path; refusing file deployment")
        if normalize(path.strip()) != wanted:
            continue
        found.append((int(pid), created.strip()))
    return sorted(found)


def parse_instances(text, executable):
    """PIDs of processes whose executable is exactly this file, not a namesake elsewhere."""
    return [pid for pid, _ in parse_processes(text, executable)]


def instance_processes(executable, *, require_paths=False):
    """``(pid, creation time)`` for every process started from this exact executable."""
    wanted = windows_path(executable)
    command = (
        "$ErrorActionPreference='Stop'; "
        "[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false); "
        f"Get-CimInstance Win32_Process -Filter \"Name='{EXE}'\" | ForEach-Object {{ "
        "$c = $_.CreationDate; if ($c) { $cs = $c.ToString('o') } else { $cs = '' }; "
        "\"$($_.ProcessId)|$($_.ExecutablePath)|$cs\" }")
    return parse_processes(powershell(command).stdout, wanted, require_paths=require_paths)


def probe_port(port, host="127.0.0.1"):
    """Ask Windows whether the service port accepts a connection."""
    command = (f"$c = New-Object Net.Sockets.TcpClient; try {{ $c.Connect('{host}', {port}); 'open' }} "
               "catch { 'closed' } finally { $c.Dispose() }")
    return "open" in powershell(command).stdout


def service_port(target):
    path = target / "ra2yrcpp.json"
    port = json.loads(path.read_text()).get("port")
    if not isinstance(port, int) or isinstance(port, bool):
        raise ValueError(f"Missing service port in {path}")
    return port


def wait_for_service(port, *, grace=STARTUP_GRACE, interval=POLL_INTERVAL,
                     probe=probe_port, sleep=time.sleep, now=time.monotonic, report=None):
    """Poll until the service accepts a connection, or the grace period ends.

    ``report`` is caller-supplied and silent by default: this runs inside the
    MCP server, whose stdout carries the protocol and nothing else.
    """
    deadline = now() + grace
    while True:
        if probe(port):
            return True
        if now() >= deadline:
            return False
        if report is not None:
            report(f"waiting for the service on port {port} ...")
        sleep(interval)


def wait_for_exit(pid, *, timeout):
    """Block until the process exits, in one PowerShell call rather than a poll.

    A closing RA2 window does not end its process, so every wait here is bounded
    and the caller decides what to do with a process that stays alive.
    """
    command = (f"$p = Get-Process -Id {pid} -ErrorAction SilentlyContinue; "
               "if ($null -eq $p) { 'gone' } else { "
               f"$null = $p.WaitForExit({int(timeout * 1000)}); "
               "if ($p.HasExited) { 'gone' } else { 'alive' } }")
    output = powershell(command, timeout=timeout + 15).stdout or ""
    return output.strip() == "gone"


def launch(executable, target):
    powershell(
        f"Start-Process -FilePath '{windows_path(executable)}' "
        f"-ArgumentList '{ARGUMENT}' "
        f"-WorkingDirectory '{windows_path(target)}'")


def focus_window(pid):
    """Bring the game window to the front; source renderers may pause when unfocused."""
    script = ('Add-Type -Namespace Ra2yr -Name Window -MemberDefinition '
              '\'[DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h); '
              '[DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int c);\'; '
              f'$p = Get-Process -Id {pid}; '
              '[void][Ra2yr.Window]::ShowWindow($p.MainWindowHandle, 9); '
              '[void][Ra2yr.Window]::SetForegroundWindow($p.MainWindowHandle)')
    powershell(script)


#: The window message cnc-ddraw ends the process on.
WM_SYSCOMMAND, SC_CLOSE, SMTO_ABORTIFHUNG = 0x0112, 0xF060, 0x0002


def request_quit(pid):
    """Send the system-close command the display wrapper actually acts on.

    A plain WM_CLOSE only destroys the game window: cnc-ddraw ends the process on
    WM_SYSCOMMAND/SC_CLOSE, and the game's own frame loop never reads WM_QUIT.
    The process usually exits while the message is being sent, so the call's
    result is ignored.
    """
    script = ('Add-Type -Namespace Ra2yr -Name Window -MemberDefinition '
              '\'[DllImport("user32.dll", SetLastError=true)] public static extern IntPtr '
              'SendMessageTimeout(IntPtr h, uint m, IntPtr w, IntPtr l, uint f, uint t, '
              'out IntPtr r);\'; '
              f'$p = Get-Process -Id {pid} -ErrorAction SilentlyContinue; '
              'if ($null -ne $p -and $p.MainWindowHandle -ne 0) { $r = [IntPtr]::Zero; '
              f'$null = [Ra2yr.Window]::SendMessageTimeout($p.MainWindowHandle, {WM_SYSCOMMAND}, '
              f'[IntPtr]{SC_CLOSE}, [IntPtr]::Zero, {SMTO_ABORTIFHUNG}, 5000, [ref]$r) }}')
    try:
        powershell(script)
    except (OSError, RuntimeError, subprocess.SubprocessError):
        # The window may disappear before the call returns; the wait decides.
        pass


def request_close(pid):
    """Ask the window to close, letting the game run its own shutdown path."""
    powershell(f"$p = Get-Process -Id {pid} -ErrorAction Stop; "
               "$null = $p.CloseMainWindow()")


def terminate(pid):
    # taskkill reports in the Windows console encoding, not UTF-8.
    subprocess.run([TASKKILL, "/PID", str(pid), "/F"], capture_output=True, text=True,
                   encoding="utf-8", errors="replace", timeout=60, cwd=WORKDIR,
                   env=subprocess_environment(windows=True))
