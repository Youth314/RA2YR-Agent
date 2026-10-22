"""Readable state checks without a running game or generated protobuf modules."""

from __future__ import annotations

import json
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ra2yr_agent.engine.observations import QueryValidationError
from ra2yr_agent.engine.state import project_current_state, readable_value, type_name
from ra2yr_agent.engine_port import EnginePort, GameStage, Mission, Veterancy
from ra2yr_agent.mcp.server import MCPServer


def house(pointer=100, index=0, current=True, **kwargs):
    values = dict(self=pointer, array_index=index, current_player=current,
                  name="Player", faction="Americans", money=5000,
                  power_output=300, power_drain=100, defeated=False)
    values.update(kwargs)
    return NS(**values)


def unit(**kwargs):
    values = dict(pointer_self=900, pointer_house=100, pointer_technotypeclass=700,
                  object_type=15, on_map=True, in_limbo=False, health=75,
                  coordinates=NS(x=257, y=257, z=12), current_mission=2,
                  HasField=lambda field: field == "coordinates")
    values.update(kwargs)
    return NS(**values)


class Reader:
    def __init__(self):
        self.calls = []
        self.state = NS(stage=2, current_frame=42, houses=[house(), house(200, 1, False, money=987654)],
                        object_types=[NS(pointer_self=700, name="GI", strength=125)],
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
        result = EnginePort(reader).get_current_state()
        self.assertEqual(reader.calls, ["game_state", "map_data"])
        self.assertIs(result["stage"], GameStage.IN_GAME)
        self.assertEqual(result["player"]["money"], 5000)
        self.assertEqual(result["player"]["power"], {"output": 300, "drain": 100})
        row = result["units"][0]
        self.assertEqual(row["type_name"], "GI (Allied Infantry)")
        self.assertIs(row["mission"], Mission.MOVE)
        self.assertEqual(row["health"], {"current": 75, "maximum": 125})
        self.assertEqual(row["position"], {"x": 257, "y": 257, "z": 12, "cell_x": 1, "cell_y": 1})
        self.assertTrue(row["is_owned"])
        self.assertIsNone(row["veterancy"])
        building = result["buildings"][0]
        self.assertEqual(building["owner_house_id"], 1)
        self.assertFalse(building["is_owned"])
        self.assertEqual(building["garrison"], {"current": None, "maximum": None})
        text = json.dumps(readable_value(result))
        self.assertNotIn("987654", text)
        self.assertNotIn("pointer", text)
        self.assertNotIn("900", text)
        self.assertNotIn("faction", text)
        self.assertEqual(Veterancy.ELITE.value, 2)

    def test_visibility_applies_before_each_independent_limit(self):
        reader = Reader()
        reader.map.cells[6].shrouded = True
        reader.state.objects = [
            unit(coordinates=NS(x=513, y=257, z=0)),
            unit(object_type=6, coordinates=NS(x=513, y=257, z=0)),
            unit(in_limbo=True), unit(on_map=False),
            unit(HasField=lambda _: False),
            unit(coordinates=NS(x=2000, y=2000, z=0)),
            unit(object_type=36),
            unit(), unit(), unit(object_type=6), unit(object_type=6),
        ]
        result = EnginePort(reader).get_current_state(limit=1)
        self.assertEqual(len(result["units"]), 1)
        self.assertEqual(len(result["buildings"]), 1)
        self.assertEqual(result["truncated"], {"units": True, "buildings": True})
        reader.state.objects = [unit(), unit(object_type=6)]
        self.assertEqual(EnginePort(reader).get_current_state(limit=1)["truncated"],
                         {"units": False, "buildings": False})

    def test_first_snapshot_type_catalog_fallback_without_caching(self):
        reader = Reader()
        reader.state.object_types = []
        engine = EnginePort(reader)
        row = engine.get_current_state()["units"][0]
        self.assertEqual(reader.calls, ["game_state", "map_data", "initial_game_state"])
        self.assertEqual(row["health"]["maximum"], 125)
        self.assertEqual(row["type_name"], "GI (Allied Infantry)")
        reader.initial.object_types[0].name = "IFV"
        self.assertEqual(engine.get_current_state()["units"][0]["type_name"],
                         "Infantry Fighting Vehicle")

    def test_mismatched_initial_catalog_not_used(self):
        reader = Reader()
        reader.state.object_types = []
        for change in ("houses", "frame"):
            with self.subTest(change=change):
                reader.initial.houses = [house(300, 0)] if change == "houses" else reader.state.houses
                reader.initial.current_frame = 1 if change == "houses" else 99
                row = EnginePort(reader).get_current_state()["units"][0]
                self.assertIsNone(row["type_name"])
                self.assertIsNone(row["health"]["maximum"])

    def test_unknown_values_are_not_zero_or_fabricated(self):
        reader = Reader()
        reader.state.objects = [unit(current_mission=999, pointer_house=777)]
        reader.state.object_types[0].strength = 0
        result = EnginePort(reader).get_current_state()
        row = result["units"][0]
        self.assertIsNone(row["mission"])
        self.assertIsNone(row["owner_house_id"])
        self.assertIsNone(row["is_owned"])
        self.assertIsNone(row["health"]["maximum"])
        self.assertFalse(result["observation"]["atomic"])

    def test_non_game_stages_do_not_read_map_or_expose_stale_state(self):
        for stage in (GameStage.NONE, GameStage.LOADING, GameStage.EXIT_GAME):
            with self.subTest(stage=stage):
                reader = Reader()
                reader.state.stage = stage
                result = EnginePort(reader).get_current_state()
                self.assertEqual(reader.calls, ["game_state"])
                self.assertIsNone(result["player"])
                self.assertEqual(result["units"], [])
                self.assertEqual(result["buildings"], [])

    def test_invalid_and_not_ready_fail_explicitly(self):
        reader = Reader()
        for limit in (0, -1, 1001, True, 1.5, "10"):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                EnginePort(reader).get_current_state(limit=limit)
        self.assertEqual(reader.calls, [])
        for players in ([], [house(), house(200, 1, True)]):
            reader.state.houses = players
            with self.assertRaisesRegex(QueryValidationError, "current player"):
                EnginePort(reader).get_current_state()
        reader.state.houses = [house()]
        reader.map.cells = []
        with self.assertRaisesRegex(QueryValidationError, "map observation"):
            EnginePort(reader).get_current_state()
        reader.state.stage = 99
        with self.assertRaisesRegex(QueryValidationError, "unknown game stage"):
            EnginePort(reader).get_current_state()

    def test_names_are_descriptions_not_id_prefix_heuristics(self):
        self.assertEqual(type_name("Civilian Texan A", 15), "Civilian")
        self.assertEqual(type_name("Civilian Texan A", 6), "Civilian Texan A")
        self.assertEqual(type_name("ZZZ Building", 6), "Civilian Building")
        self.assertEqual(type_name("Allied Construction Vehicle", 1), "Allied Mobile Construction Vehicle")
        self.assertEqual(type_name("Desolater", 15), "Desolator")
        for name in ("Chaos Drone", "Chrono Ivan", "Tech Oil Derrick", "Mod Tank", "CIVAN"):
            self.assertEqual(type_name(name, 1), name)
        self.assertIsNone(type_name(" ", 15))

    def test_mcp_readable_enums_and_errors(self):
        reader = Reader()
        server = MCPServer(EnginePort(reader))
        def call(arguments):
            return server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                  "params": {"name": "get_current_state", "arguments": arguments}})["result"]
        result = call({"limit": 1})
        self.assertFalse(result["isError"])
        content = result["structuredContent"]
        self.assertEqual(content["stage"], {"value": 2, "name": "IN_GAME"})
        self.assertEqual(content["units"][0]["mission"], {"value": 2, "name": "MOVE"})
        self.assertEqual(json.loads(result["content"][0]["text"]), content)
        for arguments in ({"limit": True}, {"limit": 0}, {"owner_id": 0}, []):
            with self.subTest(arguments=arguments):
                self.assertTrue(call(arguments)["isError"])
        reader.state.houses = []
        self.assertTrue(call({})["isError"])


if __name__ == "__main__":
    unittest.main()
