#!/usr/bin/env python3
"""Build the patched cnc-ddraw DLL from the vendored source."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys

if __package__:
    from . import build_engine, vendor_sources
else:
    import build_engine
    import vendor_sources

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from ra2yr_agent.paths import subprocess_environment, validate_application_write  # noqa: E402

SOURCE = ROOT / "vendor/cnc-ddraw"
DEFAULT_BUILD = ROOT / "build/ddraw"
DEFAULT_ARTIFACTS = ROOT / "build/game-runtime/artifacts"
DLL = "ddraw.dll"
MANIFEST = "ddraw-manifest.json"
#: The upstream release the vendored source was imported from; recorded so a
#: rebuilt DLL is never mistaken for that release binary.
UPSTREAM = {
    "url": "https://github.com/FunkyFr3sh/cnc-ddraw.git",
    "tag": "v7.1.0.0",
    "revision": "541b5de218ec3fbd6ea91e606ebfadc07c1786b0",
    "source_archive_sha256": "25f910ddee138f3fbed7584ddd88239d1c9bec326cb5a993df3b7a96aa8b57b1",
}


def output(*args):
    return subprocess.check_output(args, text=True, env=subprocess_environment()).strip()


def local_changes(source=SOURCE):
    """The declared maintenance edits the built DLL carries."""
    manifest = json.loads((Path(source) / "SOURCES.json").read_text())
    return {name: entry["reason"] for name, entry in manifest.get("local_changes", {}).items()}


def build(build_dir, jobs, artifacts=None):
    if jobs < 1:
        raise ValueError("jobs must be positive")
    artifacts = Path(artifacts) if artifacts is not None else DEFAULT_ARTIFACTS
    build_dir = validate_application_write(build_dir, repo_root=ROOT)
    artifacts = validate_application_write(artifacts, repo_root=ROOT)
    for tool in ("make", "i686-w64-mingw32-gcc", "i686-w64-mingw32-windres",
                 "i686-w64-mingw32-objdump"):
        if shutil.which(tool) is None:
            raise ValueError(f"Missing tool: {tool}")
    source_info = vendor_sources.verify_vendor(SOURCE)
    if build_dir.exists() or build_dir.is_symlink():
        raise ValueError("Use a new build directory; existing outputs are preserved")
    build_dir.mkdir(parents=True)
    (build_dir / "logs").mkdir()
    tree = build_dir / "src"
    # Build in a copy: the Makefile writes inc/git.h and object files into the
    # tree, and the vendored source must stay byte-identical to its manifest.
    shutil.copytree(SOURCE, tree, ignore=shutil.ignore_patterns("SOURCES.json"))
    # The Makefile stamps its version resource from `git describe`; keep it from
    # reporting this project's checkout instead of the upstream tag.
    environment = subprocess_environment()
    environment["GIT_CEILING_DIRECTORIES"] = str(build_dir)
    command = ["make", "-C", str(tree), f"-j{jobs}"]
    log = build_dir / "logs" / "build.log"
    print(f"build: {log}", flush=True)
    with log.open("w") as stream:
        subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT, check=True,
                       env=environment)
    details = build_engine.pe_details(tree / DLL, True)
    final = vendor_sources.verify_vendor(SOURCE)
    if final["source_fingerprint"] != source_info["source_fingerprint"]:
        raise ValueError("Vendor sources changed during the build")
    artifacts.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(tree / DLL, artifacts / DLL)
    manifest = {
        **source_info,
        "upstream": UPSTREAM,
        "compiler": output("i686-w64-mingw32-gcc", "--version").splitlines()[0],
        "make": output("make", "--version").splitlines()[0],
        "local_changes": local_changes(),
        "files": {DLL: details},
    }
    (artifacts / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Build complete: {artifacts / DLL}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, default=DEFAULT_BUILD)
    parser.add_argument("--artifacts-dir", type=Path, default=DEFAULT_ARTIFACTS)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    try:
        build(args.build_dir, args.jobs, args.artifacts_dir)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        print(f"Build failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
