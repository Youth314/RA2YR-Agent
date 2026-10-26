"""Native unit-action dispatch must match the in-game command semantics."""

from pathlib import Path
import unittest


SOURCE = (Path(__file__).resolve().parents[1] /
          "vendor/ra2yrcpp/src/commands_game.cpp").read_text(encoding="utf-8")


def arm(action: str) -> str:
    """Return the switch arm for one unit action, up to the next case label."""
    label = f"case UnitAction::UNIT_ACTION_{action}:"
    start = SOURCE.index(label) + len(label)
    rest = SOURCE[start:]
    end = rest.find("case UnitAction::")
    return rest if end < 0 else rest[:end]


class UnitActionMappingTests(unittest.TestCase):
    def test_guard_sends_the_area_guard_mission_the_guard_command_uses(self):
        body = arm("GUARD")
        self.assertIn("Mission_Area_Guard", body)
        self.assertNotIn("Mission_Guard)", body)

    def test_stop_sends_the_idle_event_instead_of_a_stop_mission(self):
        body = arm("STOP")
        self.assertIn("NETWORK_EVENT_Idle", body)
        self.assertNotIn("Mission_Stop", body)

    def test_attack_ground_targets_the_cell_in_the_object_slot(self):
        body = arm("ATTACK_GROUND")
        self.assertIn("Mission_Attack", body)
        self.assertIn("get_map_cell", body)
        self.assertIn("reinterpret_cast<std::uintptr_t>(cell)", body)

    def test_redeploy_uses_the_building_cell_click_handler(self):
        body = arm("REDEPLOY")
        self.assertIn("TechnoClass_CellClickedAction", body)
        self.assertIn("&target", body)

    def test_timeless_actions_keep_their_native_producers(self):
        self.assertIn("NETWORK_EVENT_Scatter", arm("SCATTER"))
        self.assertIn("NETWORK_EVENT_Deploy", arm("DEPLOY"))
        self.assertIn("NETWORK_EVENT_Sell", arm("SELL"))


if __name__ == "__main__":
    unittest.main()
