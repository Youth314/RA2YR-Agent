"""Map shroud projection shared by map and object observation.

The engine does not test the object's ground cell directly.  It projects the
cell by the terrain level before reading the authoritative ``Mapped`` bit, and
for odd levels it may also accept the south-east neighbour.  Keeping this in
one pure module avoids the map and object paths drifting apart.
"""

from __future__ import annotations

from typing import Any


#: One terrain level in leptons; YRpp calls this ``LevelHeight``.
LEVEL_HEIGHT = 104
#: Native FacingType.SE offset used by the odd-level fallback.
_SOUTH_EAST = (1, 1)


def ground_height(cell: Any) -> int:
    """Return the flat-cell ground height in leptons."""
    return max(0, int(getattr(cell, "level", 0) or 0)) * LEVEL_HEIGHT


def projected_cells(x: int, y: int, z: int) -> tuple[tuple[int, int], ...]:
    """Return the cells the engine checks for a coordinate at height ``z``.

    For even levels the native code subtracts ``n/2`` from both axes.  For odd
    levels it subtracts ``ceil(n/2)`` and then checks the south-east neighbour
    when the first cell is not mapped.
    """
    layers = max(0, int(z) // LEVEL_HEIGHT)
    step = layers // 2
    if layers % 2:
        step += 1
        first = (x - step, y - step)
        return first, (first[0] + _SOUTH_EAST[0], first[1] + _SOUTH_EAST[1])
    return ((x - step, y - step),)


def cell_shrouded(map_data: Any, x: int, y: int, z: int | None = None) -> bool:
    """Whether the engine's shroud covers the cell at ground height ``z``.

    ``z`` defaults to the cell's flat ground height.  A coordinate outside the
    exported bounds, or an invalid padding cell, is treated as shrouded rather
    than leaking a default ``shrouded=False``.
    """
    width, height = int(map_data.width), int(map_data.height)
    cells = map_data.cells
    if z is None:
        if not (0 <= x < width and 0 <= y < height):
            return True
        z = ground_height(cells[y * width + x])
    for cell_x, cell_y in projected_cells(x, y, z):
        if not (0 <= cell_x < width and 0 <= cell_y < height):
            continue
        index = cell_y * width + cell_x
        if index >= len(cells):
            continue
        row = cells[index]
        if not bool(getattr(row, "shrouded", True)):
            return False
    return True


def cell_visible(map_data: Any, x: int, y: int, z: int | None = None) -> bool:
    """Inverse of :func:`cell_shrouded` for the current player."""
    return not cell_shrouded(map_data, x, y, z)
