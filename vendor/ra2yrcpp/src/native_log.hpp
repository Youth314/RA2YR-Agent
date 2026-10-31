#pragma once

#include <array>
#include <atomic>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <string>
#include <thread>

namespace ra2yrcpp::native_log {

enum class Phase { Received, Queued, Dispatch, Pending, GameBegin, GameEnd,
                   Completed, Result, Error, Dropped };
enum class Result { None, Ok, Pending, Error, Cancelled };
enum class Error { None, Parse, Request, Dispatch, Callback, Cancelled,
                   ResultDiscarded, Overflow };

// Only fixed-size, already-redacted records cross the producer boundary.
struct Event {
  std::int64_t wall_ns = 0;
  std::uint64_t mono_ns = 0;
  std::uint64_t command_id = 0;
  std::uint64_t queue_id = 0;
  std::uint64_t dropped = 0;
  std::int64_t frame = -1;
  bool has_ids = false;
  Phase phase = Phase::Error;
  Result result = Result::None;
  Error error = Error::None;
  char command[64]{};
  char trace_id[97]{};
};

class Buffer {
 public:
  static constexpr std::size_t capacity = 1024;
  bool push(const Event& event) noexcept;
  bool pop(Event& event) noexcept;
  std::uint32_t take_dropped() noexcept { return dropped_.exchange(0); }
 private:
  std::array<Event, capacity> records_{};
  std::atomic_flag gate_ = ATOMIC_FLAG_INIT;
  std::atomic<std::uint32_t> dropped_{0};
  std::size_t head_ = 0, tail_ = 0, size_ = 0;
};

struct Context {
  std::string run_id, seat, instance_id, build_id;
  std::uint32_t process_id = 0;
};

bool valid_token(const std::string& value) noexcept;
const char* command_name(const std::string& name) noexcept;
Event make_event(Phase phase, const std::string& command,
                 const std::string& trace_id, std::uint64_t command_id,
                 std::uint64_t queue_id, bool has_ids, Result result,
                 Error error, std::int64_t frame = -1) noexcept;
std::string serialize(const Context& context, const Event& event);

// Writer is used only by the background consumer (or standalone tests).
class Writer {
 public:
  Writer(std::filesystem::path logs, Context context,
         std::uint64_t file_limit = 8ULL * 1024 * 1024,
         std::uint64_t quota = 512ULL * 1024 * 1024);
  bool write(const Event& event) noexcept;
  bool stopped() const noexcept { return stopped_; }
 private:
  bool safe_tree() const;
  std::uint64_t usage() const;
  void rotate();
  void fail(const char* code) noexcept;
  std::filesystem::path logs_, directory_, file_;
  Context context_;
  std::ofstream stream_;
  std::uint64_t file_limit_, quota_, size_ = 0;
  // Quota totals cached from the last full scan; rotation invalidates them so
  // the cross-process lock never has to walk the whole tree on every append.
  std::uint64_t cached_usage_ = 0;
  bool usage_known_ = false, tree_checked_ = false;
  bool opened_ = false, stopped_ = false;
};

// Start/stop on the service thread; emit never initializes a logger or does IO.
void start() noexcept;
void stop() noexcept;
void emit(Phase phase, const std::string& command = {},
          const std::string& trace_id = {}, std::uint64_t command_id = 0,
          std::uint64_t queue_id = 0, bool has_ids = false,
          Result result = Result::None, Error error = Error::None,
          std::int64_t frame = -1) noexcept;

}  // namespace ra2yrcpp::native_log
