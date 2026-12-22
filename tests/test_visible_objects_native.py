"""Native visibility flag behavior for own and non-own map objects."""

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
PARSER = ROOT / "vendor/ra2yrcpp/src/ra2/state_parser.cpp"


@unittest.skipUnless(shutil.which("c++"), "a native C++ compiler is required")
class VisibleObjectsNativeTests(unittest.TestCase):
    def test_own_live_on_map_objects_ignore_shroud_but_limbo_and_dead_do_not(self):
        source = PARSER.read_text(encoding="utf-8")
        start = source.index("void ra2::mark_visible_objects(")
        end = source.index("\n}\n", start) + 3
        parser = source[start:end]
        fixture = r'''
#include <cassert>
#include <cstdint>
#include <set>
#include <vector>

namespace ra2yrproto::ra2yr {
struct Coordinates {
  int x_ = 0, y_ = 0;
  int x() const { return x_; }
  int y() const { return y_; }
};
struct CellObject {
  std::uint32_t self_ = 0;
  std::uint32_t pointer_self() const { return self_; }
};
struct Cell {
  bool shrouded_ = true;
  std::vector<CellObject> objects_;
  bool shrouded() const { return shrouded_; }
  const std::vector<CellObject>& objects() const { return objects_; }
};
struct MapData {
  int width_ = 0, height_ = 0;
  std::vector<Cell> cells_;
  int width() const { return width_; }
  int height() const { return height_; }
  std::size_t cells_size() const { return cells_.size(); }
  const std::vector<Cell>& cells() const { return cells_; }
  const Cell& cells(int index) const { return cells_.at(index); }
};
struct House {
  bool current_player_ = false;
  std::uint32_t self_ = 0;
  bool current_player() const { return current_player_; }
  std::uint32_t self() const { return self_; }
};
struct Object {
  Coordinates coordinates_;
  std::uint32_t pointer_self_ = 0;
  std::uint32_t pointer_house_ = 0;
  int object_type_ = 0;
  int health_ = 1;
  bool on_map_ = true;
  bool in_limbo_ = false;
  std::uint32_t visibility_ = 0;
  const Coordinates& coordinates() const { return coordinates_; }
  std::uint32_t pointer_self() const { return pointer_self_; }
  std::uint32_t pointer_house() const { return pointer_house_; }
  int object_type() const { return object_type_; }
  int health() const { return health_; }
  bool on_map() const { return on_map_; }
  bool in_limbo() const { return in_limbo_; }
  std::uint32_t visibility() const { return visibility_; }
  void set_visibility(std::uint32_t value) { visibility_ = value; }
};
struct GameState {
  std::vector<House> houses_;
  std::vector<Object> objects_;
  const std::vector<House>& houses() const { return houses_; }
  std::vector<Object>* mutable_objects() { return &objects_; }
};
}

namespace ra2 {
void mark_visible_objects(ra2yrproto::ra2yr::GameState* G,
                          const ra2yrproto::ra2yr::MapData& map);
}
'''
        checks = r'''
int main() {
  using ra2yrproto::ra2yr::GameState;
  using ra2yrproto::ra2yr::MapData;
  using ra2yrproto::ra2yr::Object;
  MapData map;
  map.width_ = 4;
  map.height_ = 4;
  map.cells_.resize(16);
  GameState state;
  state.houses_.resize(2);
  state.houses_[0].current_player_ = false;
  state.houses_[0].self_ = 0x200;
  state.houses_[1].current_player_ = true;
  state.houses_[1].self_ = 0x100;
  auto object = [](std::uint32_t pointer, std::uint32_t house, int x, int y) {
    Object row;
    row.pointer_self_ = pointer;
    row.pointer_house_ = house;
    row.coordinates_ = {x, y};
    return row;
  };
  state.objects_ = {
      object(1, 0x100, 300, 300),  // own unit on a shrouded cell
      object(2, 0x200, 300, 300),  // enemy unit on the same shrouded cell
      object(3, 0x100, 600, 300),  // own building on a shrouded cell
      object(4, 0x100, 300, 800),
      object(5, 0x100, 800, 800),
      object(6, 0x100, 900, 800),
      object(7, 0x200, 900, 300),  // enemy unit on a visible cell
  };
  state.objects_[2].object_type_ = 6;
  state.objects_[3].in_limbo_ = true;
  state.objects_[4].on_map_ = false;
  state.objects_[5].health_ = 0;
  map.cells_[1 * 4 + 3].shrouded_ = false;  // object 7's cell
  ra2::mark_visible_objects(&state, map);
  assert(state.objects_[0].visibility_ == 1);
  assert(state.objects_[1].visibility_ == 2);
  assert(state.objects_[2].visibility_ == 1);
  assert(state.objects_[3].visibility_ == 2);
  assert(state.objects_[4].visibility_ == 2);
  assert(state.objects_[5].visibility_ == 2);
  assert(state.objects_[6].visibility_ == 1);
  return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            cpp = Path(directory) / "visible_objects.cpp"
            executable = Path(directory) / "visible_objects"
            cpp.write_text(fixture + parser + checks, encoding="utf-8")
            subprocess.run(
                [shutil.which("c++"), "-std=c++17", "-Wall", "-Wextra", "-Werror",
                 str(cpp), "-o", str(executable)],
                check=True)
            subprocess.run([str(executable)], check=True)


if __name__ == "__main__":
    unittest.main()
