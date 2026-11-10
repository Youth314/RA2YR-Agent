"""Load RA2YRCpp's build-generated bindings without editing vendor sources."""

from __future__ import annotations

from contextlib import contextmanager
import importlib
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from types import ModuleType

from ra2yr_agent.paths import AgentHome, validate_application_write, subprocess_environment


class ProtocolBootstrapError(RuntimeError):
    """The RA2YRCpp Python protocol bindings are unavailable."""


@dataclass(frozen=True)
class ProtocolModules:
    core: ModuleType
    commands_builtin: ModuleType
    commands_game: ModuleType
    commands_yr: ModuleType
    list_buildable: ModuleType
    production: ModuleType
    ra2yr: ModuleType


_lock = RLock()
_modules: ProtocolModules | None = None


def _repository_root() -> Path:
    return Path(__file__).resolve().parents[4]


def _protocol_path(root: Path) -> Path:
    configured = os.environ.get("RA2YR_PROTOCOL_PATH")
    return Path(configured).expanduser().resolve() if configured else (
        root / "build/game-runtime/engine/src/protocol"
    )


def _add_to_path(path: Path) -> None:
    value = str(path)
    if value not in sys.path:
        sys.path.insert(0, value)


@contextmanager
def _without_bytecode_writes():
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        yield
    finally:
        sys.dont_write_bytecode = previous


def load_protocol() -> ProtocolModules:
    """Load generated protobuf classes from the engine build directory.

    The CMake build generates the RA2YRCpp message modules but not Python
    modules for Google's imported Any, Struct and descriptor schemas. Generate
    missing well-known modules into HOME/cache or the checkout build cache.
    RA2YR_PROTOCOL_PATH remains a read-only input.
    """
    global _modules
    if _modules is not None:
        return _modules

    with _lock:
        if _modules is not None:
            return _modules

        root = _repository_root()
        protocol_path = _protocol_path(root)
        package_path = protocol_path / "ra2yrproto"
        if not (package_path / "core_pb2.py").is_file():
            raise ProtocolBootstrapError(
                "RA2YRCpp Python bindings are missing; build the engine with "
                "`python3 scripts/build_engine.py` or set RA2YR_PROTOCOL_PATH "
                "to a directory containing ra2yrproto/core_pb2.py"
            )

        runtime_path = root / "vendor/ra2yrcpp/3rdparty/protobuf/python"
        proto_sources = root / "vendor/ra2yrcpp/3rdparty/protobuf/src"
        if not runtime_path.is_dir() or not proto_sources.is_dir():
            raise ProtocolBootstrapError("vendored protobuf runtime is unavailable")

        _add_to_path(protocol_path)
        _add_to_path(runtime_path)
        with _without_bytecode_writes():
            protobuf = importlib.import_module("google.protobuf")
            home = AgentHome.from_env(required=False)
            generated = (home.directory("cache") / "protobuf" if home is not None
                         else root / "build/protocol-cache")
            well_known_path = generated / "google/protobuf"
            # A build that already ships the bindings stays a read-only input;
            # only a build that lacks them causes a cache generation.
            shipped = protocol_path / "google/protobuf"
            if all((shipped / f"{name}_pb2.py").is_file()
                   for name in ("descriptor", "any", "struct")):
                well_known_path = shipped
            missing = [
                f"google/protobuf/{name}.proto"
                for name in ("descriptor", "any", "struct")
                if not (well_known_path / f"{name}_pb2.py").is_file()
            ]
            if missing:
                protoc = shutil.which("protoc")
                if protoc is None:
                    raise ProtocolBootstrapError(
                        "protoc is required to generate protobuf well-known bindings"
                    )
                validate_application_write(well_known_path, repo_root=root)
                well_known_path.mkdir(parents=True, exist_ok=True)
                result = subprocess.run(
                    [
                        protoc,
                        f"--proto_path={proto_sources}",
                        f"--python_out={generated}",
                        *missing,
                    ],
                    cwd=root,
                    capture_output=True,
                    text=True,
                    check=False,
                    stdin=subprocess.DEVNULL,
                    timeout=30,
                    env=subprocess_environment(),
                )
                if result.returncode:
                    raise ProtocolBootstrapError(
                        "could not generate protobuf well-known bindings: "
                        + (result.stderr.strip() or f"protoc exited {result.returncode}")
                    )

            package_locations = getattr(protobuf, "__path__", ())
            well_known_location = str(well_known_path)
            if well_known_location not in package_locations:
                package_locations.append(well_known_location)
            importlib.invalidate_caches()
            # Event decoding imports this helper too; preload it while bytecode
            # writes are disabled so read-only vendor snapshots stay pristine.
            importlib.import_module("google.protobuf.json_format")

            try:
                _modules = ProtocolModules(
                    core=importlib.import_module("ra2yrproto.core_pb2"),
                    commands_builtin=importlib.import_module(
                        "ra2yrproto.commands_builtin_pb2"
                    ),
                    commands_game=importlib.import_module(
                        "ra2yrproto.commands_game_pb2"
                    ),
                    commands_yr=importlib.import_module("ra2yrproto.commands_yr_pb2"),
                    list_buildable=importlib.import_module(
                        "ra2yrproto.list_buildable_pb2"
                    ),
                    production=importlib.import_module("ra2yrproto.production_pb2"),
                    ra2yr=importlib.import_module("ra2yrproto.ra2yr_pb2"),
                )
            except ImportError as exc:
                raise ProtocolBootstrapError(
                    "could not import generated RA2YRCpp bindings; check the engine "
                    "build output and its protobuf version"
                ) from exc
        return _modules
