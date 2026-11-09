"""Offline checks for the buildable-type projection; no game is involved."""

from __future__ import annotations

from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ra2yr_agent.engine.buildable import KINDS, project_buildable
from ra2yr_agent.engine_port import EnginePort


def entry(type_value=7, array_index=0, pointer=1000, type_id="GAPOWR",
          name="Allied Power Plant", cost=800, tech_level=1, can_build=1, line=1):
    return NS(type=type_value, array_index=array_index, pointer_self=pointer,
              id=type_id, name=name, cost=cost, tech_level=tech_level,
              can_build=can_build, line=line)


def response(entries, *, buildable=None, house=1012345):
    return NS(entries=entries, buildable_count=len(entries) if buildable is None else buildable,
              result_house_unique_id=house, include_unavailable=False, house_unique_id=0)


class Reader:
    def __init__(self, answer):
        self.answer = answer
        self.calls = []

    def read_value(self, name):
        return NS(data=NS(game_state=NS(current_frame=0, stage=0, houses=[],
                                        objects=[], object_types=[], factories=[])))

    def list_buildable(self, *, include_unavailable=False):
        self.calls.append(include_unavailable)
        return self.answer


class BuildableProjectionTests(unittest.TestCase):
    def test_kinds_cover_the_four_tech_tree_arrays(self):
        self.assertEqual(sorted(KINDS), ["aircraft", "building", "infantry", "unit"])

    def test_rows_are_readable_and_sorted_by_line_then_cost(self):
        answer = response([
            entry(type_value=40, type_id="MTNK", name="Grizzly Battle Tank", cost=700, line=4),
            entry(type_value=7, type_id="GAPOWR", name="Allied Power Plant", cost=800, line=1),
            entry(type_value=7, type_id="GAPILE", name="Allied Barracks", cost=500, line=1),
            entry(type_value=7, type_id="GAPILL", name="Allied Pillbox", cost=500, line=2),
        ])
        result = project_buildable(answer)
        self.assertEqual(result["house_unique_id"], 1012345)
        self.assertEqual(result["returned"], 4)
        self.assertEqual([item["type_id"] for item in result["items"]],
                         ["GAPILE", "GAPOWR", "GAPILL", "MTNK"])
        self.assertEqual([item["kind"] for item in result["items"]],
                         ["building", "building", "building", "unit"])
        self.assertEqual([item["line"] for item in result["items"]],
                         ["structures", "structures", "defense", "vehicles"])
        self.assertTrue(all(item["available"] for item in result["items"]))

    def test_temporarily_blocked_entries_report_unavailable(self):
        result = project_buildable(response([entry(can_build=-1)]))
        self.assertFalse(result["items"][0]["available"])

    def test_kind_filter_keeps_only_the_requested_kind(self):
        answer = response([
            entry(type_value=7, type_id="GAPOWR"),
            entry(type_value=16, type_id="E1", name="GI", cost=200),
        ])
        result = project_buildable(answer, kind="infantry")
        self.assertEqual([item["type_id"] for item in result["items"]], ["E1"])
        self.assertEqual(result["returned"], 1)
        # buildable_count stays the engine's total, not the filtered count
        self.assertEqual(result["buildable"], 2)

    def test_line_filter_separates_defense_from_structures(self):
        answer = response([
            entry(type_id="GAPOWR", line=1),
            entry(type_id="GAPILL", line=2),
        ])
        defense = project_buildable(answer, line="defense")
        self.assertEqual([item["type_id"] for item in defense["items"]], ["GAPILL"])
        # buildable_count is the engine total, unaffected by filtering
        self.assertEqual(defense["buildable"], 2)

    def test_unknown_line_value_is_not_dropped_silently(self):
        result = project_buildable(response([entry(line=99)]))
        self.assertEqual(result["items"][0]["line"], "unknown")

    def test_unknown_type_values_are_not_dropped_silently(self):
        result = project_buildable(response([entry(type_value=999)]))
        self.assertEqual(result["items"][0]["kind"], "unknown")


class EnginePortBuildableTests(unittest.TestCase):
    def test_port_forwards_include_unavailable_and_exposes_rows(self):
        reader = Reader(response([entry()]))
        port = EnginePort(reader=reader)
        result = port.list_buildable(include_unavailable=True)
        self.assertEqual(reader.calls, [True])
        self.assertEqual(result["items"][0]["type_id"], "GAPOWR")
        self.assertEqual(result["frame"], 0)

    def test_port_rejects_bad_arguments(self):
        port = EnginePort(reader=Reader(response([])))
        with self.assertRaises(ValueError):
            port.list_buildable(include_unavailable="yes")
        with self.assertRaises(ValueError):
            port.list_buildable(kind="spaceship")


if __name__ == "__main__":
    unittest.main()
