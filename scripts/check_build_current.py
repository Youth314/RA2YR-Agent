#!/usr/bin/env python3
"""Fail when the canonical engine build is older than the current vendor sources."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import vendor_sources  # noqa: E402

DEFAULT_BUILD = ROOT / "build/game-runtime"
REBUILD = "python3 scripts/build_engine.py --reuse --jobs 4"


def check(build_dir: Path) -> tuple[bool, str]:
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


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, default=DEFAULT_BUILD)
    args = parser.parse_args(argv)
    ok, message = check(args.build_dir)
    print(("PASS: " if ok else "ERROR: ") + message, file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
