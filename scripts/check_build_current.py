#!/usr/bin/env python3
"""Fail when the canonical Windows builds are older than their vendor sources."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import release  # noqa: E402
import vendor_sources  # noqa: E402

DEFAULT_BUILD = ROOT / "build/game-runtime"
REBUILD = "python3 scripts/build_engine.py --reuse --jobs 4"
DDRAW_REBUILD = "python3 scripts/build_ddraw.py --jobs 4"
DDRAW_SOURCE = ROOT / "vendor/cnc-ddraw"


def check_engine(build_dir: Path) -> tuple[bool, str]:
    """Return (ok, message); a missing build is skipped, not an error."""
    manifest_path = Path(build_dir) / "artifacts" / "manifest.json"
    if not manifest_path.is_file():
        return True, f"no build manifest at {manifest_path}; skipped"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return False, f"cannot read {manifest_path}: {exc}"
    if not isinstance(manifest, dict):
        return False, f"{manifest_path} is not an object"
    current = vendor_sources.verify_vendor()
    if manifest.get("source_revision") != current["source_revision"]:
        return False, f"manifest revision is not {current['source_revision']}; rebuild with: {REBUILD}"
    if manifest.get("source_fingerprint") != current["source_fingerprint"]:
        return False, f"build artifacts do not match current vendor sources; rebuild with: {REBUILD}"
    return True, f"canonical build matches vendor {current['source_revision'][:8]}"


def check_ddraw(build_dir: Path) -> tuple[bool, str]:
    """Check the patched cnc-ddraw build; absence is skipped like the engine."""
    artifacts = Path(build_dir) / "artifacts"
    manifest_path = artifacts / "ddraw-manifest.json"
    if not manifest_path.is_file():
        return True, f"no ddraw build manifest at {manifest_path}; skipped"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return False, f"cannot read {manifest_path}: {exc}"
    if not isinstance(manifest, dict):
        return False, f"{manifest_path} is not an object"
    current = vendor_sources.verify_vendor(DDRAW_SOURCE)
    if manifest.get("source_fingerprint") != current["source_fingerprint"]:
        return False, f"ddraw build does not match current vendor sources; rebuild with: {DDRAW_REBUILD}"
    entry = (manifest.get("files") or {}).get("ddraw.dll")
    if not isinstance(entry, dict):
        return False, f"{manifest_path} does not describe ddraw.dll"
    dll = artifacts / "ddraw.dll"
    try:
        digest = hashlib.sha256(dll.read_bytes()).hexdigest()
    except OSError as exc:
        return False, f"cannot read {dll}: {exc}"
    if digest != entry.get("sha256"):
        return False, f"{dll} does not match its manifest; rebuild with: {DDRAW_REBUILD}"
    return True, f"ddraw build matches vendor {current['source_revision'][:8]}"


def check_release(artifacts: Path) -> tuple[bool, str]:
    """Verify an installed release against the current vendor sources."""
    artifacts = Path(artifacts)
    try:
        summary = release.verify(artifacts)
        manifest = json.loads((artifacts / release.MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError, release.ReleaseError) as exc:
        return False, f"release artifacts are invalid: {exc}"
    current = vendor_sources.verify_vendor()
    if manifest.get("source_fingerprint") != current["source_fingerprint"]:
        return False, "release was built from different vendor sources; install a matching release"
    return True, f"release {summary['version']} matches vendor {current['source_revision'][:8]}"


def check(build_dir: Path) -> tuple[bool, str]:
    ok_engine, engine = check_engine(build_dir)
    ok_ddraw, ddraw = check_ddraw(build_dir)
    return ok_engine and ok_ddraw, f"{engine}; {ddraw}"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, default=DEFAULT_BUILD)
    parser.add_argument("--artifacts", type=Path,
                        help="verify an installed release directory instead of a local build")
    args = parser.parse_args(argv)
    ok, message = check_release(args.artifacts) if args.artifacts else check(args.build_dir)
    print(("PASS: " if ok else "ERROR: ") + message, file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
