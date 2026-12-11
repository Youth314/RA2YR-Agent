"""Map cell queries: rectangle limits, field whitelist and shrouded terrain."""

from pathlib import Path
import sys
from types import SimpleNamespace as NS
from unittest import TestCase, main

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from test_current_state import Reader
from ra2yr_agent.engine.map import footprint_cells
from ra2yr_agent.engine_port import EnginePort
from ra2yr_agent.mcp.server import MCPServer


def cell(land_type=0, shrouded=False, **kwargs):
    values = dict(land_type=land_type, height=4, level=0, passability=0,
                  overlay_data=0, overlay_type_index=-1, tiberium_value=0,
                  radiation_level=0.0, wall_owner_index=-1, shrouded=shrouded,
                  shroud_state=0)
    values.update(kwargs)
    return NS(**values)


def overlay(type_id, name, array_index, type_value=21):
    return NS(pointer_self=array_index + 1000, id=type_id, name=name,
              array_index=array_index, type=type_value)


class MapCellTests(TestCase):
    def setUp(self):
        self.reader = Reader()
        self.reader.map = NS(width=8, height=6, cells=[
            cell(land_type=index % 12, shrouded=index % 7 == 0) for index in range(48)])
        self.port = EnginePort(self.reader)

    def call(self, **arguments):
        return self.port.get_map_cells(**arguments)

    def test_a_single_cell_reports_the_default_fields(self):
        result = self.call(x=2, y=3)
        self.assertEqual(result["map"], {"width": 8, "height": 6})
        self.assertEqual(result["returned"], 1)
        self.assertEqual(result["frame"], self.port._frame)
        row = result["cells"][0]
        self.assertEqual(set(row), {"x", "y", "land_type", "shrouded", "visible"})
        self.assertEqual((row["x"], row["y"]), (2, 3))
        self.assertEqual(int(row["land_type"]), 2)
        self.assertTrue(row["visible"])

    def test_visibility_follows_the_mapped_bit(self):
        self.reader.map.cells[0].shrouded = False
        row = self.call(x=0, y=0, fields=["visible", "shroud_state"])["cells"][0]
        self.assertFalse(row["shrouded"])
        self.assertTrue(row["visible"])
        self.assertEqual(row["shroud_state"], 0)

        self.reader.map.cells[0].shrouded = True
        row = self.call(x=0, y=0, fields=["visible"])["cells"][0]
        self.assertFalse(row["visible"])

    def test_visibility_ignores_the_height_projection_used_for_objects(self):
        # Height projection belongs to where a raised object is drawn; the
        # cell's own exploration bit must not depend on the ground underneath
        # that drawing position.
        self.reader.map.cells[4 * 8 + 4] = cell(level=4, shrouded=False)
        self.reader.map.cells[2 * 8 + 2] = cell(level=0, shrouded=True)
        row = self.call(x=4, y=4, fields=["visible"])["cells"][0]
        self.assertTrue(row["visible"])

        self.reader.map.cells[4 * 8 + 4] = cell(level=4, shrouded=True)
        self.reader.map.cells[2 * 8 + 2] = cell(level=0, shrouded=False)
        row = self.call(x=4, y=4, fields=["visible"])["cells"][0]
        self.assertFalse(row["visible"])

    def test_footprint_cells_follow_the_cell_object_lists(self):
        cells = [cell() for _ in range(12)]
        cells[1 * 4 + 1].objects = [NS(pointer_self=0xABC)]
        cells[1 * 4 + 2].objects = [NS(pointer_self=0xABC)]
        cells[2 * 4 + 1].objects = [NS(pointer_self=0xDEF)]
        map_data = NS(width=4, height=3, cells=cells)
        self.assertEqual(footprint_cells(map_data, 0xABC),
                         [{"x": 1, "y": 1}, {"x": 2, "y": 1}])
        self.assertEqual(footprint_cells(map_data, 0x999), [])

    def test_the_rectangle_keeps_row_major_order(self):
        rows = self.call(x=1, y=1, width=2, height=2)["cells"]
        self.assertEqual([(row["x"], row["y"]) for row in rows],
                         [(1, 1), (2, 1), (1, 2), (2, 2)])

    def test_shrouded_cells_keep_the_flag_but_not_the_terrain(self):
        row = self.call(x=0, y=0, fields=["land_type", "height"])["cells"][0]
        self.assertTrue(row["shrouded"])
        self.assertIsNone(row["land_type"])
        self.assertIsNone(row["height"])

    def test_named_fields_are_added_and_star_returns_everything(self):
        row = self.call(x=3, y=3, fields=["height", "passability"])["cells"][0]
        self.assertEqual(set(row), {"x", "y", "shrouded", "height", "passability"})
        full = self.call(x=3, y=3, fields=["*"])["cells"][0]
        self.assertIn("tiberium_value", full)
        self.assertIn("overlay_type_index", full)
        self.assertIn("overlay_type", full)

    def test_overlay_type_names_a_known_overlay(self):
        self.reader.state.object_types = [overlay("TROCK02", "Clear Rock #2", 174)]
        self.reader.map.cells[1] = cell(land_type=3, overlay_type_index=174)
        row = self.call(x=1, y=0,
                        fields=["overlay_type", "overlay_type_index"])["cells"][0]
        self.assertEqual(row["overlay_type"], {"id": "TROCK02", "name": "Clear Rock #2"})
        self.assertEqual(row["overlay_type_index"], 174)

    def test_overlay_type_uses_the_initial_catalog_when_the_snapshot_has_none(self):
        self.reader.state.object_types = []
        self.reader.initial.object_types = [overlay("BRIDGEB1", "Wood Bridge 1", 237)]
        self.reader.map.cells[1] = cell(overlay_type_index=237)
        row = self.call(x=1, y=0, fields=["overlay_type"])["cells"][0]
        self.assertEqual(row["overlay_type"], {"id": "BRIDGEB1", "name": "Wood Bridge 1"})

    def test_overlay_type_is_null_without_a_catalog(self):
        self.reader.state.object_types = []
        self.reader.initial.object_types = []
        self.reader.map.cells[1] = cell(overlay_type_index=174)
        row = self.call(x=1, y=0, fields=["overlay_type"])["cells"][0]
        self.assertIsNone(row["overlay_type"])

    def test_overlay_type_is_null_for_negative_or_unknown_index(self):
        self.reader.state.object_types = [overlay("TROCK02", "Clear Rock #2", 174)]
        self.reader.map.cells[1] = cell(overlay_type_index=-1)
        row = self.call(x=1, y=0, fields=["overlay_type"])["cells"][0]
        self.assertIsNone(row["overlay_type"])
        self.reader.map.cells[1] = cell(overlay_type_index=175)
        row = self.call(x=1, y=0, fields=["overlay_type"])["cells"][0]
        self.assertIsNone(row["overlay_type"])

    def test_overlay_type_ignores_non_overlay_catalog_entries(self):
        self.reader.state.object_types = [
            overlay("CABHUT", "Bridge repair hut", 174, type_value=7)]
        self.reader.map.cells[1] = cell(overlay_type_index=174)
        row = self.call(x=1, y=0, fields=["overlay_type"])["cells"][0]
        self.assertIsNone(row["overlay_type"])

    def test_overlay_type_is_absent_from_the_default_fields(self):
        self.reader.map.cells[1] = cell(overlay_type_index=174)
        row = self.call(x=1, y=0)["cells"][0]
        self.assertNotIn("overlay_type", row)
        full = self.call(x=1, y=0, fields=["*"])["cells"][0]
        self.assertIsNone(full["overlay_type"])

    def test_unknown_fields_are_rejected(self):
        for fields in (["nope"], ["*", "height"], [7], []):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.call(x=0, y=0, fields=fields)

    def test_the_rectangle_must_fit_the_map_and_the_limits(self):
        for arguments in (dict(x=0, y=0, width=65), dict(x=0, y=0, height=65),
                          dict(x=0, y=0, width=64, height=64),
                          dict(x=3, y=0, width=6), dict(x=0, y=5, height=2),
                          dict(x=-1, y=0), dict(x=0, y=0, width=True)):
            with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                self.call(**arguments)

    def test_the_validated_area_reads_the_map_only_once_per_frame(self):
        self.port.get_map_cells(x=0, y=0, width=2, height=2)
        self.reader.calls.clear()
        self.port.get_map_cells(x=1, y=1)
        self.assertNotIn("map_data", self.reader.calls)

    def test_outside_a_match_there_are_no_cells(self):
        self.reader.state.stage = 3
        with self.assertRaisesRegex(ValueError, "no active match"):
            self.call(x=0, y=0)

    def test_mcp_tool_rejects_bad_rectangles_before_the_game(self):
        server = MCPServer(self.port)
        def call(**arguments):
            return server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                  "params": {"name": "get_map_cells",
                                             "arguments": arguments}})["result"]
        self.assertTrue(call(x=0)["isError"])
        self.assertTrue(call(x=0, y=0, width=65)["isError"])
        self.assertTrue(call(x=0, y=0, extra=1)["isError"])
        ok = call(x=2, y=3)["structuredContent"]
        self.assertEqual(ok["returned"], 1)
        self.assertEqual(ok["cells"][0]["land_type"], {"value": 2, "name": "WATER"})


if __name__ == "__main__":
    main()
