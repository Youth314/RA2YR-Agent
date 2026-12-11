import unittest

from ra2yr_agent.game_api import (
    Click,
    PathLoop,
    SequenceReceipt,
    SetMode,
    SetModifiers,
    SetSelection,
    StepFailed,
    Wait,
)
from ra2yr_agent.game_commands import GameCommands


class FakeAPI:
    def __init__(self):
        self.calls = []

    def sequence(self, *operations):
        self.calls.append(operations)
        return SequenceReceipt(True, "ok", -1, len(operations), "")


class FakeObjects:
    def __init__(self):
        self.cells = {10: (5, 6), 11: (7, 8), 20: (9, 10)}

    def cell_of(self, object_id):
        return self.cells[object_id]


class GameCommandTests(unittest.TestCase):
    def setUp(self):
        self.api = FakeAPI()
        self.commands = GameCommands(self.api, FakeObjects())

    def last(self):
        return self.api.calls[-1]

    def test_move_selects_exact_units(self):
        self.commands.move([1, 2], (10, 20))
        self.assertEqual(self.last(), (SetSelection((1, 2)), Click((10, 20))))

    def test_force_move_uses_alt(self):
        self.commands.force_move([1], (10, 20))
        self.assertEqual(self.last()[1], SetModifiers(alt=True))

    def test_force_move_can_target_an_object(self):
        self.commands.force_move([1], target_id=20)
        self.assertEqual(self.last(), (
            SetSelection((1,)),
            SetModifiers(alt=True),
            Click((9, 10), object_id=20),
        ))

    def test_attack_uses_target_cell_and_object(self):
        self.commands.attack([1], 10)
        self.assertEqual(self.last(), (
            SetSelection((1,)),
            Click((5, 6), object_id=10),
        ))

    def test_guard_uses_ctrl_alt(self):
        self.commands.guard([1], target_id=20)
        self.assertEqual(self.last()[1], SetModifiers(ctrl=True, alt=True))

    def test_repair_batches_one_mode_cycle(self):
        self.commands.repair([10, 11])
        self.assertEqual(self.last(), (
            SetMode("repair", True),
            Click((5, 6), object_id=10),
            Click((7, 8), object_id=11),
            SetMode("repair", False),
        ))

    def test_sell_batches_one_mode_cycle(self):
        self.commands.sell([10])
        self.assertEqual(self.last()[0], SetMode("sell", True))
        self.assertEqual(self.last()[-1], SetMode("sell", False))

    def test_set_rally_selects_building(self):
        self.commands.set_rally(20, (1, 2))
        self.assertEqual(self.last(), (SetSelection((20,)), Click((1, 2))))

    def test_redeploy_selects_the_building_and_clicks_the_cell(self):
        self.commands.redeploy(20, (1, 2))
        self.assertEqual(self.last(), (SetSelection((20,)), Click((1, 2))))

    def test_path_loop_uses_wait_and_path_loop(self):
        self.commands.path([1], [(1, 2), (3, 4), (5, 6)], loop=True)
        self.assertEqual(self.last(), (
            SetSelection((1,)),
            SetMode("waypoint", True),
            Click((1, 2)),
            Wait(2),
            Click((3, 4)),
            Wait(2),
            Click((5, 6)),
            PathLoop((1, 2)),
            SetMode("waypoint", False),
        ))

    def test_path_points_can_target_objects_and_set_modifiers(self):
        self.commands.path([1], [
            {"target": 10},
            {"cell": (3, 4), "mode": "force_move"},
            {"cell": (5, 6), "mode": "force_attack"},
        ])
        self.assertEqual(self.last(), (
            SetSelection((1,)),
            SetMode("waypoint", True),
            Click((5, 6), object_id=10),
            Wait(2),
            SetModifiers(alt=True),
            Click((3, 4)),
            Wait(2),
            SetModifiers(ctrl=True),
            Click((5, 6)),
            SetModifiers(),
            SetMode("waypoint", False),
        ))

    def test_path_can_target_multiple_objects_across_waits(self):
        self.commands.path([1], [
            {"target": 10},
            {"target": 11},
            {"cell": (3, 4)},
        ])
        self.assertEqual(self.last(), (
            SetSelection((1,)),
            SetMode("waypoint", True),
            Click((5, 6), object_id=10),
            Wait(2),
            Click((7, 8), object_id=11),
            Wait(2),
            Click((3, 4)),
            SetMode("waypoint", False),
        ))

    def test_path_force_move_can_target_an_infantry_object(self):
        self.commands.path([1], [
            {"target": 10, "mode": "force_move"},
            {"cell": (3, 4)},
        ])
        self.assertEqual(self.last(), (
            SetSelection((1,)),
            SetMode("waypoint", True),
            SetModifiers(alt=True),
            Click((5, 6), object_id=10),
            Wait(2),
            SetModifiers(),
            Click((3, 4)),
            SetMode("waypoint", False),
        ))

    def test_force_attack_ground_must_be_last(self):
        with self.assertRaises(ValueError):
            self.commands.path([1], [
                {"cell": (1, 2), "mode": "force_attack"}, (3, 4)])
        with self.assertRaises(ValueError):
            self.commands.path([1], [(1, 2), (3, 4),
                                     {"cell": (5, 6), "mode": "force_attack"}],
                               loop=True)

    def test_exactly_one_target(self):
        with self.assertRaises(ValueError):
            self.commands.guard([1])
        with self.assertRaises(ValueError):
            self.commands.guard([1], cell=(1, 2), target_id=10)

    def test_duplicate_ids_rejected(self):
        with self.assertRaises(ValueError):
            self.commands.repair([10, 10])

    def test_failed_repair_tries_mode_off(self):
        class FailingAPI(FakeAPI):
            def sequence(self, *operations):
                self.calls.append(operations)
                if len(self.calls) == 1:
                    raise RuntimeError("click failed")
                return SequenceReceipt(True, "ok", -1, len(operations), "")
        api = FailingAPI()
        commands = GameCommands(api, FakeObjects())
        with self.assertRaises(RuntimeError):
            commands.repair([10])
        self.assertEqual(api.calls[-1], (SetMode("repair", False),))

    def test_order_drops_missing_members_before_dispatch(self):
        class Objects(FakeObjects):
            def validate(self, object_id, *, kind=None, owned=False):
                if object_id == 2:
                    raise ValueError("object is no longer available")
        api = FakeAPI()
        receipt = GameCommands(api, Objects()).move([1, 2], (10, 20))
        self.assertEqual(api.calls[-1], (SetSelection((1,)), Click((10, 20))))
        self.assertEqual(receipt.dropped, (2,))
        self.assertEqual(receipt.outcome, "partial")

    def test_order_retries_once_after_execution_race(self):
        class Objects(FakeObjects):
            def __init__(self):
                super().__init__()
                self.checks = 0

            def validate(self, object_id, *, kind=None, owned=False):
                if object_id == 2:
                    self.checks += 1
                    if self.checks >= 2:
                        raise ValueError("object is no longer available")

        class OnceAPI(FakeAPI):
            def sequence(self, *operations):
                self.calls.append(operations)
                if len(self.calls) == 1:
                    raise StepFailed(0, "selected object is no longer available")
                return SequenceReceipt(True, "ok", -1, len(operations), "")

        api = OnceAPI()
        receipt = GameCommands(api, Objects()).attack_move([1, 2], (10, 20))
        self.assertEqual(len(api.calls), 2)
        self.assertEqual(api.calls[0], (
            SetSelection((1, 2)),
            SetModifiers(ctrl=True, shift=True),
            Click((10, 20)),
        ))
        self.assertEqual(api.calls[1], (
            SetSelection((1,)),
            SetModifiers(ctrl=True, shift=True),
            Click((10, 20)),
        ))
        self.assertEqual(receipt.dropped, (2,))
        self.assertEqual(receipt.outcome, "partial")

    def test_order_rejects_when_all_members_are_gone(self):
        class Objects(FakeObjects):
            def validate(self, object_id, *, kind=None, owned=False):
                raise ValueError("object is no longer available")

        api = FakeAPI()
        receipt = GameCommands(api, Objects()).move([1, 2], (10, 20))
        self.assertFalse(receipt.submitted)
        self.assertEqual(receipt.outcome, "rejected")
        self.assertEqual(receipt.dropped, (1, 2))
        self.assertEqual(api.calls, [])

    def test_empty_unit_list_rejected(self):
        with self.assertRaises(ValueError):
            self.commands.move([], (1, 2))


if __name__ == "__main__":
    unittest.main()
