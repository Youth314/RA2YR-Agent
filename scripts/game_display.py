"""Display deployment for the isolated game copy.

The game keeps using its fullscreen DirectDraw path; cnc-ddraw owns the window.
The DLL is built from the vendored source in ``vendor/cnc-ddraw`` (with the seat
affinity patch), never taken from an upstream release archive. Only the selected
Video keys are managed in RA2MD.INI. Other game/user settings are preserved
byte-for-byte, including legacy non-UTF-8 text.
"""

import configparser
import hashlib
import json
from pathlib import Path
import re

if __package__:
    from . import vendor_sources
else:
    import vendor_sources

CNC_VERSION = "v7.1.0.0"
#: Vendored cnc-ddraw source the deployed DLL is built from.
CNC_SOURCE = Path(__file__).resolve().parents[1] / "vendor/cnc-ddraw"
#: Build record written by ``scripts/build_ddraw.py`` next to the artifact.
DDRAW_MANIFEST_NAME = "ddraw-manifest.json"
LICENSE_PATH = CNC_SOURCE / "LICENSE"
VIDEO_KEYS = ("screenwidth", "screenheight", "allowhiresmodes")


def settings(config):
    value = config.get("display", {"backend": "source"})
    if not isinstance(value, dict):
        raise ValueError("display must be an object")
    backend = value.get("backend", "source")
    allowed = ({"backend"} if backend == "source"
               else {"backend", "archive", "width", "height", "window_width",
                     "window_height", "windowed", "border", "resizable"})
    if backend not in ("source", "cnc-ddraw") or set(value) - allowed:
        raise ValueError("display backend must be source or cnc-ddraw, with supported fields only")
    if backend == "source":
        return {"backend": backend}
    archive = value.get("archive")
    result = {"backend": backend}
    # The upstream release archive is optional and no longer deployed: the DLL
    # comes from the patched vendor build. A configured path is still validated.
    if archive not in (None, ""):
        if not isinstance(archive, str) or not Path(archive).is_absolute():
            raise ValueError("display.archive must be an absolute WSL path")
        result["archive"] = archive
    for key, default, minimum in (("width", 1280, 640), ("height", 720, 480)):
        number = value.get(key, default)
        if type(number) is not int or not minimum <= number <= 8192:
            raise ValueError(f"display.{key} must be an integer from {minimum} to 8192")
        result[key] = number
    # Window size is the client area cnc-ddraw draws into; it defaults to the
    # game resolution but may differ, for example when running windowed on a
    # smaller desktop than the requested render size.
    for key, source in (("window_width", "width"), ("window_height", "height")):
        number = value.get(key, result[source])
        if type(number) is not int or not 320 <= number <= 8192:
            raise ValueError(f"display.{key} must be an integer from 320 to 8192")
        result[key] = number
    for key, default in (("windowed", True), ("border", True), ("resizable", True)):
        flag = value.get(key, default)
        if not isinstance(flag, bool):
            raise ValueError(f"display.{key} must be a boolean")
        result[key] = flag
    return result


def built_dll(artifacts):
    """The patched cnc-ddraw DLL produced by ``scripts/build_ddraw.py``.

    The build record pins the vendored source fingerprint and the DLL hash, so a
    stale build or a foreign DLL cannot be deployed silently.
    """
    artifacts = Path(artifacts)
    manifest_path = artifacts / DDRAW_MANIFEST_NAME
    try:
        manifest = json.loads(manifest_path.read_text())
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ValueError(
            f"cnc-ddraw build is missing: {manifest_path}; run scripts/build_ddraw.py") from error
    files = manifest.get("files") if isinstance(manifest, dict) else None
    entry = files.get("ddraw.dll") if isinstance(files, dict) else None
    if not isinstance(entry, dict) or not isinstance(entry.get("sha256"), str):
        raise ValueError(f"Invalid cnc-ddraw build manifest: {manifest_path}")
    path = artifacts / "ddraw.dll"
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != entry["sha256"]:
        raise ValueError(f"cnc-ddraw DLL does not match its build manifest: {path}")
    current = vendor_sources.verify_vendor(CNC_SOURCE)
    if manifest.get("source_fingerprint") != current["source_fingerprint"]:
        raise ValueError(
            f"cnc-ddraw build does not match {CNC_SOURCE}; run scripts/build_ddraw.py")
    return data


def ini_values(data):
    parser = configparser.ConfigParser(interpolation=None, strict=True, delimiters=("=",))
    try:
        parser.read_string(data.decode("latin-1"))
        if parser.defaults():
            raise ValueError("DEFAULT inheritance is not supported in game INI files")
        values = {}
        for section in parser.sections():
            name = section.lower()
            if name in values:
                raise ValueError("case-insensitive duplicate INI section")
            values[name] = dict(parser.items(section))
        return values
    except configparser.Error as exc:
        raise ValueError(f"Invalid display INI: {exc}") from exc


def patch_video(data, changes):
    """Replace/remove selected keys without rewriting unrelated lines or encoding."""
    ini_values(data)
    newline = b"\r\n" if b"\r\n" in data else b"\n"
    result, pending, section, had_video = [], dict(changes), None, False

    def append_pending():
        additions = [(key, value) for key, value in pending.items() if value is not None]
        if additions and result and not result[-1].endswith((b"\n", b"\r")):
            result[-1] += newline
        for key, value in additions:
            result.append(f"{key}={value}".encode("latin-1") + newline)
        pending.clear()

    for line in data.splitlines(keepends=True):
        match = re.match(rb"\s*\[([^\]]+)\]", line)
        if match:
            if section == "video":
                append_pending()
            section = match[1].decode("latin-1").lower()
            had_video = had_video or section == "video"
        if section == "video":
            key_match = re.match(rb"\s*([^=;#\r\n]+?)\s*=", line)
            if key_match:
                key = key_match[1].decode("latin-1").strip().lower()
                if key in changes:
                    value = pending.pop(key)
                    if value is not None:
                        result.append(key_match[1].strip() + b"=" + str(value).encode("latin-1") + newline)
                    continue
        result.append(line)
    if not had_video and any(value is not None for value in pending.values()):
        if result and not result[-1].endswith((b"\n", b"\r")):
            result[-1] += newline
        result.append(b"[Video]" + newline)
    append_pending()
    patched = b"".join(result)
    ini_values(patched)
    return patched


def verify_managed_ini(data, entry):
    values = ini_values(data).get("video", {})
    expected = entry.get("managed_values")
    if not isinstance(expected, dict) or set(expected) - set(VIDEO_KEYS):
        raise ValueError("Invalid managed Video fields in preparation record")
    for key, value in expected.items():
        if not isinstance(value, str) or values.get(key, "").strip().lower() != value.strip().lower():
            raise ValueError(f"Managed RA2MD.INI Video.{key} changed; configure display before updating")


def wrapper_ini(display):
    """Render cnc-ddraw's INI; window size falls back to the render size."""
    windowed = display.get("windowed", True)
    width = display.get("window_width", display["width"])
    height = display.get("window_height", display["height"])
    border = display.get("border", True)
    # Explicit executable profile: the custom loader name is not an upstream
    # game preset. Carry the RA2 compatibility settings into that exact profile.
    # `singlecpu=false` drops the wrapper's forced CPU 0: every seat is pinned to
    # its own core by the runtime instead, and a second late setter would fight it.
    return (f"""; Managed by ra2yr-agent. Edit display in the preparation config instead.
[ddraw]
windowed={str(windowed).lower()}
fullscreen={str(not windowed).lower()}
border={str(border).lower()}
width={width}
height={height}
renderer=auto
noactivateapp=true
savesettings=0
resizable={str(display.get('resizable', True)).lower()}
[gamemd-spawn-ra2yrcpp]
checkfile=.\\blowfish.dll
nonexclusive=false
tshack=true
noactivateapp=true
adjmouse=true
maxfps=60
minfps=-1
maintas=false
boxing=false
singlecpu=false
savesettings=0
""").replace("\n", "\r\n").encode("ascii")


def plan(ctx, previous=None):
    """Validate every display input before any target file is changed."""
    display = ctx["display"]
    source, target = ctx["source"], ctx["target"]
    old = {entry["file"]: entry for entry in (previous or {}).get("files", [])}
    previous_display = (previous or {}).get("display", {})
    if not isinstance(previous_display, dict):
        raise ValueError("Invalid display settings in preparation record")
    managed = display["backend"] == "cnc-ddraw" or previous_display.get("video_original") is not None
    current_ini = target / "RA2MD.INI"
    if current_ini.is_symlink():
        raise ValueError(f"Refusing a symlink display file: {current_ini}")
    if current_ini.is_file() and "RA2MD.INI" in old:
        data = current_ini.read_bytes()
    else:
        data = (source / "RA2MD.INI").read_bytes()
    entries = []
    state = dict(display)
    state.pop("archive", None)
    if managed:
        original = previous_display.get("video_original")
        if original is None or (display["backend"] == "cnc-ddraw" and previous_display.get("backend") != "cnc-ddraw"):
            video = ini_values(data).get("video", {})
            original = {key: video.get(key) for key in VIDEO_KEYS}
        if not isinstance(original, dict) or set(original) != set(VIDEO_KEYS) or any(
                value is not None and not isinstance(value, str) for value in original.values()):
            raise ValueError("Invalid original Video settings in preparation record")
        state["video_original"] = original
        changes = ({"screenwidth": str(display["width"]), "screenheight": str(display["height"]),
                    "allowhiresmodes": "yes"} if display["backend"] == "cnc-ddraw" else original)
        if display["backend"] == "cnc-ddraw" or previous_display.get("backend") == "cnc-ddraw":
            data = patch_video(data, changes)
        entries.append(("RA2MD.INI", data, {"role": "display-game-config", "method": "managed-ini",
                                           "managed_values": changes if display["backend"] == "cnc-ddraw" else {}}))
    else:
        # The game owns this file and rewrites it on exit: a new directory is
        # seeded from the installation, and later updates keep what is there.
        entries.append(("RA2MD.INI", data, {"role": "game-runtime-input",
                                            "method": "game-config",
                                            "source": str(source / "RA2MD.INI")}))
    if display["backend"] == "cnc-ddraw":
        state.update(version=CNC_VERSION)
        entries.extend([
            ("ddraw.dll", ctx["display_dll"], {"role": "display-runtime", "method": "build-output",
                                            "source": "vendor/cnc-ddraw",
                                            "build_manifest": DDRAW_MANIFEST_NAME}),
            ("ddraw.ini", wrapper_ini(display), {"role": "display-config", "method": "generated"}),
            ("cnc-ddraw.LICENSE", LICENSE_PATH.read_bytes(), {"role": "display-license", "method": "copy",
                                                            "source": str(LICENSE_PATH)}),
        ])
    else:
        for name in ("ddraw.dll", "DDrawCompat.ini"):
            entries.append((name, (source / name).read_bytes(),
                            {"role": "game-runtime-input", "method": "copy", "source": str(source / name)}))
    # Keep obsolete display files tracked but inactive; never delete user files
    # just to switch renderers. Source DDrawCompat ignores cnc-ddraw's INI.
    active = {name for name, _, _ in entries}
    for name in ("DDrawCompat.ini", "ddraw.ini", "cnc-ddraw.LICENSE"):
        if name in old and name not in active and (target / name).is_file():
            entries.append((name, (target / name).read_bytes(), {**old[name], "role": "inactive-display-file"}))
    for name, _, _ in entries:
        path = target / name
        if path.is_symlink() or (path.exists() and name not in old):
            raise ValueError(f"Refusing to claim an untracked display file: {path}")
    return entries, state
