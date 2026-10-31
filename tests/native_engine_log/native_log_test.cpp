#include "native_log.hpp"

#include <atomic>
#include <chrono>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <new>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>

// Track allocations on the calling thread, excluding background serialization.
static thread_local std::uint64_t allocation_count = 0;
void* operator new(std::size_t size) {
  ++allocation_count;
  if (void* p = std::malloc(size ? size : 1)) return p;
  throw std::bad_alloc();
}
void* operator new[](std::size_t size) { return ::operator new(size); }
void operator delete(void* p) noexcept { std::free(p); }
void operator delete[](void* p) noexcept { std::free(p); }
void operator delete(void* p, std::size_t) noexcept { std::free(p); }
void operator delete[](void* p, std::size_t) noexcept { std::free(p); }

namespace fs = std::filesystem;
namespace nlog = ra2yrcpp::native_log;

static void require(bool ok, const char* message) {
  if (!ok) throw std::runtime_error(message);
}
static void set_env(const char* name, const std::string& value) {
#ifdef _WIN32
  _putenv_s(name, value.c_str());
#else
  if (value.empty()) unsetenv(name); else setenv(name, value.c_str(), 1);
#endif
}
static std::string contents(const fs::path& path) {
  std::ifstream input(path);
  return {std::istreambuf_iterator<char>(input), std::istreambuf_iterator<char>()};
}
static std::size_t count_lines(const fs::path& path) {
  std::ifstream input(path);
  std::string line;
  std::size_t lines = 0;
  while (std::getline(input, line)) {
    require(!line.empty() && line.front() == '{' && line.back() == '}', "JSONL framing");
    ++lines;
  }
  return lines;
}
static nlog::Context context(std::string instance = "instance") {
  return {"run", "seat", std::move(instance), "build123", 17};
}
static nlog::Event event() {
  return nlog::make_event(nlog::Phase::Completed, "ra2yrproto.commands.UnitOrder",
      "trace-123", 41, 7, true, nlog::Result::Ok, nlog::Error::None, 55);
}
static void buffer_tests() {
  nlog::Buffer buffer;
  for (std::size_t i = 0; i < nlog::Buffer::capacity; ++i) {
    auto e = event(); e.command_id = i;
    require(buffer.push(e), "1024 preallocated slots");
  }
  require(!buffer.push(event()), "full buffer must drop immediately");
  require(buffer.take_dropped() == 1 && buffer.take_dropped() == 0, "loss counter exchange");
  nlog::Event out;
  for (std::size_t i = 0; i < nlog::Buffer::capacity; ++i) {
    require(buffer.pop(out) && out.command_id == i, "buffer FIFO");
  }
  require(!buffer.pop(out), "empty buffer");
  for (int i = 0; i < 4096; ++i) {
    require(buffer.push(event()) && buffer.pop(out), "buffer wraps");
  }

  std::atomic<unsigned> done{0}, accepted{0};
  std::vector<std::thread> producers;
  for (int p = 0; p < 4; ++p) {
    producers.emplace_back([&]() {
      for (int i = 0; i < 10000; ++i) if (buffer.push(event())) ++accepted;
      ++done;
    });
  }
  unsigned consumed = 0;
  while (done.load() < 4) if (buffer.pop(out)) ++consumed;
  for (auto& p : producers) p.join();
  while (buffer.pop(out)) ++consumed;
  require(consumed == accepted && consumed + buffer.take_dropped() == 40000,
          "concurrent producers preserve bounded accepted/lost accounting");
}
static void serialization_tests() {
  require(nlog::valid_token("build.1-trace_2") &&
          nlog::valid_token(std::string(96, 'a')) &&
          !nlog::valid_token(std::string(97, 'a')) &&
          !nlog::valid_token(".") && !nlog::valid_token(".."), "shared token grammar");
  const std::string command = "ra2yrproto.commands.UnitOrder";
  const std::string trace(96, 'a');
  const auto before = allocation_count;
  auto maximum = nlog::make_event(nlog::Phase::Completed, command, trace,
      41, 7, true, nlog::Result::Ok, nlog::Error::None);
  require(allocation_count == before, "producer record construction is allocation-free");
  require(std::string(maximum.trace_id) == trace, "96-byte trace preserved");
  auto dotted = context(); dotted.build_id = "build.1";
  require(nlog::serialize(dotted, maximum).find("build.1") != std::string::npos,
          "dotted build token preserved");
  auto e = event();
  e.wall_ns = 1704067200123000000LL;
  e.mono_ns = 12345;
  const auto line = nlog::serialize(context(), e);
  require(line.find("\"schema_version\":1") != std::string::npos, "schema");
  require(line.find("2024-01-01T00:00:00.123Z") != std::string::npos, "UTC milliseconds");
  require(line.find("\"mono_ns\":12345") != std::string::npos, "monotonic clock");
  require(line.find("\"command_id\":41,\"queue_id\":7") != std::string::npos, "ACK IDs");
  require(line.find("\"frame\":55") != std::string::npos, "game frame");
  require(line.find("\"trace_id\":\"trace-123\"") != std::string::npos, "trace");
  require(line.size() <= 4096, "bounded record");
  e = nlog::make_event(nlog::Phase::Error, "secret\npassword", "secret\"injection",
      0, 7, true, nlog::Result::Error, nlog::Error::Request);
  const auto redacted = nlog::serialize(context(), e);
  require(redacted.find("secret") == std::string::npos &&
          redacted.find("password") == std::string::npos, "redaction");
  require(redacted.find("\"command\":\"unknown\"") != std::string::npos, "command whitelist");
  require(redacted.find("\"trace_id\":\"\"") != std::string::npos, "invalid trace rejected");
  require(redacted.find("\"frame\"") == std::string::npos &&
          redacted.find("\"command_id\"") == std::string::npos, "unavailable IDs omitted");
  std::cout << line << redacted;
}
static void writer_tests(const fs::path& root) {
  const auto e = event();
  const auto line = nlog::serialize(context(), e);
  const auto logs = root / "rotation";
  {
    nlog::Writer writer(logs, context(), line.size() * 2, 1024 * 1024);
    for (int i = 0; i < 13; ++i) require(writer.write(e), "rotate write");
  }
  const auto dir = logs / "run/seat/instance";
  require(count_lines(dir / "engine.jsonl") == 1, "active rollover");
  for (int i = 1; i <= 3; ++i) {
    const auto path = dir / ("engine.jsonl." + std::to_string(i));
    require(count_lines(path) == 2 && fs::file_size(path) <= line.size() * 2, "bounded rotated files");
  }
  require(!fs::exists(dir / "engine.jsonl.4"), "exactly four generations");
  const auto original = contents(dir / "engine.jsonl");
  nlog::Writer duplicate(logs, context(), line.size() * 2, 1024 * 1024);
  require(!duplicate.write(e) && duplicate.stopped(), "existing instance never overwritten");
  require(contents(dir / "engine.jsonl") == original, "preserve previous stream");

  const auto quota_logs = root / "quota";
  fs::create_directories(quota_logs / "old-run");
  const auto history = quota_logs / "old-run/history.jsonl";
  { std::ofstream out(history); out << "historical-evidence\n"; }
  const auto quota = fs::file_size(history) + line.size();
  nlog::Writer limited(quota_logs, context(), 8192, quota);
  require(limited.write(e) && !limited.write(e) && limited.stopped(), "total quota includes history");
  require(contents(history) == "historical-evidence\n", "quota never deletes history");
  nlog::Writer no_new(quota_logs, context("another"), 8192, quota);
  require(!no_new.write(e) && !fs::exists(quota_logs / "run/seat/another"), "quota prevents new files");

  const auto locked_logs = root / "locked";
  fs::create_directories(locked_logs / ".quota-lock");
  nlog::Writer locked(locked_logs, context(), 8192, 1024 * 1024);
  require(!locked.write(e) && !locked.stopped(), "busy quota lock drops without waiting");
  require(fs::exists(locked_logs / ".quota-lock"), "never release another writer lock");

#ifndef _WIN32
  const auto outside = root / "outside";
  fs::create_directory(outside);
  fs::create_directory_symlink(outside, root / "linked");
  nlog::Writer linked(root / "linked/logs", context());
  require(!linked.write(e) && !fs::exists(outside / "logs"), "symlink HOME rejected");
  fs::create_directories(root / "nested-link/logs");
  fs::create_directory_symlink(outside, root / "nested-link/logs/escape");
  nlog::Writer nested(root / "nested-link/logs", context());
  require(!nested.write(e) && !fs::exists(root / "nested-link/logs/run"), "nested link rejected");
#endif
  bool rejected = false;
  try { nlog::Writer invalid(root / "invalid", {"../escape", "seat", "instance", "build", 1}); }
  catch (...) { rejected = true; }
  require(rejected, "unsafe run rejected");
}
static void runtime_tests(const fs::path& root) {
  set_env("RA2YR_AGENT_HOME", "");
  nlog::start(); nlog::emit(nlog::Phase::Received, "UnitOrder"); nlog::stop();
  set_env("RA2YR_AGENT_HOME", (root / "runtime").string());
  set_env("RA2YR_RUN_ID", "run"); set_env("RA2YR_SEAT", "seat");
  set_env("RA2YR_BUILD_ID", "build123"); set_env("RA2YR_DIAGNOSTIC_LOG", "");
  nlog::start();
  nlog::emit(nlog::Phase::Dispatch, "UnitOrder");
  nlog::emit(nlog::Phase::Received, "GetGameState");
  nlog::emit(nlog::Phase::Result, "GetGameState", "trace", 42, 7, true, nlog::Result::Ok);
  nlog::emit(nlog::Phase::Completed, "UnitOrder", "trace", 41, 7, true, nlog::Result::Ok);
  nlog::stop();
  std::string all;
  std::size_t lines = 0;
  for (const auto& entry : fs::recursive_directory_iterator(root / "runtime/logs")) {
    if (entry.is_regular_file()) { all += contents(entry.path()); lines += count_lines(entry.path()); }
  }
  require(lines == 2 && all.find("\"phase\":\"dispatch\"") == std::string::npos,
          "default query summary and lifecycle policy");
  require(all.find("trace") != std::string::npos, "background flush on shutdown");

  set_env("RA2YR_AGENT_HOME", (root / "diagnostic").string());
  set_env("RA2YR_DIAGNOSTIC_LOG", "1");
  nlog::start();
  const std::string command = "ra2yrproto.commands.UnitOrder";
  const std::string trace = "trace.1";
  const auto before = allocation_count;
  nlog::emit(nlog::Phase::GameBegin, command, trace, 41, 7, true,
            nlog::Result::None, nlog::Error::None, 12);
  require(allocation_count == before, "game-thread emit is allocation-free");
  nlog::stop();
  lines = 0;
  for (const auto& entry : fs::recursive_directory_iterator(root / "diagnostic/logs"))
    if (entry.is_regular_file()) lines += count_lines(entry.path());
  require(lines == 1, "diagnostic mode includes fine game phases");
  set_env("RA2YR_AGENT_HOME", "");
}
int main(int argc, char** argv) {
  try {
    require(argc == 2, "pass an absolute, nonexistent test output directory");
    const fs::path root(argv[1]);
    require(root.is_absolute() && !fs::exists(root), "test output must be new and absolute");
    fs::create_directories(root);
    buffer_tests(); serialization_tests(); writer_tests(root); runtime_tests(root);
    std::cerr << "native_engine_log_test: all checks passed\n";
    return 0;
  } catch (const std::exception& e) {
    nlog::stop();
    std::cerr << "native_engine_log_test: " << e.what() << '\n';
    return 1;
  }
}
