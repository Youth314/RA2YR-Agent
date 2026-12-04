"""Height-projected Mapped-bit checks used by object visibility."""

from __future__ import annotations

from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ra2yr_agent.engine.shroud import (LEVEL_HEIGHT, cell_shrouded,
                                       cell_visible, ground_height,
                                       projected_cells)


def map_data(size=16, *, shrouded=False, level=0):
    cells = [NS(shrouded=shrouded, level=level) for _ in range(size * size)]
    return NS(width=size, height=size, cells=cells)


class ShroudProjectionTests(unittest.TestCase):
    def test_ground_height_uses_level_height(self):
        self.assertEqual(LEVEL_HEIGHT, 104)
        self.assertEqual(ground_height(NS(level=12)), 1248)
        self.assertEqual(ground_height(NS(level=0)), 0)

    def test_even_level_projects_both_axes(self):
        m = map_data()
        m.cells[8 * 16 + 8].shrouded = True
        m.cells[8 * 16 + 8].level = 12
        m.cells[2 * 16 + 2].shrouded = False
        self.assertEqual(projected_cells(8, 8, 1248), ((2, 2),))
        self.assertTrue(cell_visible(m, 8, 8))
        self.assertFalse(cell_shrouded(m, 8, 8))

    def test_odd_level_falls_back_to_south_east(self):
        m = map_data()
        m.cells[8 * 16 + 8].shrouded = True
        m.cells[8 * 16 + 8].level = 13
        m.cells[1 * 16 + 1].shrouded = True
        m.cells[2 * 16 + 2].shrouded = False
        self.assertEqual(projected_cells(8, 8, 13 * LEVEL_HEIGHT),
                         ((1, 1), (2, 2)))
        self.assertTrue(cell_visible(m, 8, 8))

    def test_odd_level_hides_when_both_candidates_are_shrouded(self):
        m = map_data(shrouded=True)
        self.assertFalse(cell_visible(m, 8, 8, 13 * LEVEL_HEIGHT))

    def test_projection_outside_bounds_is_shrouded(self):
        m = map_data()
        self.assertTrue(cell_shrouded(m, 1, 1, 12 * LEVEL_HEIGHT))
        self.assertFalse(cell_visible(m, 1, 1, 12 * LEVEL_HEIGHT))

    def test_flat_cell_has_no_projection(self):
        m = map_data()
        self.assertEqual(projected_cells(8, 8, 0), ((8, 8),))
        self.assertTrue(cell_visible(m, 8, 8))
