"""Offline checks for production status and the player command wrappers."""

from __future__ import annotations

from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ra2yr_agent.engine.buildable import LINES, readable_entries
from ra2yr_agent.engine.production import PRODUCTION_STEPS, project_production
from ra2yr_agent.engine_port import EnginePort, GameStage

HOUSE = 0xA0
OTHER = 0xB0


def factory(line, *, object_pointer=0, owner=HOUSE, timer=0, queue=(),
            on_hold=False, suspended=False, manual=False):
    return NS(line=line, owner=owner, object=object_pointer, progress_timer=timer,
              queued_objects=list(queue), on_hold=on_hold, completed=timer == PRODUCTION_STEPS,
              is_suspended=suspended, is_manual=manual)


def obj(pointer, type_pointer, house=HOUSE, x=0, y=0, object_type=6, on_map=True):
    return NS(pointer_self=pointer, pointer_technotypeclass=type_pointer,
              pointer_house=house, object_type=object_type, on_map=on_map,
              coordinates=NS(x=x, y=y))


def catalog(*entries):
    return {pointer: {"type_id": type_id, "type_name": name}
            for pointer, type_id, name in entries}


class ProjectionTests(unittest.TestCase):
    def test_six_lines_are_always_reported_in_sidebar_order(self):
        rows = project_production([], {}, {}, house_pointer=HOUSE)
        self.assertEqual([row["line"] for row in rows], list(LINES))
        self.assertTrue(all(row["current"] is None and not row["has_factory"]
                            for row in rows))

    def test_only_owned_factories_are_reported(self):
        rows = project_production([factory(1, owner=OTHER)], {}, {}, house_pointer=HOUSE)
        self.assertFalse(rows[0]["has_factory"])

    def test_current_item_is_named_and_progress_is_relative_to_total(self):
        objects = {500: obj(500, 900)}
        types = catalog((900, "GAPOWR", "Allied Power Plant"))
        rows = project_production([factory(1, object_pointer=500, timer=19, owner=HOUSE)],
                                  objects, types, house_pointer=HOUSE)
        self.assertEqual(rows[0]["current"], {"type_id": "GAPOWR",
                                              "type_name": "Allied Power Plant",
                                              "progress": 19, "total": PRODUCTION_STEPS})
        self.assertTrue(rows[0]["has_factory"])

    def test_queue_collapses_consecutive_types_and_keeps_order(self):
        types = catalog((900, "GII", "GI"), (901, "GGI", "Guardian GI"))
        rows = project_production([factory(3, queue=(900, 900, 901))], {}, types,
                                  house_pointer=HOUSE)
        self.assertEqual(rows[2]["queue"], [
            {"type_id": "GII", "type_name": "GI", "count": 2},
            {"type_id": "GGI", "type_name": "Guardian GI", "count": 1},
        ])

    def test_queue_keeps_unknown_types_as_separate_rows(self):
        rows = project_production([factory(3, queue=(777, 778))], {}, {},
                                  house_pointer=HOUSE)
        self.assertEqual([row["type_id"] for row in rows[2]["queue"]], [None, None])

    def test_only_a_finished_building_waits_for_placement(self):
        objects = {500: obj(500, 900)}
        types = catalog((900, "GAPOWR", "Allied Power Plant"))
        building = project_production(
            [factory(1, object_pointer=500, timer=PRODUCTION_STEPS)], objects, types,
            house_pointer=HOUSE)[0]
        self.assertTrue(building["ready_to_place"])
        unit = project_production(
            [factory(3, object_pointer=500, timer=PRODUCTION_STEPS)], objects, types,
            house_pointer=HOUSE)[2]
        self.assertFalse(unit["ready_to_place"])

    def test_only_a_suspended_unfinished_item_counts_as_paused(self):
        objects = {500: obj(500, 900)}
        types = catalog((900, "E1", "GI"))
        running = project_production(
            [factory(3, object_pointer=500, timer=29, suspended=True, manual=True)],
            objects, types, house_pointer=HOUSE)[2]
        finished = project_production(
            [factory(3, object_pointer=500, timer=PRODUCTION_STEPS, suspended=True)],
            objects, types, house_pointer=HOUSE)[2]
        idle = project_production(
            [factory(3, suspended=True)], {}, {}, house_pointer=HOUSE)[2]
        self.assertTrue(running["paused"])
        self.assertFalse(finished["paused"])
        self.assertFalse(idle["paused"])

    def test_on_hold_is_reported_separately(self):
        row = project_production([factory(3, on_hold=True)], {}, {},
                                 house_pointer=HOUSE)[2]
        self.assertTrue(row["on_hold"])


class BuildableEntryTests(unittest.TestCase):
    def test_buildable_entries_keep_engine_references(self):
        entry = NS(type=7, array_index=3, pointer_self=99, id="GAPOWR",
                   name="Allied Power Plant", cost=800, tech_level=1, can_build=1, line=1)
        self.assertEqual(readable_entries(NS(entries=[entry]))[0]["pointer_self"], 99)


class CommandStub:
    def __init__(self):
        self.calls = []
        self.place_query_result = None

    def read_value(self, field):
        # The engine drops the finished object from the factory once placed.
        return NS(data=NS(game_state=NS(factories=[], houses=[], objects=[],
                                        current_frame=0)))

    def list_buildable(self, *, include_unavailable=False):
        return NS(entries=[
            NS(type=7, array_index=1, pointer_self=900, id="GAPOWR",
               name="Allied Power Plant", cost=800, tech_level=1, can_build=1, line=1),
            NS(type=16, array_index=2, pointer_self=901, id="GII",
               name="GI", cost=200, tech_level=1, can_build=1, line=3),
            NS(type=16, array_index=3, pointer_self=902, id="GGI",
               name="Guardian GI", cost=300, tech_level=2, can_build=-1, line=3),
        ], buildable_count=2, result_house_unique_id=1, include_unavailable=False,
            house_unique_id=0)

    def production_control(self, **kwargs):
        self.calls.append(kwargs)
        return NS(accepted=kwargs.get("count", 1), changed=True)

    def place_query(self, **kwargs):
        self.calls.append({"place_query": kwargs})
        if self.place_query_result is not None:
            return self.place_query_result
        cells = list(kwargs["cells"])
        legal = cells[:1]
        return {
            "legal": legal,
            "verdicts": [{"cell": {"x": x, "y": y},
                          "proximity": (x, y) in legal,
                          "proximity_extra": (x, y) in legal,
                          "can_place": (x, y) in legal} for x, y in cells],
        }

    def place_building(self, **kwargs):
        self.calls.append({"place_building": kwargs})
        return NS()


class PortCommandTests(unittest.TestCase):
    def make_port(self, factories=(), objects=None, types=None):
        commands = CommandStub()
        port = EnginePort(reader=commands, commands=commands)
        port._house_pointer = HOUSE
        port._game_info = {"stage": GameStage.IN_GAME}
        port._objects = objects or {}
        port._factories = list(factories)
        port._catalog = types or {}
        port.refresh_state = lambda **kwargs: None
        return port, commands

    def test_units_queue_with_a_single_call(self):
        port, commands = self.make_port()
        result = port.produce(type="GI", count=3)
        self.assertEqual(result["confirmed"], 3)
        self.assertEqual(result["line"], "infantry")
        self.assertEqual(commands.calls[0]["action"], "produce")
        self.assertEqual(commands.calls[0]["pointer"], 901)
        self.assertTrue(commands.calls[0]["queue"])

    def test_buildings_are_not_queued(self):
        port, commands = self.make_port()
        port.produce(type="GAPOWR")
        self.assertFalse(commands.calls[0]["queue"])

    def test_a_building_cannot_be_requested_twice(self):
        port, _ = self.make_port()
        with self.assertRaisesRegex(ValueError, "one at a time"):
            port.produce(type="GAPOWR", count=2)

    def test_a_busy_building_line_reports_what_blocks_it(self):
        objects = {500: obj(500, 900)}
        types = catalog((900, "GAPOWR", "Allied Power Plant"))
        port, _ = self.make_port([factory(1, object_pointer=500, timer=19)], objects, types)
        with self.assertRaisesRegex(ValueError, "line is busy"):
            port.produce(type="GAPOWR")

    def test_unavailable_types_are_refused_before_the_command(self):
        port, commands = self.make_port()
        with self.assertRaisesRegex(ValueError, "temporarily unavailable"):
            port.produce(type="GGI")
        self.assertEqual(commands.calls, [])

    def test_unknown_types_name_the_discovery_tool_and_its_limit(self):
        port, _ = self.make_port()
        with self.assertRaisesRegex(ValueError,
                                    "prerequisites.*include_unavailable"):
            port.produce(type="NOPE")

    def test_ambiguous_display_name_requires_a_type_id(self):
        commands = CommandStub()
        entries = [
            NS(type=7, array_index=1, pointer_self=900, id="GAPOWR",
               name="Same Name", cost=800, tech_level=1, can_build=1, line=1),
            NS(type=7, array_index=2, pointer_self=901, id="GAPILE",
               name="Same Name", cost=500, tech_level=1, can_build=1, line=1),
        ]
        commands.list_buildable = lambda **kwargs: NS(
            entries=entries, buildable_count=2, result_house_unique_id=1,
            include_unavailable=True, house_unique_id=0)
        port = EnginePort(reader=commands, commands=commands)
        port._house_pointer = HOUSE
        port._game_info = {"stage": GameStage.IN_GAME}
        port._objects = {}
        port._factories = []
        port._catalog = {}
        port.refresh_state = lambda **kwargs: None
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            port.produce(type="Same Name")
        port.produce(type="GAPILE")
        self.assertEqual(commands.calls[-1]["pointer"], 901)

    def test_placement_uses_the_chosen_cell(self):
        objects = {500: obj(500, 900, x=2560, y=5120)}
        types = catalog((900, "GAPOWR", "Allied Power Plant"))
        port, commands = self.make_port(
            [factory(1, object_pointer=500, timer=PRODUCTION_STEPS)], objects, types)
        result = port.place_building(type="GAPOWR", x=10, y=20)
        self.assertTrue(result["placed"])
        self.assertEqual(result["cell"], {"x": 10, "y": 20})
        queried = commands.calls[0]["place_query"]
        self.assertEqual(queried["type_pointer"], 900)
        self.assertEqual(queried["cells"], [(10, 20)])
        placed = commands.calls[1]["place_building"]
        self.assertEqual(placed["pointer"], 500)
        self.assertEqual(placed["cell"], (10, 20))

    def test_placement_explains_a_rejected_cell(self):
        objects = {500: obj(500, 900, x=2560, y=5120)}
        types = catalog((900, "GAPOWR", "Allied Power Plant"))
        port, commands = self.make_port(
            [factory(1, object_pointer=500, timer=PRODUCTION_STEPS)], objects, types)
        commands.place_query_result = {
            "legal": [],
            "verdicts": [{"cell": {"x": 1, "y": 2}, "proximity": False,
                          "proximity_extra": True, "can_place": False}],
        }
        with self.assertRaisesRegex(ValueError, "proximity=False"):
            port.place_building(type="GAPOWR", x=1, y=2)

    def test_place_query_returns_legal_cells_and_verdicts(self):
        types = catalog((900, "GAPOWR", "Allied Power Plant"))
        port, _ = self.make_port([], {}, types)
        result = port.place_query(type="GAPOWR", cells=[[10, 20], [11, 20]])
        self.assertEqual(result["legal"], [{"x": 10, "y": 20}])
        self.assertEqual(len(result["verdicts"]), 2)
        self.assertIn("frame", result)

    def test_placement_refuses_a_building_that_is_not_finished(self):
        objects = {500: obj(500, 900)}
        types = catalog((900, "GAPOWR", "Allied Power Plant"))
        port, _ = self.make_port([factory(1, object_pointer=500, timer=19)], objects, types)
        with self.assertRaisesRegex(ValueError, "no completed"):
            port.place_building(type="GAPOWR", x=10, y=20)

    def test_placement_refuses_units(self):
        port, _ = self.make_port()
        with self.assertRaisesRegex(ValueError, "not a building"):
            port.place_building(type="GI", x=10, y=20)

    def test_cancel_current_needs_an_item_in_production(self):
        port, commands = self.make_port()
        with self.assertRaisesRegex(ValueError, "not building anything"):
            port.control_production(action="cancel_current", line="infantry")
        self.assertEqual(commands.calls, [])

    def test_cancel_current_addresses_the_item_being_built(self):
        objects = {500: obj(500, 901, object_type=1)}
        types = catalog((901, "GII", "GI"))
        port, commands = self.make_port([factory(3, object_pointer=500, timer=12)],
                                        objects, types)
        port.control_production(action="cancel_current", line="infantry")
        self.assertEqual(commands.calls[0]["action"], "cancel_current")
        self.assertEqual(commands.calls[0]["pointer"], 901)

    def test_placement_requires_coordinates(self):
        port, _ = self.make_port()
        with self.assertRaises(TypeError):
            port.place_building(type="GAPOWR")

    def test_remove_queued_passes_the_type_reference(self):
        port, commands = self.make_port([factory(3, queue=(901, 901))], {},
                                        catalog((901, "GII", "GI")))
        result = port.control_production(action="remove_queued", line="infantry",
                                         type="GI", count=2)
        self.assertTrue(result["changed"])
        self.assertEqual(commands.calls[0]["pointer"], 901)
        self.assertEqual(commands.calls[0]["count"], 2)

    def test_remove_queued_requires_the_whole_queued_batch(self):
        port, commands = self.make_port([factory(3, queue=(901, 901))], {},
                                        catalog((901, "GII", "GI")))
        with self.assertRaisesRegex(ValueError, "queued quantity \\(2\\)"):
            port.control_production(action="remove_queued", line="infantry",
                                    type="GI", count=1)
        self.assertEqual(commands.calls, [])

    def test_remove_queued_rejects_a_type_that_is_not_queued(self):
        port, commands = self.make_port([factory(3, queue=(900,))], {},
                                        catalog((900, "GAPOWR", "Allied Power Plant")))
        with self.assertRaisesRegex(ValueError, "not queued"):
            port.control_production(action="remove_queued", line="structures",
                                    type="GAPOWR", count=1)
        self.assertEqual(commands.calls, [])

    def test_suspend_addresses_the_item_being_built(self):
        objects = {500: obj(500, 901, object_type=1)}
        types = catalog((901, "GII", "GI"))
        port, commands = self.make_port([factory(3, object_pointer=500, timer=12)],
                                        objects, types)
        result = port.control_production(action="suspend", line="infantry")
        self.assertTrue(result["changed"])
        self.assertEqual(commands.calls[0]["pointer"], 901)

    def test_control_actions_reject_extra_types_and_unknown_actions(self):
        port, _ = self.make_port()
        with self.assertRaisesRegex(ValueError, "does not take a type"):
            port.control_production(action="suspend", line="infantry", type="GI")
        with self.assertRaisesRegex(ValueError, "action must be one of"):
            port.control_production(action="abandon", line="infantry")

    def test_control_needs_a_known_line(self):
        port, _ = self.make_port()
        with self.assertRaisesRegex(ValueError, "line must be one of"):
            port.control_production(action="suspend", line="air")


if __name__ == "__main__":
    unittest.main()
