"""Object identity and last-seen query contracts without a running game."""

from __future__ import annotations

import inspect
import json
from types import SimpleNamespace as NS
import unittest

from test_current_state import Reader, house, unit
from ra2yr_agent.engine.observations import QueryValidationError
from ra2yr_agent.engine.object_pool import ObjectPool
from ra2yr_agent.engine_port import EnginePort
from ra2yr_agent.mcp.server import MCPServer


class ObjectPoolTests(unittest.TestCase):
    def make_engine(self, objects=None):
        reader = Reader()
        if objects is not None:
            reader.state.objects = objects
        return reader, EnginePort(reader)

    def test_exact_query_signature_and_response(self):
        self.assertEqual(list(inspect.signature(EnginePort.query_units).parameters),
                         ["self", "id", "type_name", "owner", "visible", "fields"])
        reader, engine = self.make_engine()
        result = engine.query_units()
        self.assertEqual(set(result), {"frame", "current_player_house_id", "units", "returned"})
        self.assertEqual(result["returned"], 1)
        self.assertEqual(result["frame"], 42)
        self.assertEqual(result["current_player_house_id"], 0)
        self.assertEqual(reader.calls, ["game_state", "map_data", "object_diff"])
        row = result["units"][0]
        self.assertEqual(set(row), {"id", "type_id", "type_name", "type_name_zh",
                                    "is_mine", "health", "position"})
        full = engine.query_units(fields=["*"])["units"][0]
        self.assertIsNotNone(full["id"])
        self.assertEqual(full["type_id"], "GI")
        self.assertTrue(full["visible"])
        self.assertEqual(full["observed_frame"], 42)
        self.assertNotIn("pointer", json.dumps(result, default=str))

    def test_zero_health_objects_are_not_reported(self):
        reader, engine = self.make_engine([unit(health=0)])
        self.assertEqual(engine.query_units()["returned"], 0)

    def test_unit_only_fields_are_rejected_for_buildings(self):
        reader, engine = self.make_engine([unit(object_type=6)])
        for field in ("weapon", "type_name_zh", "mission", "veterancy"):
            with self.subTest(field=field), self.assertRaises(QueryValidationError):
                engine.query_buildings(fields=[field])

    def test_pool_and_queries_are_unbounded_by_former_response_cap(self):
        objects = [unit(pointer_self=900 + i) for i in range(1001)]
        objects += [unit(pointer_self=3000 + i, object_type=6) for i in range(1001)]
        reader, engine = self.make_engine(objects)
        result = engine.query_units()
        buildings = engine.query_buildings()
        self.assertEqual(result["returned"], 1001)
        self.assertEqual(buildings["returned"], 1001)
        unit_ids = {row["id"] for row in result["units"]}
        building_ids = {row["id"] for row in buildings["buildings"]}
        self.assertEqual(len(unit_ids | building_ids), 2002)
        with self.assertRaisesRegex(ValueError, "query_buildings"):
            engine.query_units(id=next(iter(building_ids)))
        with self.assertRaisesRegex(ValueError, "query_units"):
            engine.query_buildings(id=next(iter(unit_ids)))
        self.assertEqual(reader.calls.count("map_data"), 1)

    def test_queries_refresh_new_frames_automatically(self):
        reader, engine = self.make_engine()
        first = engine.query_units()["units"][0]
        reader.state.current_frame = 43
        reader.state.objects[0].health = 10
        result = engine.query_units(id=first["id"], fields=["*"])
        self.assertEqual(result["frame"], 43)
        self.assertEqual(result["units"][0]["health"]["current"], 10)
        self.assertEqual(result["units"][0]["id"], first["id"])
        self.assertEqual(result["units"][0]["observed_frame"], 43)
        self.assertEqual(reader.calls, ["game_state", "map_data", "object_diff"] * 2)

    def test_never_seen_hidden_objects_are_not_revealed(self):
        reader, engine = self.make_engine([
            unit(pointer_self=900, pointer_house=200),
            unit(pointer_self=901, pointer_house=200, coordinates=NS(x=513, y=257, z=0)),
        ])
        reader.map.cells[6].shrouded = True
        self.assertEqual(engine.query_units(visible=None)["returned"], 1)
        self.assertEqual(engine.query_units(visible=False)["units"], [])
        reader.map.cells[6].shrouded = False
        reader.state.current_frame = 43
        engine.query_units()
        self.assertEqual(engine.query_units()["returned"], 2)

    def test_partial_footprint_keeps_identity_and_history(self):
        reader, engine = self.make_engine([
            unit(object_type=6, pointer_house=200),
        ])
        center = 1 * 4 + 1
        left = 1 * 4 + 0
        first = engine.query_buildings(fields=["*"])["buildings"][0]
        self.assertTrue(first["visible"])

        reader.state.current_frame = 43
        address = reader.state.objects[0].pointer_self
        reader.map.cells[center] = NS(shrouded=True)
        reader.map.cells[left] = NS(shrouded=False, objects=[NS(pointer_self=address)])
        row = engine.query_buildings(fields=["*"])["buildings"][0]
        self.assertEqual(row["id"], first["id"])
        self.assertTrue(row["visible"])
        self.assertEqual(row["observed_frame"], 43)
        self.assertIsNotNone(engine._pool.resolve_address(first["id"]))

        reader.state.current_frame = 44
        reader.map.cells[left] = NS(shrouded=True)
        self.assertEqual(engine.query_buildings()["returned"], 0)
        hidden = engine.query_buildings(visible=False, fields=["*"])["buildings"][0]
        self.assertEqual(hidden["id"], first["id"])
        self.assertEqual(hidden["observed_frame"], 43)
        with self.assertRaisesRegex(QueryValidationError, "not currently observed"):
            engine._pool.resolve_address(first["id"])

    def test_occluded_cell_drops_the_object_into_history(self):
        reader, engine = self.make_engine([unit(pointer_house=200)])
        original = engine.query_units(fields=["*"])["units"][0]
        reader.map.cells[5].shrouded = True
        reader.state.current_frame = 43
        self.assertEqual(engine.query_units()["units"], [])
        hidden = engine.query_units(visible=False, fields=["*"])["units"][0]
        self.assertEqual(hidden["id"], original["id"])
        self.assertEqual(hidden["observed_frame"], 42)

    def test_hidden_attributes_are_frozen_and_reappearance_retains_identity(self):
        reader, engine = self.make_engine()
        original = engine.query_units(fields=["*"])["units"][0]
        reader.map.cells[5].shrouded = True
        reader.state.current_frame = 43
        obj = reader.state.objects[0]
        obj.health = 1
        obj.pointer_house = 200
        obj.current_mission = 999
        obj.coordinates.z = 99
        self.assertEqual(engine.query_units()["units"], [])
        self.assertEqual(engine.query_units()["units"], [])
        hidden = engine.query_units(visible=False, fields=["*"])["units"][0]
        self.assertEqual(hidden, {**original, "visible": False})
        self.assertEqual(engine.query_units(owner="self", visible=None)["returned"], 1)
        self.assertEqual(engine.query_units(owner=1, visible=None)["returned"], 0)
        reader.map.cells[5].shrouded = False
        reader.state.current_frame = 44
        row = engine.query_units(fields=["*"])["units"][0]
        self.assertEqual(row["id"], original["id"])
        self.assertEqual(row["health"]["current"], 1)
        self.assertEqual(row["observed_frame"], 44)
        self.assertTrue(row["visible"])

    def test_missing_raw_object_does_not_disclose_destruction(self):
        reader, engine = self.make_engine()
        original = engine.query_units(fields=["*"])["units"][0]
        reader.state.objects = []
        reader.state.current_frame = 43
        engine.query_units()
        self.assertEqual(engine.query_units()["units"], [])
        hidden = engine.query_units(visible=False, fields=["*"])["units"][0]
        self.assertEqual(hidden, {**original, "visible": False})
        self.assertNotIn("alive", hidden)
        self.assertNotIn("dead", hidden)
        reader.state.objects = [unit(pointer_self=901)]
        reader.state.current_frame += 1
        new_id = engine.query_units()["units"][0]["id"]
        self.assertNotEqual(new_id, original["id"])

    def test_selection_and_projection_use_public_top_level_fields(self):
        reader, engine = self.make_engine([unit(pointer_self=900), unit(pointer_self=901, pointer_house=200)])
        engine.query_units()
        self.assertEqual(engine.query_units(owner=None)["returned"], 2)
        self.assertEqual(engine.query_units(owner="self")["returned"], 1)
        self.assertEqual(engine.query_units(owner=0)["returned"], 1)
        self.assertEqual(engine.query_units(owner=1)["returned"], 1)
        self.assertEqual(engine.query_units(owner=99)["returned"], 0)
        self.assertEqual(engine.query_units(type_name="GI")["returned"], 2)
        self.assertEqual(engine.query_units(type_name="gi")["returned"], 2)
        self.assertEqual(engine.query_units(type_name="美国大兵")["returned"], 2)
        self.assertEqual(engine.query_units(type_name="IFV")["returned"], 0)
        identity = engine.query_units(fields=[])["units"][0]
        self.assertEqual(set(identity), {"id", "visible", "observed_frame"})
        selected = engine.query_units(id=identity["id"], fields=["health", "type_name_zh"])
        self.assertEqual(selected["returned"], 1)
        self.assertEqual(set(selected["units"][0]),
                         {"id", "visible", "observed_frame", "health", "type_name_zh"})
        self.assertEqual(selected["units"][0]["type_name_zh"], "美国大兵")
        self.assertEqual(reader.calls.count("map_data"), 1)
        self.assertGreater(reader.calls.count("game_state"), 1)

    def test_type_filter_accepts_rules_id_display_name_and_translation(self):
        reader, engine = self.make_engine([unit(pointer_self=900)])
        reader.state.object_types[0].id = "ENGINEER"
        reader.state.object_types[0].name = "Engineer"
        for key in ("ENGINEER", "engineer", "Engineer", "工程师"):
            with self.subTest(key=key):
                self.assertEqual(engine.query_units(type_name=key)["returned"], 1)
        self.assertEqual(engine.query_units(type_name="GI")["returned"], 0)

    def test_owner_zero_accepts_a_decimal_string(self):
        reader, engine = self.make_engine([unit(pointer_self=900, object_type=6,
                                                pointer_house=100)])
        self.assertEqual(engine.query_buildings(owner=0)["returned"], 1)
        self.assertEqual(engine.query_buildings(owner="0")["returned"], 1)

    def test_invalid_queries_fail_explicitly(self):
        reader, engine = self.make_engine()
        invalid = [
            {"owner": True}, {"owner": -1}, {"owner": 1.5}, {"owner": "enemy"},
            {"visible": 0}, {"visible": 1}, {"visible": "true"},
            {"id": True}, {"id": -1}, {"id": 1.5},
            {"type_name": 5}, {"fields": "health"}, {"fields": ["pointer_self"]},
            {"fields": ["health.current"]}, {"fields": ["position.x"]},
            {"fields": ["owner_id"]}, {"fields": ["alive"]}, {"fields": [None]},
        ]
        for kwargs in invalid:
            with self.subTest(kwargs=kwargs), self.assertRaises(QueryValidationError):
                engine.query_units(**kwargs)
        self.assertEqual(reader.calls, [])
        for kwargs in ({"limit": 1}, {"owner_id": 0}, {"filters": []}):
            with self.subTest(kwargs=kwargs), self.assertRaises(TypeError):
                engine.query_units(**kwargs)

    def test_returned_nested_objects_are_deep_copies(self):
        _, engine = self.make_engine()
        state = engine.query_units(fields=["*"])
        original = engine.query_units(fields=["*"])["units"][0]
        state["units"][0]["health"]["current"] = -10
        state["units"][0]["position"]["x"] = -10
        result = engine.query_units(fields=["*"])
        self.assertEqual(result["units"][0], original)
        result["units"][0]["health"]["current"] = -20
        result["units"][0]["position"]["x"] = -20
        result["units"].clear()
        self.assertEqual(engine.query_units(fields=["*"])["units"], [original])

    def test_reset_conditions_drop_old_rows_but_never_recycle_ids(self):
        for reset in ("stage", "rewind", "houses"):
            with self.subTest(reset=reset):
                reader, engine = self.make_engine()
                old_id = engine.query_units()["units"][0]["id"]
                if reset == "stage":
                    reader.state.stage = 1
                    engine.query_units()
                    self.assertEqual(engine.query_units(visible=None)["units"], [])
                    reader.state.stage = 2
                elif reset == "rewind":
                    reader.state.current_frame = 1
                else:
                    reader.state.houses = [house(300), house(200, 1, False)]
                    reader.state.objects[0].pointer_house = 300
                new_id = engine.query_units()["units"][0]["id"]
                self.assertNotEqual(new_id, old_id)
                self.assertEqual(engine.query_units(id=old_id, visible=None)["units"], [])

    def test_snapshot_failure_invalidates_query_ready_and_next_query_retries(self):
        reader, engine = self.make_engine()
        engine.query_units()
        original_read = reader.read_value
        failed = False

        def read_value(field):
            nonlocal failed
            if field == "map_data" and not failed:
                failed = True
                raise RuntimeError("snapshot unavailable")
            return original_read(field)

        reader.read_value = read_value
        reader.state.current_frame = 43
        with self.assertRaisesRegex(RuntimeError, "snapshot unavailable"):
            engine.query_units()
        self.assertEqual(engine.query_units()["frame"], 43)
        self.assertEqual(reader.calls.count("game_state"), 3)
        self.assertEqual(reader.calls.count("map_data"), 2)

    def test_engine_pool_exhaustion_retry_preserves_existing_identity(self):
        reader, engine = self.make_engine([unit(pointer_self=900), unit(pointer_self=901)])
        engine._pool = ObjectPool(capacity=2)
        original = engine.query_units()
        reader.state.current_frame = 43
        reader.state.objects[0].health = 1
        reader.state.objects.append(unit(pointer_self=902))
        with self.assertRaisesRegex(QueryValidationError, "capacity"):
            engine.query_units()
        self.assertEqual(engine._pool.query_units(), original)
        reader.state.objects.pop()
        retried = engine.query_units()
        self.assertEqual(retried["frame"], 43)
        self.assertEqual([row["id"] for row in retried["units"]],
                         [row["id"] for row in original["units"]])
        self.assertEqual(retried["units"][0]["health"]["current"], 1)

    def test_pool_generation_changes_on_reset(self):
        from ra2yr_agent.engine.object_pool import ObjectPool
        pool = ObjectPool()
        first = pool.generation
        pool.reset()
        self.assertGreater(pool.generation, first)

    def test_persistent_raw_address_keeps_id_even_if_attributes_change(self):
        reader, engine = self.make_engine()
        original_id = engine.query_units()["units"][0]["id"]
        reader.state.current_frame = 43
        address = reader.state.objects[0].pointer_self
        reader.state.objects = [unit(pointer_self=address, pointer_house=200, health=100)]
        row = engine.query_units(fields=["*"])["units"][0]
        self.assertEqual(row["id"], original_id)
        self.assertEqual(row["owner_house_id"], 1)
        self.assertEqual(row["health"]["current"], 100)

    def test_same_address_with_a_new_unique_id_gets_a_new_public_id(self):
        reader, engine = self.make_engine()
        original_id = engine.query_units()["units"][0]["id"]
        reader.state.current_frame = 43
        reader.state.objects[0].unique_id = 999
        row = engine.query_units()["units"][0]
        self.assertNotEqual(row["id"], original_id)

    def test_mcp_refreshes_once_per_query_and_serializes_readable_enums(self):
        reader, engine = self.make_engine()
        server = MCPServer(engine_port=engine)
        for frame in (42, 43):
            reader.state.current_frame = frame
            response = server.handle({
                "jsonrpc": "2.0", "id": frame, "method": "tools/call",
                "params": {"name": "query_units", "arguments": {"fields": ["*"]}},
            })
            self.assertFalse(response["result"]["isError"])
            data = json.loads(response["result"]["content"][0]["text"])
            self.assertEqual(data["frame"], frame)
            self.assertEqual(data["returned"], 1)
            self.assertEqual(data["units"][0]["mission"], {"value": 2, "name": "MOVE"})
            self.assertEqual(response["result"]["structuredContent"], data)
        self.assertEqual(reader.calls, ["game_state", "map_data", "object_diff"] * 2)


class ObjectDiffPoolTests(unittest.TestCase):
    @staticmethod
    def row(unique_id, health=75):
        return {"unique_id": unique_id, "type_id": "GI", "type_name": "GI",
                "type_name_zh": "美国大兵", "owner_house_id": 0, "is_mine": True,
                "mission": 2, "veterancy": None,
                "health": {"current": health, "maximum": 125},
                "position": {"x": 257, "y": 257, "z": 0, "cell_x": 1, "cell_y": 1}}

    def test_full_diff_allocates_and_reconciles_ids(self):
        pool = ObjectPool(capacity=4)
        pool.apply_diff([("units", self.row(11)), ("units", self.row(22))],
                        [], full=True, frame=1, player_id=0)
        ids = {uid: pool._slots[slot]["data"]["id"]
               for uid, slot in pool._by_unique.items()}
        self.assertEqual(set(ids), {11, 22})
        pool.apply_diff([("units", self.row(11)), ("units", self.row(33))],
                        [], full=True, frame=2, player_id=0)
        rows = {uid: pool._slots[slot]["data"]["id"]
                for uid, slot in pool._by_unique.items()}
        self.assertEqual(rows[11], ids[11])
        self.assertNotIn(33, ids)
        self.assertNotEqual(rows[33], ids[11])

    def test_updated_preserves_id_and_removed_then_added_changes_it(self):
        pool = ObjectPool(capacity=4)
        pool.apply_diff([("units", self.row(11))], [], full=True,
                        frame=1, player_id=0)
        old = pool.query_units()["units"][0]["id"]
        pool.apply_diff([("units", self.row(11, health=50))], [], full=False,
                        frame=2, player_id=0)
        updated = pool.query_units()["units"][0]
        self.assertEqual(updated["id"], old)
        self.assertEqual(updated["health"]["current"], 50)
        pool.apply_diff([], [11], full=False, frame=3, player_id=0)
        self.assertEqual(pool.query_units()["units"], [])
        pool.apply_diff([("units", self.row(11))], [], full=False,
                        frame=4, player_id=0)
        self.assertNotEqual(pool.query_units()["units"][0]["id"], old)

class FixedPoolStorageTests(unittest.TestCase):
    @staticmethod
    def row(health=75):
        return {"type_id": "GI", "type_name": "GI", "type_name_zh": "美国大兵",
                "owner_house_id": 0, "is_mine": True, "mission": 2, "veterancy": None,
                "health": {"current": health, "maximum": 125},
                "position": {"x": 257, "y": 257, "z": 0, "cell_x": 1, "cell_y": 1}}

    def test_default_capacity_and_fixed_dictionary_slots(self):
        pool = ObjectPool()
        self.assertEqual(pool.capacity, 65536)
        self.assertEqual(len(pool._slots), 65536)
        pool.update({900}, [(900, "units", self.row())], frame=42, player_id=0)
        self.assertIsInstance(pool._slots[0], dict)
        self.assertTrue(pool._slots[0]["alive"])
        self.assertEqual(len(pool._slots), 65536)
        self.assertEqual(pool._by_address[900], 0)

    def test_retirement_preserves_history_until_lowest_free_slot_is_reused(self):
        pool = ObjectPool(capacity=3)
        pool.update({900, 901, 902},
                    [(p, "units", self.row()) for p in (900, 901, 902)],
                    frame=42, player_id=0)
        ids = [row["id"] for row in pool.query_units()["units"]]
        pool.update({901}, [], frame=43, player_id=0)
        self.assertFalse(pool._slots[0]["alive"])
        self.assertFalse(pool._slots[2]["alive"])
        self.assertTrue(pool._slots[1]["alive"])
        self.assertEqual(pool.query_units(visible=False)["returned"], 3)
        pool.update({901, 903}, [(903, "units", self.row())], frame=44, player_id=0)
        self.assertEqual(pool._by_address[903], 0)
        self.assertEqual(len(pool._slots), 3)
        self.assertEqual(pool.query_units(id=ids[0], visible=None)["units"], [])
        self.assertEqual(pool.query_units(id=ids[2], visible=False)["returned"], 1)
        new_id = pool.query_units()["units"][0]["id"]
        self.assertNotIn(new_id, ids)

    def test_capacity_failure_is_atomic_even_with_retirements(self):
        from copy import deepcopy

        pool = ObjectPool(capacity=2)
        pool.update({900, 901}, [(900, "units", self.row()), (901, "units", self.row())],
                    frame=42, player_id=0)
        before = deepcopy(pool.__dict__)
        with self.assertRaisesRegex(QueryValidationError, "capacity"):
            pool.update({900, 902, 903},
                        [(900, "units", self.row(1)), (902, "units", self.row()),
                         (903, "units", self.row())], frame=43, player_id=1)
        self.assertEqual(pool.__dict__, before)
        pool.update({902, 903}, [(902, "units", self.row()), (903, "units", self.row())],
                    frame=44, player_id=0)
        self.assertEqual(pool.query_units(visible=None)["returned"], 2)
        self.assertTrue(all(row["id"] >= 2 for row in pool.query_units()["units"]))

    def test_pool_copies_input_and_reset_keeps_id_sequence(self):
        pool = ObjectPool(capacity=1)
        row = self.row()
        pool.update({900}, [(900, "units", row)], frame=42, player_id=0)
        old_id = pool.query_units()["units"][0]["id"]
        row["health"]["current"] = -1
        self.assertEqual(pool.query_units()["units"][0]["health"]["current"], 75)
        pool.reset()
        self.assertEqual(pool.query_units(visible=None)["units"], [])
        pool.update({900}, [(900, "units", self.row())], frame=43, player_id=0)
        self.assertNotEqual(pool.query_units()["units"][0]["id"], old_id)


if __name__ == "__main__":
    unittest.main()
