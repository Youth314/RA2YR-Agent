"""Readable state checks without a running game or generated protobuf modules."""

from __future__ import annotations

import json
from itertools import count
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ra2yr_agent.engine.observations import QueryValidationError
from ra2yr_agent.engine.object_pool import UNIT_FIELDS
from ra2yr_agent.engine.state import type_name, type_name_zh
from ra2yr_agent.mcp.presentation import readable_value
from ra2yr_agent.engine.unit_names import UNIT_NAMES_ZH
from ra2yr_agent.engine_port import EnginePort, GameStage, Mission, Veterancy
from ra2yr_agent.mcp.server import MCPServer


def house(pointer=100, index=0, current=True, **kwargs):
    values = dict(self=pointer, array_index=index, current_player=current,
                  name="Player", faction="Americans", money=5000,
                  power_output=300, power_drain=100, defeated=False)
    values.update(kwargs)
    return NS(**values)


_POINTERS = count(900)


def unit(**kwargs):
    values = dict(pointer_self=next(_POINTERS), pointer_house=100, pointer_technotypeclass=700,
                  object_type=15, on_map=True, in_limbo=False, health=75,
                  coordinates=NS(x=257, y=257, z=12), current_mission=2,
                  veterancy=-1, occupants=-1, max_occupants=-1, being_repaired=False,
                  is_primary_factory=False, rally_x=-1, rally_y=-1,
                  passengers=0, max_passengers=0, in_transport=False,
                  HasField=lambda field: field == "coordinates")
    values.update(kwargs)
    return NS(**values)


class Reader:
    def __init__(self):
        self.calls = []
        self.state = NS(stage=2, current_frame=42, houses=[house(), house(200, 1, False, money=987654)],
                        object_types=[NS(pointer_self=700, id="GI", name="GI", strength=125)],
                        objects=[unit()])
        self.map = NS(width=4, height=4, cells=[NS(shrouded=False) for _ in range(16)])
        self.initial = NS(current_frame=1, houses=list(self.state.houses),
                          object_types=list(self.state.object_types))

    def read_value(self, field):
        self.calls.append(field)
        data = {"game_state": self.state, "map_data": self.map, "initial_game_state": self.initial}
        return NS(data=NS(**{field: data[field]}))


class CurrentStateTests(unittest.TestCase):
    def test_readable_units_buildings_and_own_economy(self):
        reader = Reader()
        reader.state.objects += [unit(object_type=6, pointer_house=200)]
        engine = EnginePort(reader)
        result = engine.get_player_state()
        self.assertEqual(reader.calls, ["game_state", "map_data", "object_diff"])
        self.assertIs(result["stage"], GameStage.IN_GAME)
        self.assertEqual(result["player"]["money"], 5000)
        self.assertEqual(result["player"]["power"], {"output": 300, "drain": 100})
        row = engine.query_units(fields=["*"])["units"][0]
        self.assertEqual(row["type_id"], "GI")
        self.assertEqual(row["type_name"], "GI")
        self.assertEqual(row["type_name_zh"], "美国大兵")
        self.assertIs(row["mission"], Mission.MOVE)
        self.assertEqual(row["health"], {"current": 75, "maximum": 125})
        self.assertEqual(row["position"], {"x": 257, "y": 257, "z": 12, "cell_x": 1, "cell_y": 1})
        self.assertTrue(row["is_mine"])
        self.assertIsNone(row["veterancy"])
        building = engine.query_buildings(fields=["*"])["buildings"][0]
        self.assertEqual(building["owner_house_id"], 1)
        self.assertFalse(building["is_mine"])
        self.assertEqual(building["garrison"], {"current": None, "maximum": None})
        text = json.dumps(readable_value(result))
        self.assertNotIn("987654", text)
        self.assertNotIn("pointer", text)
        self.assertNotIn("900", text)
        self.assertNotIn("faction", text)
        self.assertEqual(Veterancy.ELITE.value, 2)

    def test_visibility_applies_without_independent_response_caps(self):
        reader = Reader()
        reader.map.cells[6].shrouded = True
        reader.state.objects = [
            unit(coordinates=NS(x=513, y=257, z=0)),
            unit(object_type=6, coordinates=NS(x=513, y=257, z=0)),
            unit(in_limbo=True), unit(on_map=False),
            unit(HasField=lambda _: False),
            unit(coordinates=NS(x=2000, y=2000, z=0)), unit(object_type=36),
            unit(), unit(), unit(object_type=6), unit(object_type=6),
            unit(pointer_house=200, coordinates=NS(x=513, y=257, z=0)),
            unit(object_type=6, pointer_house=200, coordinates=NS(x=513, y=257, z=0)),
        ]
        engine = EnginePort(reader)
        self.assertEqual(engine.query_units()["returned"], 2)
        self.assertEqual(engine.query_buildings()["returned"], 2)

    def test_building_footprint_visibility_uses_any_cell(self):
        reader = Reader()
        building = unit(object_type=6, pointer_house=200)
        reader.state.objects = [building]
        # Center cell (1, 1) is unexplored; only the left edge (0, 1) is visible.
        reader.map.cells[1 * 4 + 1] = NS(shrouded=True)
        reader.map.cells[1 * 4 + 0] = NS(
            shrouded=False, objects=[NS(pointer_self=building.pointer_self)])
        engine = EnginePort(reader)
        row = engine.query_buildings(fields=["*"])["buildings"][0]
        self.assertTrue(row["visible"])
        self.assertEqual(row["position"]["cell_x"], 1)
        self.assertEqual(row["position"]["cell_y"], 1)
        self.assertEqual(row["observed_frame"], 42)

    def test_footprint_visibility_does_not_reveal_hidden_units(self):
        reader = Reader()
        tracked = unit(pointer_house=200)
        reader.state.objects = [tracked]
        reader.map.cells[1 * 4 + 1] = NS(shrouded=True)
        reader.map.cells[1 * 4 + 0] = NS(
            shrouded=False, objects=[NS(pointer_self=tracked.pointer_self)])
        engine = EnginePort(reader)
        self.assertEqual(engine.query_units()["returned"], 0)

    def test_building_without_a_visible_occupied_cell_stays_hidden(self):
        reader = Reader()
        reader.state.objects = [unit(object_type=6, pointer_house=200)]
        reader.map.cells[1 * 4 + 1].shrouded = True
        engine = EnginePort(reader)
        self.assertEqual(engine.query_buildings()["returned"], 0)

        reader.map.cells[1 * 4 + 1].shrouded = False
        reader.state.current_frame = 43
        self.assertEqual(engine.query_buildings()["returned"], 1)

    def test_visible_map_cell_reveals_building_when_center_is_hidden(self):
        reader = Reader()
        building = unit(object_type=6, pointer_self=900, pointer_house=200)
        reader.state.objects = [building]
        center = 1 * 4 + 1
        left = 1 * 4 + 0
        reader.map.cells[center] = NS(shrouded=True)
        reader.map.cells[left] = NS(
            shrouded=False, objects=[NS(pointer_self=building.pointer_self)])
        engine = EnginePort(reader)
        row = engine.query_buildings(fields=["*"])["buildings"][0]
        self.assertTrue(row["visible"])
        self.assertEqual(row["position"]["cell_x"], 1)
        self.assertEqual(row["position"]["cell_y"], 1)

    def test_visible_map_cell_does_not_reveal_units(self):
        reader = Reader()
        tracked = unit(pointer_self=900, pointer_house=200)
        reader.state.objects = [tracked]
        center = 1 * 4 + 1
        left = 1 * 4 + 0
        reader.map.cells[center] = NS(shrouded=True)
        reader.map.cells[left] = NS(
            shrouded=False, objects=[NS(pointer_self=tracked.pointer_self)])
        engine = EnginePort(reader)
        self.assertEqual(engine.query_units()["returned"], 0)

    def test_enemy_unit_visibility_uses_height_projection(self):
        reader = Reader()
        reader.map = NS(width=16, height=16, cells=[
            NS(shrouded=False, level=0) for _ in range(16 * 16)
        ])
        reader.map.cells[8 * 16 + 8] = NS(shrouded=True, level=12)
        reader.map.cells[2 * 16 + 2] = NS(shrouded=False, level=0)
        reader.state.objects = [unit(
            pointer_house=200,
            coordinates=NS(x=8 * 256 + 128, y=8 * 256 + 128, z=0),
        )]
        engine = EnginePort(reader)
        self.assertEqual(engine.query_units()["returned"], 1)

    def test_own_unit_is_visible_while_its_cell_is_explored(self):
        reader = Reader()
        own = unit(pointer_house=100)
        reader.state.objects = [own]
        reader.map.cells[1 * 4 + 1] = NS(shrouded=False)
        engine = EnginePort(reader)
        rows = engine.query_units(fields=["visible", "is_mine"])["units"]
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["visible"])
        self.assertTrue(rows[0]["is_mine"])

    def test_building_without_visible_cells_is_not_registered(self):
        reader = Reader()
        building = unit(object_type=6, pointer_self=900, pointer_house=200)
        reader.state.objects = [building]
        center = 1 * 4 + 1
        left = 1 * 4 + 0
        reader.map.cells[center] = NS(shrouded=True)
        reader.map.cells[left] = NS(
            shrouded=True, objects=[NS(pointer_self=building.pointer_self)])
        engine = EnginePort(reader)
        self.assertEqual(engine.query_buildings()["returned"], 0)

    def test_first_snapshot_type_catalog_fallback_without_caching(self):
        reader = Reader()
        reader.state.object_types = []
        engine = EnginePort(reader)
        row = engine.query_units()["units"][0]
        self.assertEqual(reader.calls, ["game_state", "map_data", "initial_game_state", "object_diff"])
        self.assertEqual(row["health"]["maximum"], 125)
        self.assertEqual(row["type_name"], "GI")
        reader.initial.object_types[0].name = "IFV"
        reader.state.current_frame += 1
        self.assertEqual(engine.query_units()["units"][0]["type_name"],
                         "IFV")

    def test_mismatched_initial_catalog_not_used(self):
        reader = Reader()
        reader.state.object_types = []
        for change in ("houses", "frame"):
            with self.subTest(change=change):
                reader.initial.houses = [house(300, 0)] if change == "houses" else reader.state.houses
                reader.initial.current_frame = 1 if change == "houses" else 99
                row = EnginePort(reader).query_units()["units"][0]
                self.assertIsNone(row["type_name"])
                self.assertIsNone(row["type_name_zh"])
                self.assertIsNone(row["health"]["maximum"])

    def test_default_view_is_brief_and_asterisk_returns_every_field(self):
        reader = Reader()
        reader.state.objects = [unit(),
                                unit(object_type=6, occupants=2, max_occupants=5,
                                     pointer_house=200)]
        engine = EnginePort(reader)
        self.assertEqual(set(engine.query_units()["units"][0]),
                         {"id", "type_id", "type_name", "type_name_zh", "is_mine",
                          "health", "position"})
        self.assertEqual(set(engine.query_units(fields=["*"])["units"][0]), set(UNIT_FIELDS))
        building = engine.query_buildings()["buildings"][0]
        self.assertEqual(set(building),
                         {"id", "type_id", "type_name", "is_mine", "health",
                          "position", "garrison"})
        self.assertEqual(building["garrison"], {"current": None, "maximum": None})
        self.assertFalse(building["is_mine"])

    def test_primary_factory_flag_is_opt_in(self):
        reader = Reader()
        reader.state.objects = [unit(object_type=6, is_primary_factory=True)]
        engine = EnginePort(reader)
        self.assertNotIn("is_primary_factory", engine.query_buildings()["buildings"][0])
        selected = engine.query_buildings(fields=["is_primary_factory"])["buildings"][0]
        self.assertIs(selected["is_primary_factory"], True)

    def test_transport_occupancy_is_opt_in(self):
        reader = Reader()
        reader.state.objects = [unit(passengers=1, max_passengers=5)]
        engine = EnginePort(reader)
        self.assertNotIn("passengers", engine.query_units()["units"][0])
        row = engine.query_units(fields=["passengers", "inside_transport"])["units"][0]
        self.assertEqual(row["passengers"], {"current": 1, "maximum": 5})
        self.assertIs(row["inside_transport"], False)

    def test_repair_state_is_opt_in_and_absent_from_the_default_row(self):
        reader = Reader()
        reader.state.objects = [unit(object_type=6, being_repaired=True)]
        engine = EnginePort(reader)
        self.assertNotIn("being_repaired", engine.query_buildings()["buildings"][0])
        selected = engine.query_buildings(fields=["being_repaired"])["buildings"][0]
        self.assertEqual(set(selected),
                         {"id", "visible", "observed_frame", "being_repaired"})
        self.assertIs(selected["being_repaired"], True)
        self.assertIn("being_repaired", engine.query_buildings(fields=["*"])["buildings"][0])

    def test_enemy_internal_state_is_not_exposed(self):
        reader = Reader()
        reader.state.objects = [
            unit(current_mission=2, veterancy=2, passengers=2, max_passengers=5),
            unit(pointer_self=901, pointer_house=200, current_mission=2, veterancy=2,
                 passengers=2, max_passengers=5),
            unit(object_type=6, occupants=2, max_occupants=5,
                 being_repaired=True, is_primary_factory=True),
            unit(pointer_self=902, pointer_house=200, object_type=6,
                 occupants=2, max_occupants=5, being_repaired=True,
                 is_primary_factory=True),
        ]
        engine = EnginePort(reader)
        self.port = engine
        rows = engine.query_units(fields=["*"])["units"]
        own = next(row for row in rows if row["is_mine"])
        enemy = next(row for row in rows if row["is_mine"] is False)
        self.assertIs(own["mission"], Mission.MOVE)
        self.assertIsNotNone(own["veterancy"])
        self.assertEqual(own["passengers"]["current"], 2)
        self.assertIsNone(enemy["mission"])
        self.assertIsNone(enemy["veterancy"])
        self.assertEqual(enemy["passengers"], {"current": None, "maximum": None})
        self.assertIsNotNone(enemy["health"]["current"])
        buildings = engine.query_buildings(fields=["*"])["buildings"]
        own_b = next(row for row in buildings if row["is_mine"])
        enemy_b = next(row for row in buildings if row["is_mine"] is False)
        self.assertEqual(own_b["garrison"]["current"], 2)
        self.assertIs(own_b["being_repaired"], True)
        self.assertIs(own_b["is_primary_factory"], True)
        self.assertEqual(enemy_b["garrison"], {"current": None, "maximum": None})
        self.assertIsNone(enemy_b["being_repaired"])
        self.assertIsNone(enemy_b["is_primary_factory"])

    def test_rally_point_is_opt_in_and_player_scoped(self):
        reader = Reader()
        reader.state.objects = [
            unit(object_type=6, rally_x=2, rally_y=3),
            unit(pointer_house=200, object_type=6, rally_x=4, rally_y=5),
            unit(object_type=6),
        ]
        engine = EnginePort(reader)
        self.assertNotIn("rally_point", engine.query_buildings()["buildings"][0])
        rows = engine.query_buildings(fields=["*"])["buildings"]
        own_rows = [row for row in rows if row["is_mine"]]
        enemy = next(row for row in rows if row["is_mine"] is False)
        points = [row["rally_point"] for row in own_rows]
        self.assertIn({"x": 2, "y": 3}, points)
        self.assertIn(None, points)
        self.assertIsNone(enemy["rally_point"])
        selected = engine.query_buildings(fields=["rally_point"])["buildings"][0]
        self.assertEqual(set(selected),
                         {"id", "visible", "observed_frame", "rally_point"})

    def test_rally_point_is_null_when_bindings_lack_the_field(self):
        reader = Reader()
        building = unit(object_type=6)
        del building.rally_x
        del building.rally_y
        reader.state.objects = [building]
        row = EnginePort(reader).query_buildings(fields=["rally_point"])["buildings"][0]
        self.assertIsNone(row["rally_point"])

    def test_veterancy_rank_comes_from_the_engine_value(self):
        for raw, expected in ((0, Veterancy.RECRUIT), (1, Veterancy.VETERAN),
                              (2, Veterancy.ELITE), (-1, None), (9, None)):
            with self.subTest(raw=raw):
                reader = Reader()
                reader.state.objects = [unit(veterancy=raw)]
                row = EnginePort(reader).query_units(fields=["veterancy"])["units"][0]
                self.assertIs(row["veterancy"], expected)

    def test_unknown_values_are_not_zero_or_fabricated(self):
        reader = Reader()
        reader.state.objects = [unit(current_mission=999, pointer_house=777)]
        reader.state.object_types[0].strength = 0
        result = EnginePort(reader).query_units(fields=["*"])
        row = result["units"][0]
        self.assertIsNone(row["mission"])
        self.assertIsNone(row["owner_house_id"])
        self.assertIsNone(row["is_mine"])
        self.assertIsNone(row["health"]["maximum"])

    def test_non_game_stages_do_not_read_map_or_expose_stale_state(self):
        for stage in (GameStage.NONE, GameStage.LOADING, GameStage.EXIT_GAME):
            with self.subTest(stage=stage):
                reader = Reader()
                reader.state.stage = stage
                engine = EnginePort(reader)
                self.assertIsNone(engine.get_player_state()["player"])
                self.assertEqual(engine.query_units(visible=None)["units"], [])
                self.assertEqual(engine.query_buildings(visible=None)["buildings"], [])
                self.assertEqual(reader.calls, ["game_state"] * 3)

    def test_not_ready_fails_explicitly(self):
        reader = Reader()
        for players in ([], [house(), house(200, 1, True)]):
            reader.state.houses = players
            with self.assertRaisesRegex(QueryValidationError, "current player"):
                EnginePort(reader).refresh_state()
        reader.state.houses = [house()]
        reader.map.cells = []
        with self.assertRaisesRegex(QueryValidationError, "map observation"):
            EnginePort(reader).refresh_state()
        reader.state.stage = 99
        with self.assertRaisesRegex(QueryValidationError, "unknown game stage"):
            EnginePort(reader).refresh_state()

    def test_names_are_descriptions_not_id_prefix_heuristics(self):
        self.assertEqual(type_name("Civilian Texan A", 15), "Civilian")
        self.assertEqual(type_name("Civilian Texan A", 6), "Civilian Texan A")
        self.assertEqual(type_name("ZZZ Building", 6), "Civilian Building")
        self.assertEqual(type_name("Allied Construction Vehicle", 1), "Allied Construction Vehicle")
        self.assertEqual(type_name("Desolater", 15), "Desolater")
        for name in ("Chaos Drone", "Chrono Ivan", "Tech Oil Derrick", "Mod Tank", "CIVAN"):
            self.assertEqual(type_name(name, 1), name)
        self.assertIsNone(type_name(" ", 15))

    def test_confirmed_unit_names_preserve_english_and_add_chinese(self):
        self.assertEqual(len(UNIT_NAMES_ZH), 73)
        self.assertEqual(UNIT_NAMES_ZH["IFV"], "多功能步兵战车")
        self.assertEqual(UNIT_NAMES_ZH["Shock Trooper"], "磁爆步兵")
        self.assertEqual(UNIT_NAMES_ZH["Desolater"], "辐射工兵")
        self.assertEqual(UNIT_NAMES_ZH["Attack Dog (Yuri version)"], "尤里军犬")
        self.assertEqual(UNIT_NAMES_ZH["Armored Transport"], UNIT_NAMES_ZH["Hover Transport Yuri"])
        reader = Reader()
        for english, chinese in UNIT_NAMES_ZH.items():
            with self.subTest(name=english):
                reader.state.object_types[0].name = english
                row = EnginePort(reader).query_units()["units"][0]
                self.assertEqual(row["type_name"], english)
                self.assertEqual(row["type_name_zh"], chinese)
        for category in (1, 2, 15):
            self.assertEqual(type_name_zh("IFV", category), "多功能步兵战车")
        self.assertEqual(type_name_zh("Civilian", 15), "平民")
        self.assertEqual(type_name_zh("Civilian Building", 6), "民用建筑")
        for name, category in (("GI", 6), ("Civilian", 1), ("E1", 15),
                               ("FV", 1), ("Mod Tank", 1), (None, 15)):
            with self.subTest(name=name, category=category):
                self.assertIsNone(type_name_zh(name, category))
        reader.state.object_types[0].name = "Mod Tank"
        row = EnginePort(reader).query_units()["units"][0]
        self.assertEqual(row["type_name"], "Mod Tank")
        self.assertIsNone(row["type_name_zh"])

    def test_mcp_readable_enums_and_errors(self):
        reader = Reader()
        server = MCPServer(EnginePort(reader))

        def call(name, arguments):
            return server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                  "params": {"name": name, "arguments": arguments}})["result"]

        result = call("get_player_state", {})
        self.assertFalse(result["isError"])
        self.assertEqual(result["structuredContent"]["stage"], {"value": 2, "name": "IN_GAME"})
        result = call("query_units", {"fields": ["*"]})
        content = result["structuredContent"]
        self.assertEqual(content["units"][0]["mission"], {"value": 2, "name": "MOVE"})
        self.assertEqual(content["units"][0]["type_name"], "GI")
        self.assertEqual(content["units"][0]["type_name_zh"], "美国大兵")
        self.assertEqual(json.loads(result["content"][0]["text"]), content)
        for name, arguments in (("refresh_state", {"force": 1}),
                                ("get_game_info", {"limit": 1}),
                                ("get_player_state", {"owner_id": 0}),
                                ("query_units", []), ("get_current_state", {})):
            with self.subTest(name=name, arguments=arguments):
                self.assertTrue(call(name, arguments)["isError"])
        reader.state.houses = []
        self.assertTrue(call("get_player_state", {})["isError"])


if __name__ == "__main__":
    unittest.main()
