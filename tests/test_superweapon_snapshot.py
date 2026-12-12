"""Exercise the actual house parser with native fixtures, without a game process."""

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
PARSER = ROOT / "vendor/ra2yrcpp/src/ra2/state_parser.cpp"


@unittest.skipUnless(shutil.which("c++"), "a native C++ compiler is required")
class SuperweaponSnapshotTests(unittest.TestCase):
    def test_reused_house_replaces_powers_and_charge_state_each_frame(self):
        source = PARSER.read_text(encoding="utf-8")
        start = source.index("void ra2::parse_HouseClass(")
        end = source.index("\n}", start) + len("\n}")
        parser = source[start:end]
        fixture = r'''
#include <cassert>
#include <cstdint>
#include <vector>
using i32 = std::int32_t;
template<class T> struct DynamicVectorClass { std::vector<T> items; };
struct SuperType { int Type = 10; const char* ID = "ForceShieldSpecial"; int RechargeTime = 4500; };
struct Timer { int remaining = 4500; int GetTimeLeft() const { return remaining; } };
struct SuperClass {
  SuperType* Type;
  bool Granted = true, IsCharged = false, IsOnHold = false;
  Timer RechargeTimer;
};
struct HouseType { const char* ID = "Americans"; int ArrayIndex = 0; };
struct HouseClass {
  int ArrayIndex = 0, Balance = 0, PowerDrain = 0, PowerOutput = 0, StartingCredits = 0;
  bool IsInPlayerControl = true, Defeated = false, IsGameOver = false;
  bool IsLoser = false, IsWinner = false, IsHumanPlayer = true;
  bool Side0TechInfiltrated = false, Side1TechInfiltrated = false, Side2TechInfiltrated = false;
  const char* PlainName = "Agent";
  HouseType* Type;
  struct ColorStruct { std::uint8_t R = 0, G = 0, B = 0; } Color;
  int ColorSchemeIndex = 0;
  DynamicVectorClass<SuperClass*> Supers;
};
namespace ra2yrproto::ra2yr {
struct Power {
  int type = -1, remaining = -1, recharge = -1;
  const char* id = nullptr;
  bool granted = false, charged = false, on_hold = false;
  void set_type(int v) { type = v; }
  void set_id(const char* v) { id = v; }
  void set_granted(bool v) { granted = v; }
  void set_charged(bool v) { charged = v; }
  void set_on_hold(bool v) { on_hold = v; }
  void set_charge_remaining_frames(int v) { remaining = v; }
  void set_recharge_frames(int v) { recharge = v; }
};
struct House {
  struct Color {
    int r = -1, g = -1, b = -1;
    void set_r(int v) { r = v; }
    void set_g(int v) { g = v; }
    void set_b(int v) { b = v; }
  } color;
  int color_scheme = -1;
  std::vector<Power> powers;
  Color* mutable_color() { return &color; }
  void set_color_scheme(int v) { color_scheme = v; }
  void clear_superweapons() { powers.clear(); }
  Power* add_superweapons() { powers.emplace_back(); return &powers.back(); }
#define IGNORE(name) template<class T> void set_##name(T) {}
  IGNORE(array_index) IGNORE(current_player) IGNORE(defeated) IGNORE(is_game_over)
  IGNORE(is_loser) IGNORE(is_winner) IGNORE(money) IGNORE(power_drain)
  IGNORE(power_output) IGNORE(start_credits) IGNORE(self) IGNORE(name)
  IGNORE(faction) IGNORE(type_array_index) IGNORE(allied_infiltrated)
  IGNORE(soviet_infiltrated) IGNORE(third_infiltrated) IGNORE(is_human_player)
#undef IGNORE
};
}
namespace ra2 {
namespace abi {
template<class T> const auto& DVCIterator(DynamicVectorClass<T>* v) { return v->items; }
}
void parse_HouseClass(ra2yrproto::ra2yr::House*, const HouseClass*);
}
'''
        checks = r'''
int main() {
  HouseType house_type;
  SuperType power_type;
  SuperClass power{&power_type};
  HouseClass live;
  live.Type = &house_type;
  live.Color = {12, 34, 56};
  live.ColorSchemeIndex = 3;
  live.Supers.items = {&power, nullptr};
  ra2yrproto::ra2yr::House snapshot;
  for (int frame = 0; frame < 1000; ++frame) {
    power.RechargeTimer.remaining = 4500 - frame;
    power.IsOnHold = frame % 2;
    ra2::parse_HouseClass(&snapshot, &live);
    assert(snapshot.powers.size() == 1);
    assert(snapshot.color.r == 12);
    assert(snapshot.color.g == 34);
    assert(snapshot.color.b == 56);
    assert(snapshot.color_scheme == 3);
    assert(snapshot.powers[0].remaining == 4500 - frame);
    assert(snapshot.powers[0].on_hold == bool(frame % 2));
  }
  power.IsCharged = true;
  power.RechargeTimer.remaining = -1;
  ra2::parse_HouseClass(&snapshot, &live);
  assert(snapshot.powers.size() == 1);
  assert(snapshot.powers[0].charged);
  assert(snapshot.powers[0].remaining == 0);
  power.Granted = false;
  ra2::parse_HouseClass(&snapshot, &live);
  assert(!snapshot.powers[0].granted);
  live.Supers.items.clear();
  ra2::parse_HouseClass(&snapshot, &live);
  assert(snapshot.powers.empty());
}
'''
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            cpp = directory / "house_parser.cpp"
            executable = directory / "house_parser"
            cpp.write_text(fixture + parser + checks, encoding="utf-8")
            compiled = subprocess.run(
                [shutil.which("c++"), "-std=c++17", "-Wall", "-Wextra", str(cpp), "-o", str(executable)],
                capture_output=True, text=True, timeout=60,
            )
            self.assertEqual(compiled.returncode, 0, compiled.stderr)
            ran = subprocess.run([str(executable)], capture_output=True, text=True, timeout=10)
            self.assertEqual(ran.returncode, 0, ran.stderr)
