#!/usr/bin/env python3
"""Check plan documents against the repository template and length limit."""
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
PLAN_STATES = ("drafts", "active")
SECTIONS = ("概述", "计划步骤", "检查点", "预计改动范围", "验收", "其他")
MAX_VISIBLE_CHARACTERS = 300
TITLE_RE = re.compile(r"^#\s+(.+?)\s*$")
BRANCH_RE = re.compile(r"^> 所属分支：\s*(.+?)\s*$")
SECTION_RE = re.compile(r"^##\s+(.+?)\s*$")
FENCE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})(.*)$")
INLINE_MARKUP_RE = re.compile(r"(?<!\\)(\*{1,3}|_{1,3}|~~|`+)(.+?)(?<!\\)\1")


def _line_states(lines):
    """Yield line number, text, code-content flag, and fence-delimiter flag."""
    fence_char = None
    fence_length = 0
    for number, line in enumerate(lines, 1):
        match = FENCE_RE.match(line)
        if fence_char is None:
            if match:
                marker = match.group(1)
                fence_char, fence_length = marker[0], len(marker)
                yield number, line, False, True
            else:
                yield number, line, False, False
            continue
        if (match and match.group(1)[0] == fence_char
                and len(match.group(1)) >= fence_length and not match.group(2).strip()):
            fence_char = None
            fence_length = 0
            yield number, line, False, True
        else:
            yield number, line, True, False


def _is_table_separator(line):
    if "|" not in line:
        return False
    cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
    return bool(cells) and all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells)


def visible_text(markdown):
    """Return visible text for the plan Markdown subset, retaining code content."""
    output = []
    for _, line, in_code, is_fence in _line_states(markdown.splitlines()):
        if is_fence:
            continue
        if in_code:
            output.append(line)
            continue
        if _is_table_separator(line):
            continue
        if re.fullmatch(r"\s{0,3}(?:(?:\*\s*){3,}|(?:-\s*){3,}|(?:_\s*){3,})", line):
            continue
        if re.match(r"^\s*\[[^\]]+\]:\s*\S+", line):
            continue

        line = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", line)
        line = re.sub(r"!\[([^\]]*)\]\[[^\]]*\]", r"\1", line)
        line = re.sub(r"\[([^\]]+)\]\((?:\\.|[^)])*\)", r"\1", line)
        line = re.sub(r"\[([^\]]+)\]\[[^\]]*\]", r"\1", line)
        for _ in range(3):
            line = re.sub(r"^\s{0,3}#{1,6}\s+", "", line)
            line = re.sub(r"^\s*>+\s*", "", line)
            line = re.sub(r"^\s*(?:[-+*]|\d+[.)])\s+", "", line)
        line = re.sub(r"^\s*\[[ xX]\]\s*", "", line)
        while True:
            unmarked = INLINE_MARKUP_RE.sub(r"\2", line)
            if unmarked == line:
                break
            line = unmarked
        line = re.sub(r"<(https?://[^>]+)>", r"\1", line)
        line = re.sub(r"</?[A-Za-z][A-Za-z0-9-]*(?:\s+[^<>]*)?\s*/?>", "", line)
        if line.lstrip().startswith("|"):
            line = line.strip().strip("|").replace("|", "")
        line = re.sub(r"\\([\\`*_{}\[\]()#+.!|>~-])", r"\1", line)
        output.append(line)
    return "".join(character for line in output for character in line
                   if not character.isspace())


def _heading_positions(lines):
    headings = []
    for number, line, in_code, is_fence in _line_states(lines):
        if in_code or is_fence:
            continue
        match = SECTION_RE.fullmatch(line)
        if match:
            headings.append((match.group(1).strip(), number - 1))
    return headings


def _is_progress_checkbox(line):
    for _ in range(3):
        previous = line
        line = re.sub(r"^\s{0,3}>\s*", "", line)
        line = re.sub(r"^\s*(?:[-+*]|\d+[.)])\s+", "", line)
        if line == previous:
            break
    return re.match(r"^\s*\[[ xX]\](?:\s|$)", line) is not None


def validate_plan_text(text, path="<plan>"):
    errors = []
    lines = text.splitlines()
    if not lines:
        return [f"{path}: empty plan"]

    title = TITLE_RE.fullmatch(lines[0])
    if not title or not title.group(1).strip() or title.group(1).strip() == "<计划名>":
        errors.append(f"{path}: line 1 must have a non-placeholder H1 title")
    if len(lines) < 2:
        errors.append(f"{path}: missing branch metadata")
    else:
        branch = BRANCH_RE.fullmatch(lines[1])
        value = branch.group(1).strip().strip("`").strip() if branch else ""
        if not value or value == "<分支名>":
            errors.append(f"{path}: line 2 must name the branch using '> 所属分支：…'")
    if len(lines) < 3 or lines[2].strip():
        errors.append(f"{path}: add a blank line after the branch metadata")

    headings = _heading_positions(lines)
    names = [name for name, _ in headings]
    if names != list(SECTIONS):
        expected = "、".join(SECTIONS)
        actual = "、".join(names) if names else "（无）"
        errors.append(f"{path}: level-two sections must be {expected} in order; found {actual}")

    section_for_line = [None] * len(lines)
    heading_by_line = {line: name for name, line in headings}
    current = None
    for number, _, in_code, is_fence in _line_states(lines):
        index = number - 1
        if not in_code and not is_fence and index in heading_by_line:
            current = heading_by_line[index]
        section_for_line[index] = current

    for number, line, in_code, is_fence in _line_states(lines):
        if (not in_code and not is_fence and _is_progress_checkbox(line)
                and section_for_line[number - 1] != "检查点"):
            errors.append(f"{path}: line {number} has a progress checkbox outside '检查点'")

    for index, (name, start) in enumerate(headings):
        end = headings[index + 1][1] if index + 1 < len(headings) else len(lines)
        body = "\n".join(lines[start + 1:end])
        count = len(visible_text(body))
        if count > MAX_VISIBLE_CHARACTERS:
            errors.append(f"{path}: section '{name}' has {count} visible characters; "
                           f"limit is {MAX_VISIBLE_CHARACTERS}")
        if not count and name != "其他":
            errors.append(f"{path}: section '{name}' must not be empty")
    return errors


def check_plans(root=ROOT):
    root = Path(root)
    errors = []
    for state in PLAN_STATES:
        directory = root / ".agents" / "plans" / state
        if directory.is_symlink():
            errors.append(f"{directory.relative_to(root)}: plan directory must not be a symlink")
            continue
        if not directory.exists():
            continue
        if not directory.is_dir():
            errors.append(f"{directory.relative_to(root)}: expected a directory")
            continue
        for path in sorted(directory.rglob("*.md")):
            relative = path.relative_to(root).as_posix()
            if path.is_symlink():
                errors.append(f"{relative}: plan file must not be a symlink")
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeError) as error:
                errors.append(f"{relative}: cannot read UTF-8 plan: {error}")
                continue
            errors.extend(validate_plan_text(text, relative))
    return errors


def main():
    errors = check_plans()
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print("PASS: plan documents match the required template and length limit")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
