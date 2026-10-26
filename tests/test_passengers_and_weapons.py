"""Transport composition and weapon slots projected from one observation frame."""

from pathlib import Path
import sys
from types import SimpleNamespace as NS
from unittest import TestCase, main

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from test_current_state import Reader, unit
from ra2yr_agent.engine_port import EnginePort


def passenger(name, kind=15):
    return NS(type_name=name, object_type=kind)


def weapon_slot(index, identifier, name):
    return NS(index=index, id=identifier, name=name)


class TargetTests(TestCase):
    def setUp(self):
        self.reader = Reader()
        self.port = EnginePort(self.reader)

    def row(self, **kwargs):
        self.reader.state.objects = [unit(pointer_self=800, **kwargs)]
        self.reader.state.current_frame += 1
        return self.port.query_units(fields=["target"])["units"][0]

    def test_a_unit_without_a_target_reports_none(self):
        self.assertIsNone(self.row()["target"])

    def test_an_object_target_resolves_to_its_observation_id(self):
        self.reader.state.objects = [
            unit(pointer_self=800, pointer_target=901,
                 target=NS(m_rtti=52, m_id=7)),
            unit(pointer_self=901),
        ]
        rows = self.port.query_units(fields=["type_name"])["units"]
        victim = next(row for row in rows if row["type_name"] == "GI" and row["id"] != rows[0]["id"])
        target = self.port.query_units(fields=["target"])["units"][0]["target"]
        self.assertEqual(target["kind"], "object")
        self.assertTrue(target["resolved"])
        self.assertEqual(target["id"], victim["id"])

    def test_a_target_outside_the_observed_pool_keeps_no_id(self):
        target = self.row(pointer_target=4242, target=NS(m_rtti=52, m_id=9))["target"]
        self.assertEqual(target, {"kind": "object", "id": None, "resolved": False})

    def test_a_cell_target_reports_its_coordinates(self):
        target = self.row(pointer_target=5150,
                          target=NS(m_rtti=11, m_id=42 + 1000 * 61))["target"]
        self.assertEqual(target, {"kind": "cell", "x": 42, "y": 61})

    def test_buildings_do_not_offer_the_target_field(self):
        with self.assertRaises(ValueError):
            self.port.query_buildings(fields=["target"])


class ProjectionTests(TestCase):
    def setUp(self):
        self.reader = Reader()
        self.port = EnginePort(self.reader)

    def rows(self, fields, pointer_house=100):
        self.reader.state.objects = [unit(pointer_self=800, pointer_house=pointer_house)]
        self.reader.state.current_frame += 1
        return self.port.query_units(fields=fields)["units"]

    def test_own_transport_reports_passenger_types(self):
        self.reader.state.objects = [unit(pointer_self=800, passengers=2, max_passengers=2,
                                          passenger_details=[passenger("GI"),
                                                             passenger("Engineer", 15)])]
        row = self.port.query_units(fields=["passenger_types"])["units"][0]
        self.assertEqual([item["type_name"] for item in row["passenger_types"]],
                         ["GI", "Engineer"])

    def test_an_enemy_transport_never_reports_its_contents(self):
        self.reader.state.objects = [unit(pointer_self=800, pointer_house=200, passengers=2,
                                          max_passengers=2,
                                          passenger_details=[passenger("GI"),
                                                             passenger("Engineer", 15)])]
        self.reader.state.houses[1].current_player = False
        row = self.port.query_units(owner=1, fields=["passenger_types"])["units"][0]
        self.assertIsNone(row["passenger_types"])

    def test_a_partial_list_is_withheld_rather_than_truncated(self):
        self.reader.state.objects = [unit(pointer_self=800, passengers=3, max_passengers=5,
                                          passenger_details=[passenger("GI")])]
        row = self.port.query_units(fields=["passenger_types"])["units"][0]
        self.assertIsNone(row["passenger_types"])

    def test_an_empty_own_transport_reports_an_empty_list(self):
        self.reader.state.objects = [unit(pointer_self=800, passengers=0, max_passengers=5)]
        row = self.port.query_units(fields=["passenger_types"])["units"][0]
        self.assertEqual(row["passenger_types"], [])

    def test_a_unit_that_cannot_carry_passengers_has_no_composition(self):
        self.reader.state.objects = [unit(pointer_self=800, passengers=0, max_passengers=0)]
        row = self.port.query_units(fields=["passenger_types"])["units"][0]
        self.assertIsNone(row["passenger_types"])

    def test_buildings_do_not_offer_the_passenger_field(self):
        with self.assertRaises(ValueError):
            self.port.query_buildings(fields=["passenger_types"])

    def test_a_turreted_unit_reports_its_engine_weapon_slot(self):
        self.reader.state.object_types = [NS(
            pointer_self=700, name="IFV", strength=200, turret_count=1, is_gattling=False,
            weapons=[weapon_slot(0, "VulcanII", "Vulcan Cannon"),
                     weapon_slot(8, "RepairBullet", "Repair")],
            elite_weapons=[])]
        self.reader.state.objects = [unit(pointer_self=800, current_weapon_index=8)]
        row = self.port.query_units(fields=["weapon"])["units"][0]
        self.assertEqual(row["weapon"], {"index": 8, "id": "RepairBullet", "name": "Repair"})

    def test_elite_units_prefer_the_elite_weapon_table(self):
        self.reader.state.object_types = [NS(
            pointer_self=700, name="IFV", strength=200, turret_count=1, is_gattling=False,
            weapons=[weapon_slot(0, "VulcanII", "Vulcan Cannon")],
            elite_weapons=[weapon_slot(0, "VulcanElite", "Elite Vulcan")])]
        self.reader.state.objects = [unit(pointer_self=800, current_weapon_index=0, veterancy=2)]
        row = self.port.query_units(fields=["weapon"])["units"][0]
        self.assertEqual(row["weapon"]["id"], "VulcanElite")

    def test_sentinel_and_out_of_range_indexes_resolve_or_are_withheld(self):
        self.reader.state.object_types = [NS(
            pointer_self=700, name="IFV", strength=200, turret_count=1, is_gattling=False,
            weapons=[weapon_slot(0, "VulcanII", "Vulcan Cannon")], elite_weapons=[])]
        for index, expected in ((-1, "VulcanII"), (0xFFFFFFFF, None), (5, None)):
            with self.subTest(index=index):
                self.reader.state.objects = [unit(pointer_self=800, current_weapon_index=index)]
                self.reader.state.current_frame += 1
                row = self.port.query_units(fields=["weapon"])["units"][0]
                self.assertEqual((row["weapon"] or {}).get("id"), expected)

    def test_plain_units_do_not_publish_a_weapon_slot(self):
        self.reader.state.objects = [unit(pointer_self=800, current_weapon_index=1)]
        row = self.port.query_units(fields=["weapon"])["units"][0]
        self.assertIsNone(row["weapon"])

    def test_weapon_is_not_in_the_default_row(self):
        row = self.port.query_units()["units"][0]
        self.assertNotIn("weapon", row)
        self.assertNotIn("passenger_types", row)


if __name__ == "__main__":
    main()
