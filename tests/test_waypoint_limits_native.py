"""Portable checks for the native planning-path limit contract."""

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
NATIVE = ROOT / "vendor/ra2yrcpp/src"


class WaypointLimitNativeTests(unittest.TestCase):
    def setUp(self):
        self.source = (NATIVE / "commands_game.cpp").read_text(encoding="utf-8")
        self.proto = (
            NATIVE / "protocol/ra2yrproto/ra2yrproto/commands_game.proto"
        ).read_text(encoding="utf-8")
        self.async_client = (
            ROOT / "src/ra2yr_agent/engine/ra2yrcpp/async_client.py"
        ).read_text(encoding="utf-8")
        self.core = (
            ROOT / "src/ra2yr_agent/game_commands/core.py"
        ).read_text(encoding="utf-8")

    def test_check_reports_the_engine_limit_and_selected_path_state(self):
        helper = self.source.split("bool planning_path_can_add", 1)[1].split(
            "void loop_planning_path", 1)[0]
        handler = self.source.split("auto ui_waypoint_check()", 1)[1].split(
            "auto ui_select()", 1)[0]
        self.assertIn("0x5090F0", helper)
        self.assertIn("house->SelectedPathIndex", helper)
        self.assertIn("house->PlanningPaths[index]", helper)
        self.assertIn("RulesClass::Instance->MaxWaypointPathLength", handler)
        self.assertIn("path->Waypoints.Count", handler)
        self.assertIn("selected->CurrentWaypointIndex", handler)
        self.assertIn("set_planning_path_limit(kPlanningPathLimit)", handler)
        self.assertIn("set_selected_can_add(selected_can_add)", handler)
        self.assertIn("ui_waypoint_check(),", self.source)

    def test_loop_checks_the_selected_path_before_looping(self):
        loop = self.source.split("void loop_planning_path", 1)[1].split(
            "}  // namespace", 1)[0]
        self.assertIn(
            "planning_path_can_add(HouseClass::CurrentPlayer.get())", loop)
        self.assertLess(loop.index("planning_path_can_add"),
                        loop.index("0x63AD50"))

    def test_proto_exposes_the_native_check_receipt(self):
        for field in (
            "max_points", "planning_path_limit", "used_paths", "free_paths",
            "selected_path_index", "selected_path_points",
            "selected_path_current_index", "selected_can_add",
            "can_start_path",
        ):
            self.assertIn(f" {field} =", self.proto)
        self.assertIn("ra2yrproto.commands.UiWaypointCheck", self.async_client)
        self.assertIn("waypoint_state", self.core)
        self.assertIn('reason="waypoint_limit"', self.core)


if __name__ == "__main__":
    unittest.main()
