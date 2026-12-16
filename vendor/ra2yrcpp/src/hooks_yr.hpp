#pragma once

#include "ra2yrproto/ra2yr.pb.h"

#include "async_queue.hpp"
#include "command/is_command.hpp"
#include "config.hpp"
#include "match_events.hpp"
#include "ra2/abi.hpp"
#include "ra2/state_context.hpp"
#include "types.h"
#include "utility/sync.hpp"

#include <google/protobuf/repeated_ptr_field.h>
#include <Unsorted.h>

#include <cstddef>

#include <chrono>
#include <cstdint>
#include <cstdio>
#include <fstream>

#include <intrin.h>
#include <functional>
#include <map>
#include <memory>
#include <mutex>
#include <vector>

namespace util_command {
template <typename T>
struct ISCommand;
}

namespace ra2yrcpp::hooks_yr {

using gpb::RepeatedPtrField;

/// Append one flushed breadcrumb line to the trace file.
///
/// The trace exists so a hard process crash still shows the last callback that
/// ran: the regular log is buffered and loses its tail when the process dies.
/// One line is written and flushed per event, which is cheap enough for the
/// low-frequency hooks and keeps the file consistent without a flush thread.
inline void trace(const char* what, unsigned long long detail = 0U,
                  unsigned long long extra = 0U) {
  static std::FILE* handle = std::fopen("ra2yrcpp-trace.log", "a");
  if (handle == nullptr) {
    return;
  }
  const auto stamp = static_cast<unsigned long long>(
      std::chrono::high_resolution_clock::now().time_since_epoch().count());
  std::fprintf(handle, "%llu %s %llu %llu\n", stamp, what, detail, extra);
  std::fflush(handle);
}

/// Diagnostic switches: an empty marker file in the game directory turns a
/// subsystem off so a crash can be attributed to it without a rebuild. The
/// answer is cached on first use; creating the marker later has no effect.
inline bool event_hooks_disabled() {
  static const bool disabled =
      std::ifstream("ra2yrcpp-no-event-hooks").good();
  return disabled;
}

inline bool superweapon_hook_disabled() {
  static const bool disabled =
      std::ifstream("ra2yrcpp-no-superweapon-hook").good();
  return disabled;
}

inline bool state_save_disabled() {
  static const bool disabled = std::ifstream("ra2yrcpp-no-state-save").good();
  return disabled;
}

/// True when the calling thread's stack pointer no longer lies inside the
/// stack the thread was created with. A hook trampoline or a smashed frame
/// shows up here one frame before the wild jump.
inline bool stack_pointer_outside() {
  unsigned probe = 0U;
  const auto sp = static_cast<unsigned>(reinterpret_cast<std::uintptr_t>(&probe));
  const unsigned base = static_cast<unsigned>(__readfsdword(0x4));
  const unsigned limit = static_cast<unsigned>(__readfsdword(0x8));
  return limit != 0U && base != 0U && (sp < limit || sp >= base);
}

// Self-loader only: installed explicitly after validating the original bytes.
// Do not expose this as Syringe metadata; Syringe cannot apply that guard.
u32 __cdecl factory_product_completed(X86Regs* regs) noexcept;
u32 __cdecl insufficient_funds(X86Regs* regs) noexcept;
u32 __cdecl low_power(X86Regs* regs) noexcept;
u32 __cdecl unit_lost(X86Regs* regs) noexcept;
u32 __cdecl player_defeated(X86Regs* regs) noexcept;
u32 __cdecl building_under_attack(X86Regs* regs) noexcept;
u32 __cdecl harvester_under_attack(X86Regs* regs) noexcept;
u32 __cdecl building_destroyed(X86Regs* regs) noexcept;
u32 __cdecl superweapon_ready(X86Regs* regs) noexcept;
u32 __cdecl superweapon_launched(X86Regs* regs) noexcept;
u32 __cdecl radar_event_created(X86Regs* regs) noexcept;
u32 __cdecl building_captured(X86Regs* regs) noexcept;
u32 __cdecl building_infiltrated(X86Regs* regs) noexcept;
u32 __cdecl superweapon_detected(X86Regs* regs) noexcept;
u32 __cdecl building_sold(X86Regs* regs) noexcept;
u32 __cdecl unit_promoted_veteran(X86Regs* regs) noexcept;
u32 __cdecl unit_promoted_elite(X86Regs* regs) noexcept;

// Service-lifetime resources; scenario-specific state is reset at boundaries.
class ServiceData {
 public:
  ServiceData() = default;
  virtual ~ServiceData() = default;
};

enum class ServiceDataId : u32 {
  GAME_COMMAND = 0U,
  RECORD_TRAFFIC = 1U,
  STATE_SAVE = 2U
};

// Should this be a singleton?
struct GameDataYR {
  GameDataYR();

  ra2::abi::ABIGameMD abi;
  ra2yrproto::ra2yr::StorageValue sv;
  std::unique_ptr<ra2::StateContext> ctx{nullptr};
  util::AtomicVariable<bool> game_paused{false};
  MatchEvents match_events;
  // AcceptDefeat may be called more than once for the same house.
  std::vector<int> defeated_houses;
  // Object address -> last frame an attack event was published for it. Attack
  // notifications repeat every hit, so each object gets a quiet window.
  std::map<int, int> building_attacked_at;
  std::map<int, int> harvester_attacked_at;
  // Buildings already reported as destroyed; one event per object per match.
  std::map<int, bool> buildings_destroyed;
  // Native insufficient-funds condition is level-triggered; publish one edge
  // per low-funds period so a full AI tick cannot flood the event queue.
  bool insufficient_funds_announced{false};
};

/// Singleton
class MainData {
 public:
  void initialize_service_datas();
  GameDataYR* data();
  static MainData& get();
  static util::acquire_t<MainData, std::recursive_mutex> acquire();
  static void lock();
  static void unlock();
  std::map<ServiceDataId, std::unique_ptr<ServiceData>>& service_datas();
  void update_config(const ra2yrcpp::config::Config& cfg);

 private:
  static MainData* instance_;
  // TODO: Explain rationale behind recursive mutex
  static std::recursive_mutex lock_;
  std::unique_ptr<GameDataYR> data_;
  std::map<ServiceDataId, std::unique_ptr<ServiceData>> service_datas_;
  MainData();
  ~MainData();
};

class GameDataInterface : public ServiceData {
 public:
  using tc_t = RepeatedPtrField<ra2yrproto::ra2yr::ObjectTypeClass>;
  ra2::abi::ABIGameMD* abi();
  ra2yrproto::ra2yr::GameState* game_state();
  ra2yrproto::ra2yr::PrerequisiteGroups* prerequisite_groups();
  tc_t* type_classes();
  ra2::StateContext* get_state_context();
  GameDataYR* data();

 private:
  // NB. cyclic dependency
  GameDataYR* data_{nullptr};
};

class GameCommandData : public GameDataInterface {
 public:
  using work_t = std::function<void(bool)>;
  static constexpr auto id = ServiceDataId::GAME_COMMAND;

  GameCommandData();
  void put_work(work_t fn);
  void consume_work();
  void start_work();
  void stop_work();

  // Get global instance
  static GameCommandData* get();
  static std::unique_ptr<GameCommandData> create();

 private:
  MatchWorkQueue work;
};

template <typename T>
void get_gameloop_command(const ra2yrcpp::command::ISCommand<T>* Q,
                          std::function<void(GameCommandData*)> fn) {
  auto* ctx = GameCommandData::get();
  auto* cmd = Q->c;
  try {
    auto shared = cmd->shared_from_this();
    auto cancelled = std::make_shared<bool>(false);
    cmd->set_async_handler([ctx, fn, cancelled](auto*) {
      if (*cancelled) {
        throw std::runtime_error("scenario ended before command dispatch");
      }
      trace("cmd.begin", static_cast<unsigned long long>(Unsorted::CurrentFrame));
      try {
        fn(ctx);
      } catch (...) {
        trace("cmd.error", static_cast<unsigned long long>(Unsorted::CurrentFrame));
        throw;
      }
      trace("cmd.end", static_cast<unsigned long long>(Unsorted::CurrentFrame));
    });
    ctx->put_work([shared, cancelled](bool cancel) {
      *cancelled = cancel;
      const auto frame = static_cast<std::int64_t>(Unsorted::CurrentFrame);
      if (cancel) {
        shared->log(native_log::Phase::Error,
                    native_log::Result::Cancelled,
                    native_log::Error::Cancelled, frame);
      }
      shared->run_async_handler(frame);
    });
  } catch (...) {
    // Initial dispatch will publish its error; no async callback was accepted.
    cmd->pending().store(false);
    throw;
  }
}

};  // namespace ra2yrcpp::hooks_yr
