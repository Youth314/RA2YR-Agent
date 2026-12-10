#!/usr/bin/env python3
"""Verify the byte-preserved vendor baseline and explicitly recorded local edits."""

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from ra2yr_agent.paths import scratch_directory, subprocess_environment

BASELINE_REVISION = "ee215f5a01f709c52b1fe4dd333d16cbe5d5f146"


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _path(value, *, component=False):
    _require(isinstance(value, str), "path must be a string")
    if component and value == ".":
        return value
    _require(bool(value) and "\\" not in value and "\x00" not in value,
             f"invalid relative path: {value!r}")
    p = PurePosixPath(value)
    _require(not p.is_absolute() and all(x not in ("", ".", "..") for x in value.split("/"))
             and ":" not in value, f"invalid relative path: {value!r}")
    return value


def _digest(value, length=64):
    return isinstance(value, str) and re.fullmatch(rf"[0-9a-f]{{{length}}}", value) is not None


def _git(*args, cwd=ROOT, check=True):
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True,
                            env=subprocess_environment())
    if check and result.returncode:
        raise ValueError(f"git {' '.join(args)} failed: {result.stderr.decode(errors='replace').strip()}")
    return result


def _json(data):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            _require(key not in result, f"duplicate manifest key: {key}")
            result[key] = value
        return result
    try:
        return json.loads(data, object_pairs_hook=unique)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid SOURCES.json: {exc}") from exc


def _manifest(data):
    m = _json(data)
    _require(isinstance(m, dict) and type(m.get("format")) is int and m["format"] == 1,
             "unsupported SOURCES format")
    components = m.get("components")
    _require(isinstance(components, list) and components, "components must be a nonempty array")
    paths = set()
    for c in components:
        _require(isinstance(c, dict), "invalid component")
        path = _path(c.get("path"), component=True)
        _require(path not in paths, f"duplicate component: {path}")
        paths.add(path)
        _require(isinstance(c.get("url"), str) and c["url"].strip(), "missing component URL")
        _require(_digest(c.get("revision"), 40), "invalid component revision")
        licenses = c.get("licenses")
        _require(isinstance(licenses, list), "licenses must be an array")
        for license_path in licenses:
            _path(license_path)
        status = c.get("license_status")
        _require(isinstance(status, str) and status.strip(), "missing license_status")
        if not licenses:
            _require(PurePosixPath(path).name.lower() == "yrpp" and status == "not-found",
                     f"missing component license: {path}")
        else:
            _require(status != "not-found", f"inconsistent license_status: {path}")
    files, changes = m.get("files"), m.get("local_changes")
    _require(isinstance(files, dict) and files, "files must be a nonempty mapping")
    _require(isinstance(changes, dict), "local_changes must be a mapping")
    for name, entry in files.items():
        _path(name)
        _require(name != "SOURCES.json" and isinstance(entry, dict), f"invalid file entry: {name}")
        _require(_digest(entry.get("sha256")) and _digest(entry.get("git_blob"), 40),
                 f"invalid file hashes: {name}")
        _require(entry.get("mode") in ("100644", "100755"), f"invalid file mode: {name}")
        _path(entry.get("source_path"))
        component = _path(entry.get("component"), component=True)
        _require(component in paths, f"unknown component: {name}")
        _require(component == "." or name.startswith(component + "/"),
                 f"file outside component: {name}")
    for name, entry in changes.items():
        _path(name)
        _require(name != "SOURCES.json" and isinstance(entry, dict), f"invalid local change: {name}")
        _require(isinstance(entry.get("reason"), str) and entry["reason"].strip(),
                 f"local change requires reason: {name}")
        _require("sha256" in entry and (entry["sha256"] is None or _digest(entry["sha256"])),
                 f"invalid local change hash: {name}")
        _require(entry.get("mode", "100644") in ("100644", "100755"), f"invalid local mode: {name}")
        _require(entry["sha256"] is not None or name in files, f"deletion absent from baseline: {name}")
    return m


def _whitespace(old, new, label):
    # Temporary paths bypass the vendor -whitespace attribute without relaxing Git's rules.
    with tempfile.TemporaryDirectory(prefix="vendor-whitespace-", dir=scratch_directory()) as directory:
        a, b = Path(directory) / "old", Path(directory) / "new"
        a.write_bytes(old)
        b.write_bytes(new)
        result = _git("-c", "core.whitespace=blank-at-eol,blank-at-eof,space-before-tab",
                      "-c", "core.autocrlf=false", "-c", "core.safecrlf=false",
                      "-c", "core.eol=lf",
                      "-c", f"core.attributesFile={os.devnull}", "diff", "--no-index", "--check",
                      "--", str(a), str(b), cwd=directory, check=False)
        _require(result.returncode in (0, 1) and not result.stdout and not result.stderr,
                 f"whitespace errors in {label}: {result.stdout.decode(errors='replace')}"
                 f"{result.stderr.decode(errors='replace')}")


def _original(entry):
    result = _git("cat-file", "blob", entry["git_blob"], check=False)
    _require(result.returncode == 0,
             f"original Git blob unavailable: {entry['git_blob']}; fetch the upstream objects before checking local edits")
    data = result.stdout
    _require(hashlib.sha256(data).hexdigest() == entry["sha256"], "original Git blob does not match baseline hash")
    return data


def verify_vendor(source=ROOT / "vendor/ra2yrcpp", *, diff_base=None):
    """Verify local edits against HEAD (or diff_base), then original blobs as fallback.

    Sources outside ROOT have no project-relative HEAD path and use original blobs.
    Missing Git history never silently disables maintenance whitespace checks.
    """
    source = Path(source).absolute()
    _require(source.is_dir() and not source.is_symlink(), f"vendor source missing or symlink: {source}")
    for parent in source.parents:
        _require(not parent.is_symlink(), f"symlink parent: {parent}")
    manifest_path = source / "SOURCES.json"
    _require(manifest_path.is_file() and not manifest_path.is_symlink(), "SOURCES.json missing or symlink")
    raw = manifest_path.read_bytes()
    _whitespace(b"", raw, "SOURCES.json")
    m = _manifest(raw)
    # Every tree records the upstream revision it was imported from; when the
    # manifest also declares the tree root, the two must agree.
    root = next((c for c in m["components"] if c["path"] == "."), None)
    _require(root is None or m.get("baseline_revision") == root["revision"],
             "baseline revision does not match the root component")
    expected = dict(m["files"])
    for name, change in m["local_changes"].items():
        if change["sha256"] is None:
            expected.pop(name, None)
        else:
            expected[name] = {**expected.get(name, {"mode": "100644"}), **change}
    actual = {}
    for directory, dirs, names in os.walk(source, followlinks=False):
        for name in dirs + names:
            p = Path(directory) / name
            _require(not p.is_symlink(), f"symlink in vendor: {p.relative_to(source)}")
        for name in names:
            p = Path(directory) / name
            relative = p.relative_to(source).as_posix()
            _require(stat.S_ISREG(p.stat().st_mode), f"nonregular vendor file: {relative}")
            if relative == "SOURCES.json":
                continue
            _require(relative in expected, f"extra vendor file: {relative}")
            data = p.read_bytes()
            entry = expected[relative]
            _require(hashlib.sha256(data).hexdigest() == entry["sha256"], f"hash mismatch: {relative}")
            if os.name == "nt":
                # Windows checkout has no meaningful execute bit; the manifest mode is authoritative.
                mode = entry["mode"]
            else:
                mode = "100755" if p.stat().st_mode & 0o111 else "100644"
            _require(mode == entry["mode"], f"mode mismatch: {relative}")
            actual[relative] = data
    _require(set(actual) == set(expected), f"missing vendor files: {sorted(set(expected) - set(actual))}")
    for c in m["components"]:
        for name in c["licenses"]:
            full = (PurePosixPath(c["path"]) / name).as_posix()
            _require(full in actual, f"component license missing: {full}")
    for name, change in m["local_changes"].items():
        if change["sha256"] is not None:
            previous = None
            try:
                relative = source.relative_to(ROOT).as_posix() + "/" + name
            except ValueError:
                _require(diff_base is None, "diff_base requires vendor sources inside project ROOT")
            else:
                base = diff_base if diff_base is not None else "HEAD"
                blob = _git("show", f"{base}:{relative}", check=False)
                if blob.returncode == 0:
                    previous = blob.stdout
            if previous is None:
                previous = _original(m["files"][name]) if name in m["files"] else b""
            _whitespace(previous, actual[name], name)
    fingerprint = hashlib.sha256()
    for name, data in sorted({**actual, "SOURCES.json": raw}.items()):
        encoded = name.encode("utf-8")
        fingerprint.update(len(encoded).to_bytes(8, "big") + encoded)
        fingerprint.update(len(data).to_bytes(8, "big") + data)
    revision = _git("rev-parse", "HEAD", check=False)
    dirty = _git("status", "--porcelain", "--untracked-files=normal", check=False)
    return {"source_revision": m["baseline_revision"], "source_fingerprint": fingerprint.hexdigest(),
            "components": m["components"],
            "project_revision": revision.stdout.decode().strip() if revision.returncode == 0 else None,
            "project_dirty": bool(dirty.stdout) if dirty.returncode == 0 else None}


def check_diff(base, head, source=ROOT / "vendor/ra2yrcpp"):
    """Check actual added lines in committed vendor edits, independently of attributes."""
    prefix = Path(source).absolute().relative_to(ROOT).as_posix() + "/"
    ancestor = _git("merge-base", base, head).stdout.decode().strip()
    changed = _git("diff", "--name-only", "--no-renames", "-z", ancestor, head, "--", prefix).stdout
    names = [name.decode() for name in changed.split(b"\0") if name]
    if not names:
        return
    manifest_result = _git("show", f"{head}:{prefix}SOURCES.json", check=False)
    _require(manifest_result.returncode == 0, "diff head is missing vendor SOURCES.json")
    m = _manifest(manifest_result.stdout)
    _whitespace(b"", manifest_result.stdout, "SOURCES.json at diff head")
    for full in names:
        name = full[len(prefix):]
        if name == "SOURCES.json":
            continue
        new = _git("show", f"{head}:{full}", check=False)
        old = _git("show", f"{ancestor}:{full}", check=False)
        if new.returncode:
            _require(name in m["local_changes"] and m["local_changes"][name]["sha256"] is None,
                     f"undeclared vendor deletion: {name}")
            continue
        change = m["local_changes"].get(name)
        if change is None:
            entry = m["files"].get(name)
            _require(entry is not None and hashlib.sha256(new.stdout).hexdigest() == entry["sha256"],
                     f"undeclared vendor modification: {name}")
            if old.returncode == 0:
                _whitespace(old.stdout, new.stdout, name)
            continue
        _require(hashlib.sha256(new.stdout).hexdigest() == change["sha256"], f"diff head hash mismatch: {name}")
        previous = old.stdout if old.returncode == 0 else (_original(m["files"][name]) if name in m["files"] else b"")
        _whitespace(previous, new.stdout, name)


def vendored_trees(root=ROOT / "vendor"):
    """Every vendored tree that carries a SOURCES.json, in a stable order."""
    return sorted(path.parent for path in Path(root).glob("*/SOURCES.json"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--diff-base")
    parser.add_argument("--diff-head", default="HEAD")
    args = parser.parse_args()
    try:
        ancestor = (_git("merge-base", args.diff_base, args.diff_head).stdout.decode().strip()
                    if args.diff_base else None)
        results = []
        for source in vendored_trees():
            result = verify_vendor(source, diff_base=ancestor)
            result["source"] = source.relative_to(ROOT).as_posix()
            results.append(result)
            if args.diff_base:
                check_diff(args.diff_base, args.diff_head, source)
        print(json.dumps(results, ensure_ascii=False, sort_keys=True))
    except (ValueError, OSError) as exc:
        parser.exit(1, f"ERROR: {exc}\n")


if __name__ == "__main__":
    main()
