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
from ra2yr_agent.map_render.document import MapParseError, parse_map_document
from ra2yr_agent.map_render.ini import parse_ini
from ra2yr_agent.map_render.live import scene_from_snapshot
from ra2yr_agent.map_render.lzo import LzoError, decompress
from ra2yr_agent.map_render.mapfile import (map_sections, map_text,
                                            static_map_facts, static_scene)
from ra2yr_agent.map_render.model import (MapCell, MapMarker, MapObject,
                                          MapScene)
from ra2yr_agent.map_render.paint import (PaintItem, PaintPlan, View)
from ra2yr_agent.map_render.packed import (PackedError,
                                           decode_format80_lcw)
from ra2yr_agent.map_render.preview import PreviewError, extract_preview
from ra2yr_agent.map_render.raster import RasterError
from ra2yr_agent.map_render.renderer import render_plan, render_scene
from ra2yr_agent.map_render.rules import (cell_fields_for_rules, parse_rules,
                                         rule_plan)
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


def _lcw_chunk(raw: bytes) -> bytes:
    """Small test encoder for Format80/LCW raw runs and RLE fills."""
    out = bytearray()
    index = 0
    length = len(raw)
    while index < length:
        run = 1
        while (index + run < length and raw[index + run] == raw[index]
               and run < 0xFFFF):
            run += 1
        if run >= 4:
            out.extend((0xFE, run & 0xFF, run >> 8, raw[index]))
            index += run
            continue
        start = index
        index += 1
        while index < length and index - start < 0x3F:
            run = 1
            while (index + run < length and raw[index + run] == raw[index]
                   and run < 4):
                run += 1
            if run != 4:
                break
            index += 1
        out.append(0x80 | (index - start))
        out.extend(raw[start:index])
    out.append(0x80)
    return bytes(out)


def _format80_lcw(raw: bytes) -> bytes:
    chunks = []
    for start in range(0, len(raw), 8192):
        block = raw[start:start + 8192]
        encoded = _lcw_chunk(block)
        chunks.append(struct.pack("<HH", len(encoded), len(block)) + encoded)
    return b"".join(chunks)


def _format5_lzo(raw: bytes) -> bytes:
    """One chunk with an LZO literal run; fixtures stay under 239 bytes."""
    if len(raw) > 238:
        raise ValueError("test fixture is too large for a literal LZO chunk")
    block = bytes((17 + len(raw),)) + raw + b"\x11\x00\x00"
    return struct.pack("<HH", len(block), len(raw)) + block


def _packed_and_split(encoded: bytes) -> str:
    text = base64.b64encode(encoded).decode("ascii")
    middle = len(text) // 2
    return f"2={text[middle:]}\r\n1={text[:middle]}\r\n"


def _full_map_text() -> str:
    tiles = (
        struct.pack("<hhI3B", 0, 1, 0x12345678, 2, 3, 4)
        + struct.pack("<hhI3B", 1, 1, 1, 0, 4, 5)
        + b"\x00\x00\x00\x00"
    )
    overlay_types = bytearray([0xFF]) * (512 * 512)
    overlay_types[3 + 512] = 112
    overlay_data = bytearray(512 * 512)
    overlay_data[3 + 512] = 7
    return (
        "[Header]\r\nNumberStartingPoints=2\r\n"
        "[Basic]\r\nName=Full Map\r\nNewINIFormat=4\r\nMinPlayer=1\r\nMaxPlayer=2\r\n"
        "[Map]\r\nSize=0,0,2,2\r\nTheater=TEMPERATE\r\n"
        "[IsoMapPack5]\r\n" + _packed_and_split(_format5_lzo(tiles)) +
        "[OverlayPack]\r\n1=" + base64.b64encode(
            _format80_lcw(bytes(overlay_types))).decode("ascii") + "\r\n"
        "[OverlayDataPack]\r\n1=" + base64.b64encode(
            _format80_lcw(bytes(overlay_data))).decode("ascii") + "\r\n"
        "[Structures]\r\n0=Neutral,CABHUT,128,1,2,0,None,1,0,1,0,0,None,None,None,1,0\r\n"
        "[Units]\r\n0=Americans,TRUCKB,200,2,3,0,Guard,None,100,-1,0,-1,0,0\r\n"
        "[Infantry]\r\n0=Americans,GI,150,3,3,2,Guard,64,None,100,-1,0,0,0\r\n"
        "[Aircraft]\r\n0=Americans,ORCA,90,0,0,0,Guard,None,0,-1,0,0\r\n"
        "[Terrain]\r\n3001=TREE01\r\n"
        "[Waypoints]\r\n0=2001\r\n1=3002\r\n"
        "[Houses]\r\n0=Neutral\r\n1=Americans\r\n"
    )


FULL_MAP_TEXT = _full_map_text()
FULL_MAP_BYTES = FULL_MAP_TEXT.encode("latin-1")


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



class PackedMapTests(unittest.TestCase):
    def test_format80_literal_copy_and_backreference(self):
        payload = bytes.fromhex("824142c1000080")
        data = struct.pack("<HH", len(payload), 6) + payload
        self.assertEqual(decode_format80_lcw(data), b"ABABAB")
        relative = bytes.fromhex("83414243000380")
        data = struct.pack("<HH", len(relative), 6) + relative
        self.assertEqual(decode_format80_lcw(data), b"ABCABC")

    def test_format80_output_limit_is_enforced(self):
        payload = bytes.fromhex("fe0a004180")
        data = struct.pack("<HH", len(payload), 5) + payload
        with self.assertRaises(PackedError):
            decode_format80_lcw(data)


class MapDocumentTests(unittest.TestCase):
    def test_full_map_parses_tiles_overlay_objects_and_waypoints(self):
        document = parse_map_document(FULL_MAP_BYTES)
        self.assertEqual((document.name, document.theater),
                         ("Full Map", "TEMPERATE"))
        self.assertEqual((document.width, document.height), (2, 2))
        self.assertEqual((document.grid_width, document.grid_height), (4, 4))
        self.assertEqual(document.new_ini_format, 4)
        self.assertEqual(len(document.tiles), 2)
        first = document.tiles[0]
        self.assertEqual((first.x, first.y), (0, 1))
        self.assertEqual(first.tile_index, 0x12345678)
        self.assertEqual((first.tile_index_low, first.tile_index_high),
                         (0x5678, 0x1234))
        self.assertEqual((first.tile_sub_index, first.level, first.ice_growth),
                         (2, 3, 4))
        self.assertIsNone(document.overlay_type_at(0, 0))
        self.assertEqual(document.overlay_type_at(3, 1), 112)
        self.assertEqual(document.overlay_data_at(3, 1), 7)
        self.assertEqual(len(document.structures), 1)
        self.assertEqual((document.structures[0].type_name,
                          document.structures[0].fields["health"]),
                         ("CABHUT", 128))
        self.assertEqual((document.units[0].type_name,
                          document.units[0].fields["mission"]),
                         ("TRUCKB", "Guard"))
        self.assertEqual((document.infantry[0].type_name,
                          document.infantry[0].fields["sub_cell"]),
                         ("GI", 2))
        self.assertEqual(document.aircraft[0].type_name, "ORCA")
        self.assertEqual((document.terrain[0].type_name,
                          document.terrain[0].x, document.terrain[0].y),
                         ("TREE01", 1, 3))
        self.assertEqual(dict(document.waypoints), {0: (1, 2), 1: (2, 3)})
        self.assertEqual(document.starting_point_count, 2)
        self.assertEqual(dict(document.houses), {0: "Neutral", 1: "Americans"})

    def test_static_scene_contains_raw_cells_and_preplaced_objects(self):
        facts = static_map_facts(FULL_MAP_BYTES)
        scene = static_scene(facts, map_bytes=FULL_MAP_BYTES)
        self.assertEqual(scene.capabilities,
                         frozenset({"cells", "objects", "markers"}))
        cells = {(cell.x, cell.y): cell for cell in scene.cells}
        self.assertEqual(set(cells), {(0, 1), (1, 1), (3, 1)})
        self.assertEqual(cells[(0, 1)].fields["tile_index"], 0x12345678)
        self.assertEqual(cells[(0, 1)].fields["level"], 3)
        self.assertNotIn("overlay_type_index", cells[(0, 1)].fields)
        self.assertEqual(cells[(3, 1)].fields["overlay_type_index"], 112)
        self.assertEqual(cells[(3, 1)].fields["overlay_data"], 7)
        self.assertEqual([(obj.kind, obj.type_name, obj.x, obj.y)
                          for obj in scene.objects],
                         [("building", "CABHUT", 1, 2),
                          ("unit", "TRUCKB", 2, 3),
                          ("unit", "GI", 3, 3),
                          ("unit", "ORCA", 0, 0),
                          ("terrain", "TREE01", 1, 3)])
        starts = [marker for marker in scene.markers if marker.kind == "start"]
        self.assertEqual([(marker.x, marker.y, marker.label) for marker in starts],
                         [(1, 2, "0"), (2, 3, "1")])

    def test_newiniformat_five_uses_two_byte_overlay_types(self):
        overlay_types = bytearray([0xFF]) * (512 * 512 * 2)
        offset = (2 + 512 * 1) * 2
        overlay_types[offset:offset + 2] = (112).to_bytes(2, "little")
        text = (
            "[Basic]\r\nName=Overlay 5\r\nNewINIFormat=5\r\n"
            "[Map]\r\nSize=0,0,2,2\r\n"
            "[OverlayPack]\r\n1=" + base64.b64encode(
                _format80_lcw(bytes(overlay_types))).decode("ascii") + "\r\n"
        )
        document = parse_map_document(text.encode("latin-1"))
        self.assertEqual(document.overlay_type_width, 2)
        self.assertEqual(document.overlay_type_at(2, 1), 112)
        self.assertIsNone(document.overlay_type_at(0, 0))
        self.assertIsNone(document.overlay_data_at(2, 1))

    def test_ini_document_preserves_order_duplicates_and_unknown_sections(self):
        document = parse_ini(b"[Custom]\r\nKey=1\r\nKey=2\r\n"
                             b"[Basic]\r\nName=x\r\n", encoding="latin-1")
        self.assertEqual([section.name for section in document.sections],
                         ["Custom", "Basic"])
        self.assertEqual([(entry.key, entry.value, entry.line)
                          for entry in document.sections[0].entries],
                         [("Key", "1", 2), ("Key", "2", 3)])
        self.assertEqual(document.encoding, "latin-1")
        self.assertEqual(document.section_map()["custom"],
                         [("key", "1"), ("key", "2")])

    def test_invalid_packed_sections_raise_map_parse_error(self):
        bad_iso = (b"[Map]\r\nSize=0,0,2,2\r\n[IsoMapPack5]\r\n1=AAAA\r\n")
        with self.assertRaises(MapParseError):
            parse_map_document(bad_iso)
        bad_overlay = (b"[Map]\r\nSize=0,0,2,2\r\n[OverlayPack]\r\n1=AAAA\r\n")
        with self.assertRaises(MapParseError):
            parse_map_document(bad_overlay)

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


    def test_adapter_keeps_fields_center_and_full_footprint(self):
        snapshot = {
            "frame": 3, "map": {"width": 2, "height": 2},
            "cells": [{"x": 0, "y": 0, "land_type": 0, "shrouded": False,
                       "visible": True, "height": 3, "overlay_type_index": 112}],
            "objects": [{
                "id": 7, "kind": "building", "type_name": "CABHUT",
                "owner_house_id": 1, "is_mine": False, "visible": True,
                "center": [0, 0], "cells": [[0, 0]],
                "full_cells": [[0, 0], [1, 0]],
                "fields": {"health": {"current": 50, "maximum": 100}},
            }],
        }
        scene = scene_from_snapshot(snapshot)
        cell = scene.cells[0]
        self.assertEqual(cell.fields["height"], 3)
        self.assertEqual(cell.fields["overlay_type_index"], 112)
        obj = scene.objects[0]
        self.assertEqual(obj.center, (0, 0))
        self.assertEqual(obj.full_cells, ((0, 0), (1, 0)))
        self.assertEqual(obj.fields["health"]["current"], 50)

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


    def test_snapshot_projects_requested_cell_fields_and_object_fields(self):
        reader = Reader()
        reader.map = NS(width=4, height=4, cells=[
            NS(shrouded=False, land_type=0, height=index, level=2,
               passability=True, overlay_type_index=5, overlay_data=7)
            for index in range(16)])
        reader.state.objects = [unit()]
        snapshot = EnginePort(reader).get_map_render_snapshot(
            x=0, y=0, width=2, height=2,
            cell_fields=["height", "passability", "overlay_type_index"])
        cell = snapshot["cells"][0]
        self.assertEqual(cell["height"], 0)
        self.assertTrue(cell["passability"])
        self.assertEqual(cell["overlay_type_index"], 5)
        self.assertIn("land_type", cell)
        self.assertIn("visible", cell)
        self.assertNotIn("radiation_level", cell)
        obj = snapshot["objects"][0]
        self.assertEqual(obj["center"], [1, 1])
        self.assertEqual(obj["full_cells"], [[1, 1]])
        self.assertEqual(obj["fields"]["health"]["current"], 75)
        with self.assertRaises(ValueError):
            EnginePort(reader).get_map_render_snapshot(cell_fields=["not_a_field"])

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



class RuleTests(unittest.TestCase):
    def setUp(self):
        self.scene = MapScene(
            width=4, height=2,
            cells=(
                MapCell(0, 0, "clear", fields={"height": 2, "overlay_type_index": None}),
                MapCell(1, 0, "water", fields={"height": 5, "overlay_type_index": 112}),
                MapCell(2, 0, "clear", fields={"height": 5, "overlay_type_index": None}),
                MapCell(0, 1, "clear", fields={"height": 1, "overlay_type_index": None}),
                MapCell(1, 1, "clear", fields={"height": 7, "overlay_type_index": 113}),
            ),
            objects=(
                MapObject(1, "building", 0, 0,
                          cells=((0, 0), (1, 0), (0, 1)), type_name="CABHUT",
                          center=(0, 0),
                          full_cells=((0, 0), (1, 0), (0, 1), (1, 1)),
                          fields={"section": "structures", "owner": "Neutral",
                                  "health": 128}),
                MapObject(2, "unit", 2, 0, cells=((2, 0),), type_name="GI",
                          is_mine=True, center=(2, 0),
                          full_cells=((2, 0),),
                          fields={"section": "infantry", "owner": "Americans",
                                  "health": 50}),
                MapObject(3, "terrain", 1, 1, cells=((1, 1),), type_name="TREE01",
                          center=(1, 1), full_cells=((1, 1),),
                          fields={"section": "terrain"}),
            ),
            markers=(MapMarker(1, 1, "start", "0"),),
        )

    def _matched_cells(self, where):
        rules = parse_rules([{
            "source": "cells", "where": where, "color": "#ff0000",
            "layer": 7, "name": "matched",
        }])
        plan = rule_plan(self.scene, rules)
        return {(item.x + offset, item.y)
                for item in plan.items for offset in range(item.width)}

    def test_cell_conditions_and_boolean_groups(self):
        cases = [
            ({"height": 5}, {(1, 0), (2, 0)}),
            ({"height": {"ne": 5}}, {(0, 0), (0, 1), (1, 1)}),
            ({"height": {"lte": 2}}, {(0, 0), (0, 1)}),
            ({"height": {"gt": 2, "lte": 5}}, {(1, 0), (2, 0)}),
            ({"overlay_type_index": {"in": [112, 113]}}, {(1, 0), (1, 1)}),
            ({"overlay_type_index": None}, {(0, 0), (2, 0), (0, 1)}),
            ({"not_a_field": {"exists": False}},
             {(0, 0), (1, 0), (2, 0), (0, 1), (1, 1)}),
            ({"$all": [{"height": {"gte": 5}},
                       {"overlay_type_index": None}]}, {(2, 0)}),
            ({"$any": [{"height": 1},
                       {"overlay_type_index": 112}]}, {(1, 0), (0, 1)}),
            ({"$not": {"height": {"gte": 5}}}, {(0, 0), (0, 1)}),
        ]
        for where, expected in cases:
            with self.subTest(where=where):
                self.assertEqual(self._matched_cells(where), expected)

    def test_object_sources_filters_and_footprint_modes(self):
        def plan_for(where, *, source="buildings", footprint="visible"):
            rules = parse_rules([{
                "source": source, "where": where, "color": "#00ff00",
                "layer": 3, "name": "objects", "footprint": footprint,
            }])
            return rule_plan(self.scene, rules)

        visible = plan_for({"owner": "Neutral", "health": {"lt": 200}})
        self.assertEqual([(item.x, item.y, item.width, item.layer)
                          for item in visible.items],
                         [(0, 0, 2, 3), (0, 1, 1, 3)])
        center = plan_for({"owner": "Neutral"}, footprint="center")
        self.assertEqual([(item.x, item.y, item.width) for item in center.items],
                         [(0, 0, 1)])
        full = plan_for({"owner": "Neutral"}, footprint="all")
        self.assertEqual([(item.x, item.y, item.width) for item in full.items],
                         [(0, 0, 2), (0, 1, 2)])
        units = plan_for({"type_name": {"startswith": "G"}}, source="units")
        self.assertEqual([(item.x, item.y) for item in units.items], [(2, 0)])
        infantry = plan_for({"section": {"contains": "infan"}}, source="objects")
        self.assertEqual([(item.x, item.y) for item in infantry.items], [(2, 0)])
        terrain = plan_for({}, source="terrain")
        self.assertEqual([(item.x, item.y) for item in terrain.items], [(1, 1)])

    def test_markers_legend_and_missing_field_rules(self):
        marker_rule = parse_rules([{
            "source": "markers", "where": {"label": "0"},
            "color": "#123456", "layer": 4, "name": "start",
        }])
        plan = rule_plan(self.scene, marker_rule)
        self.assertEqual([(item.x, item.y, item.layer) for item in plan.items],
                         [(1, 1, 4)])
        self.assertEqual(plan.legend,
                         {"start": {"color": "#123456", "layer": 4}})
        no_match = parse_rules([{
            "source": "cells", "where": {"height": 99},
            "color": "#ffffff", "name": "none",
        }])
        self.assertEqual(rule_plan(self.scene, no_match).legend, {})

    def test_cell_field_projection_and_invalid_rules(self):
        rules = parse_rules([{
            "source": "cells",
            "where": {"height": {"gt": 2},
                      "$any": [{"overlay_type_index": 112},
                               {"land_type": 0}]},
            "color": "#ffffff", "name": "cell",
        }])
        self.assertEqual(set(cell_fields_for_rules(rules)),
                         {"height", "overlay_type_index", "land_type"})
        invalid = [
            {"source": "unknown", "color": "#fff"},
            {"source": "cells"},
            {"source": "cells", "color": "not-a-color"},
            {"source": "cells", "color": "#fff", "unknown": 1},
            {"source": "cells", "color": "#fff", "footprint": "center"},
            {"source": "cells", "color": "#fff", "where": {"$any": "no"}},
            {"source": "cells", "color": "#fff", "where": {"height": {"in": 1}}},
            {"source": "cells", "color": "#fff", "where": {"$not": {}}},
            {"source": "cells", "color": "#fff", "layer": True},
            {"source": "cells", "color": "#fff", "name": "same"},
            {"source": "cells", "color": "#fff", "name": "same"},
        ]
        for item in invalid:
            with self.subTest(item=item), self.assertRaises(ValueError):
                parse_rules([item])
        with self.assertRaises(ValueError):
            parse_rules([
                {"source": "cells", "color": "#fff", "name": "same"},
                {"source": "cells", "color": "#fff", "name": "same"},
            ])
        self.assertEqual(parse_rules([]), ())


RULE_SNAPSHOT = {
    "frame": 20, "map": {"width": 2, "height": 2},
    "cells": [
        {"x": 0, "y": 0, "land_type": 0, "shrouded": False,
         "visible": True, "height": 5},
        {"x": 1, "y": 0, "land_type": 0, "shrouded": False,
         "visible": True, "height": 1, "overlay_type_index": 112},
        {"x": 0, "y": 1, "land_type": 0, "shrouded": False,
         "visible": True, "height": 4},
        {"x": 1, "y": 1, "land_type": 0, "shrouded": True,
         "visible": False, "height": None},
    ],
    "objects": [{
        "id": 1, "kind": "building", "type_name": "CABHUT",
        "owner_house_id": 1, "is_mine": False, "visible": True,
        "center": [0, 0], "cells": [[0, 0]], "full_cells": [[0, 0]],
        "fields": {"health": {"current": 50, "maximum": 100}},
    }],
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

    def test_static_full_map_rules_filter_cells_and_preplaced_objects(self):
        result = render_map(
            None, self.workspace,
            {"mode": "static", "layers": [], "cell_size": 4, "name": "rules",
             "rules": [
                 {"source": "cells", "where": {"overlay_type_index": 112},
                  "color": "#ffff00", "layer": 0, "name": "overlay"},
                 {"source": "cells", "where": {"tile_index_high": 0x1234},
                  "color": "#ff0000", "layer": 1, "name": "tile"},
                 {"source": "buildings", "where": {"health": {"lt": 200}},
                  "color": "#00ff00", "layer": 2, "name": "hurt-building"},
                 {"source": "units", "where": {"section": "infantry"},
                  "color": "#0000ff", "layer": 3, "name": "infantry"},
                 {"source": "terrain", "color": "#ffffff", "layer": 4,
                  "name": "trees"},
             ]},
            self._map_source(FULL_MAP_BYTES))
        self.assertEqual(result["source"], "text")
        self.assertEqual(result["layers"], [])
        self.assertEqual((result["width"], result["height"]), (16, 16))
        self.assertEqual(set(result["legend"]),
                         {"overlay", "tile", "hurt-building", "infantry", "trees"})
        image = _rgba((self.workspace / result["path"]).read_bytes())
        _assert_rgb(self, image.getpixel((0, 4)), (255, 0, 0))
        _assert_rgb(self, image.getpixel((12, 4)), (255, 255, 0))
        _assert_rgb(self, image.getpixel((4, 8)), (0, 255, 0))
        _assert_rgb(self, image.getpixel((12, 12)), (0, 0, 255))
        _assert_rgb(self, image.getpixel((4, 12)), (255, 255, 255))

    def test_static_rules_without_layers_use_text_mode(self):
        result = render_map(
            None, self.workspace,
            {"mode": "static", "cell_size": 2, "name": "auto-rules",
             "rules": [{"source": "buildings", "where": {"owner": "Neutral"},
                        "color": "#00ff00", "name": "neutral"}]},
            self._map_source(FULL_MAP_BYTES))
        self.assertEqual(result["source"], "text")
        self.assertEqual(result["layers"], [])
        self.assertIn("neutral", result["legend"])

    def test_static_units_layer_uses_preplaced_units(self):
        result = render_map(
            None, self.workspace,
            {"mode": "static", "layers": ["units"], "cell_size": 4,
             "name": "units"},
            self._map_source(FULL_MAP_BYTES))
        self.assertIn("unit.other", result["legend"])
        image = _rgba((self.workspace / result["path"]).read_bytes())
        self.assertEqual(image.size, (16, 16))
        self.assertNotEqual(image.getpixel((12, 12)), (0, 0, 0, 255))

    def test_live_rules_projection_and_layer_order(self):
        port = FakeRenderPort(RULE_SNAPSHOT)
        result = render_map(
            port, self.workspace,
            {"mode": "live", "layers": [], "cell_size": 4, "name": "live-rules",
             "rules": [
                 {"source": "cells", "where": {"height": {"gte": 4}},
                  "color": "#ff0000", "layer": 8, "name": "high"},
                 {"source": "buildings",
                  "where": {"health.current": {"lt": 100}},
                  "color": "#00ff00", "layer": 9, "name": "hurt"},
             ]},
            self._map_source())
        self.assertEqual(port.calls[0]["cell_fields"], ("height",))
        self.assertEqual(result["layers"], [])
        self.assertEqual(result["legend"]["high"]["layer"], 8)
        self.assertEqual(result["legend"]["hurt"]["layer"], 9)
        image = _rgba((self.workspace / result["path"]).read_bytes())
        _assert_rgb(self, image.getpixel((0, 0)), (0, 255, 0))
        _assert_rgb(self, image.getpixel((0, 4)), (255, 0, 0))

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
        with self.assertRaises(ValueError):
            render_map(None, self.workspace,
                       {"mode": "static", "layers": ["preview"],
                        "rules": [{"source": "cells", "color": "#ffffff"}]},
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
        self.assertIn("rules=None", stub_text())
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

    def test_worker_passes_static_rules(self):
        from ra2yr_agent.mcp.game_python import GamePythonRunner

        class Port:
            def get_game_info(self):
                return {"stage": 0}

        with tempfile.TemporaryDirectory() as home:
            data = FULL_MAP_BYTES
            sha = hashlib.sha256(data).hexdigest()
            runner = GamePythonRunner(
                Port(), Path(home), prepare_layout=False,
                map_source=lambda: {"match_id": "match-test",
                                    "map_sha256": sha, "map_bytes": data})
            result = runner.run(
                code=("import json\n"
                      "print(json.dumps(game.map.render(mode='static', layers=[], "
                      "cell_size=2, rules=[{'source':'cells', "
                      "'where':{'tile_index':0x12345678}, "
                      "'color':'#ff0000','name':'tile'}])))"),
                file=None, timeout_s=20)
            self.assertEqual(result["status"], "ok", result["exception"])
            payload = json.loads(result["stdout"])
            self.assertEqual(payload["legend"]["tile"]["layer"], 10)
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
