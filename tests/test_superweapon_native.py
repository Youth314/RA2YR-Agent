"""Portable checks for the multiplayer superweapon dispatch path; never loads a game."""

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
NATIVE = ROOT / "vendor/ra2yrcpp/src"


class SuperweaponDispatchContractTests(unittest.TestCase):
    def setUp(self):
        self.source = (NATIVE / "commands_game.cpp").read_text(encoding="utf-8")
        self.context = (NATIVE / "ra2/state_context.cpp").read_text(encoding="utf-8")
        self.launch = self.source.split("auto launch_superweapon() {", 1)[1].split(
            "std::map<std::string, ra2yrcpp::command::iservice_cmd::handler_t>", 1)[0]
        self.chronosphere = self.source.split("auto launch_chronosphere() {", 1)[1].split(
            "auto launch_superweapon() {", 1)[0]

    def test_special_place_event_carries_the_super_index_and_cell(self):
        self.assertIn("} else if (ev.has_special_place()) {", self.context)
        self.assertIn("E.Data.SpecialPlace = {.ID = e.id(),", self.context)
        self.assertIn(".Location = ra2::coord_to_cell(e.location())};", self.context)

    def test_multiplayer_enqueues_the_engine_event_instead_of_firing_locally(self):
        for requirement in [
            "NETWORK_EVENT_SpecialPlace",
            "place->set_id(index)",
            "place->mutable_location()->CopyFrom(args.coordinates())",
            "ctx->add_event(event, 0U, false, false)",
            "found->Type->ArrayIndex != index",
            "out_list.count >= out_list.length",
        ]:
            self.assertIn(requirement, self.launch)
        # The direct native call stays in the single-player branch only.
        self.assertLess(self.launch.index("if (multiplayer) {"),
                        self.launch.index("HouseClass_Fire_SW::call"))
        self.assertEqual(self.launch.count("HouseClass_Fire_SW::call"), 1)

    def test_multiplayer_is_accepted_and_single_player_keeps_its_local_checks(self):
        self.assertNotIn("SessionClass::IsMultiplayer() ||", self.launch)
        self.assertIn("const bool multiplayer = SessionClass::IsMultiplayer();",
                      self.launch)
        self.assertIn("if (!multiplayer && !ra2::is_local(", self.launch)
        self.assertIn("(!multiplayer && human_count != 1)", self.launch)
        self.assertLess(self.launch.index("if (!found->Granted)"),
                        self.launch.index("if (multiplayer) {"))
        self.assertLess(self.launch.index("SuperClass_CanFire::call"),
                        self.launch.index("if (multiplayer) {"))

    def test_multiplayer_launch_requires_a_target_cell(self):
        self.assertIn("if (!args.has_coordinates())", self.launch)
        self.assertLess(self.launch.index("args.has_coordinates()"),
                        self.launch.index("NETWORK_EVENT_SpecialPlace"))

    def test_chronosphere_queues_two_ordered_events_in_multiplayer(self):
        self.assertNotIn("SessionClass::IsMultiplayer() ||", self.chronosphere)
        self.assertIn("const bool multiplayer = SessionClass::IsMultiplayer();",
                      self.chronosphere)
        self.assertIn("(!multiplayer && human_count != 1)", self.chronosphere)
        self.assertIn("ra2yrcpp::chronosphere::resolve(", self.chronosphere)
        self.assertEqual(
            self.chronosphere.count("ctx->add_event(event, 0U, false, false)"), 2)
        self.assertIn("place->set_id(pair.source_index)", self.chronosphere)
        self.assertIn("place->set_id(pair.warp_index)", self.chronosphere)
        self.assertLess(self.chronosphere.index("if (multiplayer) {"),
                        self.chronosphere.index("HouseClass_Fire_SW::call"))


if __name__ == "__main__":
    unittest.main()
