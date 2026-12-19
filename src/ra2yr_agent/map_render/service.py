"""High-level map rendering: validation, output policy and workspace paths."""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from .document import MapParseError
from .live import scene_from_snapshot
from .mapfile import static_map_facts, static_scene
from .paint import (MAX_CELL_SIZE, MIN_CELL_SIZE, PaintItem, PaintPlan, View)
from .preview import PreviewError, extract_preview
from .renderer import render_plan
from .rules import Rule, cell_fields_for_rules, parse_rules, rule_plan
from .style import DEFAULT_STYLE, DEFAULT_LAYERS, LAYERS


MAX_MAP_INPUT_BYTES = 8 * 1024 * 1024
MAX_OUTPUT_BYTES = 16 * 1024 * 1024
MAX_OUTPUT_FILES = 32
MAX_CUSTOM_ITEMS = 1024
DEFAULT_CELL_SIZE = 4
DEFAULT_CUSTOM_LAYER = 10
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
_RESERVED = frozenset({"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                       *(f"LPT{i}" for i in range(1, 10))})


class MapRenderError(RuntimeError):
    """Map rendering is unavailable, unsafe or outside its resource budget."""

    code = "unavailable"


def _require_pillow() -> None:
    try:
        from PIL import Image  # noqa: F401 - availability check only
    except ImportError as error:
        raise MapRenderError(
            "Pillow is required for map rendering; install the project dependencies") from error


def _safe_slug(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _NAME.fullmatch(value):
        raise ValueError(
            f"{label} must be 1-64 ASCII letters, digits, '.', '_' or '-'; "
            "it cannot contain separators")
    stem = value.split(".", 1)[0].upper()
    if value.endswith(".") or stem in _RESERVED:
        raise ValueError(f"{label} is not a safe file name")
    return value


def _safe_directory(parent: Path, name: str) -> Path:
    if not name or name in (".", "..") or any(sep in name for sep in ("/", "\\")):
        raise MapRenderError("unsafe workspace directory name")
    child = parent / name
    if child.is_symlink():
        raise MapRenderError(f"workspace path must not be a symlink: {child}")
    try:
        child.mkdir(exist_ok=True)
    except OSError as error:
        raise MapRenderError(f"cannot create workspace directory {child}: {error}") from error
    if not child.is_dir():
        raise MapRenderError(f"workspace path is not a directory: {child}")
    return child


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".ra2yr-", suffix=".tmp",
                                             dir=str(path.parent))
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def _map_source(map_source: Any) -> tuple[str, str, bytes]:
    if not callable(map_source):
        raise MapRenderError("map rendering needs prepared map information")
    try:
        value = map_source()
    except MapRenderError:
        raise
    except Exception as error:  # noqa: BLE001 - provider failures are server context
        raise MapRenderError(str(error)) from error
    if not isinstance(value, Mapping):
        raise MapRenderError("map rendering needs prepared map information")
    match_id = value.get("match_id")
    if not isinstance(match_id, str):
        raise MapRenderError("match information has no match id")
    map_sha = value.get("map_sha256")
    raw = value.get("map_bytes")
    if not isinstance(map_sha, str) or len(map_sha) != 64 \
            or any(character not in "0123456789abcdef" for character in map_sha):
        raise MapRenderError("prepared map information has no valid sha256")
    if not isinstance(raw, (bytes, bytearray)):
        raise MapRenderError("prepared map bytes are unavailable")
    data = bytes(raw)
    if len(data) > MAX_MAP_INPUT_BYTES:
        raise MapRenderError(
            f"prepared map exceeds the {MAX_MAP_INPUT_BYTES} byte map-render budget")
    if hashlib.sha256(data).hexdigest() != map_sha:
        raise MapRenderError("prepared map bytes do not match the prepared metadata")
    return match_id, map_sha, data


def _workspace_map(workspace: Path, map_bytes: bytes, map_sha: str) -> str:
    root = _safe_directory(workspace, "inputs")
    maps = _safe_directory(root, "maps")
    target = maps / f"{map_sha}.map"
    relative = f"inputs/maps/{map_sha}.map"
    if target.is_symlink():
        raise MapRenderError(f"workspace map input must not be a symlink: {target}")
    if target.exists():
        if not target.is_file():
            raise MapRenderError(f"workspace map input is not a file: {target}")
        try:
            if target.stat().st_size > MAX_MAP_INPUT_BYTES:
                raise MapRenderError("workspace map input is unexpectedly large")
            existing = target.read_bytes()
        except OSError as error:
            raise MapRenderError(f"cannot read workspace map input {target}: {error}") from error
        if hashlib.sha256(existing).hexdigest() != map_sha:
            raise MapRenderError(
                f"workspace map input conflicts with its content hash: {target}")
        return relative
    try:
        _atomic_write(target, map_bytes)
    except OSError as error:
        raise MapRenderError(f"cannot write workspace map input {target}: {error}") from error
    return relative


def _output_path(workspace: Path, match_id: str, name: str) -> tuple[Path, str]:
    match_id = _safe_slug(match_id, "match id")
    name = _safe_slug(name, "output name")
    root = _safe_directory(workspace, "visual")
    maps = _safe_directory(root, "maps")
    match_dir = _safe_directory(maps, match_id)
    target = match_dir / f"{name}.png"
    if target.is_symlink():
        raise MapRenderError("map output path must not be a symlink")
    if not target.exists():
        try:
            count = sum(1 for entry in match_dir.iterdir()
                        if entry.suffix.lower() == ".png" and entry.is_file())
        except OSError as error:
            raise MapRenderError(f"cannot inspect map output directory: {error}") from error
        if count >= MAX_OUTPUT_FILES:
            raise MapRenderError(
                f"map output limit of {MAX_OUTPUT_FILES} images per match is reached")
    relative = target.relative_to(workspace).as_posix()
    return target, relative


def _write_output(target: Path, relative: str, png: bytes, *, max_bytes: int) -> str:
    if len(png) > max_bytes:
        raise MapRenderError(f"rendered image exceeds {max_bytes} bytes")
    try:
        _atomic_write(target, png)
    except OSError as error:
        raise MapRenderError(f"cannot write rendered map image: {error}") from error
    return relative


def _bounds(value: Any) -> tuple[int, int, int, int] | None:
    if value is None:
        return None
    if isinstance(value, Mapping):
        pieces = (value.get("x"), value.get("y"), value.get("width"), value.get("height"))
    elif isinstance(value, (list, tuple)) and len(value) == 4:
        pieces = tuple(value)
    else:
        raise ValueError("bounds must be {x, y, width, height} or [x, y, width, height]")
    result = []
    for name, item in zip(("x", "y", "width", "height"), pieces):
        if isinstance(item, bool) or not isinstance(item, int) or item < 0:
            raise ValueError(f"bounds {name} must be a nonnegative integer")
        result.append(item)
    x, y, width, height = result
    if x < 0 or y < 0 or width < 1 or height < 1:
        raise ValueError("bounds need nonnegative x/y and positive width/height")
    return x, y, width, height


def _items(value: Any) -> list[PaintItem]:
    if value is None:
        return []
    if not isinstance(value, (list, tuple)):
        raise ValueError("paint items must be a list")
    if len(value) > MAX_CUSTOM_ITEMS:
        raise ValueError(f"at most {MAX_CUSTOM_ITEMS} custom paint items are allowed")
    result = []
    for index, item in enumerate(value):
        if not isinstance(item, Mapping):
            raise ValueError(f"paint item {index} must be an object")
        unknown = set(item) - {"x", "y", "width", "height", "color", "layer"}
        if unknown:
            raise ValueError(f"paint item {index} has unknown key(s): "
                             + ", ".join(sorted(map(str, unknown))))
        missing = {"x", "y", "color"} - set(item)
        if missing:
            raise ValueError(f"paint item {index} misses: " + ", ".join(sorted(missing)))
        try:
            result.append(PaintItem(
                x=item["x"], y=item["y"], color=item["color"],
                width=item.get("width", 1), height=item.get("height", 1),
                layer=item.get("layer", DEFAULT_CUSTOM_LAYER)))
        except ValueError as error:
            raise ValueError(f"paint item {index}: {error}") from error
    return result


def _layers(value: Any) -> tuple[str, ...] | None:
    if value is None:
        return None
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise ValueError("layers must be a list of layer names")
    return tuple(value)



def _merge_plans(plans: Sequence[PaintPlan]) -> PaintPlan:
    items: list[PaintItem] = []
    legend: dict[str, dict[str, Any]] = {}
    for plan in plans:
        items.extend(plan.items)
        for key, value in plan.legend.items():
            if key in legend:
                raise ValueError(f"duplicate legend key: {key!r}")
            legend[key] = dict(value)
    return PaintPlan(items=tuple(items), legend=legend)


def _with_custom(plan: PaintPlan, custom: Sequence[PaintItem]) -> PaintPlan:
    if not custom:
        return plan
    return PaintPlan(items=(*plan.items, *custom), legend=plan.legend)

def _base_result(mode: str, layers: Sequence[str], path: str, width: int,
                 height: int, map_sha: str, map_path: str) -> dict[str, Any]:
    return {
        "schema": 1,
        "mode": mode,
        "layers": list(layers),
        "path": path,
        "width": width,
        "height": height,
        "map_sha256": map_sha,
        "map": {"sha256": map_sha, "path": map_path},
    }


def render_live(port: Any, workspace: Path, request: Mapping[str, Any],
                map_source: Any, *, style: Any = DEFAULT_STYLE) -> dict[str, Any]:
    """Render one same-frame live scene into the workspace and describe it."""
    layers = _layers(request.get("layers"))
    custom = _items(request.get("items"))
    rules = parse_rules(request.get("rules"))
    if layers is None:
        layers = DEFAULT_LAYERS
    if any(not isinstance(layer, str) or layer not in LAYERS for layer in layers):
        raise ValueError("unknown map layer(s)")
    if not layers and not custom and not rules:
        raise ValueError(
            "select at least one layer, rule or paint item")
    name = request.get("name") or "live"
    _safe_slug(name, "output name")
    bounds = _bounds(request.get("bounds"))
    cell_size = request.get("cell_size")
    if cell_size is None:
        cell_size = DEFAULT_CELL_SIZE
    if isinstance(cell_size, bool) or not isinstance(cell_size, int) \
            or not MIN_CELL_SIZE <= cell_size <= MAX_CELL_SIZE:
        raise ValueError(
            f"cell_size must be an integer from {MIN_CELL_SIZE} to {MAX_CELL_SIZE}")
    snapshot_method = getattr(port, "get_map_render_snapshot", None)
    if not callable(snapshot_method):
        raise MapRenderError("live map rendering is unavailable for this seat")
    _require_pillow()
    match_id, map_sha, map_bytes = _map_source(map_source)
    map_path = _workspace_map(workspace, map_bytes, map_sha)
    size = bounds[2:] if bounds else (None, None)
    extra_cell_fields = cell_fields_for_rules(rules)
    snapshot_kwargs = {}
    if extra_cell_fields:
        snapshot_kwargs["cell_fields"] = extra_cell_fields
    if bounds is None:
        snapshot = snapshot_method(**snapshot_kwargs)
    else:
        snapshot = snapshot_method(
            x=bounds[0], y=bounds[1], width=bounds[2], height=bounds[3],
            **snapshot_kwargs)
    scene = scene_from_snapshot(snapshot, map_sha256=map_sha)
    actual = snapshot.get("bounds", {})
    if not isinstance(actual, Mapping):
        actual = {}
    view_x = int(actual.get("x", bounds[0] if bounds else 0))
    view_y = int(actual.get("y", bounds[1] if bounds else 0))
    view_width = int(actual.get("width", size[0] or scene.width))
    view_height = int(actual.get("height", size[1] or scene.height))
    base_plan = style.plan(scene, layers=layers, colors=request.get("colors"))
    plan = _merge_plans((base_plan, rule_plan(scene, rules)))
    plan = _with_custom(plan, custom)
    background = request.get("background")
    if background is None:
        background = (0, 0, 0, 255)
    view = View(x=view_x, y=view_y, width=view_width, height=view_height,
                cell_size=cell_size, background=background)
    result = render_plan(plan, view, scene)
    target, relative = _output_path(workspace, match_id, name)
    path = _write_output(target, relative, result.png, max_bytes=MAX_OUTPUT_BYTES)
    value = _base_result("live", tuple(layers), path, result.pixel_width,
                         result.pixel_height, map_sha, map_path)
    value.update({
        "bounds": {"x": result.bounds[0], "y": result.bounds[1],
                   "width": result.bounds[2], "height": result.bounds[3]},
        "cell_size": result.cell_size,
        "frame": result.frame,
        "legend": {key: dict(item) for key, item in result.legend.items()},
    })
    return value


def _validate_cell_options(request: Mapping[str, Any]) -> tuple[int, Any]:
    cell_size = request.get("cell_size")
    if cell_size is None:
        cell_size = DEFAULT_CELL_SIZE
    if isinstance(cell_size, bool) or not isinstance(cell_size, int) \
            or not MIN_CELL_SIZE <= cell_size <= MAX_CELL_SIZE:
        raise ValueError(
            f"cell_size must be an integer from {MIN_CELL_SIZE} to {MAX_CELL_SIZE}")
    background = request.get("background")
    if background is None:
        background = (0, 0, 0, 255)
    return cell_size, background


def _static_preview(workspace: Path, request: Mapping[str, Any],
                    map_source: Any) -> dict[str, Any]:
    layers = _layers(request.get("layers"))
    if layers is not None and list(layers) != ["preview"]:
        raise ValueError("static preview uses only the preview layer")
    if request.get("rules") is not None:
        raise ValueError("static preview does not support rules")
    for key in ("bounds", "colors", "items", "cell_size", "background"):
        if request.get(key) is not None:
            raise ValueError(
                f"static preview does not support {key}; "
                "choose a text layer such as markers for cell rendering")
    name = request.get("name") or "preview"
    _safe_slug(name, "output name")
    _require_pillow()
    match_id, map_sha, map_bytes = _map_source(map_source)
    map_path = _workspace_map(workspace, map_bytes, map_sha)
    try:
        preview = extract_preview(map_bytes)
    except PreviewError as error:
        raise MapRenderError(str(error)) from error
    if preview is None:
        raise MapRenderError(
            "this map has no visible embedded preview; use a text layer such as markers")
    target, relative = _output_path(workspace, match_id, name)
    path = _write_output(target, relative, preview.png, max_bytes=MAX_OUTPUT_BYTES)
    value = _base_result("static", ("preview",), path, preview.width,
                         preview.height, map_sha, map_path)
    value["source"] = "preview"
    return value


def _static_text(workspace: Path, request: Mapping[str, Any],
                 map_source: Any, layers: tuple[str, ...],
                 rules: Sequence[Rule], *,
                 style: Any = DEFAULT_STYLE) -> dict[str, Any]:
    allowed = {"buildings", "units", "markers"}
    unknown = sorted(set(layers) - allowed)
    if unknown:
        raise ValueError(
            "unknown static text layer(s): " + ", ".join(unknown)
            + "; use 'preview' for the embedded image")
    custom = _items(request.get("items"))
    if not layers and not custom and not rules:
        raise ValueError(
            "select at least one static text layer, rule or paint item")
    name = request.get("name") or "static"
    _safe_slug(name, "output name")
    bounds = _bounds(request.get("bounds"))
    cell_size, background = _validate_cell_options(request)
    _require_pillow()
    match_id, map_sha, map_bytes = _map_source(map_source)
    map_path = _workspace_map(workspace, map_bytes, map_sha)
    facts = static_map_facts(map_bytes)
    try:
        scene = static_scene(facts, map_bytes=map_bytes)
    except MapParseError as error:
        raise MapRenderError(str(error)) from error
    if scene.width < 1 or scene.height < 1:
        raise MapRenderError("prepared map has no usable cell grid")
    if bounds is not None:
        x, y, width, height = bounds
        if x + width > scene.width or y + height > scene.height:
            raise ValueError("render bounds are outside the map")
        view = View(x=x, y=y, width=width, height=height,
                    cell_size=cell_size, background=background)
    else:
        view = View(width=scene.width, height=scene.height,
                    cell_size=cell_size, background=background)
    base_plan = style.plan(scene, layers=layers, colors=request.get("colors"))
    plan = _merge_plans((base_plan, rule_plan(scene, rules)))
    plan = _with_custom(plan, custom)
    result = render_plan(plan, view, scene)
    target, relative = _output_path(workspace, match_id, name)
    path = _write_output(target, relative, result.png, max_bytes=MAX_OUTPUT_BYTES)
    value = _base_result("static", layers, path, result.pixel_width,
                         result.pixel_height, map_sha, map_path)
    value.update({
        "source": "text",
        "bounds": {"x": result.bounds[0], "y": result.bounds[1],
                   "width": result.bounds[2], "height": result.bounds[3]},
        "cell_size": result.cell_size,
        "legend": {key: dict(item) for key, item in result.legend.items()},
    })
    return value


def render_static(workspace: Path, request: Mapping[str, Any],
                  map_source: Any, *, style: Any = DEFAULT_STYLE) -> dict[str, Any]:
    """Save the embedded preview or render parsed map layers/rules."""
    layers = _layers(request.get("layers"))
    rules = parse_rules(request.get("rules"))
    if layers == ("preview",) and rules:
        raise ValueError("preview cannot be combined with rules")
    if layers is None and rules:
        layers = ()
    if layers is None or layers == ("preview",):
        return _static_preview(workspace, request, map_source)
    return _static_text(workspace, request, map_source, layers, rules, style=style)


def render_map(port: Any, workspace: Path, request: Mapping[str, Any],
               map_source: Any, *, style: Any = DEFAULT_STYLE) -> dict[str, Any]:
    """Dispatch one ``game.map.render`` request."""
    if not isinstance(request, Mapping):
        raise ValueError("map render request must be a mapping")
    mode = request.get("mode", "live")
    if mode == "live":
        return render_live(port, workspace, request, map_source, style=style)
    if mode == "static":
        return render_static(workspace, request, map_source, style=style)
    raise ValueError("mode must be 'live' or 'static'")
