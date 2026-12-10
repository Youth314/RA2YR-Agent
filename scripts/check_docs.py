#!/usr/bin/env python3
"""Check relative Markdown links, heading anchors and generated documentation."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
SKIP_NAMES = {".git", ".codegraph", ".agents", "build", "game-knowledge", "local", "node_modules", "tmp", "vendor"}
FENCE = re.compile(r"^\s*(```|~~~)")
LINK = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+['\"][^'\"]*['\"])?\)")
HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
ANCHOR = re.compile(r"<a\s+[^>]*(?:name|id)=[\"']([^\"']+)[\"']", re.IGNORECASE)
INLINE_CODE = re.compile(r"`[^`\n]*`")
EXTERNAL = ("http://", "https://", "mailto:", "tel:", "data:", "javascript:", "//")


def markdown_files(root: Path) -> list[Path]:
    """All project Markdown, excluding generated, vendored and local trees."""
    files = []
    for path in sorted(root.rglob("*.md")):
        relative = path.relative_to(root)
        if any(part in SKIP_NAMES for part in relative.parts):
            continue
        if path.is_symlink():
            continue
        files.append(path)
    return files


def content_lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8", errors="replace").splitlines()


def prose_lines(path: Path) -> list[tuple[int, str]]:
    """Drop fenced code blocks while preserving original line numbers."""
    result = []
    marker = None
    for number, line in enumerate(content_lines(path), start=1):
        match = FENCE.match(line)
        if match:
            current = match.group(1)
            if marker is None:
                marker = current
                continue
            if current == marker:
                marker = None
                continue
        if marker is None:
            result.append((number, line))
    return result


def slug(text: str) -> str:
    """Approximate the GitHub heading anchor for the repository's titles."""
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = text.replace("`", "").strip().lower()
    text = re.sub(r"[^\w\- ]", "", text, flags=re.UNICODE)
    return re.sub(r"-+", "-", text.replace(" ", "-")).strip("-")


def anchors(path: Path) -> set[str]:
    found: dict[str, int] = {}
    result = set()
    for _, line in prose_lines(path):
        for explicit in ANCHOR.findall(line):
            result.add(explicit)
        match = HEADING.match(line)
        if not match:
            continue
        base = slug(match.group(2))
        count = found.get(base, 0)
        found[base] = count + 1
        result.add(base if count == 0 else f"{base}-{count}")
    return result


def check_file(path: Path, root: Path) -> list[tuple[Path, int, str]]:
    errors = []
    for number, original in prose_lines(path):
        line = INLINE_CODE.sub("", original)
        for raw in LINK.findall(line):
            target = raw.strip().strip("<>")
            if not target or target.startswith(EXTERNAL):
                continue
            file_part, _, anchor = target.partition("#")
            file_part = unquote(file_part)
            if file_part:
                candidate = (root / file_part.lstrip("/")) if file_part.startswith("/") else (path.parent / file_part)
                candidate = candidate.resolve()
                if not candidate.exists():
                    errors.append((path, number, f"missing link target: {target}"))
                    continue
            else:
                candidate = path
            if anchor and candidate.suffix.lower() == ".md" and candidate.is_file():
                heading = unquote(anchor)
                if heading not in anchors(candidate):
                    errors.append((path, number, f"missing anchor: {target}"))
    return errors


def check_generated(root: Path) -> list[tuple[Path, int, str]]:
    script = root / "scripts/gen_action_docs.py"
    if not script.is_file():
        return []
    result = subprocess.run([sys.executable, str(script), "--check"], cwd=root,
                            capture_output=True, text=True, check=False)
    if result.returncode == 0:
        return []
    detail = (result.stdout or result.stderr).strip() or "generated documentation is stale"
    return [(script, 0, detail)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--skip-generated", action="store_true")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    files = markdown_files(root)
    errors = []
    for path in files:
        errors.extend(check_file(path, root))
    generated = [] if args.skip_generated else check_generated(root)
    errors.extend(generated)
    if args.json:
        print(json.dumps({"ok": not errors, "files": len(files),
                          "generated": not generated,
                          "generated_checked": not args.skip_generated,
                          "errors": [{"path": str(path.relative_to(root)), "line": line,
                                      "message": message} for path, line, message in errors]},
                         ensure_ascii=False, indent=2))
    else:
        for path, line, message in errors:
            location = path.relative_to(root) if path.is_relative_to(root) else path
            print(f"ERROR: {location}:{line}: {message}", file=sys.stderr)
        if errors:
            print(f"ERROR: {len(errors)} Markdown problem(s)", file=sys.stderr)
        else:
            suffix = "" if args.skip_generated else "; generated docs current"
            print(f"PASS: {len(files)} Markdown file(s), links and anchors verified{suffix}")
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
