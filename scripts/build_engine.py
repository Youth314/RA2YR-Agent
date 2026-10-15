#!/usr/bin/env python3
"""Build the pinned Windows DLL and CLI without changing upstream sources."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "third_party/ra2yrcpp"
REVISION = "ee215f5a01f709c52b1fe4dd333d16cbe5d5f146"


def output(*args):
    return subprocess.check_output(args, text=True).strip()


def fingerprint(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def prepare_build_directory(directory, source):
    if directory == source or source in directory.parents or directory in source.parents:
        raise ValueError("Build directory must be separate from upstream sources")
    if directory.exists() or directory.is_symlink():
        raise ValueError("Use a new build directory; existing outputs are preserved")
    directory.mkdir(parents=True)


def validate_source(source):
    if output("git", "-C", str(source), "rev-parse", "HEAD") != REVISION:
        raise ValueError("ra2yrcpp revision does not match the pinned baseline")
    if output("git", "-C", str(source), "status", "--porcelain", "--untracked-files=all", "--ignore-submodules=none"):
        raise ValueError("ra2yrcpp and its submodules must be clean")
    modules = output("git", "-C", str(source), "submodule", "status", "--recursive")
    if len(modules.splitlines()) != 10 or any(line.startswith(("-", "+", "U")) for line in modules.splitlines()):
        raise ValueError("Initialize all recursive submodules at their pinned commits")
    paths = [source]
    for line in modules.splitlines():
        paths.append(source / line.split()[1])
    for path in paths:
        if output("git", "-C", str(path), "ls-files", "--others", "--ignored", "--exclude-standard"):
            raise ValueError(f"Extra ignored input files in upstream checkout: {path}")
    return modules.splitlines()


def pe_details(path, dll):
    blob = path.read_bytes()
    if len(blob) < 64 or blob[:2] != b"MZ":
        raise ValueError(f"Not a PE file: {path}")
    offset = struct.unpack_from("<I", blob, 0x3C)[0]
    if offset + 26 > len(blob) or blob[offset:offset + 4] != b"PE\0\0":
        raise ValueError(f"Invalid PE header: {path}")
    machine = struct.unpack_from("<H", blob, offset + 4)[0]
    magic = struct.unpack_from("<H", blob, offset + 24)[0]
    flags = struct.unpack_from("<H", blob, offset + 22)[0]
    if machine != 0x14C or magic != 0x10B or bool(flags & 0x2000) != dll:
        raise ValueError(f"Expected PE32 i386 {'DLL' if dll else 'executable'}: {path}")
    details = output("i686-w64-mingw32-objdump", "-p", str(path))
    return {"sha256": fingerprint(path), "size_bytes": len(blob),
            "architecture": "PE32 i386", "imports": re.findall(r"DLL Name:\s*(\S+)", details)}


def run_step(directory, name, command):
    log = directory / "logs" / f"{name}.log"
    (directory / "logs" / f"{name}.command.json").write_text(json.dumps(command, indent=2) + "\n")
    print(f"{name}: {log}", flush=True)
    with log.open("w") as stream:
        subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT, check=True)


def build(directory, jobs):
    if jobs < 1:
        raise ValueError("jobs must be positive")
    if directory == SOURCE or SOURCE in directory.parents or directory in SOURCE.parents:
        raise ValueError("Build directory must be separate from upstream sources")
    tools = ("cmake", "git", "protoc", "i686-w64-mingw32-g++",
             "i686-w64-mingw32-ar", "i686-w64-mingw32-objdump")
    for tool in tools:
        if shutil.which(tool) is None:
            raise ValueError(f"Missing tool: {tool}")
    modules = validate_source(SOURCE)
    if output("protoc", "--version") != "libprotoc 3.21.12":
        raise ValueError("Pinned protobuf requires protoc 3.21.12")
    prepare_build_directory(directory, SOURCE)
    for child in ("logs", "runtime", "artifacts"):
        (directory / child).mkdir(parents=True, exist_ok=True)
    pthread = Path(output("i686-w64-mingw32-g++", "-print-file-name=libwinpthread.a")).resolve()
    zlib = Path(output("i686-w64-mingw32-g++", "-print-file-name=libz.a")).resolve()
    runtime = directory / "runtime/libwinpthread.a"
    shutil.copyfile(pthread, runtime)
    # Exclude the duplicate VERSIONINFO resource only from this local archive copy.
    subprocess.run(["i686-w64-mingw32-ar", "d", str(runtime), "version.o"], check=True)
    toolchain = str(SOURCE / "toolchains/mingw-w64-i686.cmake")
    common = [f"--toolchain={toolchain}", "-DCMAKE_BUILD_TYPE=Release",
              f"-DZLIB_LIBRARY={zlib}", "-DZLIB_INCLUDE_DIR=/usr/i686-w64-mingw32/include"]
    protobuf = directory / "protobuf"
    engine = directory / "engine"
    run_step(directory, "protobuf-configure", ["cmake", "-S", str(SOURCE / "3rdparty/protobuf"),
             "-B", str(protobuf), *common, "-Dprotobuf_BUILD_TESTS=OFF",
             "-Dprotobuf_BUILD_PROTOC_BINARIES=OFF", "-Dprotobuf_BUILD_LIBPROTOC=OFF",
             "-Dprotobuf_BUILD_SHARED_LIBS=OFF", "-Dprotobuf_WITH_ZLIB=ON"])
    run_step(directory, "protobuf-build", ["cmake", "--build", str(protobuf),
             "--target", "libprotobuf", "--parallel", str(jobs)])
    gcc_runtime = Path(output("i686-w64-mingw32-g++", "-print-file-name=libgcc_s_dw2-1.dll")).parent
    run_step(directory, "engine-configure", ["cmake", "-S", str(SOURCE), "-B", str(engine),
             *common, "-DRA2YRCPP_VERSION=0.01-ee215f5", "-DRA2YRCPP_BUILD_TESTS=OFF",
             "-DRA2YRCPP_BUILD_CLI_TOOL=ON", f"-DPROTOC_PATH={shutil.which('protoc')}",
             f"-DPROTO_LIB={protobuf / 'libprotobuf.a'}", f"-DCMAKE_INCLUDE_PATH={gcc_runtime}",
             f"-DCMAKE_SHARED_LINKER_FLAGS=-L{directory / 'runtime'}",
             f"-DCMAKE_EXE_LINKER_FLAGS=-L{directory / 'runtime'}"])
    run_step(directory, "engine-build", ["cmake", "--build", str(engine), "--target",
             "ra2yrcpp_dll", "ra2yrcppcli-bin", "addscn", "--parallel", str(jobs)])
    artifacts = directory / "artifacts"
    files = {}
    for name, is_dll in (("libra2yrcpp.dll", True), ("ra2yrcppcli.exe", False), ("addscn.exe", False)):
        shutil.copyfile(engine / "bin" / name, artifacts / name)
        files[name] = pe_details(artifacts / name, is_dll)
    # Upstream CLI and DLL may have different dynamic-library requirements.
    system_imports = {"KERNEL32.DLL", "MSVCRT.DLL", "WS2_32.DLL", "WSOCK32.DLL", "USER32.DLL",
                      "ADVAPI32.DLL", "SHELL32.DLL", "OLE32.DLL"}
    pending = list(files.values())
    copied = {name.upper() for name in files}
    while pending:
        item = pending.pop()
        for imported in item["imports"]:
            if imported.upper() in system_imports or imported.upper() in copied:
                continue
            path = Path(output("i686-w64-mingw32-g++", f"-print-file-name={imported}"))
            if not path.is_file():
                candidates = (Path("/usr/i686-w64-mingw32/lib") / imported,
                              Path("/usr/i686-w64-mingw32/bin") / imported, gcc_runtime / imported)
                path = next((candidate for candidate in candidates if candidate.is_file()), path)
            if not path.is_file():
                raise ValueError(f"Missing runtime library: {imported}")
            shutil.copyfile(path, artifacts / imported)
            files[imported] = pe_details(artifacts / imported, True)
            copied.add(imported.upper())
            pending.append(files[imported])
    validate_source(SOURCE)
    manifest = {"source_url": "https://github.com/shmocz/ra2yrcpp.git", "source_revision": REVISION,
                "submodules": modules, "cmake": output("cmake", "--version").splitlines()[0],
                "compiler": output("i686-w64-mingw32-g++", "--version").splitlines()[0],
                "protoc": output("protoc", "--version"), "files": files,
                "winpthread_original_sha256": fingerprint(pthread),
                "winpthread_local_sha256": fingerprint(runtime)}
    (artifacts / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Build complete: {artifacts}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, default=ROOT / "build/game-runtime")
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    try:
        build(args.build_dir.resolve(), args.jobs)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        print(f"Build failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
