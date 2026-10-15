#!/usr/bin/env python3
"""Start, inspect and stop the game instance prepared in the configured directory."""
import argparse
import base64
import json
from pathlib import Path
import subprocess
import sys
import time

if __package__:
    from . import prepare_game
else:
    import prepare_game

ROOT = Path(__file__).resolve().parents[1]
POWERSHELL = "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
TASKKILL = "/mnt/c/Windows/System32/taskkill.exe"
EXE = "gamemd-spawn-ra2yrcpp.exe"
ARGUMENT = "-SPAWN"
#: The service starts listening about three seconds after launch in practice.
STARTUP_GRACE = 60.0
POLL_INTERVAL = 2.0
STOP_GRACE = 30.0


def powershell(command, timeout=60):
    encoded = base64.b64encode(command.encode("utf-16le")).decode()
    return subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                          capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, check=True)


def normalize(path):
    return str(path).replace("/", "\\").rstrip("\\").lower()


def parse_instances(text, executable):
    """PIDs from `ProcessId|ExecutablePath` lines whose path is exactly `executable`."""
    wanted = normalize(executable)
    found = []
    for line in (text or "").splitlines():
        pid, separator, path = line.strip().partition("|")
        if separator and pid.strip().isdigit() and normalize(path.strip()) == wanted:
            found.append(int(pid))
    return sorted(found)


def instance_pids(executable):
    """PIDs of processes whose executable is exactly this file, not a namesake elsewhere."""
    wanted = prepare_game.windows_path(executable)
    command = (f"Get-CimInstance Win32_Process -Filter \"Name='{EXE}'\" | ForEach-Object "
               "{ \"$($_.ProcessId)|$($_.ExecutablePath)\" }")
    return parse_instances(powershell(command).stdout, wanted)


def probe_port(port, host="127.0.0.1"):
    """Ask Windows whether the service port accepts a connection."""
    command = (f"$c = New-Object Net.Sockets.TcpClient; try {{ $c.Connect('{host}', {port}); 'open' }} "
               "catch { 'closed' } finally { $c.Dispose() }")
    return "open" in powershell(command).stdout


def wait_for_service(port, *, grace=STARTUP_GRACE, interval=POLL_INTERVAL,
                     probe=probe_port, sleep=time.sleep, now=time.monotonic, report=print):
    deadline = now() + grace
    while True:
        if probe(port):
            return True
        if now() >= deadline:
            return False
        report(f"waiting for the service on port {port} ...")
        sleep(interval)


def service_port(target):
    path = target / "ra2yrcpp.json"
    port = json.loads(path.read_text()).get("port")
    if not isinstance(port, int) or isinstance(port, bool):
        raise ValueError(f"Missing service port in {path}")
    return port


def target_directory(config):
    target = Path(config["target_dir"])
    if not target.is_dir():
        raise ValueError(f"Prepared game directory is missing: {target}")
    prepare_game.read_record(target)
    executable = target / EXE
    if not executable.is_file():
        raise ValueError(f"Missing game launcher: {executable}")
    return target, executable


def start(config, *, wait=True, **kwargs):
    target, executable = target_directory(config)
    running = instance_pids(executable)
    if running:
        raise ValueError(f"Game already running: {running}")
    script = (f"Start-Process -FilePath '{prepare_game.windows_path(executable)}' "
              f"-ArgumentList '{ARGUMENT}' -WorkingDirectory '{prepare_game.windows_path(target)}'")
    powershell(script)
    print(f"Started: {target}")
    if not wait:
        return
    port = service_port(target)
    if not wait_for_service(port, **kwargs):
        raise ValueError(f"Nothing is listening on port {port} after {STARTUP_GRACE:.0f}s; "
                         "the game may have crashed. Use 'status' and 'stop'.")
    print(f"Service listening on port {port}")


def status(config):
    target, executable = target_directory(config)
    pids = instance_pids(executable)
    port = service_port(target)
    listening = probe_port(port) if pids else False
    print(f"Directory: {target}")
    print(f"Processes: {', '.join(map(str, pids)) if pids else 'none'}")
    print(f"Port {port}: {'listening' if listening else 'not listening'}")


def focus(config):
    """Bring the game window to the front; its main loop only advances while it is focused."""
    _, executable = target_directory(config)
    pids = instance_pids(executable)
    if not pids:
        raise ValueError("No game process is running")
    script = ('Add-Type -Namespace Ra2yr -Name Window -MemberDefinition '
              '\'[DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h); '
              '[DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int c);\'; '
              f'$p = Get-Process -Id {pids[0]}; '
              '[void][Ra2yr.Window]::ShowWindow($p.MainWindowHandle, 9); '
              '[void][Ra2yr.Window]::SetForegroundWindow($p.MainWindowHandle)')
    powershell(script)
    print(f"Focused: {pids[0]}")


def stop(config, *, grace=STOP_GRACE, sleep=time.sleep, now=time.monotonic):
    _, executable = target_directory(config)
    pids = instance_pids(executable)
    if not pids:
        print("No game process is running")
        return
    for pid in pids:
        # taskkill reports in the Windows console encoding, not UTF-8.
        subprocess.run([TASKKILL, "/PID", str(pid), "/F"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=60)
    deadline = now() + grace
    while instance_pids(executable) and now() < deadline:
        sleep(1.0)
    remaining = instance_pids(executable)
    if remaining:
        raise ValueError(f"Game processes did not exit: {remaining}")
    print(f"Stopped: {', '.join(map(str, pids))}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=ROOT / "config/game-runtime.local.json")
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("start", help="launch the prepared game").add_argument(
        "--no-wait", action="store_true", help="return without waiting for the service port")
    actions.add_parser("status", help="report the game processes and the service port")
    actions.add_parser("focus", help="bring the game window to the front")
    actions.add_parser("stop", help="kill the processes started from the configured directory")
    args = parser.parse_args()
    try:
        config = prepare_game.read_config(args.config)
        if args.action == "start":
            start(config, wait=not args.no_wait)
        elif args.action == "status":
            status(config)
        elif args.action == "focus":
            focus(config)
        else:
            stop(config)
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
        print(f"{args.action} failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
