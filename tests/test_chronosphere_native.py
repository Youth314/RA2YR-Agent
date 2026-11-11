"""Portable native regression checks; never loads or mutates a game."""

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
NATIVE = ROOT / "vendor/ra2yrcpp/src"


HARNESS = r'''
#include "chronosphere.hpp"
#include <iostream>
#include <string>
#include <vector>

struct Cell { short X, Y; };
struct Type {
  char ID[24];
  int Type, ArrayIndex;
  bool PreClick, PostClick, UseChargeDrain;
  int PreDependent;
};
template <typename T> struct Vector { T* Items; int Count, Capacity; };
struct House;
struct Super {
  struct Type* Type;
  House* Owner;
  bool Granted, IsOnHold, IsCharged;
  Cell ChronoMapCoords;
};
struct House { Vector<Super*> Supers; };

int main(int argc, char** argv) {
  const std::string mode = argc > 1 ? argv[1] : "ok";
  Type source_type{"ChronoSphereSpecial", 3, 7, true, false, false, -1};
  Type warp_type{"ChronoWarpSpecial", 4, 2, false, true, false, 5};
  Super* items[6]{};
  House house{{items, 6, 6}}, other{{nullptr, 0, 0}};
  Super source{&source_type, &house, true, false, true, {-1, -1}};
  // Hidden destination need not be granted, charged, ready, or off hold.
  Super warp{&warp_type, &house, false, true, false, {-1, -1}};
  Super duplicate = source;
  items[5] = &source;
  items[1] = &warp;
  Type* type_items[8]{};
  type_items[7] = &source_type;
  type_items[2] = &warp_type;
  Vector<Type*> types{type_items, 8, 8};
  Cell source_cell{41, 52}, destination_cell{61, 72};
  if (mode == "dependency") warp_type.PreDependent = 4;
  if (mode == "negative_dependency") warp_type.PreDependent = -1;
  if (mode == "overflow_dependency") warp_type.PreDependent = 6;
  if (mode == "owner") warp.Owner = &other;
  if (mode == "source_owner") source.Owner = &other;
  if (mode == "type_index") source_type.ArrayIndex = 8;
  if (mode == "type_identity") type_items[7] = &warp_type;
  if (mode == "wrong_enum") source_type.Type = 4;
  if (mode == "wrong_id") source_type.ID[0] = 'X';
  if (mode == "source_config") source_type.PreClick = false;
  if (mode == "warp_config") warp_type.PostClick = false;
  if (mode == "charge_drain") source_type.UseChargeDrain = true;
  if (mode == "warp_charge_drain") warp_type.UseChargeDrain = true;
  if (mode == "ungranted") source.Granted = false;
  if (mode == "hold") source.IsOnHold = true;
  if (mode == "missing") items[1] = nullptr;
  if (mode == "ambiguous_source") items[0] = &duplicate;
  if (mode == "ambiguous_warp") items[0] = &warp;
  if (mode == "bad_vector") house.Supers.Capacity = 5;
  if (mode == "bad_types") types.Items = nullptr;
  std::vector<int> calls;
  std::string error;
  try {
    ra2yrcpp::chronosphere::launch(
      &house, types, source_cell, destination_cell,
      [&](Super* super) {
        if (super != &source) throw std::runtime_error("hidden CanFire called");
        return mode != "not_ready";
      },
      [&](int index, const Cell& cell) {
        calls.push_back(index);
        if (index == 5) {
          if (mode == "source_throw") throw std::runtime_error("first call threw");
          source.ChronoMapCoords = cell;
          source.IsCharged = mode == "still_charged";
          if (mode == "wrong_source_cell") source.ChronoMapCoords.X++;
          if (cell.X != 41 || cell.Y != 52) throw std::runtime_error("bad source");
        } else if (index == 1) {
          if (cell.X != 61 || cell.Y != 72) throw std::runtime_error("bad destination");
          if (mode == "destination_throw") throw 42;
        } else {
          throw std::runtime_error("enum used instead of house index");
        }
        return false; // Fire_SW's return value is not effect confirmation.
      });
  } catch (const std::exception& e) {
    error = e.what();
  }
  for (int index : calls) std::cout << index << ',';
  std::cout << '\n' << error;
}
'''


class ChronosphereNativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = shutil.which("g++") or shutil.which("clang++")
        if compiler is None:
            raise unittest.SkipTest("a host C++ compiler is needed for native helper tests")
        cls.temp = tempfile.TemporaryDirectory(prefix="chronosphere-native-")
        cls.addClassCleanup(cls.temp.cleanup)
        root = Path(cls.temp.name)
        source = root / "test.cpp"
        source.write_text(HARNESS)
        cls.binary = root / "chronosphere-test"
        subprocess.run([compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror",
                        "-I", str(NATIVE), str(source), "-o", str(cls.binary)],
                       check=True, capture_output=True, text=True)

    def run_case(self, mode):
        result = subprocess.run([str(self.binary), mode], check=True,
                                capture_output=True, text=True)
        calls, error = result.stdout.split("\n", 1)
        return [int(index) for index in calls.split(",") if index], error

    def test_two_calls_use_house_indexes_and_ignore_hidden_readiness_and_native_bool(self):
        self.assertEqual(self.run_case("ok"), ([5, 1], ""))

    def test_all_pair_validation_precedes_first_native_mutation(self):
        cases = ["dependency", "negative_dependency", "overflow_dependency",
                 "owner", "source_owner", "type_index", "type_identity",
                 "wrong_enum", "wrong_id", "source_config", "warp_config",
                 "charge_drain", "warp_charge_drain", "ungranted", "hold",
                 "not_ready", "missing", "ambiguous_source", "ambiguous_warp",
                 "bad_vector", "bad_types"]
        for case in cases:
            with self.subTest(case=case):
                calls, error = self.run_case(case)
                self.assertEqual(calls, [])
                self.assertTrue(error)
                self.assertNotIn("partial/unknown", error)

    def test_source_transition_failure_never_dispatches_destination(self):
        for case in ["still_charged", "wrong_source_cell", "source_throw"]:
            with self.subTest(case=case):
                calls, error = self.run_case(case)
                self.assertEqual(calls, [5])
                self.assertIn("partial/unknown", error)
                self.assertIn("do not automatically retry", error)

    def test_unknown_destination_exception_stays_partial_not_success(self):
        calls, error = self.run_case("destination_throw")
        self.assertEqual(calls, [5, 1])
        self.assertIn("partial/unknown", error)
        self.assertIn("do not automatically retry", error)


class ChronosphereCommandContractTests(unittest.TestCase):
    def test_environment_and_both_map_cells_are_checked_before_dispatch_helper(self):
        source = (NATIVE / "commands_game.cpp").read_text()
        body = source.split("auto launch_chronosphere() {", 1)[1].split(
            "auto launch_superweapon() {", 1)[0]
        self.assertEqual(body.count("get_gameloop_command("), 1)
        before, after = body.split("ra2yrcpp::chronosphere::launch(", 1)
        for requirement in ["ra2::is_local(", "HouseClass::CurrentPlayer.get()",
                            "human_count != 1", "house->Defeated", "house->IsObserver()",
                            "Unsorted::CurrentSWType.get() != -1",
                            "args.has_source()", "args.has_destination()",
                            "chronosphere_cell(args.source())",
                            "chronosphere_cell(args.destination())",
                            "{source, destination}", "CoordinatesLegal::call(",
                            "ra2yrcpp::chronosphere::resolve("]:
            self.assertIn(requirement, before)
        for field in ["submitted", "source_activated", "destination_dispatched"]:
            self.assertIn(f"result.set_{field}(true)", body)
        self.assertIn("launch_chronosphere()", source.split("get_commands()", 1)[1])

    def test_multiplayer_queues_two_ordered_special_place_events(self):
        source = (NATIVE / "commands_game.cpp").read_text()
        body = source.split("auto launch_chronosphere() {", 1)[1].split(
            "auto launch_superweapon() {", 1)[0]
        self.assertNotIn("SessionClass::IsMultiplayer() ||", body)
        self.assertIn("const bool multiplayer = SessionClass::IsMultiplayer();", body)
        self.assertIn("(!multiplayer && human_count != 1)", body)
        self.assertEqual(body.count("NETWORK_EVENT_SpecialPlace"), 1)
        self.assertEqual(body.count("ctx->add_event(event, 0U, false, false)"), 2)
        self.assertIn("place->set_id(pair.source_index)", body)
        self.assertIn("place->set_id(pair.warp_index)", body)
        self.assertIn("Chronosphere vector index does not match its type array index",
                      body)
        self.assertIn("out_list.count > out_list.length - 2", body)
        # The direct native pair stays on the single-player side only.
        self.assertLess(body.index("if (multiplayer) {"),
                        body.index("HouseClass_Fire_SW::call"))

    def test_proto_field_numbers_and_generic_two_stage_refusal(self):
        proto = (NATIVE / "protocol/ra2yrproto/ra2yrproto/commands_game.proto").read_text()
        body = proto.split("message LaunchChronosphere {", 1)[1].split("}", 1)[0]
        for declaration in ["Coordinates source = 1;", "Coordinates destination = 2;",
                            "bool submitted = 3;", "bool source_activated = 4;",
                            "bool destination_dispatched = 5;"]:
            self.assertIn(declaration, body)
        source = (NATIVE / "commands_game.cpp").read_text()
        generic = source.split("auto launch_superweapon() {", 1)[1]
        self.assertIn("args.superweapon() == 3 || args.superweapon() == 4", generic)
        self.assertLess(generic.index("two-stage LaunchChronosphere"),
                        generic.index("HouseClass_Fire_SW::call"))


if __name__ == "__main__":
    unittest.main()
