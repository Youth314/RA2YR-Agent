#!/usr/bin/env python3
"""Initialize application storage and run explicit deployment stages (WSL + Windows)."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import platform
import shlex
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from ra2yr_agent.actions.loader import seed_defaults  # noqa: E402
from ra2yr_agent.paths import AREAS, AgentHome, HOME_ENV  # noqa: E402

if __package__:
    from . import prepare_game
else:
    import prepare_game

PLUGIN = ROOT / "harness-plugins/dsh/dsh-ra2yr-agent"
BUILD_TOOLS = ("git", "cmake", "make", "protoc", "i686-w64-mingw32-g++",
               "i686-w64-mingw32-gcc", "i686-w64-mingw32-ar",
               "i686-w64-mingw32-objdump", "i686-w64-mingw32-windres")


def environment(home: AgentHome) -> dict[str, str]:
    """Pin configuration for every stage, rather than inheriting stale overrides."""
    return {**os.environ, HOME_ENV: str(home.root),
            "RA2YR_GAME_CONFIG": str(home.file("config", "game-runtime.local.json")),
            "RA2YR_ACTIONS_CONFIG": str(home.file("config", "actions.local.json")),
            "RA2YR_AGENT_ROOT": str(ROOT), "RA2YR_PYTHON": sys.executable}


def initialize(home: AgentHome, *, import_config: Path | None = None,
               import_actions: Path | None = None, confirm_import: bool = False) -> list[str]:
    """Create missing files exclusively; never overwrite or silently migrate."""
    imports = {"game-runtime.local.json": import_config, "actions.local.json": import_actions}
    if any(imports.values()) and not confirm_import:
        raise ValueError("migration requires --confirm-import; source files are never changed")
    # Validate every destination and input before creating any application data.
    for area in sorted(AREAS):
        home.directory(area)
    payloads = {}
    for name, source in imports.items():
        destination = home.file("config", name)
        if destination.exists():
            if not destination.is_file():
                raise ValueError(f"configuration is not a regular file: {destination}")
            if source is not None:
                raise ValueError(f"refusing to replace existing configuration: {destination}")
            continue
        if source is not None:
            data = source.read_bytes()
            document = json.loads(data)
            if not isinstance(document, dict):
                raise ValueError(f"configuration must be a JSON object: {source}")
            if name == "game-runtime.local.json":
                prepare_game.read_config(source)
            else:
                from ra2yr_agent.actions import ACTION_NAMES
                from ra2yr_agent.actions.loader import action_id, load_actions
                from ra2yr_agent.mcp.config import load_settings
                loaded = load_actions(home)
                load_settings(source, known=ACTION_NAMES | {action_id(action) for action in loaded.actions})
        else:
            document = {"default": True, "tools": {}}
            if name.startswith("game-"):
                document = json.loads((ROOT / "config/game-runtime.example.json").read_text())
                document.pop("target_dir", None)
                document["instances_root"] = ""
                document["artifacts_dir"] = str(ROOT / "build/game-runtime/artifacts")
                document["windows_python"] = "python.exe"
            data = (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode()
        payloads[name] = data
    for area in sorted(AREAS):
        home.directory(area, create=True)
    messages = []
    for name in imports:
        path = home.file("config", name)
        if name in payloads:
            # Exclusive creation also prevents a concurrent initializer overwriting a file.
            with path.open("xb") as stream:
                stream.write(payloads[name])
            messages.append(f"created {path}")
        else:
            messages.append(f"preserved {path}")
    return messages


def run(command: list[str], home: AgentHome) -> int:
    """Execute argv directly; use the checkout as cwd for existing script contracts."""
    return subprocess.run(command, cwd=ROOT, env=environment(home), check=False).returncode


def require_initialized(home: AgentHome) -> None:
    for name in ("game-runtime.local.json", "actions.local.json"):
        if not home.file("config", name).is_file():
            raise ValueError(f"HOME is not initialized; run init first (missing {name})")


def windows_python_exists(value: str) -> bool:
    """Check a configured executable without launching it or changing its spelling."""
    if os.name != "nt" and PureWindowsPath(value).is_absolute():
        try:
            result = subprocess.run(["wslpath", "-u", value], capture_output=True,
                                    text=True, timeout=15, check=False)
        except (OSError, subprocess.SubprocessError):
            return False
        path = Path(result.stdout.strip())
        return result.returncode == 0 and path.is_absolute() and path.is_file()
    return Path(value).is_file() or shutil.which(value) is not None


def check(home: AgentHome, stage: str) -> list[tuple[bool, str]]:
    """Read inputs and query tool versions; never prepare directories or start games."""
    checks = [(sys.version_info >= (3, 11), "Python >= 3.11"),
              (platform.system() == "Linux" and "microsoft" in platform.release().lower(),
               "supported deployment environment: WSL + Windows")]
    if stage == "build":
        checks.extend((shutil.which(tool) is not None, f"build tool: {tool}") for tool in BUILD_TOOLS)
        if shutil.which("protoc"):
            version = subprocess.run(["protoc", "--version"], capture_output=True,
                                     text=True, timeout=15, check=False)
            checks.append((version.returncode == 0 and version.stdout.strip() == "libprotoc 3.21.12",
                           "protoc must be 3.21.12"))
        compiler = shutil.which("i686-w64-mingw32-g++")
        if compiler:
            for library in ("libwinpthread.a", "libz.a"):
                result = subprocess.run([compiler, f"-print-file-name={library}"],
                                        capture_output=True, text=True, timeout=15, check=False)
                path = Path(result.stdout.strip())
                checks.append((result.returncode == 0 and path.is_absolute() and path.is_file(),
                               f"MinGW target library: {library}"))
        checks.append((Path("/usr/i686-w64-mingw32/include/zlib.h").is_file(), "MinGW zlib headers"))
    elif stage == "prepare":
        checks.extend(((shutil.which("wslpath") is not None, "WSL path conversion: wslpath"),
                       (Path(prepare_game.POWERSHELL).is_file(), "Windows PowerShell interop")))
        try:
            config = prepare_game.read_config(home.file("config", "game-runtime.local.json"))
        except (OSError, ValueError) as exc:
            checks.append((False, f"complete HOME game configuration first: {exc}"))
            return checks
        source = Path(config["source_dir"])
        for name in ("gamemd.exe", "BINKW32.DLL", "Blowfish.dll", "RA2MD.INI"):
            checks.append(((source / name).is_file(), f"game input: {name}"))
        checks.append((source.is_dir() and any(p.suffix.lower() == ".mix" and p.is_file()
                                               for p in source.iterdir()), "game MIX resources"))
        for key in ("spawner_archive", "map_file"):
            path = Path(config[key])
            valid = path.is_file()
            if valid and key == "spawner_archive":
                with path.open("rb") as stream:
                    valid = hashlib.file_digest(stream, "sha256").hexdigest() == prepare_game.SPAWNER_ARCHIVE_SHA256
            elif valid:
                data = path.read_bytes()
                valid = b"[Map]" in data and b"[Basic]" in data and b"\0" not in data
            checks.append((valid, f"validated input: {key}"))
        artifacts = Path(config["artifacts_dir"])
        for name in ("manifest.json", "libra2yrcpp.dll", "ra2yrcppcli.exe", "addscn.exe"):
            checks.append(((artifacts / name).is_file(), f"build artifact: {name}"))
        if config.get("display", {}).get("backend") == "cnc-ddraw":
            for name in ("ddraw.dll", "ddraw-manifest.json"):
                checks.append(((artifacts / name).is_file(), f"display artifact: {name}"))
        checks.append((windows_python_exists(config["windows_python"]),
                       "Windows Python executable (existence only; execution is checked during prepare)"))
    elif stage == "dsh":
        checks.extend((shutil.which(tool) is not None, f"DSH command: {tool}")
                      for tool in ("node", "pnpm", "dsh"))
        checks.append(((PLUGIN / "lib/index.js").is_file(), "plugin build output"))
    return checks


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--home", type=Path, help="absolute application directory; defaults to RA2YR_AGENT_HOME")
    commands = result.add_subparsers(dest="stage", required=True)
    init = commands.add_parser("init", help="create storage and configuration templates; preserve existing files")
    init.add_argument("--import-config", type=Path)
    init.add_argument("--import-actions", type=Path)
    init.add_argument("--confirm-import", action="store_true")
    doctor = commands.add_parser("check", help="read-only prerequisite checks; not a full runtime acceptance")
    doctor.add_argument("--stage", dest="check_stage", choices=("build", "prepare", "dsh"), default="build")
    commands.add_parser("init-learning", help="initialize the independent learning Git repository and development links")
    commands.add_parser("env", help="print POSIX shell exports; evaluate explicitly in your shell")
    execute = commands.add_parser("run", help="run a command with this HOME and pinned config paths")
    execute.add_argument("command", nargs=argparse.REMAINDER)
    build = commands.add_parser("build", help="explicitly invoke an existing build script (may download/build)")
    build.add_argument("--component", choices=("engine", "ddraw"), default="engine")
    build.add_argument("--jobs", type=int, default=4)
    build.add_argument("--reuse", action="store_true", help="engine incremental rebuild only")
    prepare = commands.add_parser("prepare", help="deploy game copies; does not launch games")
    prepare.add_argument("--update", action="store_true")
    prepare.add_argument("--only")
    plugin = commands.add_parser("plugin", help="build plugin against an explicit DSH checkout; optional install")
    plugin.add_argument("--dsh-root", type=Path, required=True)
    plugin.add_argument("--install", action="store_true", help="install bundle; can activate it in the selected Host")
    plugin.add_argument("--profile", help="required with --install; do not infer a running Host's profile")
    return result


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        home = AgentHome(args.home) if args.home is not None else AgentHome.from_env()
        if args.stage == "init":
            for message in initialize(home, import_config=args.import_config,
                                      import_actions=args.import_actions, confirm_import=args.confirm_import):
                print(message)
            print("Fill source_dir, instances_root, spawner_archive and map_file before prepare; see docs/runtime/setup.md")
            return 0
        if args.stage == "check":
            checks = check(home, args.check_stage)
            for ok, message in checks:
                print(f"{'PASS' if ok else 'MISSING'}: {message}")
            print("Checks are preliminary; prepare validates hashes, ownership and Windows interop again.")
            return 0 if all(ok for ok, _ in checks) else 1
        require_initialized(home)
        if args.stage == "init-learning":
            from ra2yr_agent.learning.workspace import initialize_learning
            messages = initialize_learning(home)
            seeded = seed_defaults(home)
            if seeded is not None:
                messages.append(f"created {seeded}")
            for message in messages:
                print(message)
            return 0
        if args.stage == "env":
            env = environment(home)
            for key in (HOME_ENV, "RA2YR_GAME_CONFIG", "RA2YR_ACTIONS_CONFIG", "RA2YR_AGENT_ROOT", "RA2YR_PYTHON"):
                print(f"export {key}={shlex.quote(env[key])}")
            return 0
        if args.stage == "run":
            command = args.command[1:] if args.command[:1] == ["--"] else args.command
            if not command:
                raise ValueError("run requires a command after --")
            return run(command, home)
        if args.stage == "build":
            if args.jobs < 1:
                raise ValueError("--jobs must be positive")
            if args.reuse and args.component != "engine":
                raise ValueError("--reuse is supported only for engine; ddraw requires a new build directory")
            command = [sys.executable, str(ROOT / f"scripts/build_{args.component}.py"), "--jobs", str(args.jobs)]
            if args.reuse:
                command.append("--reuse")
            return run(command, home)
        if args.stage == "prepare":
            if args.only and not args.update:
                raise ValueError("--only requires --update")
            command = [sys.executable, str(ROOT / "scripts/prepare_game.py"),
                       "--config", str(home.file("config", "game-runtime.local.json"))]
            if args.update:
                command.append("--update")
            if args.only:
                command.extend(["--only", args.only])
            return run(command, home)
        if args.stage == "plugin":
            if not args.dsh_root.is_absolute():
                raise ValueError("--dsh-root must be an absolute checkout path")
            if args.install and not args.profile:
                raise ValueError("--install requires an explicit --profile")
            command = ["node", str(PLUGIN / "build.mjs"), "build", "--dsh-root", str(args.dsh_root)]
            code = run(command, home)
            if code or not args.install:
                return code
            return run(["dsh", "plugin", "add", str(PLUGIN), "--profile", args.profile], home)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"Setup failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
