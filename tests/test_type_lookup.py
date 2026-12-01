"""Type lookup accepts IDs, English names and localized unit names by tier."""

from __future__ import annotations

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ra2yr_agent.engine.type_lookup import (TYPE_ID, TYPE_NAME, TYPE_NAME_ZH,
                                            select_type, select_type_indices)


class TypeLookupTests(unittest.TestCase):
    def test_rules_id_wins_over_another_type_display_name(self):
        rows = [
            {"type_id": "ENGINEER", "type_name": "Engineer"},
            {"type_id": "UNIT_X", "type_name": "ENGINEER"},
        ]
        self.assertEqual(select_type(rows, "ENGINEER"), [rows[0]])
        self.assertEqual(select_type(rows, "engineer"), [rows[0]])

    def test_exact_display_name_and_case_insensitive_fallback(self):
        rows = [{"type_id": "GAPOWR", "type_name": "Allied Power Plant"}]
        self.assertEqual(select_type(rows, "Allied Power Plant"), rows)
        self.assertEqual(select_type(rows, "allied power plant"), rows)

    def test_localized_names_are_opt_in_and_may_match_many(self):
        rows = [
            {"type_id": "TRANSPORT", "type_name": "Armored Transport",
             TYPE_NAME_ZH: "装甲运兵船"},
            {"type_id": "HOVER", "type_name": "Hover Transport Yuri",
             TYPE_NAME_ZH: "装甲运兵船"},
        ]
        self.assertEqual(select_type(rows, "装甲运兵船"), [])
        self.assertEqual(
            select_type(rows, "装甲运兵船",
                        fields=(TYPE_ID, TYPE_NAME, TYPE_NAME_ZH)), rows)

    def test_indices_follow_the_same_tiers(self):
        rows = [
            {"type_id": "A", "type_name": "First"},
            {"type_id": "B", "type_name": "Second"},
        ]
        self.assertEqual(select_type_indices(rows, "second"), [1])
        self.assertEqual(select_type_indices(rows, "missing"), [])

    def test_empty_query_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "nonempty"):
            select_type([], "  ")


if __name__ == "__main__":
    unittest.main()
