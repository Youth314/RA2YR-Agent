#pragma once

#include <cstdint>
#include <functional>
#include <mutex>
#include <stdexcept>
#include <utility>
#include <vector>

namespace ra2yrcpp::hooks_yr {

// Game-thread state, independent of the per-scenario storage and service socket.
// IDs distinguish scenarios within one service instance, not across processes.
struct MatchEvents {
  enum class Stage { idle, loading, ingame };
  Stage stage{Stage::idle};
  std::uint32_t match_id{0};

  bool loading() {
    if (stage != Stage::idle) {
      return false;
    }
    ++match_id;
    stage = Stage::loading;
    return true;
  }

  bool started() {
    if (stage == Stage::ingame) {
      return false;
    }
    if (stage == Stage::idle) {
      ++match_id;
    }
    stage = Stage::ingame;
    return true;
  }

  bool ended() {
    if (stage == Stage::idle) {
      return false;
    }
    stage = Stage::idle;
    return true;
  }
};

// Stable for the service lifetime. Stop rejects new work atomically and
// completes already accepted work as cancelled instead of silently dropping it.
class MatchWorkQueue {
 public:
  using work_t = std::function<void(bool cancelled)>;

  void push(work_t fn) {
    std::lock_guard<std::mutex> guard(mutex_);
    if (!accepting_) {
      throw std::runtime_error("no active scenario accepts game commands");
    }
    items_.push_back(std::move(fn));
  }

  void start() {
    std::lock_guard<std::mutex> guard(mutex_);
    accepting_ = true;
  }

  void stop() {
    std::vector<work_t> items;
    {
      std::lock_guard<std::mutex> guard(mutex_);
      accepting_ = false;
      items.swap(items_);
    }
    for (auto& item : items) {
      item(true);
    }
  }

  // Only the game thread consumes or changes scenario boundaries.
  void consume() {
    std::vector<work_t> items;
    {
      std::lock_guard<std::mutex> guard(mutex_);
      items.swap(items_);
    }
    for (auto& item : items) {
      item(false);
    }
  }

 private:
  std::mutex mutex_;
  bool accepting_{false};
  std::vector<work_t> items_;
};

}  // namespace ra2yrcpp::hooks_yr
