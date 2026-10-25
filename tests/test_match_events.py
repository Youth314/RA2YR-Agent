"""Exercise the game-thread lifecycle state machine without game resources."""

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("c++"), "a native C++ compiler is required")
class MatchEventsTests(unittest.TestCase):
    def test_scenario_boundaries_and_duplicate_callbacks(self):
        source = r'''
#include "match_events.hpp"
#include <cassert>
#include <atomic>
#include <future>
#include <thread>
using ra2yrcpp::hooks_yr::MatchEvents;
using ra2yrcpp::hooks_yr::MatchWorkQueue;
int main() {
  MatchEvents state;
  assert(!state.ended()); // startup cleanup is not a match ending
  assert(state.match_id == 0);
  assert(state.loading());
  assert(state.match_id == 1);
  assert(!state.loading());
  assert(state.started());
  assert(state.match_id == 1);
  assert(!state.started());
  assert(!state.loading()); // stale progress must not open another match
  assert(state.ended());
  assert(!state.ended());
  assert(state.loading());
  assert(state.match_id == 2);
  assert(state.ended()); // aborted loading still closes its own epoch
  assert(!state.ended());
  assert(state.started()); // a save/load path may omit loading callbacks
  assert(state.match_id == 3);
  assert(state.stage == MatchEvents::Stage::ingame);
  assert(!state.started());
  assert(state.ended());
  assert(state.stage == MatchEvents::Stage::idle);

  MatchWorkQueue work;
  bool rejected = false;
  try { work.push([](bool) { assert(false); }); }
  catch (const std::runtime_error&) { rejected = true; }
  assert(rejected);
  work.start();
  int ran = 0, cancelled = 0;
  work.push([&](bool cancel) { cancel ? ++cancelled : ++ran; });
  work.consume();
  assert(ran == 1 && cancelled == 0);
  work.push([&](bool cancel) { cancel ? ++cancelled : ++ran; });
  work.push([&](bool cancel) { cancel ? ++cancelled : ++ran; });
  work.stop();
  assert(ran == 1 && cancelled == 2);
  work.stop();
  work.consume();
  assert(ran == 1 && cancelled == 2); // no stale command can run next match
  rejected = false;
  try { work.push([](bool) { assert(false); }); }
  catch (const std::runtime_error&) { rejected = true; }
  assert(rejected);
  work.start();
  work.push([&](bool cancel) { assert(!cancel); ++ran; });
  work.consume();
  assert(ran == 2 && cancelled == 2);
  work.stop();

  // Race service-thread enqueue with the game-thread exit boundary. Every
  // accepted callback must terminate once, and none may run in the next match.
  work.start();
  std::atomic<int> accepted{0}, completed{0};
  std::promise<void> first;
  auto ready = first.get_future();
  std::thread sender([&] {
    for (int i = 0; i < 1000; ++i) {
      try {
        work.push([&](bool cancel) { assert(cancel); ++completed; });
        ++accepted;
      } catch (const std::runtime_error&) {}
      if (i == 0) { first.set_value(); }
    }
  });
  ready.wait();
  work.stop();
  sender.join();
  assert(accepted > 0 && accepted == completed);
  work.start();
  work.consume();
  assert(accepted == completed);
}
'''
        with tempfile.TemporaryDirectory(prefix="ra2yr-match-events-") as directory:
            binary = Path(directory) / "match-events"
            compiled = subprocess.run(
                [shutil.which("c++"), "-std=c++17", "-pthread", "-Wall", "-Wextra", "-Werror",
                 "-I", str(ROOT / "vendor/ra2yrcpp/src"), "-x", "c++", "-",
                 "-o", str(binary)], input=source, text=True, capture_output=True)
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
            result = subprocess.run([str(binary)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
