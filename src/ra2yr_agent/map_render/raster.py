"""Pillow-backed raster canvas for renderer paint items."""

from __future__ import annotations

import io
from collections.abc import Iterable

from .paint import (MAX_PAINT_ITEMS, MAX_VIEW_PIXELS, MAX_VIEW_SIDE, PaintItem,
                    View)


class RasterError(ValueError):
    """The requested canvas or paint item cannot be rendered safely."""


def _pillow():
    try:
        from PIL import Image, ImageDraw
    except ImportError as error:  # pragma: no cover - exercised by packaged installs
        raise RasterError(
            "Pillow is required for map rendering; install the project dependencies") from error
    return Image, ImageDraw


class RasterCanvas:
    """One RGBA canvas with bounded size and ordered paint-item fills."""

    def __init__(self, view: View) -> None:
        if not isinstance(view, View):
            raise RasterError("view must be a View")
        if view.width is None or view.height is None:
            raise RasterError("raster views need explicit width and height")
        self.view = view
        self.pixel_width = view.width * view.cell_size
        self.pixel_height = view.height * view.cell_size
        if max(self.pixel_width, self.pixel_height) > MAX_VIEW_SIDE:
            raise RasterError(
                f"image dimensions must not exceed {MAX_VIEW_SIDE} pixels per side")
        if self.pixel_width * self.pixel_height > MAX_VIEW_PIXELS:
            raise RasterError(
                f"image must not exceed {MAX_VIEW_PIXELS} pixels")
        Image, ImageDraw = _pillow()
        self._image_module = Image
        self._image = Image.new("RGBA", (self.pixel_width, self.pixel_height),
                                view.background)
        self._draw = ImageDraw.Draw(self._image)

    def draw(self, items: Iterable[PaintItem]) -> None:
        selected = tuple(items)
        if len(selected) > MAX_PAINT_ITEMS:
            raise RasterError(
                f"paint plan has more than {MAX_PAINT_ITEMS} paint items")
        if any(not isinstance(item, PaintItem) for item in selected):
            raise RasterError("paint plans may contain only PaintItem values")
        # Stable sort by layer; equal layers keep style/input order.
        ordered = sorted(enumerate(selected), key=lambda pair: (pair[1].layer, pair[0]))
        view = self.view
        scale = view.cell_size
        for _, item in ordered:
            left = max(item.x, view.x)
            top = max(item.y, view.y)
            right = min(item.x + item.width, view.x + view.width)
            bottom = min(item.y + item.height, view.y + view.height)
            if left >= right or top >= bottom:
                continue
            x0 = (left - view.x) * scale
            y0 = (top - view.y) * scale
            x1 = (right - view.x) * scale
            y1 = (bottom - view.y) * scale
            color = tuple(item.color)
            if len(color) == 3:
                color = (*color, 255)
            if color[3] == 255:
                self._draw.rectangle((x0, y0, x1 - 1, y1 - 1), fill=color)
            else:
                region = self._image.crop((x0, y0, x1, y1))
                overlay = self._image_module.new("RGBA", region.size, color)
                composited = self._image_module.alpha_composite(region, overlay)
                self._image.paste(composited, (x0, y0))

    def png(self) -> bytes:
        output = io.BytesIO()
        self._image.save(output, format="PNG", optimize=False, compress_level=6)
        return output.getvalue()
