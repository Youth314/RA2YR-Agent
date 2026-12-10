#!/usr/bin/env python3
"""Package, verify and install self-contained Windows build artifacts.

The release contains only project-built binaries, build manifests and license
texts.  The game, maps, spawner archive and Python runtime stay external; see
docs/runtime/inputs.md for that contract.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

FORMAT = "ra2yr-agent-release"
SCHEMA = 1
MANIFEST = "release-manifest.json"
SUMS = "SHA256SUMS"
ENGINE_MANIFEST = "manifest.json"
DDRAW_MANIFEST = "ddraw-manifest.json"
ENGINE_FILES = ("libra2yrcpp.dll", "ra2yrcppcli.exe", "addscn.exe")
DDRAW_FILES = ("ddraw.dll",)
REQUIRED_FILES = (*ENGINE_FILES, ENGINE_MANIFEST)
MAX_ARCHIVE_FILES = 256
MAX_ARCHIVE_BYTES = 256 * 1024 * 1024
ROLES = {
    "libra2yrcpp.dll": "engine-library",
    "ra2yrcppcli.exe": "engine-cli",
    "addscn.exe": "engine-tool",
    "ddraw.dll": "display-library",
    ENGINE_MANIFEST: "engine-build-manifest",
    DDRAW_MANIFEST: "display-build-manifest",
}
VENDORS = (("vendor/ra2yrcpp", "ra2yrcpp"), ("vendor/cnc-ddraw", "cnc-ddraw"))


class ReleaseError(ValueError):
    """A release input, manifest or archive is not safe to use."""


def digest_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def digest_file(path: Path) -> str:
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ReleaseError(f"cannot read {path}: {error}") from error
    if not isinstance(data, dict):
        raise ReleaseError(f"{path} is not a JSON object")
    return data


def _safe_file_name(name: str) -> str:
    """A release payload name is one ordinary path component."""
    if (not isinstance(name, str) or not name or name in {".", ".."}
            or "/" in name or "\\" in name or "\x00" in name):
        raise ReleaseError(f"unsafe release file name: {name!r}")
    return name


def _safe_member(name: str) -> str:
    """Reject absolute, traversal and backslash archive members."""
    if not isinstance(name, str) or not name or "\\" in name or "\x00" in name:
        raise ReleaseError(f"unsafe archive member: {name!r}")
    path = PurePosixPath(name)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise ReleaseError(f"unsafe archive member: {name!r}")
    return path.as_posix()


def _sha256_entry(entry: dict, path: Path, label: str) -> dict:
    if not isinstance(entry, dict) or not isinstance(entry.get("sha256"), str):
        raise ReleaseError(f"{label} has no sha256 entry")
    actual = digest_file(path)
    if actual != entry["sha256"]:
        raise ReleaseError(f"{label} does not match its manifest hash")
    size = path.stat().st_size
    if "size_bytes" in entry and entry["size_bytes"] != size:
        raise ReleaseError(f"{label} does not match its manifest size")
    return {"sha256": actual, "size_bytes": size}


def _engine_manifest(artifacts: Path) -> dict:
    manifest = _read_json(artifacts / ENGINE_MANIFEST)
    files = manifest.get("files")
    if not isinstance(files, dict):
        raise ReleaseError(f"{artifacts / ENGINE_MANIFEST} has no files mapping")
    for name in ENGINE_FILES:
        if name not in files:
            raise ReleaseError(f"engine manifest is missing {name}")
        path = artifacts / _safe_file_name(name)
        if not path.is_file() or path.is_symlink():
            raise ReleaseError(f"missing regular engine artifact: {path}")
        _sha256_entry(files[name], path, name)
    for key in ("source_revision", "source_fingerprint"):
        if not isinstance(manifest.get(key), str) or not manifest[key]:
            raise ReleaseError(f"engine manifest is missing {key}")
    return manifest


def _ddraw_manifest(artifacts: Path, *, required: bool) -> dict | None:
    path = artifacts / DDRAW_MANIFEST
    dll = artifacts / DDRAW_FILES[0]
    if not path.is_file() and not dll.exists():
        if required:
            raise ReleaseError(f"missing display artifacts under {artifacts}")
        return None
    if not path.is_file() or not dll.is_file():
        raise ReleaseError(f"display artifacts are incomplete under {artifacts}")
    manifest = _read_json(path)
    files = manifest.get("files")
    if not isinstance(files, dict) or not isinstance(files.get(DDRAW_FILES[0]), dict):
        raise ReleaseError(f"{path} does not describe {DDRAW_FILES[0]}")
    _sha256_entry(files[DDRAW_FILES[0]], dll, DDRAW_FILES[0])
    return manifest


def _license_payload() -> tuple[dict[str, bytes], str]:
    """Collect declared license texts and build the third-party notice."""
    payload: dict[str, bytes] = {}
    components = []
    for directory, vendor in VENDORS:
        source = ROOT / directory
        manifest_path = source / "SOURCES.json"
        if not manifest_path.is_file():
            continue
        manifest = _read_json(manifest_path)
        payload[f"licenses/{vendor}/SOURCES.json"] = manifest_path.read_bytes()
        for component in manifest.get("components", []):
            if not isinstance(component, dict):
                continue
            prefix = "" if component.get("path") in {None, "."} else component["path"]
            for name in component.get("licenses", []):
                license_path = source / prefix / name
                if not license_path.is_file():
                    raise ReleaseError(f"declared license is missing: {license_path}")
                destination = f"licenses/{vendor}/" + (
                    f"{prefix}/" if prefix else "") + name
                payload[_safe_member(destination)] = license_path.read_bytes()
            components.append((vendor, component))
    project_license = ROOT / "LICENSE"
    if not project_license.is_file():
        raise ReleaseError("project LICENSE is missing")
    payload["LICENSE"] = project_license.read_bytes()
    payload["THIRD-PARTY-NOTICES.md"] = _notices(components).encode("utf-8")
    return payload, "THIRD-PARTY-NOTICES.md"


def _notices(components) -> str:
    lines = [
        "# Third-party notices",
        "",
        "This archive contains binaries compiled from the vendored sources below.",
        "The project's own code is MIT-licensed; each component keeps its own terms.",
        "",
        "| Component | Revision | License | Status |",
        "| --- | --- | --- | --- |",
    ]
    for vendor, component in components:
        name = f"{vendor}/{component.get('path')}" if component.get("path") != "." else vendor
        licenses = ", ".join(component.get("licenses", [])) or "no license file"
        status = component.get("license_status", "unknown")
        lines.append(f"| {name} | `{component.get('revision', '')}` | {licenses} | {status} |")
    lines.extend([
        "",
        "## YRpp",
        "",
        "The vendored `ra2yrcpp/3rdparty/YRpp` snapshot declares no license file and",
        "its redistribution authorization is unverified in `vendor/ra2yrcpp/SOURCES.json`.",
        "The binaries in this archive were built from that snapshot by the project",
        "maintainer.  This notice records the unresolved status; it is not a license",
        "grant or a claim that redistribution is authorized.",
        "",
        "The corresponding source, revision records and local maintenance patches are",
        "available in the project repository.",
        "",
    ])
    return "\n".join(lines)


def _git(*args: str) -> str | None:
    try:
        result = subprocess.run(["git", *args], cwd=ROOT, capture_output=True,
                                text=True, check=False)
    except OSError:
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def _created_at() -> str:
    raw = os.environ.get("SOURCE_DATE_EPOCH")
    try:
        epoch = int(raw) if raw is not None else int(datetime.now(tz=timezone.utc).timestamp())
    except ValueError:
        epoch = 0
    stamp = datetime.fromtimestamp(epoch, tz=timezone.utc).replace(microsecond=0)
    return stamp.isoformat().replace("+00:00", "Z")


def _payload(artifacts: Path, version: str, *, without_ddraw: bool) -> dict[str, bytes]:
    engine = _engine_manifest(artifacts)
    ddraw = _ddraw_manifest(artifacts, required=not without_ddraw)
    payload: dict[str, bytes] = {}
    entries: dict[str, dict] = {}
    for name in (*ENGINE_FILES, ENGINE_MANIFEST):
        data = (artifacts / name).read_bytes()
        payload[name] = data
        entry = {"sha256": digest_bytes(data), "size_bytes": len(data), "role": ROLES[name]}
        if name in engine["files"]:
            source = engine["files"][name]
            for key in ("architecture", "imports"):
                if key in source:
                    entry[key] = source[key]
        entries[name] = entry
    if ddraw is not None:
        data = (artifacts / DDRAW_MANIFEST).read_bytes()
        payload[DDRAW_MANIFEST] = data
        entries[DDRAW_MANIFEST] = {
            "sha256": digest_bytes(data), "size_bytes": len(data),
            "role": ROLES[DDRAW_MANIFEST]}
        data = (artifacts / DDRAW_FILES[0]).read_bytes()
        payload[DDRAW_FILES[0]] = data
        entry = {"sha256": digest_bytes(data), "size_bytes": len(data),
                 "role": ROLES[DDRAW_FILES[0]]}
        source = ddraw["files"][DDRAW_FILES[0]]
        for key in ("architecture", "imports"):
            if key in source:
                entry[key] = source[key]
        entries[DDRAW_FILES[0]] = entry
    licenses, notices = _license_payload()
    for name, data in licenses.items():
        payload[name] = data
        entries[name] = {"sha256": digest_bytes(data), "size_bytes": len(data), "role": "license"}
    readme = _readme(version, engine, ddraw is not None).encode("utf-8")
    payload["README.txt"] = readme
    entries["README.txt"] = {"sha256": digest_bytes(readme), "size_bytes": len(readme),
                             "role": "documentation"}
    manifest = {
        "format": FORMAT,
        "schema": SCHEMA,
        "version": version,
        "created_at": _created_at(),
        "source_revision": engine["source_revision"],
        "source_fingerprint": engine["source_fingerprint"],
        "display_source_fingerprint": (ddraw or {}).get("source_fingerprint"),
        "project_revision": _git("rev-parse", "HEAD") or engine.get("project_revision"),
        "project_dirty": bool(_git("status", "--porcelain")),
        "toolchain": engine.get("toolchain"),
        "files": entries,
        "notices": notices,
    }
    payload[MANIFEST] = (json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True)
                         + "\n").encode("utf-8")
    sums = [f"{digest_bytes(data)}  {name}" for name, data in sorted(payload.items())]
    payload[SUMS] = ("\n".join(sums) + "\n").encode("utf-8")
    return payload


def _readme(version: str, engine: dict, has_display: bool) -> str:
    lines = [
        "RA2YR-Agent Windows build artifacts",
        "",
        f"Version: {version}",
        f"Source revision: {engine['source_revision']}",
        f"Display DLL included: {'yes' if has_display else 'no'}",
        "",
        "This archive contains only project-built Windows binaries, build manifests",
        "and license texts.  It does not contain the game, maps, the CnCNet spawner",
        "archive, or Python.",
        "",
        "Install into an explicit directory from a repository checkout:",
        "",
        "  python3 scripts/setup.py artifacts install --archive <this.zip>",
        "",
        "Then verify the installed manifest and prepare the game separately:",
        "",
        "  python3 scripts/setup.py doctor --stage artifacts",
        "  python3 scripts/setup.py doctor --stage prepare",
        "",
        "External input and directory requirements:",
        "  https://github.com/Youth314/RA2YR-Agent/blob/main/docs/runtime/inputs.md",
        "",
        "YRpp has no declared license and its redistribution authorization is",
        "unverified.  See THIRD-PARTY-NOTICES.md before redistributing this archive.",
        "",
    ]
    return "\n".join(lines)


def _write_zip(payload: dict[str, bytes], output: Path, *, force: bool) -> Path:
    output = Path(output)
    if output.exists() and not force:
        raise ReleaseError(f"output already exists: {output}; choose another path or pass --force")
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.name + ".tmp")
    try:
        with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
            for name in sorted(payload):
                info = zipfile.ZipInfo(_safe_member(name), date_time=(1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o644 << 16
                archive.writestr(info, payload[name])
        os.replace(temporary, output)
    finally:
        if temporary.exists():
            temporary.unlink()
    return output


def package(artifacts: Path, output: Path, version: str, *,
            without_ddraw: bool = False, force: bool = False) -> dict:
    artifacts = Path(artifacts)
    if not artifacts.is_dir() or artifacts.is_symlink():
        raise ReleaseError(f"artifacts directory is missing or a symlink: {artifacts}")
    if not version or any(character.isspace() for character in version):
        raise ReleaseError("version must be a nonempty string without whitespace")
    payload = _payload(artifacts, version, without_ddraw=without_ddraw)
    archive = _write_zip(payload, Path(output), force=force)
    return {
        "ok": True,
        "archive": str(archive.resolve()),
        "version": version,
        "files": len(payload),
        "sha256": digest_file(archive),
        "size_bytes": archive.stat().st_size,
    }


def _validate_release_manifest(manifest: dict) -> dict[str, dict]:
    if manifest.get("format") != FORMAT or manifest.get("schema") != SCHEMA:
        raise ReleaseError("unsupported release manifest format")
    if not isinstance(manifest.get("version"), str) or not manifest["version"]:
        raise ReleaseError("release manifest is missing version")
    files = manifest.get("files")
    if not isinstance(files, dict) or not files:
        raise ReleaseError("release manifest is missing files")
    for name in files:
        _safe_member(name)
    for name in REQUIRED_FILES:
        if name not in files:
            raise ReleaseError(f"release manifest is missing {name}")
    if any(name in files for name in (MANIFEST, SUMS)):
        raise ReleaseError("release manifest must not list itself or SHA256SUMS")
    return files


def verify(directory: Path) -> dict:
    directory = Path(directory)
    if not directory.is_dir() or directory.is_symlink():
        raise ReleaseError(f"release directory is missing or a symlink: {directory}")
    manifest = _read_json(directory / MANIFEST)
    files = _validate_release_manifest(manifest)
    for name, entry in sorted(files.items()):
        path = directory / _safe_member(name)
        if not path.is_file() or path.is_symlink():
            raise ReleaseError(f"release file is missing or a symlink: {path}")
        _sha256_entry(entry, path, name)
    if DDRAW_FILES[0] in files and DDRAW_MANIFEST not in files:
        raise ReleaseError("display DLL is present without its manifest")
    sums_path = directory / SUMS
    if not sums_path.is_file() or sums_path.is_symlink():
        raise ReleaseError(f"missing {sums_path}")
    sums = {}
    for line in sums_path.read_text(encoding="utf-8").splitlines():
        checksum, separator, name = line.partition("  ")
        if not separator or len(checksum) != 64 or not name:
            raise ReleaseError(f"malformed {SUMS} line: {line!r}")
        sums[_safe_member(name)] = checksum
    expected = set(files) | {MANIFEST}
    if set(sums) != expected:
        raise ReleaseError(f"{SUMS} does not describe exactly the release files")
    for name, checksum in sums.items():
        if digest_file(directory / name) != checksum:
            raise ReleaseError(f"{SUMS} does not match {name}")
    return {
        "ok": True,
        "directory": str(directory.resolve()),
        "version": manifest["version"],
        "source_revision": manifest.get("source_revision"),
        "files": len(files),
        "display": DDRAW_FILES[0] in files,
    }


def _extract(archive: Path, directory: Path) -> None:
    try:
        with zipfile.ZipFile(archive) as bundle:
            infos = bundle.infolist()
            if len(infos) > MAX_ARCHIVE_FILES:
                raise ReleaseError("archive contains too many files")
            total = 0
            for info in infos:
                name = _safe_member(info.filename)
                if info.is_dir():
                    continue
                mode = (info.external_attr >> 16) & 0o170000
                if mode == 0o120000:
                    raise ReleaseError(f"archive contains a symlink: {name}")
                target = directory / name
                target.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(info) as source, target.open("wb") as destination:
                    while True:
                        chunk = source.read(1024 * 1024)
                        if not chunk:
                            break
                        total += len(chunk)
                        if total > MAX_ARCHIVE_BYTES:
                            raise ReleaseError("archive expands beyond the size limit")
                        destination.write(chunk)
    except (OSError, zipfile.BadZipFile) as error:
        raise ReleaseError(f"cannot read archive {archive}: {error}") from error


def _update_config(path: Path, artifacts_dir: Path) -> bool:
    path = Path(path)
    if path.is_symlink():
        raise ReleaseError(f"config must not be a symlink: {path}")
    document = _read_json(path)
    value = str(artifacts_dir.resolve())
    if document.get("artifacts_dir") == value:
        return False
    document["artifacts_dir"] = value
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n",
                         encoding="utf-8")
    os.replace(temporary, path)
    return True


def install(archive: Path, dest: Path, *, config: Path | None = None) -> dict:
    archive = Path(archive)
    dest = Path(dest).expanduser()
    if not dest.is_absolute() or ".." in dest.parts:
        raise ReleaseError("destination must be an absolute path without '..'")
    if not archive.is_file() or archive.is_symlink():
        raise ReleaseError(f"release archive is missing or a symlink: {archive}")
    if config is not None and (not Path(config).is_file() or Path(config).is_symlink()):
        raise ReleaseError(f"configuration is missing or a symlink: {config}")
    if dest.exists() and (dest.is_symlink() or not dest.is_dir()):
        raise ReleaseError(f"destination is not a regular directory: {dest}")
    parent = dest.parent
    parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ra2yr-release-", dir=parent) as scratch:
        scratch_path = Path(scratch)
        _extract(archive, scratch_path)
        summary = verify(scratch_path)
        names = sorted(path.relative_to(scratch_path).as_posix()
                       for path in scratch_path.rglob("*") if path.is_file())
        conflict = []
        missing = []
        for name in names:
            target = dest / name
            if target.exists():
                if (target.is_symlink() or not target.is_file()
                        or target.read_bytes() != (scratch_path / name).read_bytes()):
                    conflict.append(name)
            else:
                missing.append(name)
        if conflict:
            raise ReleaseError("destination already contains different files: "
                               + ", ".join(conflict))
        if missing:
            dest.mkdir(mode=0o700, parents=True, exist_ok=True)
            for name in missing:
                target = dest / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(scratch_path / name, target)
        changed = bool(missing)
        config_changed = _update_config(config, dest) if config is not None else False
    return {
        "ok": True,
        "destination": str(dest.resolve()),
        "version": summary["version"],
        "files": summary["files"],
        "changed": changed,
        "config_changed": config_changed,
    }


def verify_archive(archive: Path) -> dict:
    archive = Path(archive)
    if not archive.is_file() or archive.is_symlink():
        raise ReleaseError(f"release archive is missing or a symlink: {archive}")
    with tempfile.TemporaryDirectory(prefix="ra2yr-release-") as scratch:
        directory = Path(scratch)
        _extract(archive, directory)
        summary = verify(directory)
        summary.pop("directory", None)
        summary["archive"] = str(archive.resolve())
        return summary


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    build = commands.add_parser("package", help="package build artifacts into a release zip")
    build.add_argument("--artifacts", type=Path,
                       default=ROOT / "build/game-runtime/artifacts")
    build.add_argument("--output", type=Path)
    build.add_argument("--version", default=None)
    build.add_argument("--without-ddraw", action="store_true")
    build.add_argument("--force", action="store_true")
    build.add_argument("--json", action="store_true")

    check = commands.add_parser("verify", help="verify an installed directory or a release zip")
    target = check.add_mutually_exclusive_group(required=True)
    target.add_argument("--dir", type=Path)
    target.add_argument("--archive", type=Path)
    check.add_argument("--json", action="store_true")

    unpack = commands.add_parser("install", help="verify and install a release zip")
    unpack.add_argument("--archive", type=Path, required=True)
    unpack.add_argument("--dest", type=Path, required=True)
    unpack.add_argument("--config", type=Path)
    unpack.add_argument("--json", action="store_true")
    return parser.parse_args(argv)


def _version() -> str:
    try:
        from ra2yr_agent import __version__
    except ImportError as error:
        raise ReleaseError(f"cannot read the project version: {error}") from error
    return __version__


def main(argv=None) -> int:
    args = parse_args(argv)
    try:
        if args.command == "package":
            version = args.version or _version()
            output = args.output or ROOT / "dist" / f"ra2yr-agent-{version}-win32.zip"
            result = package(args.artifacts, output, version,
                             without_ddraw=args.without_ddraw, force=args.force)
        elif args.command == "verify":
            result = verify(args.dir) if args.dir is not None else verify_archive(args.archive)
        else:
            result = install(args.archive, args.dest, config=args.config)
    except (OSError, ReleaseError, zipfile.BadZipFile) as error:
        if args.json:
            print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False))
        else:
            print(f"release failed: {error}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif args.command == "package":
        print(f"Release: {result['archive']}\nVersion: {result['version']}\n"
              f"Files: {result['files']}\nSHA-256: {result['sha256']}")
    elif args.command == "verify":
        print(f"PASS: release {result['version']} ({result['files']} files) at {result['directory']}")
    else:
        print(f"Installed release {result['version']} at {result['destination']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
