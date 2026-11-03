"""Explicit application-owned storage; resolving paths alone never creates files."""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Mapping

HOME_ENV = "RA2YR_AGENT_HOME"
AREAS = frozenset({"config", "state", "logs", "cache", "tmp", "diagnostics", "learning"})
REPO_ROOT = Path(__file__).resolve().parents[2]


class StorageError(ValueError):
    """Application storage was not explicitly configured or is unsafe."""


def _no_symlinks(path: Path) -> None:
    for item in (*reversed(path.parents), path):
        if item.is_symlink():
            raise StorageError(f"storage path must not traverse a symbolic link: {item}")


@dataclass(frozen=True)
class AgentHome:
    root: Path

    def __post_init__(self) -> None:
        root = Path(self.root)
        if not root.is_absolute() or ".." in root.parts:
            raise StorageError(f"{HOME_ENV} must be an absolute path without '..'")
        _no_symlinks(root)
        if root.exists() and not root.is_dir():
            raise StorageError(f"{HOME_ENV} is not a directory: {root}")
        object.__setattr__(self, "root", root)

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None,
                 *, required: bool = True) -> AgentHome | None:
        value = (os.environ if env is None else env).get(HOME_ENV)
        if not value:
            if required:
                raise StorageError(f"set {HOME_ENV} to an absolute directory before writing application data")
            return None
        return cls(Path(value))

    def directory(self, area: str, *, create: bool = False) -> Path:
        if area not in AREAS:
            raise StorageError(f"unknown application storage area: {area}")
        path = self.root / area
        _no_symlinks(path)
        if create:
            try:
                path.mkdir(mode=0o700, parents=True, exist_ok=True)
            except OSError as exc:
                raise StorageError(f"cannot create application directory {path}: {exc}") from exc
            _no_symlinks(path)
        if path.exists() and not path.is_dir():
            raise StorageError(f"application storage is not a directory: {path}")
        return path

    def file(self, area: str, name: str, *, create_parent: bool = False) -> Path:
        if not name or name in {".", ".."} or any(c in name for c in ("/", "\\", "\x00")):
            raise StorageError("storage filename must be a single nonempty path component")
        path = self.directory(area, create=create_parent) / name
        _no_symlinks(path)
        return path


def config_path(name: str, *, env: Mapping[str, str] | None = None) -> Path:
    """Prefer HOME config; the repository fallback is read-only compatibility."""
    home = AgentHome.from_env(env, required=False)
    if home is not None:
        return home.file("config", name)
    return REPO_ROOT / "config" / name


def scratch_directory() -> Path:
    """Build/interop scratch stays in HOME/tmp or the checkout's build output."""
    home = AgentHome.from_env(required=False)
    if home is not None:
        return home.directory("tmp", create=True)
    path = REPO_ROOT / "build" / "tmp"
    _no_symlinks(path)
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def subprocess_environment(*, windows: bool = False) -> dict[str, str]:
    """Pin tool temporary output without changing HOME or the game's cwd."""
    env = os.environ.copy()
    scratch = str(scratch_directory())
    env.update(TMPDIR=scratch, TMP=scratch, TEMP=scratch)
    if windows and os.name != "nt":
        # WSL translates these POSIX paths before starting the Windows process.
        # WSL only forwards variables named here; the correlation identifiers
        # travel untranslated while the path-shaped ones need wslpath.
        names = {"TMP", "TEMP", HOME_ENV}
        translated = {name for name in names
                      if name in env} | {
            name for name in env
            if name.startswith("RA2YR_") and name.endswith(("_PATH", "_HOME", "_CONFIG"))}
        forwarded = translated | {
            name for name in env if name.startswith("RA2YR_")}
        entries = [item for item in env.get("WSLENV", "").split(":")
                   if item and item.split("/", 1)[0] not in forwarded]
        entries.extend(f"{name}/p" for name in sorted(translated & forwarded))
        entries.extend(sorted(forwarded - translated))
        env["WSLENV"] = ":".join(entries)
    return env


def validate_application_write(path: Path, *, repo_root: Path = REPO_ROOT,
                               env: Mapping[str, str] | None = None) -> Path:
    """Allow repository output or explicit HOME, not arbitrary external output.

    Callers writing an explicitly configured game deployment use their own
    deployment ownership checks rather than this application-storage policy.
    """
    target = Path(os.path.abspath(path))
    _no_symlinks(target)
    repo = repo_root.resolve()
    if target.is_relative_to(repo):
        return target
    home = AgentHome.from_env(env)
    if not target.is_relative_to(home.root):
        raise StorageError(f"application output must be inside {HOME_ENV}: {target}")
    return target
