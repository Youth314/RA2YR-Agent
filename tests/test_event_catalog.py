"""P0 event metadata and EVA perception stay separate from game facts."""

import unittest

from ra2yr_agent.mcp.event_catalog import EVENT_FIELDS, event_perception


class EventPerceptionTests(unittest.TestCase):
    def test_every_spec_has_a_field_tuple(self):
        for name, fields in EVENT_FIELDS.items():
            self.assertTrue(name)
            self.assertTrue(fields)
            self.assertIsInstance(fields, tuple)

    def test_unit_lost_maps_to_unit_lost(self):
        self.assertEqual(event_perception("unit_lost", {})[0]["key"],
                         "EVA_UnitLost")

    def test_low_power_maps_native_condition(self):
        self.assertEqual(event_perception("low_power", {})[0]["key"],
                         "EVA_LowPower")

    def test_insufficient_funds_maps_native_condition(self):
        self.assertEqual(event_perception("insufficient_funds", {})[0]["key"],
                         "EVA_InsufficientFunds")

    def test_chronosphere_launch_only_maps_the_target_stage(self):
        self.assertEqual(event_perception("superweapon_launched", {
            "type": 4})[0]["key"], "EVA_ChronosphereActivated")
        self.assertEqual(event_perception("superweapon_launched", {
            "type": 3}), ())

    def test_noncampaign_loss_does_not_duplicate_player_defeated(self):
        self.assertEqual(event_perception("match_outcome", {
            "result": "lost", "campaign": False}), ())
        self.assertEqual(event_perception("match_outcome", {
            "result": "lost", "campaign": True}), ())

    def test_ready_type_four_has_no_voice(self):
        self.assertEqual(event_perception("superweapon_ready", {"type": 4}), ())

    def test_capture_maps_tech_and_typed_capture(self):
        base = {"old_house_id": 1, "new_house_id": 0, "type_id": "GAPOWR",
                "cell_x": 1, "cell_y": 2}
        self.assertEqual(event_perception("building_captured", {
            **base, "tech_building": False})[0]["key"],
            "EVA_BuildingCaptured")
        self.assertEqual(event_perception("building_captured", {
            **base, "tech_building": True, "role": "old_owner"})[0]["key"],
            "EVA_TechBuildingLost")
        self.assertEqual(event_perception("building_captured", {
            **base, "tech_building": True, "role": "new_owner"})[0]["key"],
            "EVA_TechBuildingCaptured")
        self.assertEqual(event_perception("building_captured", {
            **base, "capture_eva": "EVA_OilRefineryCaptured"})[0]["key"],
            "EVA_OilRefineryCaptured")

    def test_infiltration_role_and_effect_choose_different_keys(self):
        self.assertEqual(event_perception("building_infiltrated", {
            "effect": "power", "role": "owner"})[0]["key"],
            "EVA_PowerSabotaged")
        self.assertEqual(event_perception("building_infiltrated", {
            "effect": "power", "role": "infiltrator"})[0]["key"],
            "EVA_EnemyBasePoweredDown")
        for effect in ("infantry_veteran", "vehicle_veteran", "unlock"):
            self.assertEqual(event_perception("building_infiltrated", {
                "effect": effect, "role": "infiltrator"})[0]["key"],
                "EVA_NewTechnologyAcquired")
        self.assertEqual(event_perception("building_infiltrated", {
            "effect": "unknown", "role": "owner"})[0]["key"],
            "EVA_BuildingInfiltrated")

    def test_detected_uses_superweapon_type_not_radar_twelve(self):
        self.assertEqual(event_perception("superweapon_detected", {
            "sw_type": 2})[0]["key"], "EVA_WeatherDeviceReady")
        self.assertEqual(event_perception("superweapon_detected", {
            "sw_type": 8}), ())
