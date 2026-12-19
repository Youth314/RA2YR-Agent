"""Split observation API contracts, using deterministic raw snapshots."""

from __future__ import annotations

import inspect
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from test_current_state import Reader, unit
from ra2yr_agent.engine.observations import QueryValidationError
from ra2yr_agent.engine_port import EnginePort, GameStage
from ra2yr_agent.engine_port import api


class SplitStateTests(unittest.TestCase):
    def test_a_successful_read_clears_a_stale_frame_probe_error(self):
        engine = EnginePort(Reader())
        engine._frame_probe_error = "frame probe failed: old"
        engine.refresh_state(force=True)
        self.assertIsNone(engine._frame_probe_error)

    def test_a_successful_read_advances_the_frame_clock(self):
        reader = Reader()
        engine = EnginePort(reader)
        engine._frame = 1
        reader.state.current_frame = 77
        engine.refresh_state(force=True)
        self.assertEqual(engine.frame, 77)

    def test_public_surface_and_signatures(self):
        public = {name for name, value in inspect.getmembers(EnginePort)
                  if not name.startswith("_") and callable(value)}
        self.assertEqual(public, {"refresh_state", "get_game_info", "get_player_state",
                                  "query_units", "query_buildings", "get_map_cells",
                                  "get_map_render_snapshot", "building_footprint", "list_buildable",
                                  "get_production_state", "production_status", "produce", "place_query", "place_building",
                                  "control_production", "order_units_to_cell",
                                  "order_units_to_target", "order_units",
                                  "sell_buildings", "redeploy_building", "set_building_repair", "set_primary_factory",
                                  "set_rally_point", "unload_building", "launch_superweapon", "launch_chronosphere",
                                  "place_beacon", "remove_beacon", "set_beacon_text",
                          "set_group", "group_unit_ids", "query_groups", "clear_group",
                                  "notify_agent", "set_notice_sink", "subscribe_events",
                                  "start_events", "close",
                                  "attach_game", "current_frame", "wait_frames", "frames",
                                  "ui_select", "ui_click_cell", "ui_click_object", "ui_set_mode",
                                  "ui_sequence", "ui_command", "ui_commands", "ui_right_click",
                                  "ui_sidebar_tab", "ui_sidebar_cameo", "ui_sidebar_cameos",
                                  "ui_place_building", "ui_superweapon", "ui_beacon_place",
                                  "ui_beacon_select", "ui_beacon_delete", "ui_path_loop",
                                  "ui_area_guard"})
        signature = inspect.signature(EnginePort.refresh_state)
        self.assertEqual(list(signature.parameters), ["self", "force"])
        self.assertEqual(signature.parameters["force"].kind, inspect.Parameter.KEYWORD_ONLY)
        self.assertIs(signature.parameters["force"].default, False)
        for name in ("get_game_info", "get_player_state"):
            self.assertEqual(list(inspect.signature(getattr(EnginePort, name)).parameters), ["self"])
        for name in ("query_units", "query_buildings"):
            parameters = inspect.signature(getattr(EnginePort, name)).parameters
            self.assertEqual(list(parameters), ["self", "id", "type_name", "owner", "visible", "fields"])
            self.assertTrue(all(p.kind is inspect.Parameter.KEYWORD_ONLY
                                for key, p in parameters.items() if key != "self"))
        parameters = inspect.signature(EnginePort.place_beacon).parameters
        self.assertEqual(list(parameters), ["self", "cell_x", "cell_y"])
        for name in ("remove_beacon", "set_beacon_text"):
            parameters = inspect.signature(getattr(EnginePort, name)).parameters
            self.assertEqual(list(parameters),
                             ["self", "slot", "cell_x", "cell_y"]
                             if name == "remove_beacon"
                             else ["self", "text", "slot", "cell_x", "cell_y"])
            self.assertTrue(all(p.kind is inspect.Parameter.KEYWORD_ONLY
                                for key, p in parameters.items() if key != "self"))
            for optional in ("slot", "cell_x", "cell_y"):
                self.assertIsNone(parameters[optional].default)

    def test_same_frame_reads_raw_snapshot_but_skips_projection_and_pool_update(self):
        reader = Reader()
        engine = EnginePort(reader)
        with patch.object(api, "project_state", wraps=api.project_state) as project, \
                patch.object(engine._pool, "update", wraps=engine._pool.update) as update:
            self.assertEqual(engine.refresh_state(),
                             {"stage": GameStage.IN_GAME, "frame": 42, "refreshed": True})
            original = engine.query_units()["units"][0]
            reader.state.objects[0].health = 1
            reader.state.houses[0].money = 7
            self.assertFalse(engine.refresh_state()["refreshed"])
            self.assertEqual(engine.query_units()["units"][0], original)
            self.assertEqual(engine.get_player_state()["player"]["money"], 7)
            self.assertEqual(engine.get_game_info()["frame"], 42)
            self.assertEqual(engine.query_buildings()["returned"], 0)
            self.assertEqual(reader.calls.count("game_state"), 7)
            self.assertEqual(reader.calls.count("map_data"), 3)
            self.assertEqual(project.call_count, 3)
            self.assertEqual(update.call_count, 3)
            self.assertTrue(engine.refresh_state(force=True)["refreshed"])
            self.assertEqual(engine.query_units()["units"][0]["health"]["current"], 1)
            self.assertEqual(engine.get_player_state()["player"]["money"], 7)
            self.assertEqual(project.call_count, 5)
            self.assertEqual(update.call_count, 5)
            reader.state.current_frame += 1
            self.assertEqual(engine.get_game_info()["frame"], 43)

    def test_catalog_fallback_is_not_repeated_for_same_frame(self):
        reader = Reader()
        reader.state.object_types = []
        engine = EnginePort(reader)
        engine.get_game_info()
        engine.get_player_state()
        engine.query_units()
        engine.query_buildings()
        self.assertEqual(reader.calls.count("game_state"), 4)
        self.assertEqual(reader.calls.count("map_data"), 2)
        self.assertEqual(reader.calls.count("initial_game_state"), 2)
        engine.refresh_state(force=True)
        self.assertEqual(reader.calls.count("initial_game_state"), 3)

    def test_failed_forced_refresh_retries_same_frame(self):
        reader = Reader()
        engine = EnginePort(reader)
        old = engine.query_units()["units"][0]
        reader.state.objects[0].health = 3
        read = reader.read_value

        def fail_map(field):
            if field == "map_data":
                raise RuntimeError("map unavailable")
            return read(field)

        with patch.object(reader, "read_value", side_effect=fail_map):
            with self.assertRaisesRegex(RuntimeError, "map unavailable"):
                engine.refresh_state(force=True)
        result = engine.query_units()["units"][0]
        self.assertEqual(result["id"], old["id"])
        self.assertEqual(result["health"]["current"], 3)
        self.assertEqual(reader.calls.count("game_state"), 3)
        self.assertEqual(reader.calls.count("map_data"), 2)

    def test_failed_boundary_refresh_does_not_restore_previous_match_ids(self):
        for boundary in ("rewind", "house_pointer", "house_id", "current_player"):
            with self.subTest(boundary=boundary):
                reader = Reader()
                reader.state.objects.append(unit(object_type=6))
                engine = EnginePort(reader)
                old_unit_id = engine.query_units()["units"][0]["id"]
                old_building_id = engine.query_buildings()["buildings"][0]["id"]
                if boundary == "rewind":
                    reader.state.current_frame = 1
                elif boundary == "house_pointer":
                    reader.state.houses[0].self = 300
                elif boundary == "house_id":
                    reader.state.houses[0].array_index = 2
                else:
                    reader.state.houses[0].current_player = False
                    reader.state.houses[1].current_player = True
                read = reader.read_value

                def fail_map(field):
                    if field == "map_data":
                        raise RuntimeError("boundary map unavailable")
                    return read(field)

                with patch.object(reader, "read_value", side_effect=fail_map):
                    with self.assertRaisesRegex(RuntimeError, "boundary map unavailable"):
                        engine.refresh_state()
                # Restore the roster; a rewind catches up past the last good frame.
                reader.state.current_frame = 43 if boundary == "rewind" else 42
                reader.state.houses[0].self = 100
                reader.state.houses[0].array_index = 0
                reader.state.houses[0].current_player = True
                reader.state.houses[1].current_player = False
                result = engine.query_units()
                self.assertEqual(result["frame"], reader.state.current_frame)
                self.assertNotIn(result["units"][0]["id"], {old_unit_id, old_building_id})
                building = engine.query_buildings()["buildings"][0]
                self.assertNotIn(building["id"], {old_unit_id, old_building_id})
                self.assertEqual(engine.query_units(id=old_unit_id, visible=None)["returned"], 0)
                self.assertEqual(engine.query_buildings(id=old_building_id, visible=None)["returned"], 0)

    def test_raw_probe_failure_invalidates_same_frame_cache(self):
        reader = Reader()
        engine = EnginePort(reader)
        engine.refresh_state()
        reader.state.objects[0].health = 4
        with patch.object(reader, "read_value", side_effect=RuntimeError("probe unavailable")):
            with self.assertRaisesRegex(RuntimeError, "probe unavailable"):
                engine.get_game_info()
        self.assertEqual(engine.query_units()["units"][0]["health"]["current"], 4)
        self.assertEqual(reader.calls.count("map_data"), 2)

    def test_observed_exit_clears_both_kinds_and_player_metadata(self):
        reader = Reader()
        reader.state.objects.append(unit(object_type=6))
        engine = EnginePort(reader)
        unit_id = engine.query_units()["units"][0]["id"]
        building_id = engine.query_buildings()["buildings"][0]["id"]
        reader.state.stage = GameStage.EXIT_GAME
        self.assertIsNone(engine.get_player_state()["player"])
        self.assertEqual(engine.query_units(visible=None)["returned"], 0)
        self.assertEqual(engine.query_buildings(visible=None)["returned"], 0)
        self.assertIs(engine.get_game_info()["stage"], GameStage.EXIT_GAME)
        self.assertEqual(reader.calls.count("map_data"), 1)
        reader.state.stage = GameStage.IN_GAME
        self.assertNotIn(engine.query_units()["units"][0]["id"], {unit_id, building_id})
        self.assertNotIn(engine.query_buildings()["buildings"][0]["id"], {unit_id, building_id})

    def test_superweapons_follow_current_grants_without_history(self):
        reader = Reader()
        power = SimpleNamespace(
            type=10, id="ForceShieldSpecial", granted=True, charged=False,
            on_hold=False, charge_remaining_frames=4500, recharge_frames=4500)
        reader.state.houses[0].superweapons = [power]
        engine = EnginePort(reader)
        initial = engine.get_game_info()
        self.assertEqual(initial["players"][0]["superweapons"],
                         [{"type": 10, "id": "ForceShieldSpecial", "charged": False,
                           "on_hold": False, "charge_remaining_frames": 4500,
                           "recharge_frames": 4500}])
        self.assertEqual(initial["players"][1]["superweapons"], [])

        power.granted = False
        reader.state.current_frame += 1
        self.assertEqual(engine.get_game_info()["players"][0]["superweapons"], [])
        self.assertEqual(len(initial["players"][0]["superweapons"]), 1)

        reader.state.houses[0].superweapons = [
            SimpleNamespace(type=3, id="ChronoSphereSpecial", granted=True,
                            charged=False, on_hold=False,
                            charge_remaining_frames=6300, recharge_frames=6300)]
        reader.state.current_frame += 1
        self.assertEqual(engine.get_game_info()["players"][0]["superweapons"],
                         [{"type": 3, "id": "ChronoSphereSpecial", "charged": False,
                           "on_hold": False, "charge_remaining_frames": 6300,
                           "recharge_frames": 6300}])
        reader.state.houses[0].superweapons = []
        reader.state.current_frame += 1
        self.assertEqual(engine.get_game_info()["players"][0]["superweapons"], [])

    def test_superweapon_charge_updates_for_own_and_global_types(self):
        reader = Reader()
        power = SimpleNamespace(
            type=3, id="ChronoSphereSpecial", granted=True, charged=False,
            on_hold=False, charge_remaining_frames=6101, recharge_frames=6300)
        reader.state.houses[0].superweapons = [power]
        reader.state.houses[1].superweapons = [power]
        engine = EnginePort(reader)
        initial = engine.get_game_info()
        own = initial["players"][0]["superweapons"][0]
        self.assertEqual(own["charge_remaining_frames"], 6101)
        self.assertFalse(own["charged"])
        self.assertEqual(initial["players"][1]["superweapons"],
                         [{"type": 3, "id": "ChronoSphereSpecial", "charged": False,
                           "on_hold": False, "charge_remaining_frames": 6101,
                           "recharge_frames": 6300}])
        for remaining, held, charged in ((5975, False, False), (5975, True, False),
                                         (0, False, True), (6299, False, False)):
            with self.subTest(remaining=remaining, on_hold=held, charged=charged):
                power.charge_remaining_frames = remaining
                power.on_hold = held
                power.charged = charged
                reader.state.current_frame += 1
                current = engine.get_game_info()["players"][0]["superweapons"][0]
                self.assertEqual(current["charge_remaining_frames"], remaining)
                self.assertIs(current["on_hold"], held)
                self.assertIs(current["charged"], charged)
                self.assertEqual(current["recharge_frames"], 6300)
        self.assertEqual(own["charge_remaining_frames"], 6101)

    def test_non_local_support_skills_are_hidden(self):
        reader = Reader()
        power = SimpleNamespace(
            type=10, id="ForceShieldSpecial", granted=True, charged=True,
            on_hold=False, charge_remaining_frames=0, recharge_frames=4500)
        reader.state.houses[0].superweapons = [power]
        reader.state.houses[1].superweapons = [power]
        info = EnginePort(reader).get_game_info()
        self.assertEqual(len(info["players"][0]["superweapons"]), 1)
        self.assertEqual(info["players"][1]["superweapons"], [])

    def test_global_superweapons_are_visible_to_every_house(self):
        reader = Reader()
        power = SimpleNamespace(
            type=0, id="NukeSpecial", granted=True, charged=True,
            on_hold=True, charge_remaining_frames=0, recharge_frames=6000)
        reader.state.houses[1].superweapons = [power]
        info = EnginePort(reader).get_game_info()
        self.assertEqual(info["players"][1]["superweapons"],
                         [{"type": 0, "id": "NukeSpecial", "charged": True,
                           "on_hold": True, "charge_remaining_frames": 0,
                           "recharge_frames": 6000}])

    def test_house_color_and_scheme_are_projected(self):
        reader = Reader()
        reader.state.houses[0].color = SimpleNamespace(r=12, g=34, b=56)
        reader.state.houses[0].color_scheme = 3
        info = EnginePort(reader).get_game_info()
        self.assertEqual(info["players"][0]["color"], {"r": 12, "g": 34, "b": 56})
        self.assertEqual(info["players"][0]["color_scheme"], 3)
        self.assertIsNone(info["players"][1]["color"])
        self.assertIsNone(info["players"][1]["color_scheme"])

    def test_match_scores_appear_only_once_the_game_builds_them(self):
        reader = Reader()
        port = EnginePort(reader)
        self.assertIsNone(port.get_game_info()["match_scores"])
        reader.state.match_scores = [SimpleNamespace(
            name="Agent", color_scheme=6, alive=True, kills=3, lost=1, built=5, score=99)]
        reader.state.match_scores_winner = 0
        reader.state.current_frame += 1
        self.assertEqual(port.get_game_info()["match_scores"],
                         {"winner_index": 0,
                          "players": [{"name": "Agent", "color_scheme": 6, "alive": True,
                                       "kills": 3, "lost": 1, "built": 5, "score": 99}]})

    def test_metadata_privacy_and_deepcopy(self):
        reader = Reader()
        reader.state.houses[1].defeated = True
        # Raw values must never become inferred public starting positions.
        for player in reader.state.houses:
            player.start_position = {"x": 99}
            player.start_cell = 99
            player.color = "red"
            player.team = 2
        engine = EnginePort(reader)
        info = engine.get_game_info()
        self.assertEqual(set(info), {"stage", "frame", "players", "unavailable_fields",
                                     "match_scores", "game_mode"})
        self.assertIs(info["stage"], GameStage.IN_GAME)
        keys = {"house_id", "name", "country_id", "alive", "defeated", "current_player",
                "start_credits", "is_human_player", "start_position", "start_cell",
                "color", "color_scheme", "team", "superweapons"}
        self.assertEqual(len(info["players"]), 2)
        for index, player in enumerate(info["players"]):
            self.assertEqual(set(player), keys)
            self.assertEqual(player["house_id"], index)
            self.assertEqual(player["alive"], not player["defeated"])
            self.assertEqual(player["current_player"], index == 0)
            for field in ("start_position", "start_cell", "color", "team"):
                self.assertIsNone(player[field])
        self.assertFalse(info["players"][1]["alive"])
        self.assertNotIn("players.color", info["unavailable_fields"])
        self.assertNotIn("987654", json.dumps(info, default=str))
        player = engine.get_player_state()
        self.assertEqual(set(player), {"stage", "frame", "player", "beacons"})
        self.assertEqual(player["player"]["money"], 5000)
        player["player"]["power"]["output"] = -1
        info["players"][0]["name"] = "mutated"
        info["unavailable_fields"].clear()
        self.assertEqual(engine.get_player_state()["player"]["power"]["output"], 300)
        self.assertEqual(engine.get_game_info()["players"][0]["name"], "Player")
        self.assertTrue(engine.get_game_info()["unavailable_fields"])

    def test_building_envelope_projection_and_history(self):
        reader = Reader()
        reader.state.objects = [unit(object_type=6, pointer_house=200)]
        engine = EnginePort(reader)
        result = engine.query_buildings()
        self.assertEqual(set(result), {"frame", "current_player_house_id", "buildings", "returned"})
        self.assertEqual(result["returned"], 1)
        original = result["buildings"][0]
        self.assertEqual(set(original), {"id", "type_id", "type_name", "is_mine",
                                         "health", "position", "garrison"})
        full = engine.query_buildings(fields=["*"])["buildings"][0]
        self.assertEqual(set(full), {"id", "visible", "observed_frame", "type_id", "type_name",
                                     "owner_house_id", "is_mine", "health", "position", "garrison",
                                     "being_repaired", "is_primary_factory",
                                     "can_be_primary_factory", "rally_point"})
        self.assertIsNone(full["rally_point"])
        self.assertEqual(engine.query_buildings(owner="self")["returned"], 0)
        self.assertEqual(engine.query_buildings(owner=1)["returned"], 1)
        self.assertEqual(engine.query_buildings(type_name="GI")["returned"], 1)
        selected = engine.query_buildings(id=original["id"], fields=["garrison"])["buildings"][0]
        self.assertEqual(set(selected), {"id", "visible", "observed_frame", "garrison"})
        selected["garrison"]["current"] = 100
        result["buildings"][0]["health"]["current"] = -1
        self.assertEqual(engine.query_buildings()["buildings"][0]["health"]["current"], 75)
        reader.map.cells[5].shrouded = True
        reader.state.objects[0].health = 1
        reader.state.current_frame += 1
        self.assertEqual(engine.query_buildings()["returned"], 0)
        self.assertEqual(engine.query_buildings(visible=False)["buildings"], [])

    def test_rally_point_projection_is_opt_in_and_player_scoped(self):
        reader = Reader()
        reader.state.objects = [
            unit(object_type=6, rally_x=2, rally_y=3),
            unit(pointer_house=200, object_type=6, rally_x=4, rally_y=5),
        ]
        engine = EnginePort(reader)
        self.assertNotIn("rally_point", engine.query_buildings()["buildings"][0])
        rows = engine.query_buildings(fields=["rally_point", "is_mine"])["buildings"]
        own = next(row for row in rows if row["is_mine"])
        enemy = next(row for row in rows if row["is_mine"] is False)
        self.assertEqual(own["rally_point"], {"x": 2, "y": 3})
        self.assertIsNone(enemy["rally_point"])

    def test_invalid_arguments_do_not_read_raw_state(self):
        reader = Reader()
        engine = EnginePort(reader)
        for value in (None, 0, 1, "true", []):
            with self.subTest(force=value), self.assertRaises(ValueError):
                engine.refresh_state(force=value)
        for name in ("query_units", "query_buildings"):
            query = getattr(engine, name)
            for kwargs in ({"owner": True}, {"visible": 1}, {"fields": ["health", "health"]},
                           {"id": -1}, {"type_name": " "}, {"fields": ["pointer_self"]}):
                with self.subTest(name=name, kwargs=kwargs), self.assertRaises(QueryValidationError):
                    query(**kwargs)
        for field in ("mission", "veterancy", "alive", "garrison.current"):
            with self.subTest(field=field), self.assertRaises(QueryValidationError):
                engine.query_buildings(fields=[field])
        for name in ("get_game_info", "get_player_state", "query_units", "query_buildings"):
            with self.subTest(name=name), self.assertRaises(TypeError):
                getattr(engine, name)(limit=1)
        self.assertEqual(reader.calls, [])

    def test_current_player_signature_change_resets_even_at_same_frame(self):
        reader = Reader()
        engine = EnginePort(reader)
        old_id = engine.query_units()["units"][0]["id"]
        reader.state.houses[0].current_player = False
        reader.state.houses[1].current_player = True
        self.assertEqual(engine.get_player_state()["player"]["money"], 987654)
        result = engine.query_units()
        self.assertEqual(result["current_player_house_id"], 1)
        self.assertNotEqual(result["units"][0]["id"], old_id)
        self.assertEqual(engine.query_units(id=old_id, visible=None)["returned"], 0)


if __name__ == "__main__":
    unittest.main()
