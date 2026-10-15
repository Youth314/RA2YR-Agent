#!/usr/bin/env python3
"""Prepare an isolated Windows game directory from explicit local inputs."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

if __package__:
    from . import vendor_sources
else:
    import vendor_sources

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = ROOT / "vendor/ra2yrcpp"
SPAWNER_ARCHIVE_SHA256 = "a6d4a85cca7d5c56d864c5a36d9283214d66fb7b5e7ca47b0b65b2078a6bb95f"
POWERSHELL = "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def windows_path(path):
    return subprocess.check_output(["wslpath", "-w", str(path)], text=True).strip()


def quote(value):
    return "'" + value.replace("'", "''") + "'"


def powershell(command, timeout=60):
    encoded = base64.b64encode(command.encode("utf-16le")).decode()
    return subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                          capture_output=True, text=True, timeout=timeout, check=True)


def validate_target(source, target, protected=()):
    source = source.resolve(strict=True)
    resolved = target.resolve()
    if target.exists() or target.is_symlink():
        raise ValueError("Target must be a new directory; existing files are preserved")
    for path in (source, *protected):
        path = path.resolve(strict=True)
        if resolved == path or resolved in path.parents or path in resolved.parents:
            raise ValueError(f"Target overlaps an input path: {path}")
    return source, resolved


def read_config(path):
    data = json.loads(path.read_text())
    required = {"source_dir", "target_dir", "spawner_archive", "map_file", "artifacts_dir", "windows_python"}
    if not isinstance(data, dict) or set(data) != required:
        raise ValueError(f"Config must contain exactly: {', '.join(sorted(required))}")
    if any(not isinstance(value, str) or not value for value in data.values()):
        raise ValueError("All config values must be nonempty strings")
    for key in required - {"windows_python"}:
        if not Path(data[key]).is_absolute():
            raise ValueError(f"Use an absolute WSL path for {key}")
    return data


def write_exclusive(path, data):
    with path.open("xb") as stream:
        stream.write(data)


def transfer(source, target, link=False):
    if target.exists() or target.is_symlink():
        raise ValueError(f"Refusing to overwrite: {target}")
    if link:
        os.link(source, target)
        if not os.path.samefile(source, target):
            raise ValueError(f"Hardlink verification failed: {target}")
    else:
        with source.open("rb") as src, target.open("xb") as dst:
            shutil.copyfileobj(src, dst)


def prepare(config):
    source = Path(config["source_dir"])
    archive = Path(config["spawner_archive"])
    map_file = Path(config["map_file"])
    artifacts = Path(config["artifacts_dir"])
    source, target = validate_target(source, Path(config["target_dir"]), (archive, map_file, artifacts, ROOT))
    if sha256(archive) != SPAWNER_ARCHIVE_SHA256:
        raise ValueError("Spawner archive does not match the approved fingerprint")
    manifest = json.loads((artifacts / "manifest.json").read_text())
    source_info = vendor_sources.verify_vendor(UPSTREAM)
    if manifest["source_revision"] != source_info["source_revision"]:
        raise ValueError("Build manifest is not the pinned baseline")
    if manifest.get("source_fingerprint") != source_info["source_fingerprint"]:
        raise ValueError("Build artifacts do not match the current vendor sources")
    for name, info in manifest["files"].items():
        if Path(name).name != name or "\\" in name or sha256(artifacts / name) != info["sha256"]:
            raise ValueError(f"Invalid or changed build artifact: {name}")
    for name in ("libra2yrcpp.dll", "ra2yrcppcli.exe", "addscn.exe"):
        if name not in manifest["files"]:
            raise ValueError(f"Required artifact missing: {name}")
    map_data = map_file.read_bytes()
    if b"[Map]" not in map_data or b"[Basic]" not in map_data or b"\0" in map_data:
        raise ValueError("map_file must be an extracted plain INI map")
    required = ("gamemd.exe", "BINKW32.DLL", "Blowfish.dll", "ddraw.dll", "DDrawCompat.ini", "RA2MD.INI")
    for name in required:
        if not (source / name).is_file():
            raise ValueError(f"Missing game input: {name}")
    mixes = sorted(path for path in source.iterdir() if path.is_file() and path.suffix.lower() == ".mix")
    if not mixes:
        raise ValueError("No game MIX resources found")
    entries = []
    target.mkdir(parents=True)
    try:
        # Immutable resource links share contents with the installation; only read them.
        for path in mixes:
            transfer(path, target / path.name, link=True)
            entries.append({"file": path.name, "role": "game-resource", "method": "hardlink",
                            "source": str(path), "size_bytes": path.stat().st_size})
        for name in required[1:]:
            transfer(source / name, target / name)
            entries.append({"file": name, "role": "game-runtime-input", "method": "copy",
                            "source": str(source / name), "sha256": sha256(target / name)})
        with zipfile.ZipFile(archive) as zip_input:
            for name in ("gamemd-spawn.exe", "cncnet5.dll"):
                write_exclusive(target / name, zip_input.read("release/cncnet/" + name))
                entries.append({"file": name, "role": "spawner", "method": "archive-extract",
                                "source": str(archive), "member": "release/cncnet/" + name,
                                "sha256": sha256(target / name)})
        for name in manifest["files"]:
            transfer(artifacts / name, target / name)
            entries.append({"file": name, "role": "engine-build", "method": "copy",
                            "source": str(artifacts / name), "sha256": sha256(target / name)})
        setup = target / "_setup"
        setup.mkdir()
        transfer(UPSTREAM / "scripts/patch_gamemd.py", setup / "patch_gamemd.py")
        transfer(UPSTREAM / "data/patches.txt", setup / "patches.txt")
        args = [windows_path(setup / "patch_gamemd.py"), "--auto-patch", "--build-dir", windows_path(target),
                "--raw", windows_path(setup / "patches.txt"), "--input", windows_path(target / "gamemd-spawn.exe"),
                "--output", windows_path(target / "gamemd-spawn-ra2yrcpp.exe")]
        command = "$ErrorActionPreference='Stop'; & " + quote(config["windows_python"]) + " " + " ".join(map(quote, args)) + "; exit $LASTEXITCODE"
        result = powershell(command)
        (setup / "patch.stdout.txt").write_text(result.stdout)
        (setup / "patch.stderr.txt").write_text(result.stderr)
        generated = target / "gamemd-spawn-ra2yrcpp.exe"
        if not generated.is_file() or generated.stat().st_size <= (target / "gamemd-spawn.exe").stat().st_size:
            raise ValueError("Loader patch did not produce the expected new executable")
        entries.append({"file": generated.name, "role": "game-launcher", "method": "generated",
                        "source": "pinned patch_gamemd.py + patches.txt + addscn + spawner", "sha256": sha256(generated)})
        write_exclusive(target / "spawnmap.ini", map_data)
        entries.append({"file": "spawnmap.ini", "role": "test-map", "method": "copy",
                        "source": str(map_file), "sha256": sha256(target / "spawnmap.ini")})
        spawn = """[Settings]
Name=Agent
Scenario=spawnmap.ini
Side=1
Color=6
AIPlayers=1
Seed=1
ShortGame=True
MCVRedeploy=True
BuildOffAlly=True
Crates=False
UnitCount=10
GameSpeed=1
Credits=10000
TechLevel=10
FogOfWar=No
MultiEngineer=Yes
[HouseHandicaps]
Multi2=2
[HouseCountries]
Multi2=1
[HouseColors]
Multi2=1
"""
        write_exclusive(target / "spawn.ini", spawn.replace("\n", "\r\n").encode())
        write_exclusive(target / "ra2yrcpp.json", (json.dumps({"port": 14521, "allowedHostsRegex": "127\\.0\\.0\\.1",
                        "logFilename": "ra2yrcpp.log"}, indent=2) + "\n").encode())
        for name in ("spawn.ini", "ra2yrcpp.json"):
            entries.append({"file": name, "role": "runtime-config", "method": "generated", "sha256": sha256(target / name)})
        for name in ("patch_gamemd.py", "patches.txt"):
            entries.append({"file": "_setup/" + name, "role": "loader-source", "method": "copy", "sha256": sha256(setup / name)})
        record = {"source_dir": str(source), "target_dir": str(target), **source_info,
                  "spawner_archive_sha256": SPAWNER_ARCHIVE_SHA256, "files": entries,
                  "linked_bytes": sum(entry["size_bytes"] for entry in entries if entry["method"] == "hardlink")}
        write_exclusive(target / "game-runtime-manifest.json", (json.dumps(record, indent=2, ensure_ascii=False) + "\n").encode())
    except BaseException:
        print(f"Preparation failed; partial directory preserved for inspection: {target}", file=sys.stderr)
        raise
    print(f"Prepared: {target}")
    print(f"Hardlinked resources: {record['linked_bytes'] / 1024**3:.2f} GiB")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=ROOT / "config/game-runtime.local.json")
    args = parser.parse_args()
    try:
        prepare(read_config(args.config))
    except (ValueError, KeyError, OSError, subprocess.SubprocessError, zipfile.BadZipFile) as error:
        print(f"Preparation failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
