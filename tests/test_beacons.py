"""Beacon commands: slot targeting, multiplayer gating and text limits."""

from __future__ import annotations

from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from test_current_state import Reader, house
from test_unit_orders import Commands
from ra2yr_agent.engine_port import ActionError, EnginePort
from ra2yr_agent.mcp.server import MCPServer


def beacon(slot, cell_x, cell_y, *, mine=True, allied=True, owner=0,
           cell_z=0, text=""):
    """One beacon row exactly as the state projection exposes it."""
    return NS(slot=slot, cell_x=cell_x, cell_y=cell_y, cell_z=cell_z,
              owner_index=owner, mine=mine, allied=allied, text=text)


class BeaconCommands(Commands):
    """Record beacon dispatches; every other command stays a no-op."""

    def __init__(self):
        super().__init__()
        self.beacon_calls = []
        self.place_slot = 0

    def place_beacon(self, **kwargs):
        self.beacon_calls.append(("place", kwargs))
        if self.error is not None:
            raise self.error
        return {"slot": self.place_slot}

    def remove_beacon(self, **kwargs):
        self.beacon_calls.append(("remove", kwargs))
        if self.error is not None:
            raise self.error

    def set_beacon_text(self, **kwargs):
        self.beacon_calls.append(("text", kwargs))
        if self.error is not None:
            raise self.error


class BeaconTestBase(unittest.TestCase):
    def setUp(self):
        self.reader = Reader()
        self.reader.state.game_mode = 4  # internet
        self.reader.state.beacons = []
        self.commands = BeaconCommands()
        self.port = EnginePort(self.reader, self.commands)

    def server_call(self, name, **arguments):
        server = MCPServer(engine_port=self.port)
        return server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                              "params": {"name": name,
                                         "arguments": arguments}})["result"]


class BeaconStateTests(BeaconTestBase):
    def test_player_state_lists_own_and_allied_beacons_only(self):
        self.reader.state.beacons = [
            beacon(0, 1, 2, text="rally here"),
            beacon(1, 3, 4, mine=False, allied=True, owner=1),
            beacon(2, 5, 6, mine=False, allied=False, owner=2),
        ]
        state = self.port.get_player_state()
        self.assertEqual([row["slot"] for row in state["beacons"]], [0, 1])
        self.assertEqual(state["beacons"][0], {
            "slot": 0, "cell_x": 1, "cell_y": 2, "cell_z": 0,
            "owner_index": 0, "mine": True, "allied": True,
            "text": "rally here"})
        self.assertFalse(state["beacons"][1]["mine"])
        self.assertTrue(state["beacons"][1]["allied"])

    def test_enemy_beacon_is_never_projected(self):
        self.reader.state.beacons = [beacon(0, 9, 9, mine=False, allied=False, owner=3)]
        self.assertEqual(self.port.get_player_state()["beacons"], [])

    def test_game_info_reports_the_session_mode(self):
        self.assertEqual(self.port.get_game_info()["game_mode"], "internet")
        for mode, name in ((5, "skirmish"), (0, "campaign"), (3, "lan"), (7, None)):
            with self.subTest(mode=name):
                # Session fields are sampled per frame, like the rest of the state.
                self.reader.state.game_mode = mode
                self.reader.state.current_frame += 1
                self.assertEqual(self.port.get_game_info()["game_mode"], name)

    def test_beacons_are_empty_outside_a_match(self):
        self.reader.state.stage = 0
        self.assertEqual(self.port.get_player_state()["beacons"], [])


class PlaceBeaconTests(BeaconTestBase):
    def test_placement_reports_the_slot_the_engine_filled(self):
        self.commands.place_slot = 2
        result = self.port.place_beacon(cell_x=2, cell_y=3)
        self.assertEqual(result, {"slot": 2, "cell_x": 2, "cell_y": 3,
                                  "submitted": True})
        self.assertEqual(self.commands.beacon_calls, [("place", {"cell": (2, 3)})])

    def test_placement_is_rejected_outside_multiplayer(self):
        for mode, name in ((0, "campaign"), (5, "skirmish")):
            with self.subTest(mode=name):
                self.reader.state.game_mode = mode
                with self.assertRaises(ActionError) as caught:
                    self.port.place_beacon(cell_x=1, cell_y=1)
                self.assertEqual(caught.exception.code, "not_multiplayer")
                self.assertFalse(caught.exception.retryable)
        self.assertEqual(self.commands.beacon_calls, [])

    def test_a_full_row_reports_the_limit_without_dispatching(self):
        self.reader.state.beacons = [beacon(0, 1, 1), beacon(1, 2, 2),
                                     beacon(2, 3, 3)]
        with self.assertRaises(ActionError) as caught:
            self.port.place_beacon(cell_x=0, cell_y=0)
        self.assertEqual(caught.exception.code, "beacon_limit")
        self.assertFalse(caught.exception.retryable)
        self.assertEqual(self.commands.beacon_calls, [])

    def test_a_house_without_a_beacon_row_is_rejected(self):
        self.reader.state.houses[0] = house(100, 9, True)
        with self.assertRaises(ActionError) as caught:
            self.port.place_beacon(cell_x=1, cell_y=1)
        self.assertEqual(caught.exception.code, "unsupported_house")
        self.assertEqual(self.commands.beacon_calls, [])

    def test_at_most_three_beacons_of_the_player_count(self):
        # Allied beacons occupy other rows, so they never exhaust the local row.
        self.reader.state.beacons = [
            beacon(0, 1, 1, mine=False, owner=1),
            beacon(1, 2, 2, mine=False, owner=1),
            beacon(2, 3, 3, mine=False, owner=1),
        ]
        self.port.place_beacon(cell_x=0, cell_y=0)
        self.assertEqual(len(self.commands.beacon_calls), 1)

    def test_arguments_are_checked_before_the_game_is_touched(self):
        for arguments in ({"cell_x": -1, "cell_y": 0},
                          {"cell_x": 0, "cell_y": True},
                          {"cell_x": 0, "cell_y": 99}):
            with self.subTest(arguments=arguments):
                with self.assertRaises(ValueError):
                    self.port.place_beacon(**arguments)
        self.assertEqual(self.commands.beacon_calls, [])

    def test_placement_before_joining_a_match_is_retryable(self):
        self.reader.state.stage = 0
        with self.assertRaises(ActionError) as caught:
            self.port.place_beacon(cell_x=1, cell_y=1)
        self.assertEqual(caught.exception.code, "not_in_game")
        self.assertTrue(caught.exception.retryable)


class RemoveBeaconTests(BeaconTestBase):
    def setUp(self):
        super().setUp()
        self.reader.state.beacons = [beacon(0, 1, 2), beacon(1, 3, 4),
                                     beacon(2, 5, 6, mine=False, owner=1)]

    def test_slot_selects_one_beacon(self):
        result = self.port.remove_beacon(slot=1)
        self.assertEqual(result, {"slot": 1, "cell_x": 3, "cell_y": 4,
                                  "submitted": True})
        self.assertEqual(self.commands.beacon_calls, [("remove", {"slot": 1})])

    def test_cell_resolves_to_the_slot(self):
        result = self.port.remove_beacon(cell_x=1, cell_y=2)
        self.assertEqual(result["slot"], 0)
        self.assertEqual(self.commands.beacon_calls, [("remove", {"slot": 0})])

    def test_an_omitted_locator_needs_exactly_one_beacon(self):
        self.reader.state.beacons = [beacon(2, 5, 6)]
        self.assertEqual(self.port.remove_beacon()["slot"], 2)
        self.reader.state.beacons = [beacon(0, 1, 2), beacon(1, 3, 4)]
        with self.assertRaises(ValueError):
            self.port.remove_beacon()
        self.reader.state.beacons = []
        with self.assertRaises(ActionError) as caught:
            self.port.remove_beacon()
        self.assertEqual(caught.exception.code, "target_unavailable")

    def test_a_foreign_slot_is_not_removable(self):
        with self.assertRaises(ActionError) as caught:
            self.port.remove_beacon(slot=2)
        self.assertEqual(caught.exception.code, "target_unavailable")
        self.assertEqual(self.commands.beacon_calls, [])

    def test_removal_is_rejected_outside_multiplayer(self):
        self.reader.state.game_mode = 5
        with self.assertRaises(ActionError) as caught:
            self.port.remove_beacon(slot=0)
        self.assertEqual(caught.exception.code, "not_multiplayer")
        self.assertFalse(caught.exception.retryable)
        self.assertEqual(self.commands.beacon_calls, [])

    def test_a_cell_without_a_local_beacon_is_reported(self):
        with self.assertRaises(ActionError) as caught:
            self.port.remove_beacon(cell_x=5, cell_y=6)  # the ally's cell
        self.assertEqual(caught.exception.code, "target_unavailable")
        self.assertEqual(self.commands.beacon_calls, [])

    def test_two_local_beacons_on_one_cell_require_a_slot(self):
        self.reader.state.beacons = [beacon(0, 7, 7), beacon(1, 7, 7)]
        with self.assertRaises(ValueError) as caught:
            self.port.remove_beacon(cell_x=7, cell_y=7)
        self.assertIn("slot", str(caught.exception))
        self.port.remove_beacon(slot=0)
        self.assertEqual(self.commands.beacon_calls, [("remove", {"slot": 0})])

    def test_slot_and_cell_are_mutually_exclusive(self):
        for arguments in ({"slot": 0, "cell_x": 1, "cell_y": 2},
                          {"cell_x": 1},
                          {"slot": 3}):
            with self.subTest(arguments=arguments):
                with self.assertRaises(ValueError):
                    self.port.remove_beacon(**arguments)
        self.assertEqual(self.commands.beacon_calls, [])

    def test_a_lost_beacon_is_retryable(self):
        self.reader.state.beacons = []
        with self.assertRaises(ActionError) as caught:
            self.port.remove_beacon(slot=0)
        self.assertEqual(caught.exception.code, "target_unavailable")
        self.assertTrue(caught.exception.retryable)


class SetBeaconTextTests(BeaconTestBase):
    def setUp(self):
        super().setUp()
        self.reader.state.beacons = [beacon(0, 1, 2, text="old")]

    def test_text_is_dispatched_with_the_resolved_slot(self):
        result = self.port.set_beacon_text(text="attack here", cell_x=1, cell_y=2)
        self.assertEqual(result, {"slot": 0, "cell_x": 1, "cell_y": 2,
                                  "text": "attack here", "submitted": True})
        self.assertEqual(self.commands.beacon_calls,
                         [("text", {"slot": 0, "text": "attack here"})])

    def test_text_is_rejected_outside_multiplayer(self):
        self.reader.state.game_mode = 0
        with self.assertRaises(ActionError) as caught:
            self.port.set_beacon_text(text="hello", slot=0)
        self.assertEqual(caught.exception.code, "not_multiplayer")
        self.assertEqual(self.commands.beacon_calls, [])

    def test_empty_text_clears_the_message(self):
        self.port.set_beacon_text(text="")
        self.assertEqual(self.commands.beacon_calls, [("text", {"slot": 0, "text": ""})])

    def test_the_limit_counts_utf16_units(self):
        # 127 ASCII characters fit; 64 astral code points do not (128 units).
        self.port.set_beacon_text(text="a" * 127)
        self.assertEqual(len(self.commands.beacon_calls), 1)
        with self.assertRaises(ValueError) as caught:
            self.port.set_beacon_text(text="\U0001F600" * 64)
        self.assertIn("127", str(caught.exception))
        self.assertIn("128", str(caught.exception))
        with self.assertRaises(ValueError):
            self.port.set_beacon_text(text="a" * 128)
        self.assertEqual(len(self.commands.beacon_calls), 1)

    def test_control_characters_are_rejected(self):
        for text in ("a\nb", "a\rb", "a\x00b"):
            with self.subTest(text=repr(text)):
                with self.assertRaises(ValueError):
                    self.port.set_beacon_text(text=text)
        self.assertEqual(self.commands.beacon_calls, [])

    def test_non_string_text_is_rejected(self):
        for value in (None, 7, b"abc"):
            with self.subTest(value=type(value).__name__):
                with self.assertRaises(ValueError):
                    self.port.set_beacon_text(text=value)
        self.assertEqual(self.commands.beacon_calls, [])


class BeaconActionTests(BeaconTestBase):
    def test_remove_all_removes_each_own_slot_in_order(self):
        self.reader.state.beacons = [
            beacon(2, 5, 6), beacon(0, 1, 2),
            beacon(1, 3, 4, mine=False, owner=1),
        ]
        result = apply_action(self.port, "remove_all_beacons", {})
        self.assertEqual(result["count"], 2)
        self.assertEqual([row["slot"] for row in result["removed"]], [0, 2])
        self.assertEqual(self.commands.beacon_calls,
                         [("remove", {"slot": 0}), ("remove", {"slot": 2})])

    def test_remove_all_without_own_beacons_is_empty_not_an_error(self):
        self.reader.state.beacons = [beacon(0, 1, 2, mine=False, owner=1)]
        result = apply_action(self.port, "remove_all_beacons", {})
        self.assertEqual(result, {"removed": [], "count": 0})
        self.assertEqual(self.commands.beacon_calls, [])

    def test_beacon_locator_validation_runs_before_the_game(self):
        result = self.server_call("remove_beacon", slot=0, cell_x=1, cell_y=2)
        self.assertTrue(result["isError"])
        self.assertEqual(result["structuredContent"]["code"], "invalid_arguments")
        self.assertEqual(self.commands.beacon_calls, [])

    def test_not_multiplayer_reaches_the_model_with_its_code(self):
        self.reader.state.game_mode = 5
        result = self.server_call("place_beacon", cell_x=1, cell_y=2)
        self.assertTrue(result["isError"])
        self.assertEqual(result["structuredContent"]["code"], "not_multiplayer")
        self.assertFalse(result["structuredContent"]["retryable"])

    def test_place_beacon_schema_requires_both_coordinates(self):
        result = self.server_call("place_beacon", cell_x=1)
        self.assertTrue(result["isError"])
        self.assertEqual(result["structuredContent"]["code"], "invalid_arguments")
        self.assertEqual(self.commands.beacon_calls, [])


def apply_action(port, name, arguments):
    """Run one built-in Action the way the tool host does."""
    from ra2yr_agent.actions import by_name

    action = by_name()[name]
    if action.validate is not None:
        action.validate(arguments)
    return action.invoke(port, arguments)


if __name__ == "__main__":
    unittest.main()
