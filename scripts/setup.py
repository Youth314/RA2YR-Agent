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
from ra2yr_agent.paths import AREAS, AgentHome, HOME_ENV  # noqa: E402
from ra2yr_agent.runtime import platform as runtime_platform  # noqa: E402

if __package__:
    from . import new_workspace, prepare_game, release
else:
    import new_workspace
    import prepare_game
    import release

PLUGIN = ROOT / "harness-plugins/dsh/dsh-ra2yr-agent"
BUILD_TOOLS = ("git", "cmake", "make", "protoc", "i686-w64-mingw32-g++",
               "i686-w64-mingw32-gcc", "i686-w64-mingw32-ar",
               "i686-w64-mingw32-objdump", "i686-w64-mingw32-windres")
ENV_KEYS = (HOME_ENV, "RA2YR_GAME_CONFIG", "RA2YR_ACTIONS_CONFIG", "RA2YR_AGENT_ROOT",
            "RA2YR_PYTHON")
PATH_SETTINGS = ("source_dir", "target_dir", "instances_root", "spawner_archive",
                 "map_file", "maps_dir", "artifacts_dir")
INIT_SETTINGS = (*PATH_SETTINGS, "windows_python")


def environment(home: AgentHome) -> dict[str, str]:
    """Pin configuration for every stage, rather than inheriting stale overrides."""
    return {**os.environ, HOME_ENV: str(home.root),
            "RA2YR_GAME_CONFIG": str(home.file("config", "game-runtime.local.json")),
            "RA2YR_ACTIONS_CONFIG": str(home.file("config", "actions.local.json")),
            "RA2YR_AGENT_ROOT": str(ROOT), "RA2YR_PYTHON": sys.executable}


def _apply_settings(document: dict, settings: dict[str, str | None]) -> dict:
    """Apply explicit CLI settings without letting the two directory shapes coexist."""
    result = dict(document)
    if settings.get("target_dir") is not None or settings.get("instances_root") is not None:
        result.pop("target_dir", None)
        result.pop("instances_root", None)
    for key in INIT_SETTINGS:
        value = settings.get(key)
        if value is None:
            continue
        if not isinstance(value, str) or not value:
            raise ValueError(f"{key} must be a nonempty string")
        if key in PATH_SETTINGS and not runtime_platform.is_absolute_path(value):
            raise ValueError(f"Use an absolute path for {key}")
        result[key] = value
    if "target_dir" in result and "instances_root" in result:
        raise ValueError("Use only one of target_dir and instances_root")
    return result


def initialize(home: AgentHome, *, import_config: Path | None = None,
               import_actions: Path | None = None, confirm_import: bool = False,
               settings: dict[str, str | None] | None = None) -> list[tuple[str, Path]]:
    """Create missing files exclusively; never overwrite or silently migrate."""
    settings = settings or {}
    if import_config is not None and any(value is not None for value in settings.values()):
        raise ValueError("--import-config cannot be combined with path settings")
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
                from ra2yr_agent.mcp.config import load_settings
                load_settings(source, known=ACTION_NAMES)
        else:
            document = {"default": True, "tools": {}}
            if name.startswith("game-"):
                document = json.loads((ROOT / "config/game-runtime.example.json").read_text())
                document.pop("target_dir", None)
                document["instances_root"] = ""
                document["artifacts_dir"] = str(ROOT / "build/game-runtime/artifacts")
                document["windows_python"] = "python.exe"
                document = _apply_settings(document, settings)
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
            messages.append(("created", path))
        else:
            messages.append(("preserved", path))
    return messages


def run(command: list[str], home: AgentHome) -> int:
    """Execute argv directly; use the checkout as cwd for existing script contracts."""
    return subprocess.run(command, cwd=ROOT, env=environment(home), check=False).returncode


def run_capture(command: list[str], home: AgentHome,
                extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    """Run a diagnostic child without mixing its output into this command's stdout."""
    env = environment(home)
    if extra_env:
        env.update(extra_env)
    return subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", check=False)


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


def _nearest_existing(path: Path) -> Path:
    path = Path(path)
    while not path.exists() and path != path.parent:
        path = path.parent
    return path


def _overlaps(first: Path, second: Path) -> bool:
    a, b = Path(first).resolve(), Path(second).resolve()
    return a == b or a.is_relative_to(b) or b.is_relative_to(a)


def _same_device(first: Path, second: Path) -> bool:
    return _nearest_existing(first).stat().st_dev == _nearest_existing(second).stat().st_dev


def _target_directories(config: dict) -> list[Path]:
    try:
        return [Path(item["target_dir"]) for item in prepare_game.match_instances(config)]
    except (ValueError, RuntimeError, OSError):
        target = config.get("target_dir")
        return [Path(target)] if isinstance(target, str) and target else []


def _target_checks(config: dict, home: AgentHome, source: Path,
                   artifacts: Path) -> list[tuple[bool, str]]:
    checks = []
    targets = _target_directories(config)
    if not targets:
        return [(False, "game configuration has no target directory")]
    protected = (("game source", source), ("artifacts", artifacts),
                 ("application HOME", home.root), ("repository", ROOT))
    for target in targets:
        label = str(target)
        if target.is_symlink():
            checks.append((False, f"target must not be a symlink: {label}"))
            continue
        if target.exists() and not target.is_dir():
            checks.append((False, f"target is not a directory: {label}"))
            continue
        overlapping = [name for name, path in protected if _overlaps(target, path)]
        if overlapping:
            checks.append((False, f"target overlaps {', '.join(overlapping)}: {label}"))
        else:
            checks.append((True, f"target does not overlap inputs: {label}"))
        try:
            checks.append((_same_device(target, source),
                           f"target shares a filesystem with the game source: {label}"))
        except OSError as error:
            checks.append((False, f"cannot compare target filesystem: {label}: {error}"))
        writable = target if target.exists() else _nearest_existing(target.parent)
        try:
            checks.append((writable.is_dir() and os.access(writable, os.W_OK),
                           f"target location is writable: {label}"))
        except OSError as error:
            checks.append((False, f"cannot inspect target location: {label}: {error}"))
    return checks


def _file_sha256(path: Path) -> str:
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _artifact_checks(artifacts: Path) -> list[tuple[bool, str]]:
    manifest_path = artifacts / release.ENGINE_MANIFEST
    if not manifest_path.is_file():
        return [(False, f"build manifest is missing: {manifest_path}")]
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        return [(False, f"cannot read build manifest: {error}")]
    if not isinstance(manifest, dict) or not isinstance(manifest.get("files"), dict):
        return [(False, "build manifest has no files mapping")]
    files = manifest["files"]
    checks = []
    for name in release.ENGINE_FILES:
        entry = files.get(name)
        path = artifacts / name
        valid = isinstance(entry, dict) and path.is_file() and not path.is_symlink()
        if valid:
            try:
                valid = _file_sha256(path) == entry.get("sha256")
            except OSError:
                valid = False
        checks.append((valid, f"build artifact hash: {name}"))
    display = artifacts / release.DDRAW_MANIFEST
    if display.is_file():
        try:
            document = json.loads(display.read_text(encoding="utf-8"))
            entry = (document.get("files") or {}).get(release.DDRAW_FILES[0])
            dll = artifacts / release.DDRAW_FILES[0]
            valid = (isinstance(entry, dict) and dll.is_file() and not dll.is_symlink()
                     and _file_sha256(dll) == entry.get("sha256"))
        except (OSError, ValueError):
            valid = False
        checks.append((valid, "display artifact hash: ddraw.dll"))
    release_manifest = artifacts / release.MANIFEST
    if release_manifest.is_file():
        try:
            summary = release.verify(artifacts)
        except (OSError, release.ReleaseError) as error:
            checks.append((False, f"release manifest: {error}"))
        else:
            checks.append((True, f"release manifest verified: version {summary['version']}"))
    return checks


def iced_x86_available(value: str) -> bool:
    """Run the configured Windows Python once; importing iced_x86 writes nothing."""
    try:
        if runtime_platform.is_windows():
            result = subprocess.run([value, "-B", "-c", "import iced_x86"], capture_output=True,
                                    text=True, timeout=30, check=False)
        else:
            result = prepare_game.powershell(
                "& " + prepare_game.quote(value) + " -B -c 'import iced_x86'; exit $LASTEXITCODE",
                timeout=30)
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def check(home: AgentHome, stage: str) -> list[tuple[bool, str]]:
    """Read inputs and query tool versions; never prepare directories or start games."""
    native = runtime_platform.is_windows()
    wsl = platform.system() == "Linux" and "microsoft" in platform.release().lower()
    checks = [(sys.version_info >= (3, 11), "Python >= 3.11"),
              (native or wsl, "supported deployment environment: native Windows or WSL + Windows")]
    if stage == "build":
        if native:
            checks.append((True, "native Windows uses prebuilt release artifacts; "
                                 "run doctor --stage artifacts instead of building"))
            return checks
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
        if native:
            checks.append((runtime_platform.powershell_available(), "Windows PowerShell"))
        else:
            checks.extend(((shutil.which("wslpath") is not None, "WSL path conversion: wslpath"),
                           (runtime_platform.powershell_available(), "Windows PowerShell interop")))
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
        checks.extend(_artifact_checks(artifacts))
        if config.get("display", {}).get("backend") == "cnc-ddraw":
            checks.append(((artifacts / release.DDRAW_FILES[0]).is_file()
                           and (artifacts / release.DDRAW_MANIFEST).is_file(),
                           "display artifacts: ddraw.dll and ddraw-manifest.json"))
        python = config["windows_python"]
        exists = windows_python_exists(python)
        checks.append((exists, "Windows Python executable"))
        if exists:
            checks.append((iced_x86_available(python),
                           "Windows Python imports iced_x86 (loader patch)"))
        checks.extend(_target_checks(config, home, source, artifacts))
    elif stage == "artifacts":
        artifacts = home.root / "artifacts"
        config_path = home.file("config", "game-runtime.local.json")
        if config_path.is_file():
            try:
                artifacts = configured_artifacts(config_path)
            except ValueError as error:
                checks.append((False, str(error)))
                return checks
        try:
            summary = release.verify(artifacts)
        except (OSError, release.ReleaseError) as error:
            checks.append((False, f"release artifacts: {error}"))
        else:
            checks.append((True, f"release {summary['version']} verified "
                                  f"({summary['files']} files) at {summary['directory']}"))
    elif stage == "dsh":
        checks.extend((shutil.which(tool) is not None, f"DSH command: {tool}")
                      for tool in ("node", "pnpm", "dsh"))
        checks.append(((PLUGIN / "lib/index.js").is_file(), "plugin build output"))
    return checks


def render_checks(checks: list[tuple[bool, str]], stage: str, as_json: bool) -> str:
    """Render a check result in a form an agent can parse or a human can read."""
    ok = all(item[0] for item in checks)
    hint = ("See docs/runtime/inputs.md for external input acquisition and directory rules."
            if not ok and stage in ("prepare", "artifacts") else None)
    if as_json:
        payload = {"ok": ok, "stage": stage,
                   "checks": [{"ok": passed, "message": message}
                              for passed, message in checks]}
        if hint is not None:
            payload["hint"] = hint
        return json.dumps(payload, ensure_ascii=False, indent=2)
    lines = [f"{'PASS' if passed else 'MISSING'}: {message}" for passed, message in checks]
    if hint is not None:
        lines.append(hint)
    lines.append("Checks are preliminary; prepare validates hashes, ownership and Windows interop again.")
    return "\n".join(lines)


def render_environment(home: AgentHome, fmt: str) -> str:
    """Export the pinned paths in a shell or machine-readable form."""
    env = environment(home)
    values = {key: env[key] for key in ENV_KEYS}
    if fmt == "json":
        return json.dumps(values, ensure_ascii=False, indent=2)
    if fmt == "powershell":
        return "\n".join(f"$env:{key} = '{value.replace(chr(39), chr(39) * 2)}'"
                         for key, value in values.items())
    return "\n".join(f"export {key}={shlex.quote(value)}" for key, value in values.items())


def verify(home: AgentHome, *, game: bool = False, port: int | None = None) -> list[dict]:
    """Run the offline MCP handshake and, optionally, one read-only game query."""
    if port is not None and not 1 <= port <= 65535:
        raise ValueError("--port must be an integer from 1 to 65535")
    commands = [("mcp-dry-run", [sys.executable, str(ROOT / "scripts/e2e_match.py"), "--dry-run"], {})]
    if game:
        extra = {"RA2YR_PORT": str(port)} if port is not None else {}
        commands.append(("game-read", [sys.executable, str(ROOT / "scripts/smoke_observation.py")], extra))
    results = []
    for name, command, extra in commands:
        result = run_capture(command, home, extra)
        results.append({"name": name, "ok": result.returncode == 0,
                        "returncode": result.returncode,
                        "stdout": (result.stdout or "")[-4000:],
                        "stderr": (result.stderr or "")[-4000:]})
    return results


def render_verification(results: list[dict], as_json: bool) -> str:
    ok = all(item["ok"] for item in results)
    if as_json:
        return json.dumps({"ok": ok, "checks": results}, ensure_ascii=False, indent=2)
    lines = []
    for item in results:
        lines.append(f"{'PASS' if item['ok'] else 'FAIL'}: {item['name']} (exit {item['returncode']})")
        if not item["ok"] and item["stderr"]:
            lines.append(item["stderr"].rstrip())
    return "\n".join(lines)


def configured_artifacts(path: Path) -> Path:
    """Read only artifacts_dir; the rest of the game config may still be empty."""
    try:
        document = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ValueError(f"cannot read game configuration: {error}") from error
    if not isinstance(document, dict):
        raise ValueError("game configuration is not a JSON object")
    value = document.get("artifacts_dir")
    if not isinstance(value, str) or not value:
        raise ValueError("game configuration has no artifacts_dir")
    return Path(value)


def workspace_command(args) -> int:
    """Initialize one long-lived agent workspace without requiring an app HOME."""
    try:
        root = Path(args.root)
        if not runtime_platform.is_absolute_path(root):
            raise ValueError("--root must be an absolute path")
        name = args.name
        if (not isinstance(name, str) or not name or name in {".", ".."}
                or any(character in name for character in ("/", "\\", "\x00"))):
            raise ValueError("--name must be a single directory name")
        if root.is_symlink():
            raise ValueError(f"--root must not be a symlink: {root}")
        target = root / name
        if target.is_symlink():
            raise ValueError(f"workspace must not be a symlink: {target}")
        existed = target.exists()
        path = new_workspace.initialize(target, update=args.update)
        result = {
            "ok": True,
            "action": "updated" if existed else "created",
            "workspace": str(path.resolve()),
            "template": new_workspace.TEMPLATE_VERSION,
        }
    except (OSError, ValueError) as error:
        if args.json:
            print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False))
            return 1
        raise
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"{'Updated' if existed else 'Initialized'}: {result['workspace']}")
    return 0


def artifacts_command(home: AgentHome, args) -> int:
    """Install or verify a release; JSON errors stay machine-readable."""
    try:
        if args.artifacts_action == "install":
            destination = args.dest or home.root / "artifacts"
            config = None
            if not args.no_config:
                config = args.config or home.file("config", "game-runtime.local.json")
                if args.config is not None and not config.is_file():
                    raise ValueError(f"config does not exist: {config}")
                if not config.is_file():
                    config = None
            result = release.install(args.archive, destination, config=config)
            if args.json:
                print(json.dumps(result, ensure_ascii=False, indent=2))
            else:
                print(f"Installed release {result['version']} at {result['destination']}")
            return 0
        target = args.dir
        if target is None:
            config_path = home.file("config", "game-runtime.local.json")
            target = configured_artifacts(config_path) if config_path.is_file() else home.root / "artifacts"
        result = release.verify(target)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(f"PASS: release {result['version']} ({result['files']} files) at {result['directory']}")
        return 0
    except (OSError, release.ReleaseError) as error:
        if args.json:
            print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False))
            return 1
        raise


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--home", type=Path, help="absolute application directory; defaults to RA2YR_AGENT_HOME")
    commands = result.add_subparsers(dest="stage", required=True)
    init = commands.add_parser("init", help="create storage and configuration templates; preserve existing files")
    init.add_argument("--import-config", type=Path)
    init.add_argument("--import-actions", type=Path)
    init.add_argument("--confirm-import", action="store_true")
    init.add_argument("--source-dir", help="Steam game directory (absolute path)")
    shape = init.add_mutually_exclusive_group()
    shape.add_argument("--target-dir", help="single prepared game directory (absolute path)")
    shape.add_argument("--instances-root", help="directory pool root (absolute path)")
    init.add_argument("--spawner-archive", help="yr-patches.zip path (absolute path)")
    init.add_argument("--map-file", help="extracted plain INI map path (absolute path)")
    init.add_argument("--maps-dir", help="optional map directory for the settings page (absolute path)")
    init.add_argument("--artifacts-dir", help="build artifacts directory (absolute path)")
    init.add_argument("--windows-python", help="Windows Python executable or command")
    init.add_argument("--json", action="store_true", help="print a machine-readable result")
    doctor = commands.add_parser("doctor", help="read-only prerequisite checks with actionable output")
    doctor.add_argument("--stage", dest="check_stage", choices=("build", "prepare", "artifacts", "dsh"), default="prepare")
    doctor.add_argument("--json", action="store_true")
    check_command = commands.add_parser("check", help="read-only prerequisite checks; doctor is the preferred name")
    check_command.add_argument("--stage", dest="check_stage", choices=("build", "prepare", "artifacts", "dsh"), default="build")
    check_command.add_argument("--json", action="store_true")
    artifacts = commands.add_parser("artifacts", help="install or verify a prebuilt release")
    artifact_commands = artifacts.add_subparsers(dest="artifacts_action", required=True)
    artifact_install = artifact_commands.add_parser("install", help="verify and install a release zip")
    artifact_install.add_argument("--archive", type=Path, required=True)
    artifact_install.add_argument("--dest", type=Path, help="absolute destination; defaults to HOME/artifacts")
    artifact_install.add_argument("--config", type=Path, help="game config to update; defaults to HOME config")
    artifact_install.add_argument("--no-config", action="store_true", help="leave game configuration unchanged")
    artifact_install.add_argument("--json", action="store_true")
    artifact_verify = artifact_commands.add_parser("verify", help="verify an installed release directory")
    artifact_verify.add_argument("--dir", type=Path, help="release directory; defaults to configured artifacts_dir")
    artifact_verify.add_argument("--json", action="store_true")
    workspace = commands.add_parser("workspace", help="initialize a long-lived agent workspace")
    workspace_commands = workspace.add_subparsers(dest="workspace_action", required=True)
    workspace_init = workspace_commands.add_parser("init", help="create or update one workspace")
    workspace_init.add_argument("--root", type=Path, required=True,
                                help="absolute parent directory for agent workspaces")
    workspace_init.add_argument("--name", required=True, help="single directory name, for example player-a")
    workspace_init.add_argument("--update", action="store_true",
                                help="refresh the marker without touching AGENTS.md")
    workspace_init.add_argument("--json", action="store_true")
    env = commands.add_parser("env", help="print pinned environment exports or JSON")
    env.add_argument("--format", choices=("posix", "powershell", "json"), default="posix")
    verify_command = commands.add_parser("verify", help="run the offline MCP handshake and optional read-only game query")
    verify_command.add_argument("--json", action="store_true")
    verify_command.add_argument("--game", action="store_true", help="also query a running game read-only")
    verify_command.add_argument("--port", type=int, help="game service port for --game")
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
        if args.stage == "workspace":
            return workspace_command(args)
        home = AgentHome(args.home) if args.home is not None else AgentHome.from_env()
        if args.stage == "init":
            settings = {key: getattr(args, key) for key in INIT_SETTINGS}
            messages = initialize(home, import_config=args.import_config,
                                  import_actions=args.import_actions,
                                  confirm_import=args.confirm_import, settings=settings)
            if args.json:
                print(json.dumps({"ok": True,
                                  "messages": [{"action": action, "path": str(path)}
                                               for action, path in messages]},
                                 ensure_ascii=False, indent=2))
            else:
                for action, path in messages:
                    print(f"{action} {path}")
                try:
                    prepare_game.read_config(home.file("config", "game-runtime.local.json"))
                except (OSError, ValueError):
                    print("Fill source_dir, instances_root, spawner_archive and map_file before prepare; see docs/runtime/quickstart.md")
            return 0
        if args.stage in ("check", "doctor"):
            checks = check(home, args.check_stage)
            print(render_checks(checks, args.check_stage, args.json))
            return 0 if all(ok for ok, _ in checks) else 1
        if args.stage == "artifacts":
            return artifacts_command(home, args)
        require_initialized(home)
        if args.stage == "env":
            print(render_environment(home, args.format))
            return 0
        if args.stage == "verify":
            results = verify(home, game=args.game, port=args.port)
            print(render_verification(results, args.json))
            return 0 if all(item["ok"] for item in results) else 1
        if args.stage == "run":
            command = args.command[1:] if args.command[:1] == ["--"] else args.command
            if not command:
                raise ValueError("run requires a command after --")
            return run(command, home)
        if args.stage == "build":
            if runtime_platform.is_windows():
                raise ValueError("native Windows cannot build the engine; "
                                 "install a release with: setup.py artifacts install")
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
