"""Compose a style plan into a raster image through the generic canvas."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from .model import MapScene
from .paint import (MAX_VIEW_PIXELS, MAX_VIEW_SIDE, MapStyle, PaintPlan,
                    RenderResult, View)
from .raster import RasterCanvas, RasterError


def fitted_view(scene: MapScene, view: View) -> View:
    """Resolve an omitted view size against the scene and validate its pixels."""
    if not isinstance(scene, MapScene):
        raise RasterError("scene must be a MapScene")
    if not isinstance(view, View):
        raise RasterError("view must be a View")
    width = view.width if view.width is not None else scene.width - view.x
    height = view.height if view.height is not None else scene.height - view.y
    if width < 1 or height < 1:
        raise RasterError("view does not overlap a positive scene area")
    try:
        fitted = View(x=view.x, y=view.y, width=width, height=height,
                      cell_size=view.cell_size, background=view.background)
    except ValueError as error:
        raise RasterError(str(error)) from error
    pixel_width = fitted.width * fitted.cell_size
    pixel_height = fitted.height * fitted.cell_size
    if pixel_width > MAX_VIEW_SIDE or pixel_height > MAX_VIEW_SIDE:
        raise RasterError(
            f"image dimensions must not exceed {MAX_VIEW_SIDE} pixels per side")
    if pixel_width * pixel_height > MAX_VIEW_PIXELS:
        raise RasterError(f"image must not exceed {MAX_VIEW_PIXELS} pixels")
    return fitted


def render_plan(plan: PaintPlan, view: View, scene: MapScene) -> RenderResult:
    """Render one already-built plan under the scene's coordinate metadata."""
    if not isinstance(plan, PaintPlan):
        raise RasterError("plan must be a PaintPlan")
    canvas = RasterCanvas(fitted_view(scene, view))
    canvas.draw(plan.items)
    bounds = canvas.view.bounds
    assert bounds is not None
    return RenderResult(
        png=canvas.png(),
        bounds=bounds,
        pixel_width=canvas.pixel_width,
        pixel_height=canvas.pixel_height,
        cell_size=canvas.view.cell_size,
        frame=scene.frame,
        map_sha256=scene.map_sha256,
        legend=plan.legend,
    )


def render_scene(scene: MapScene, style: MapStyle, view: View,
                 *, layers: Sequence[str] | None = None,
                 colors: Mapping[str, Any] | None = None) -> RenderResult:
    """Ask a style for its paint plan and draw it into one PNG result."""
    if style is None or not callable(getattr(style, "plan", None)):
        raise RasterError("style must provide plan(scene, ...)")
    plan = style.plan(scene, layers=layers, colors=colors)
    return render_plan(plan, view, scene)
