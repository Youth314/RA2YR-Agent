"""Explicit initialization of an application-owned, independent learning repository."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess

from ra2yr_agent.paths import AgentHome, REPO_ROOT

MARKER = ".ra2yr-learning.json"


def learning_path(home: AgentHome | None = None) -> Path:
    return (home or AgentHome.from_env()).directory("learning")


def checked_path(root: Path, relative: str) -> Path:
    """Only generated regular paths; reference links are checked separately."""
    part = Path(relative)
    if part.is_absolute() or ".." in part.parts:
        raise ValueError(f"learning path must stay inside its root: {relative}")
    current = root
    for index, name in enumerate(part.parts):
        current /= name
        if current.is_symlink():
            raise ValueError(f"learning output must not traverse a symbolic link: {current}")
        if index < len(part.parts) - 1 and current.exists() and not current.is_dir():
            raise ValueError(f"learning path ancestor is not a directory: {current}")
    return current


def _knowledge_bytes(source: Path, seed: Path, destination: Path, root: Path,
                     repo: Path) -> bytes:
    if source.suffix != ".md":
        return source.read_bytes()
    # Keep references within knowledge relative; point main-project references
    # through the regenerated, ignored, read-only development link.
    def target(match: re.Match[str]) -> str:
        label, url = match.groups()
        plain = url.strip("<>")
        if "://" in plain or plain.startswith("#"):
            return match.group(0)
        path, separator, anchor = plain.partition("#")
        original = (source.parent / path).resolve()
        if original.is_relative_to(seed.resolve()) or not original.is_relative_to(repo.resolve()):
            return match.group(0)
        linked = root / "dev/project" / original.relative_to(repo.resolve())
        relative = Path(os.path.relpath(linked, destination.parent)).as_posix()
        return f"]({relative}{separator}{anchor})" if label == "]" else match.group(0)
    return re.sub(r"(\])\(([^)]+)\)", target, source.read_text(encoding="utf-8")).encode("utf-8")


def initialize_learning(home: AgentHome, *, repo: Path = REPO_ROOT) -> list[str]:
    """Seed missing files and reference links, without replacing existing content."""
    root = home.directory("learning")
    marker = checked_path(root, MARKER)
    if root.exists() and any(root.iterdir()):
        if not marker.is_file():
            raise ValueError(f"learning directory is nonempty and is not managed: {root}")
        if json.loads(marker.read_text(encoding="utf-8")) != {"schema": 1}:
            raise ValueError(f"unsupported learning repository marker: {marker}")
    git = shutil.which("git")
    if git is None:
        raise ValueError("git is required to initialize the learning repository")
    git_directory = checked_path(root, ".git")
    if git_directory.exists() and not git_directory.is_dir():
        raise ValueError(f"learning .git must be a regular directory: {git_directory}")
    templates = repo / "src/ra2yr_agent/learning/templates"
    payloads = {
        MARKER: b'{"schema": 1}\n',
        "actions.json": b'{"default": true, "modules": [], "tools": {}}\n',
        ".gitignore": b"__pycache__/\n*.py[cod]\nactions/default/\ndev/\n.agents/skills/\n",
        "actions/__init__.py": b"",
        "actions/.gitkeep": b"",
        "tests/.gitkeep": b"",
        "AGENTS.md": (templates / "workspace-instructions.md").read_bytes(),
        "README.md": (templates / "README.md").read_bytes(),
    }
    seed = repo / "game-knowledge"
    if seed.is_dir():
        for source in sorted(seed.rglob("*")):
            if source.is_symlink():
                raise ValueError(f"knowledge seed must not be a symbolic link: {source}")
            if source.is_file() and source.suffix in {".md", ".py"}:
                relative = "knowledge/" + source.relative_to(seed).as_posix()
                payloads[relative] = _knowledge_bytes(source, seed, root / relative, root, repo)
    links = {
        "dev/project": repo,
        "dev/new_action.py": repo / "scripts/new_action.py",
        "dev/check_actions.py": repo / "scripts/check_learning.py",
        ".agents/skills/ra2yr-learning-action": repo / ".agents/skills/ra2yr-learning-action",
    }
    # Validate all existing targets before the first write.
    for relative in (*payloads, "actions", "knowledge", "tests", "dev", ".agents/skills"):
        path = checked_path(root, relative)
        if path.exists() and relative in payloads and not path.is_file():
            raise ValueError(f"learning file is not a regular file: {path}")
        if path.exists() and relative not in payloads and not path.is_dir():
            raise ValueError(f"learning directory is not a directory: {path}")
    for relative, target in links.items():
        if not target.exists():
            raise ValueError(f"missing development reference: {target}")
        path = root / relative
        checked_path(root, str(Path(relative).parent))
        if path.is_symlink():
            if path.resolve() != target.resolve():
                raise ValueError(f"refusing to replace a development link: {path}")
        elif path.exists():
            raise ValueError(f"development reference is not a link: {path}")
    home.directory("learning", create=True)
    messages = []
    for relative, data in payloads.items():
        path = checked_path(root, relative)
        if path.exists():
            messages.append(f"preserved {path}")
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(data)
        messages.append(f"created {path}")
    for relative in ("actions", "knowledge", "tests", "dev", ".agents/skills"):
        checked_path(root, relative).mkdir(parents=True, exist_ok=True)
    for relative, target in links.items():
        path = root / relative
        if not path.is_symlink():
            path.symlink_to(target, target_is_directory=target.is_dir())
            messages.append(f"linked {path}")
    if not git_directory.exists():
        env = {key: value for key, value in os.environ.items()
               if key not in {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"}}
        subprocess.run([git, "init", "--initial-branch=main", str(root)],
                       env=env, check=True, capture_output=True, text=True,
                       stdin=subprocess.DEVNULL)
        messages.append(f"initialized Git repository {root}; commit changes manually")
    return messages
