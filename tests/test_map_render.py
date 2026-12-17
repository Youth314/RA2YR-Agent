"""Generic map rendering, static previews and observe adapters."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from PIL import Image

from test_current_state import Reader, unit
from ra2yr_agent.engine_port import EnginePort
from ra2yr_agent.map_render.live import scene_from_snapshot
from ra2yr_agent.map_render.lzo import LzoError, decompress
from ra2yr_agent.map_render.mapfile import (map_sections, map_text,
                                            static_map_facts, static_scene)
from ra2yr_agent.map_render.model import MapCell, MapObject, MapScene
from ra2yr_agent.map_render.paint import (PaintItem, PaintPlan, View)
from ra2yr_agent.map_render.preview import PreviewError, extract_preview
from ra2yr_agent.map_render.raster import RasterError
from ra2yr_agent.map_render.renderer import render_plan, render_scene
from ra2yr_agent.map_render.service import (MapRenderError, render_map)
from ra2yr_agent.map_render.style import DEFAULT_STYLE

PREVIEW_B64 = "EAAMAB0AAP8A/wD/AAD///8RAAA="
MAP_TEXT = (
    "[Header]\r\nNumberStartingPoints=2\r\n"
    "[Basic]\r\nName=Preview Map\r\nMinPlayer=1\r\nMaxPlayer=2\r\n"
    "[Map]\r\nSize=0,0,3,2\r\nTheater=NEWURBAN\r\n"
    "[Preview]\r\nSize=0,0,2,2\r\n"
    "[PreviewPack]\r\n1=" + PREVIEW_B64 + "\r\n"
    "[Waypoints]\r\n0=2001\r\n1=3002\r\n"
    "[Structures]\r\n0=Neutral,INPURPLAMP,256,3,4,64,None,1,0,1,0,0,None,None,None,0,0\r\n"
)
MAP_BYTES = MAP_TEXT.encode("latin-1")


def _rgba(png: bytes) -> Image.Image:
    return Image.open(io.BytesIO(png)).convert("RGBA")


def _assert_rgb(test, pixel, expected):
    if len(expected) == 3:
        expected = (*expected, 255)
    test.assertEqual(pixel, expected)


class RendererTests(unittest.TestCase):
    def test_view_clipping_layer_order_and_same_layer_order(self):
        scene = MapScene(width=3, height=2)
        plan = PaintPlan(items=(
            PaintItem(0, 0, "#ff0000", width=3, layer=0),
            PaintItem(1, 0, "#0000ff", layer=2),
            PaintItem(2, 0, "#ffff00", layer=0),
            PaintItem(0, 0, "#00ff00", layer=5),
        ))
        result = render_plan(plan, View(x=1, y=0, width=2, height=1, cell_size=2),
                             scene)
        image = _rgba(result.png)
        _assert_rgb(self, image.getpixel((0, 0)), (0, 0, 255))
        _assert_rgb(self, image.getpixel((2, 0)), (255, 255, 0))
        self.assertEqual(result.bounds, (1, 0, 2, 1))
        self.assertEqual((result.pixel_width, result.pixel_height), (4, 2))

    def test_rgba_items_composite_over_lower_layers(self):
        scene = MapScene(width=1, height=1)
        plan = PaintPlan(items=(
            PaintItem(0, 0, "#ff0000", layer=0),
            PaintItem(0, 0, (0, 0, 255, 128), layer=1),
        ))
        result = render_plan(plan, View(width=1, height=1, cell_size=2), scene)
        red, green, blue, alpha = _rgba(result.png).getpixel((0, 0))
        self.assertEqual((green, alpha), (0, 255))
        self.assertIn(red, (127, 128))
        self.assertIn(blue, (127, 128))

    def test_view_sizes_fit_the_scene_when_omitted(self):
        scene = MapScene(width=3, height=2)
        result = render_scene(scene, DEFAULT_STYLE, View(x=1, cell_size=1))
        self.assertEqual(result.bounds, (1, 0, 2, 2))

    def test_default_style_coalesces_rows_and_skips_hidden_objects(self):
        scene = MapScene(
            width=3, height=2,
            cells=(MapCell(0, 0, "clear"), MapCell(1, 0, "clear"),
                   MapCell(2, 0, "water"),
                   MapCell(0, 1, "clear", shrouded=True)),
            objects=(MapObject(1, "unit", 2, 1, is_mine=True),
                     MapObject(2, "building", 0, 1, visible=False)))
        plan = DEFAULT_STYLE.plan(scene, layers=("terrain", "shroud", "units"))
        self.assertEqual(
            [(item.x, item.y, item.width, item.height, item.layer)
             for item in plan.items],
            [(0, 0, 2, 1, 0), (2, 0, 1, 1, 0), (0, 1, 1, 1, 1), (2, 1, 1, 1, 3)])
        self.assertEqual(set(plan.legend),
                         {"clear", "water", "shrouded", "unit.self"})
        self.assertNotIn("building.other", plan.legend)

    def test_style_color_overrides_are_parsed_and_reported(self):
        scene = MapScene(width=2, height=1,
                         cells=(MapCell(0, 0, "water"),
                                MapCell(0, 0, "water", shrouded=True)))
        plan = DEFAULT_STYLE.plan(
            scene, layers=("terrain", "shroud"),
            colors={"water": "#12345680", "shrouded": "#010203"})
        self.assertEqual(plan.legend["water"], {"color": "#12345680", "layer": 0})
        self.assertEqual(plan.legend["shrouded"], {"color": "#010203", "layer": 1})
        self.assertEqual(plan.items[0].color, (0x12, 0x34, 0x56, 0x80))

    def test_invalid_views_items_and_plans_are_rejected(self):
        scene = MapScene(width=2, height=2)
        with self.assertRaises(ValueError):
            View(cell_size=0)
        with self.assertRaises(ValueError):
            View(cell_size=17)
        with self.assertRaises((ValueError, RasterError)):
            render_scene(scene, DEFAULT_STYLE, View(width=513, height=1, cell_size=4))
        for kwargs in (dict(x=-1, y=0, color="#ffffff"),
                       dict(x=0, y=0, color="#ffffff", width=0),
                       dict(x=0, y=0, color="rgb(0,0,0)")):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                PaintItem(**kwargs)


class LzoTests(unittest.TestCase):
    def test_literal_and_overlapping_copy_vectors(self):
        self.assertEqual(
            decompress(bytes.fromhex("1668656c6c6f110000"), max_output=5),
            b"hello")
        expected = b"ABC" * 8
        self.assertEqual(
            decompress(bytes.fromhex("14414243330800110000"),
                       max_output=len(expected)),
            expected)

    def test_output_limit_truncation_and_trailing_data_are_rejected(self):
        with self.assertRaises(LzoError):
            decompress(bytes.fromhex("1668656c6c6f110000"), max_output=4)
        self.assertEqual(
            decompress(bytes.fromhex("1668656c6c6f110000"), max_output=5),
            b"hello")
        with self.assertRaises(LzoError):
            decompress(bytes.fromhex("1668656c6c6f11000000"), max_output=5)


class PreviewTests(unittest.TestCase):
    def test_embedded_preview_is_converted_from_bgr_to_png(self):
        preview = extract_preview(MAP_BYTES)
        self.assertIsNotNone(preview)
        image = Image.open(io.BytesIO(preview.png))
        self.assertEqual((image.mode, image.size), ("RGB", (2, 2)))
        self.assertEqual(image.getpixel((0, 0)), (255, 0, 0))
        self.assertEqual(image.getpixel((1, 0)), (0, 255, 0))
        self.assertEqual(image.getpixel((0, 1)), (0, 0, 255))
        self.assertEqual(image.getpixel((1, 1)), (255, 255, 255))

    def test_missing_hidden_and_malformed_preview_cases(self):
        no_preview = b"[Basic]\r\nName=No preview\r\n"
        self.assertIsNone(extract_preview(no_preview))
        hidden = ("[Preview]\r\nSize=0,0,2,2\r\n[PreviewPack]\r\n1="
                  "yAsAIAXQ5PDQ5PDQ6JQATAEE6PDQ4PDI4JgBTAFEAkgAJyAATAG0AydEAEABpAJIA0wBVA\r\n")
        self.assertIsNone(extract_preview(hidden.encode("latin-1")))
        malformed = b"[Preview]\r\nSize=0,0,2,2\r\n[PreviewPack]\r\n1=not base64!\r\n"
        with self.assertRaises(PreviewError):
            extract_preview(malformed)

    def test_preview_dimension_limits_and_bad_size_are_rejected(self):
        too_large = ("[Preview]\r\nSize=0,0,4096,1\r\n[PreviewPack]\r\n1="
                     + PREVIEW_B64 + "\r\n").encode("latin-1")
        with self.assertRaises(PreviewError):
            extract_preview(too_large)
        bad_size = ("[Preview]\r\nSize=0,0,0,2\r\n[PreviewPack]\r\n1="
                    + PREVIEW_B64 + "\r\n").encode("latin-1")
        with self.assertRaises(PreviewError):
            extract_preview(bad_size)


class MapFileTests(unittest.TestCase):
    def test_static_facts_and_scene_shell(self):
        facts = static_map_facts(MAP_BYTES)
        self.assertEqual((facts.name, facts.theater, facts.width, facts.height),
                         ("Preview Map", "NEWURBAN", 3, 2))
        self.assertEqual((facts.min_players, facts.max_players), (1, 2))
        self.assertEqual(facts.sha256, hashlib.sha256(MAP_BYTES).hexdigest())
        scene = static_scene(facts, has_preview=True, map_bytes=MAP_BYTES)
        self.assertEqual(scene.capabilities,
                         frozenset({"preview", "objects", "markers"}))
        self.assertEqual((scene.width, scene.height), (5, 5))
        self.assertEqual([(marker.x, marker.y, marker.kind, marker.label)
                          for marker in scene.markers],
                         [(1, 2, "start", "0"), (2, 3, "start", "1")])
        self.assertEqual([(obj.kind, obj.x, obj.y, obj.type_name)
                          for obj in scene.objects],
                         [("building", 3, 4, "INPURPLAMP")])

    def test_sections_preserve_duplicate_keys_and_decode_gbk(self):
        data = "[Basic]\r\nName=测试地图\r\n[PreviewPack]\r\n1=a\r\n2=b\r\n".encode("gb18030")
        sections = map_sections(data)
        self.assertEqual(sections["basic"][0][1], "测试地图")
        self.assertEqual(sections["previewpack"], [("1", "a"), ("2", "b")])


class LiveAdapterTests(unittest.TestCase):
    def test_snapshot_becomes_a_scene_and_hidden_objects_are_dropped(self):
        snapshot = {
            "frame": 9, "map": {"width": 2, "height": 2},
            "bounds": {"x": 0, "y": 0, "width": 2, "height": 2},
            "cells": [
                {"x": 0, "y": 0, "land_type": 0, "shrouded": False},
                {"x": 1, "y": 0, "land_type": 2, "shrouded": False},
                {"x": 0, "y": 1, "land_type": None, "shrouded": True},
                {"x": 1, "y": 1, "land_type": 1, "shrouded": False},
            ],
            "objects": [
                {"id": 1, "kind": "unit", "visible": True, "is_mine": True,
                 "cells": [[1, 1]]},
                {"id": 2, "kind": "building", "visible": False,
                 "cells": [[0, 0]]},
            ],
        }
        scene = scene_from_snapshot(snapshot, map_sha256="a" * 64)
        self.assertEqual(scene.frame, 9)
        self.assertEqual(len(scene.cells), 4)
        self.assertEqual([cell.land_type for cell in scene.cells],
                         ["clear", "water", None, "road"])
        self.assertEqual(len(scene.objects), 1)
        self.assertEqual(scene.objects[0].cells, ((1, 1),))

    def test_snapshot_rejects_missing_or_outside_dimensions(self):
        with self.assertRaises(ValueError):
            scene_from_snapshot({})
        bad = {"frame": 1, "map": {"width": 1, "height": 1},
               "cells": [{"x": 1, "y": 0, "land_type": 0}]}
        with self.assertRaises(ValueError):
            scene_from_snapshot(bad)


class EnginePortSnapshotTests(unittest.TestCase):
    def test_snapshot_has_same_frame_cells_and_visible_objects(self):
        reader = Reader()
        reader.map = NS(width=4, height=4, cells=[
            NS(shrouded=False, land_type=index % 12) for index in range(16)])
        reader.state.objects = [
            unit(),
            unit(coordinates=NS(x=3 * 256 + 128, y=3 * 256 + 128, z=0)),
        ]
        snapshot = EnginePort(reader).get_map_render_snapshot(
            x=0, y=0, width=2, height=2)
        self.assertEqual(snapshot["frame"], 42)
        self.assertEqual(snapshot["map"], {"width": 4, "height": 4})
        self.assertEqual(len(snapshot["cells"]), 4)
        self.assertEqual([item["kind"] for item in snapshot["objects"]], ["unit"])
        self.assertEqual(snapshot["objects"][0]["cells"], [[1, 1]])

    def test_snapshot_uses_visible_only_and_building_footprint(self):
        reader = Reader()
        reader.map = NS(width=4, height=4, cells=[
            NS(shrouded=False, land_type=0) for _ in range(16)])
        building = unit(object_type=6, pointer_house=200)
        reader.state.objects = [building]
        reader.map.cells[1 * 4 + 1] = NS(shrouded=True, land_type=6)
        reader.map.cells[1 * 4 + 0] = NS(
            shrouded=False, land_type=1,
            objects=[NS(pointer_self=building.pointer_self)])
        snapshot = EnginePort(reader).get_map_render_snapshot()
        self.assertEqual(snapshot["objects"][0]["kind"], "building")
        self.assertEqual(snapshot["objects"][0]["cells"], [[0, 1]])

        reader = Reader()
        reader.map = NS(width=4, height=4, cells=[
            NS(shrouded=False, land_type=0) for _ in range(16)])
        reader.map.cells[1 * 4 + 1] = NS(shrouded=True, land_type=0)
        reader.state.objects = [unit(object_type=6, pointer_house=200)]
        self.assertEqual(EnginePort(reader).get_map_render_snapshot()["objects"], [])


class FakeRenderPort:
    def __init__(self, snapshot):
        self.snapshot = snapshot
        self.calls = []

    def get_map_render_snapshot(self, **arguments):
        self.calls.append(arguments)
        bounds = dict(x=0, y=0, width=self.snapshot["map"]["width"],
                      height=self.snapshot["map"]["height"])
        for key in ("x", "y", "width", "height"):
            if key in arguments and arguments[key] is not None:
                bounds[key] = arguments[key]
        cells = [cell for cell in self.snapshot["cells"]
                 if bounds["x"] <= cell["x"] < bounds["x"] + bounds["width"]
                 and bounds["y"] <= cell["y"] < bounds["y"] + bounds["height"]]
        objects = [obj for obj in self.snapshot["objects"]
                   if any(bounds["x"] <= x < bounds["x"] + bounds["width"]
                          and bounds["y"] <= y < bounds["y"] + bounds["height"]
                          for x, y in obj["cells"])]
        return {**self.snapshot, "bounds": bounds, "cells": cells,
                "objects": objects}


SNAPSHOT = {
    "frame": 12, "map": {"width": 2, "height": 2},
    "cells": [
        {"x": 0, "y": 0, "land_type": 0, "shrouded": False, "visible": True},
        {"x": 1, "y": 0, "land_type": 2, "shrouded": False, "visible": True},
        {"x": 0, "y": 1, "land_type": None, "shrouded": True, "visible": False},
        {"x": 1, "y": 1, "land_type": 1, "shrouded": False, "visible": True},
    ],
    "objects": [
        {"id": 1, "kind": "unit", "type_name": "GI", "owner_house_id": 1,
         "is_mine": True, "visible": True, "cells": [[1, 1]]},
    ],
}


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.workspace = Path(self.temp.name)
        self.sha = hashlib.sha256(MAP_BYTES).hexdigest()

    def _map_source(self, data=None, sha=None, match_id="match-test"):
        data = MAP_BYTES if data is None else data
        sha = hashlib.sha256(data).hexdigest() if sha is None else sha
        return lambda: {"match_id": match_id, "map_sha256": sha,
                        "map_bytes": data}

    def test_static_preview_copies_map_and_writes_png(self):
        result = render_map(None, self.workspace, {"mode": "static"},
                            self._map_source())
        self.assertEqual(result["mode"], "static")
        self.assertEqual(result["source"], "preview")
        self.assertEqual((result["width"], result["height"]), (2, 2))
        self.assertEqual(result["map"]["sha256"], self.sha)
        self.assertEqual(result["map"]["path"], f"inputs/maps/{self.sha}.map")
        image = Image.open(self.workspace / result["path"])
        self.assertEqual((image.size, image.getpixel((0, 0))), ((2, 2), (255, 0, 0)))
        self.assertEqual((self.workspace / result["map"]["path"]).read_bytes(),
                         MAP_BYTES)

    def test_live_render_uses_one_requested_bounds_and_returns_metadata(self):
        port = FakeRenderPort(SNAPSHOT)
        result = render_map(
            port, self.workspace,
            {"mode": "live", "bounds": {"x": 1, "y": 1, "width": 1, "height": 1},
             "cell_size": 8, "name": "corner"},
            self._map_source())
        self.assertEqual(port.calls, [{"x": 1, "y": 1, "width": 1, "height": 1}])
        self.assertEqual(result["frame"], 12)
        self.assertEqual(result["bounds"], {"x": 1, "y": 1, "width": 1, "height": 1})
        self.assertEqual((result["width"], result["height"]), (8, 8))
        self.assertEqual(result["legend"]["unit.self"]["color"], "#00e5ff")
        image = _rgba((self.workspace / result["path"]).read_bytes())
        _assert_rgb(self, image.getpixel((0, 0)), (0, 229, 255))

    def test_custom_items_and_no_default_layers(self):
        result = render_map(
            FakeRenderPort(SNAPSHOT), self.workspace,
            {"mode": "live", "layers": [], "cell_size": 2, "name": "overlay",
             "items": [{"x": 0, "y": 0, "color": "#ff0000"}]},
            self._map_source())
        image = _rgba((self.workspace / result["path"]).read_bytes())
        _assert_rgb(self, image.getpixel((0, 0)), (255, 0, 0))
        self.assertEqual(result["layers"], [])

    def test_static_text_layers_render_verified_structures_and_starts(self):
        result = render_map(
            None, self.workspace,
            {"mode": "static", "layers": ["markers", "buildings"],
             "cell_size": 1, "name": "text"},
            self._map_source())
        self.assertEqual(result["mode"], "static")
        self.assertEqual(result["source"], "text")
        self.assertEqual((result["width"], result["height"]), (5, 5))
        self.assertEqual(result["bounds"],
                         {"x": 0, "y": 0, "width": 5, "height": 5})
        self.assertEqual(result["legend"]["marker"]["color"], "#ffffff")
        self.assertEqual(result["legend"]["building.other"]["color"], "#dc3c3c")
        image = _rgba((self.workspace / result["path"]).read_bytes())
        _assert_rgb(self, image.getpixel((1, 2)), (255, 255, 255))
        _assert_rgb(self, image.getpixel((2, 3)), (255, 255, 255))
        _assert_rgb(self, image.getpixel((3, 4)), (220, 60, 60))

    def test_static_text_bounds_only_render_the_requested_cells(self):
        result = render_map(
            None, self.workspace,
            {"mode": "static", "layers": ["markers"],
             "bounds": {"x": 1, "y": 2, "width": 2, "height": 2},
             "cell_size": 2, "name": "crop"},
            self._map_source())
        self.assertEqual((result["width"], result["height"]), (4, 4))
        image = _rgba((self.workspace / result["path"]).read_bytes())
        _assert_rgb(self, image.getpixel((0, 0)), (255, 255, 255))
        _assert_rgb(self, image.getpixel((0, 2)), (0, 0, 0))

    def test_static_rejects_live_only_options(self):
        for key, value in (("colors", {"water": "#000000"}),
                           ("items", []), ("bounds", [0, 0, 1, 1]),
                           ("cell_size", 4), ("background", "#000000"),
                           ("layers", ["terrain"])):
            with self.subTest(key=key), self.assertRaises(ValueError):
                render_map(None, self.workspace, {"mode": "static", key: value},
                           self._map_source())

    def test_missing_preview_and_source_mismatch_are_unavailable(self):
        no_preview = b"[Basic]\r\nName=No preview\r\n[Map]\r\nSize=0,0,1,1\r\n"
        with self.assertRaises(MapRenderError):
            render_map(None, self.workspace, {"mode": "static"},
                       self._map_source(no_preview))
        with self.assertRaises(MapRenderError):
            render_map(None, self.workspace, {"mode": "static"},
                       self._map_source(MAP_BYTES, sha="0" * 64))
        with self.assertRaises(MapRenderError):
            render_map(None, self.workspace, {"mode": "static"}, None)

    def test_names_and_output_directories_are_restricted(self):
        for name in ("../escape", "a/b", "CON", "name."):
            with self.subTest(name=name), self.assertRaises(ValueError):
                render_map(None, self.workspace, {"mode": "static", "name": name},
                           self._map_source())
        with self.assertRaises(ValueError):
            render_map(None, self.workspace, {"mode": "live", "bounds": [0, 0, 0, 1]},
                       self._map_source())

    def test_output_limit_counts_only_new_files(self):
        match_dir = self.workspace / "visual" / "maps" / "match-test"
        match_dir.mkdir(parents=True)
        for index in range(32):
            (match_dir / f"old-{index}.png").write_bytes(b"x")
        with self.assertRaisesRegex(MapRenderError, "limit"):
            render_map(None, self.workspace, {"mode": "static", "name": "new"},
                       self._map_source())
        (match_dir / "old-0.png").unlink()
        result = render_map(None, self.workspace,
                            {"mode": "static", "name": "new"}, self._map_source())
        self.assertTrue((self.workspace / result["path"]).is_file())

    def test_symlinked_output_directory_is_refused(self):
        if not hasattr(os, "symlink"):
            self.skipTest("symlinks are unavailable")
        outside = Path(self.temp.name) / "outside"
        outside.mkdir()
        try:
            os.symlink(outside, self.workspace / "visual")
        except OSError:
            self.skipTest("symlinks are unavailable")
        with self.assertRaises(MapRenderError):
            render_map(None, self.workspace, {"mode": "static"},
                       self._map_source())


class ApiWiringTests(unittest.TestCase):
    def test_spec_exposes_map_render_without_map_write_gate(self):
        from ra2yr_agent.mcp.game_python_spec import (gate_write, method_table,
                                                      stub_text)
        self.assertIn("map.render", {item["name"] for item in method_table()})
        self.assertIn("def render(self, mode=", stub_text())
        self.assertIn("map: _Map", stub_text())
        self.assertFalse(gate_write("map.render"))

    def test_worker_runs_static_map_render(self):
        from ra2yr_agent.mcp.game_python import GamePythonRunner

        class Port:
            def get_game_info(self):
                return {"stage": 0}

        with tempfile.TemporaryDirectory() as home:
            data = MAP_BYTES
            sha = hashlib.sha256(data).hexdigest()
            runner = GamePythonRunner(
                Port(), Path(home), prepare_layout=False,
                map_source=lambda: {"match_id": "match-test",
                                    "map_sha256": sha, "map_bytes": data})
            result = runner.run(
                code=("import json\n"
                      "print(json.dumps(game.map.render(mode='static')))"),
                file=None, timeout_s=20)
            self.assertEqual(result["status"], "ok", result["exception"])
            payload = json.loads(result["stdout"])
            self.assertEqual(payload["width"], 2)
            self.assertTrue((Path(home) / payload["path"]).is_file())

    def test_server_map_source_checks_prepared_file_sha(self):
        from ra2yr_agent.mcp.server import MCPServer
        from ra2yr_agent.mcp.game_python import GamePythonError

        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            (target / "spawnmap.ini").write_bytes(MAP_BYTES)
            server = MCPServer()
            server._registry = object()
            server._match_info_for = lambda client: {
                "match_id": "match-test",
                "map": {"sha256": hashlib.sha256(MAP_BYTES).hexdigest()},
            }
            server._bound_seat = lambda client: NS(target=target)
            source = server._map_source_for("s1")
            self.assertEqual(source["match_id"], "match-test")
            self.assertEqual(source["map_bytes"], MAP_BYTES)

            (target / "spawnmap.ini").write_bytes(MAP_BYTES + b" tampered")
            with self.assertRaises(GamePythonError):
                server._map_source_for("s1")


if __name__ == "__main__":
    unittest.main()
