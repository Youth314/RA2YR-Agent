import unittest

from ra2yr_agent.game_api import (
    Click,
    GameAPI,
    IdentityExpired,
    PathLoop,
    SetModifiers,
    SetMode,
    SetSelection,
    StepFailed,
    Wait,
)


class FakeIdentity:
    def __init__(self, addresses):
        self.addresses = addresses

    def resolve_unique_id(self, object_id):
        return self.addresses[object_id]


class FakeCommands:
    def __init__(self):
        self.clicks = []
        self.sequences = []
        self.failure = None
        self.waypoint = {
            "max_points": 15,
            "planning_path_limit": 12,
            "used_paths": 1,
            "free_paths": 11,
            "selected_path_index": 0,
            "selected_path_points": 3,
            "selected_path_current_index": -1,
            "selected_can_add": True,
            "can_start_path": True,
        }

    def ui_click(self, *, cell, object_address=None):
        self.clicks.append((cell, object_address))
        return {"submitted": True}

    def ui_sequence(self, *, operations):
        self.sequences.append(operations)
        if self.failure is not None:
            return self.failure
        return {
            "submitted": True, "outcome": "ok", "failed_step": -1,
            "completed_steps": len(operations), "error": "",
        }

    def ui_waypoint_check(self):
        return dict(self.waypoint)


class GameAPITests(unittest.TestCase):
    def setUp(self):
        self.commands = FakeCommands()
        self.api = GameAPI(self.commands, FakeIdentity({7: 0x2000}), max_wait_frames=5)

    def test_click_resolves_object(self):
        self.api.click((10, 20), object_id=7)
        self.assertEqual(self.commands.sequences[-1], [
            {"op": "click", "cell": (10, 20), "object_unique_id": 0x2000},
        ])

    def test_select_is_sequence(self):
        self.api.select(7)
        self.assertEqual(self.commands.sequences[-1], [
            {"op": "set_selection", "object_unique_ids": [0x2000]},
        ])

    def test_sequence_orders_operations(self):
        self.api.sequence(
            SetSelection((7,)),
            SetModifiers(ctrl=True),
            Click((1, 2)),
            Wait(2),
            SetMode("waypoint", True),
            PathLoop((3, 4)),
        )
        self.assertEqual(self.commands.sequences[-1], [
            {"op": "set_selection", "object_unique_ids": [0x2000]},
            {"op": "set_modifiers", "ctrl": True, "alt": False, "shift": False},
            {"op": "click", "cell": (1, 2)},
            {"op": "wait", "frames": 2},
            {"op": "set_mode", "mode": "waypoint", "on": True},
            {"op": "path_loop", "cell": (3, 4)},
        ])

    def test_waypoint_state_reads_native_check(self):
        self.assertEqual(self.api.waypoint_state(), self.commands.waypoint)

    def test_object_after_wait_uses_unique_id(self):
        self.api.sequence(Wait(1), Click((1, 2), object_id=7))
        self.assertEqual(self.commands.sequences[-1][-1],
                         {"op": "click", "cell": (1, 2),
                          "object_unique_id": 0x2000})

    def test_total_wait_limit(self):
        with self.assertRaises(ValueError):
            self.api.sequence(Wait(5), Wait(5), Wait(5), Wait(5), Wait(5), Wait(5),
                              Wait(5), Wait(5), Wait(5), Wait(5), Wait(5), Wait(5),
                              Wait(5))

    def test_wait_limit(self):
        with self.assertRaises(ValueError):
            self.api.sequence(Wait(6))

    def test_failure_raises_step(self):
        self.commands.failure = {
            "submitted": True, "outcome": "failed", "failed_step": 2,
            "completed_steps": 2, "error": "bad target",
        }
        with self.assertRaises(StepFailed) as ctx:
            self.api.sequence(Click((1, 2)), Wait(1))
        self.assertEqual(ctx.exception.step, 2)
        self.assertIn("bad target", str(ctx.exception))

    def test_identity_expired(self):
        with self.assertRaises(IdentityExpired):
            self.api.select(99)


if __name__ == "__main__":
    unittest.main()
