#include "native_log.hpp"

#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <iomanip>
#include <limits>
#include <sstream>
#include <stdexcept>
#ifdef _WIN32
#include <windows.h>
#else
#include <unistd.h>
#endif

namespace ra2yrcpp::native_log {
namespace {
namespace fs = std::filesystem;
static_assert(std::atomic<std::uint32_t>::is_always_lock_free,
              "game-thread counters must not acquire hidden locks");
Buffer buffer;
std::atomic<std::uint32_t> enabled{0}, running{0};
std::atomic<std::uint32_t> diagnostic{0}, exited{1};
// Deliberately process-lifetime on abnormal exit. There is no static thread
// destructor/join under the Windows loader lock; explicit stop owns reclamation.
std::thread* consumer = nullptr;

std::uint64_t monotonic_ns() noexcept {
  return std::chrono::duration_cast<std::chrono::nanoseconds>(
      std::chrono::steady_clock::now().time_since_epoch()).count();
}
std::string env(const char* key) {
  const char* value = std::getenv(key);
  return value ? value : "";
}
const char* phase_name(Phase p) {
  switch (p) {
    case Phase::Received: return "received";
    case Phase::Queued: return "work_queued";
    case Phase::Dispatch: return "dispatch";
    case Phase::Pending: return "game_callback_pending";
    case Phase::GameBegin: return "game_callback_begin";
    case Phase::GameEnd: return "game_callback_end";
    case Phase::Completed: return "completed";
    case Phase::Result: return "result_collected";
    case Phase::Error: return "error";
    case Phase::Dropped: return "log_dropped";
  }
  return "unknown";
}
const char* result_name(Result r) {
  switch (r) {
    case Result::Ok: return "ok";
    case Result::Pending: return "pending";
    case Result::Error: return "error";
    case Result::Cancelled: return "cancelled";
    default: return "none";
  }
}
const char* error_name(Error e) {
  switch (e) {
    case Error::Parse: return "parse_failed";
    case Error::Request: return "request_failed";
    case Error::Dispatch: return "dispatch_failed";
    case Error::Callback: return "callback_failed";
    case Error::Cancelled: return "scenario_cancelled";
    case Error::ResultDiscarded: return "result_discarded";
    case Error::Overflow: return "buffer_overflow_or_contention";
    default: return "none";
  }
}
bool unsafe(const fs::path& path) {
  const auto status = fs::symlink_status(path);
  if (fs::is_symlink(status)) return true;
#ifdef _WIN32
  const auto attrs = GetFileAttributesW(path.c_str());
  if (attrs != INVALID_FILE_ATTRIBUTES &&
      (attrs & FILE_ATTRIBUTE_REPARSE_POINT)) return true;
#endif
  return false;
}
void check_components(const fs::path& path) {
  fs::path current;
  for (const auto& part : path) {
    if (part == ".." || part == "~") throw std::runtime_error("unsafe path");
    current /= part;
    if (unsafe(current)) throw std::runtime_error("unsafe path");
  }
}
// Shared with the other log writers. A crashed owner's stale lock is never
// removed automatically: diagnostics may drop, but never bypass quota locking.
class QuotaLock {
 public:
  explicit QuotaLock(const fs::path& logs) : path_(logs / ".quota-lock") {
    held_ = fs::create_directory(path_);
  }
  ~QuotaLock() {
    if (held_) { std::error_code ec; fs::remove(path_, ec); }
  }
  bool held() const { return held_; }
 private:
  fs::path path_;
  bool held_ = false;
};
}  // namespace

bool Buffer::push(const Event& event) noexcept {
  if (gate_.test_and_set(std::memory_order_acquire)) {
    dropped_.fetch_add(1, std::memory_order_relaxed);
    return false;
  }
  const bool ok = size_ < capacity;
  if (ok) {
    records_[tail_] = event;
    tail_ = (tail_ + 1) % capacity;
    ++size_;
  } else {
    dropped_.fetch_add(1, std::memory_order_relaxed);
  }
  gate_.clear(std::memory_order_release);
  return ok;
}
bool Buffer::pop(Event& event) noexcept {
  if (gate_.test_and_set(std::memory_order_acquire)) return false;
  const bool ok = size_ != 0;
  if (ok) {
    event = records_[head_];
    head_ = (head_ + 1) % capacity;
    --size_;
  }
  gate_.clear(std::memory_order_release);
  return ok;
}

bool valid_token(const std::string& value) noexcept {
  if (value.empty() || value.size() > 96 || value == "." || value == "..")
    return false;
  for (unsigned char c : value) {
    if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
          (c >= '0' && c <= '9') || c == '-' || c == '_' || c == '.')) return false;
  }
  return true;
}
const char* command_name(const std::string& name) noexcept {
  static const char* names[] = {
      "ClickEvent", "UnitCommand", "GetGameState", "InspectConfiguration",
      "MissionClicked", "AddEvent", "PlaceQuery", "AddMessage", "ReadValue",
      "ListBuildable", "ExperimentalHouseControl", "UnitOrder", "ProduceOrder",
      "PlaceBuilding", "BuildingRepair", "SetPrimaryFactory", "SetRallyPoint",
      "LaunchChronosphere", "LaunchSuperweapon", "ProductionControl",
      "StoreValue", "GetSystemState", "GetValue"};
  constexpr char prefix[] = "ra2yrproto.commands.";
  const char* short_name = name.c_str();
  if (name.compare(0, sizeof(prefix) - 1, prefix) == 0)
    short_name += sizeof(prefix) - 1;
  for (const auto* known : names)
    if (std::strcmp(short_name, known) == 0) return known;
  return "unknown";
}
Event make_event(Phase phase, const std::string& command,
                 const std::string& trace, std::uint64_t id,
                 std::uint64_t queue, bool has_ids, Result result,
                 Error error, std::int64_t frame) noexcept {
  Event e;
  e.wall_ns = std::chrono::duration_cast<std::chrono::nanoseconds>(
      std::chrono::system_clock::now().time_since_epoch()).count();
  e.mono_ns = monotonic_ns();
  e.phase = phase; e.result = result; e.error = error;
  e.command_id = id; e.queue_id = queue; e.has_ids = has_ids; e.frame = frame;
  std::strcpy(e.command, command_name(command));
  if (valid_token(trace)) std::memcpy(e.trace_id, trace.c_str(), trace.size() + 1);
  return e;
}

std::string serialize(const Context& c, const Event& e) {
  // All strings below are fixed literals or validated ASCII identifiers. There
  // is deliberately no free-form message, exception, or parameter interface.
  auto token = [](const std::string& v) { return valid_token(v) ? v : "unknown"; };
  const auto seconds = static_cast<std::time_t>(e.wall_ns / 1000000000);
  std::tm utc{};
#ifdef _WIN32
  gmtime_s(&utc, &seconds);
#else
  gmtime_r(&seconds, &utc);
#endif
  std::ostringstream out;
  out << "{\"schema_version\":1,\"wall_time\":\""
      << std::put_time(&utc, "%Y-%m-%dT%H:%M:%S") << '.'
      << std::setfill('0') << std::setw(3) << (e.wall_ns / 1000000 % 1000)
      << "Z\",\"mono_ns\":" << e.mono_ns
      << ",\"run_id\":\"" << token(c.run_id) << "\",\"seat\":\"" << token(c.seat)
      << "\",\"process_id\":" << c.process_id
      << ",\"instance_id\":\"" << token(c.instance_id)
      << "\",\"build_id\":\"" << token(c.build_id)
      << "\",\"trace_id\":\"" << (valid_token(e.trace_id) ? e.trace_id : "")
      << "\",\"component\":\"engine\",\"phase\":\"" << phase_name(e.phase)
      << "\",\"command\":\"" << command_name(e.command) << '"';
  if (e.has_ids) {
    if (e.command_id) out << ",\"command_id\":" << e.command_id;
    out << ",\"queue_id\":" << e.queue_id;
  }
  if (e.frame >= 0) out << ",\"frame\":" << e.frame;
  out << ",\"result\":\"" << result_name(e.result)
      << "\",\"error_code\":\"" << error_name(e.error) << '"';
  if (e.dropped) out << ",\"dropped_count\":" << e.dropped;
  out << "}\n";
  return out.str();
}

Writer::Writer(fs::path logs, Context context, std::uint64_t limit,
               std::uint64_t quota)
    : logs_(std::move(logs)), context_(std::move(context)),
      file_limit_(limit), quota_(quota) {
  if (!logs_.is_absolute() || !valid_token(context_.run_id) ||
      !valid_token(context_.seat) || !valid_token(context_.instance_id) ||
      !limit || !quota) throw std::runtime_error("invalid log context");
  directory_ = logs_ / context_.run_id / context_.seat / context_.instance_id;
  file_ = directory_ / "engine.jsonl";
}
bool Writer::safe_tree() const {
  check_components(directory_);
  for (const auto& entry : fs::recursive_directory_iterator(logs_)) {
    if (unsafe(entry.path())) return false;
  }
  return true;
}
std::uint64_t Writer::usage() const {
  std::uint64_t total = 0;
  for (const auto& entry : fs::recursive_directory_iterator(logs_)) {
    if (entry.is_regular_file()) {
      const auto size = entry.file_size();
      if (size > std::numeric_limits<std::uint64_t>::max() - total)
        return std::numeric_limits<std::uint64_t>::max();
      total += size;
    }
  }
  return total;
}
void Writer::fail(const char* code) noexcept {
  if (!stopped_) std::fprintf(stderr, "ra2yr engine log: %s\n", code);
  stopped_ = true;
  stream_.close();
}
void Writer::rotate() {
  stream_.close();
  // Only this instance's four-file stream is rotated, never another run.
  fs::remove(directory_ / "engine.jsonl.3");
  for (int i = 2; i >= 1; --i) {
    auto old = directory_ / ("engine.jsonl." + std::to_string(i));
    if (fs::exists(old)) fs::rename(old, directory_ / ("engine.jsonl." + std::to_string(i + 1)));
  }
  fs::rename(file_, directory_ / "engine.jsonl.1");
  size_ = 0;
}
bool Writer::write(const Event& event) noexcept {
  if (stopped_) return false;
  try {
    const auto line = serialize(context_, event);
    if (line.size() > 4096 || line.size() > file_limit_) {
      fail("record_limit"); return false;
    }
    check_components(directory_);
    fs::create_directories(logs_);
    QuotaLock lock(logs_);
    if (!lock.held()) return false;
    if (!safe_tree()) { fail("unsafe_path"); return false; }
    const auto used = usage();
    if (used >= quota_ || line.size() > quota_ - used) {
      fail("quota_exhausted"); return false;
    }
    if (!opened_) {
      // A previous process's diagnostics are evidence, not append targets.
      if (fs::exists(directory_)) { fail("instance_exists"); return false; }
      fs::create_directories(directory_);
      opened_ = true;
    }
    if (size_ && size_ + line.size() > file_limit_) rotate();
    if (!stream_.is_open()) stream_.open(file_, std::ios::binary | std::ios::app);
    stream_ << line;
    stream_.flush();
    if (!stream_) { fail("write_failed"); return false; }
    size_ += line.size();
    return true;
  } catch (...) { fail("io_failed"); return false; }
}

void start() noexcept {
  if (consumer != nullptr) return;
  try {
#ifdef _WIN32
    const wchar_t* home = _wgetenv(L"RA2YR_AGENT_HOME");
    fs::path root = home ? fs::path(home) : fs::path();
    const auto pid = static_cast<std::uint32_t>(GetCurrentProcessId());
#else
    fs::path root(env("RA2YR_AGENT_HOME"));
    const auto pid = static_cast<std::uint32_t>(getpid());
#endif
    if (root.empty()) return;
    if (!root.is_absolute()) throw std::runtime_error("invalid home");
    const auto instance = std::to_string(pid) + "-" + std::to_string(monotonic_ns());
    Context context{env("RA2YR_RUN_ID"), env("RA2YR_SEAT"), instance,
                    env("RA2YR_BUILD_ID"), pid};
    if (context.run_id.empty()) context.run_id = instance;
    if (context.seat.empty()) context.seat = "default";
    if (context.build_id.empty()) context.build_id = "unknown";
    diagnostic = env("RA2YR_DIAGNOSTIC_LOG") == "1";
    // Validate before publishing enabled; Writer performs all IO on its thread.
    Writer validate(root / "logs", context);
    running.store(1);
    exited.store(0);
    consumer = new std::thread([root, context]() {
      try {
        Writer writer(root / "logs", context);
        std::uint64_t lost = 0;
        for (;;) {
          Event event;
          bool any = false;
          // A bounded batch prevents continuous producers delaying shutdown.
          for (std::size_t i = 0; i < Buffer::capacity && buffer.pop(event); ++i) {
            any = true;
            if (!writer.write(event)) ++lost;
          }
          lost += buffer.take_dropped();
          if (lost) {
            auto notice = make_event(Phase::Dropped, {}, {}, 0, 0, false,
                                     Result::Error, Error::Overflow);
            notice.dropped = lost;
            if (writer.write(notice)) lost = 0;
          }
          if (!running.load() && !any) break;
          std::this_thread::sleep_for(std::chrono::milliseconds(10));
        }
        if (lost) std::fprintf(stderr, "ra2yr engine log: records_dropped=%llu\n",
                              static_cast<unsigned long long>(lost));
      } catch (...) { std::fprintf(stderr, "ra2yr engine log: writer_failed\n"); }
      exited.store(1, std::memory_order_release);
    });
    enabled.store(1, std::memory_order_release);
  } catch (...) { std::fprintf(stderr, "ra2yr engine log: start_failed\n"); }
}
void stop() noexcept {
  enabled.store(0, std::memory_order_release);
  running.store(0);
  if (consumer == nullptr) return;
  // Only the explicit service shutdown path may wait, never DllMain or a
  // game-loop producer. A stuck filesystem cannot hold up service teardown.
  const auto deadline = std::chrono::steady_clock::now() + std::chrono::milliseconds(250);
  while (!exited.load(std::memory_order_acquire) &&
         std::chrono::steady_clock::now() < deadline)
    std::this_thread::sleep_for(std::chrono::milliseconds(1));
  if (exited.load(std::memory_order_acquire)) {
    consumer->join();
    delete consumer;
    consumer = nullptr;
  }
  // On timeout retain process-lifetime state and forbid a replacement consumer.
  // The outstanding writer may finish, but no new producer can use this stream.
}
void emit(Phase phase, const std::string& command, const std::string& trace,
          std::uint64_t id, std::uint64_t queue, bool has_ids,
          Result result, Error error, std::int64_t frame) noexcept {
  if (!enabled.load(std::memory_order_acquire)) return;
  if (!diagnostic && error == Error::None) {
    if (phase == Phase::Dispatch || phase == Phase::GameBegin || phase == Phase::GameEnd)
      return;
    const auto* name = command_name(command);
    const bool query = std::strcmp(name, "GetGameState") == 0 ||
        std::strcmp(name, "GetSystemState") == 0 || std::strcmp(name, "ReadValue") == 0 ||
        std::strcmp(name, "InspectConfiguration") == 0 || std::strcmp(name, "GetValue") == 0 ||
        std::strcmp(name, "ListBuildable") == 0;
    if (query && phase != Phase::Result) return;
  }
  buffer.push(make_event(phase, command, trace, id, queue, has_ids, result, error, frame));
}
}  // namespace ra2yrcpp::native_log
