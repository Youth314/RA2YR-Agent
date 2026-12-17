"""Map scene data, styles, static previews and the generic Pillow renderer.

The package keeps the raster backend out of its module import path: callers
import the specific model, parser, preview or renderer module they need.
"""
