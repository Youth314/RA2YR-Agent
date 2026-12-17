#include "hooks_yr.hpp"

#include "ra2yrproto/commands_yr.pb.h"
#include "ra2yrproto/ra2yr.pb.h"

#include "auto_thread.hpp"
#include "commands_game.hpp"
#include "constants.hpp"
#include "hook.hpp"
#include "instrumentation_service.hpp"
#include "logging.hpp"
#include "protocol/helpers.hpp"
#include "ra2/abi.hpp"
#include "ra2/state_context.hpp"
#include "ra2/state_parser.hpp"
#include "ra2/yrpp_export.hpp"
#include "ra2yrcpp.hpp"
#include "types.h"

#include <SessionClass.h>

#ifndef NDEBUG
#include "win32/windows_debug.hpp"
#endif

#include <fmt/core.h>
#include <google/protobuf/repeated_ptr_field.h>

#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#include <algorithm>
#include <chrono>
#include <iostream>
#include <map>
#include <memory>
#include <mutex>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#ifdef _MSC_VER
#pragma section(".syhks00", read, write)
#endif

using hook::HookEntry;

using namespace ra2yrcpp::hooks_yr;
using namespace std::chrono_literals;

GameDataYR::GameDataYR() {
  ctx = std::make_unique<ra2::StateContext>(&abi, &sv);
}

ra2::abi::ABIGameMD* GameDataInterface::abi() { return &data()->abi; }

ra2yrproto::ra2yr::GameState* GameDataInterface::game_state() {
  return data()->sv.mutable_game_state();
}

GameDataInterface::tc_t* GameDataInterface::type_classes() {
  return data()->sv.mutable_initial_game_state()->mutable_object_types();
}

ra2::StateContext* GameDataInterface::get_state_context() {
  return data()->ctx.get();
}

ra2yrcpp::hooks_yr::GameDataYR* GameDataInterface::data() {
  if (data_ == nullptr) {
    data_ = MainData::get().data();
  }
  return data_;
}

void MainData::update_config(const ra2yrcpp::config::Config& C) {
  auto& cfg = ra2yrcpp::Main::get()->config();
  // TODO: Figure out other way to indicate "disabled" state. Currently client can only
  // disable map data parsing by setting this to a high value.
  if (C.c().parse_map_data_interval > 0U) {
    cfg.set_parse_map_data_interval(C.c().parse_map_data_interval);
  }
  cfg.set_single_step(C.c().single_step);
}

ra2yrproto::ra2yr::PrerequisiteGroups*
GameDataInterface::prerequisite_groups() {
  return data()->sv.mutable_initial_game_state()->mutable_prerequisite_groups();
}

template <typename T>
static T* get_service_data() {
  return reinterpret_cast<T*>(MainData::get().service_datas().at(T::id).get());
}

struct StateSave : public GameDataInterface {
  ra2yrcpp::protocol::MessageOstream out;
  utility::worker_util<std::shared_ptr<ra2yrproto::ra2yr::GameState>> work;
  ra2yrproto::ra2yr::GameState* initial_state;
  std::vector<ra2::Cell> cells;
  std::string record_path;


  static constexpr auto id = ServiceDataId::STATE_SAVE;

  StateSave(std::shared_ptr<std::ostream> record_stream, std::string path)
      : out(record_stream, true),
        work([this](const auto& w) { this->serialize_state(*w.get()); }, 10U),
        initial_state(nullptr), record_path(std::move(path)) {}

  void serialize_state(const ra2yrproto::ra2yr::GameState& G) {
    if (out.os == nullptr && !record_path.empty()) {
      // Completed scenarios form concatenated gzip members, supported by the
      // protocol reader; a later match must not truncate the earlier recording.
      out = ra2yrcpp::protocol::MessageOstream(std::make_shared<std::ofstream>(
          record_path, std::ios_base::out | std::ios_base::binary | std::ios_base::app), true);
    }
    if (out.os != nullptr) {
      if (!out.write(G)) {
        throw std::runtime_error("write_message");
      }
    }
  }

  void update_MapData(
      ra2yrproto::ra2yr::MapData* M,
      const RepeatedPtrField<ra2yrproto::ra2yr::Cell>& difference) {
    for (const auto& c : difference) {
      M->mutable_cells()->at(c.index()).CopyFrom(c);
    }
  }

  std::shared_ptr<ra2yrproto::ra2yr::GameState> state_to_protobuf(
      const bool do_type_classes = false, const bool copy_for_recording = true) {
    auto* sval = &data()->sv;
    auto* gbuf = sval->mutable_game_state();

    // put load stages
    gbuf->mutable_load_progresses()->CopyFrom(
        sval->load_state().load_progresses());

    gbuf->clear_object_types();
    gbuf->clear_prerequisite_groups();

    // Parse type classes only once
    if (do_type_classes) {
      ra2::parse_AbstractTypeClasses(type_classes(), abi());
      ra2::parse_prerequisiteGroups(prerequisite_groups());
      gbuf->mutable_object_types()->CopyFrom(*type_classes());
      gbuf->mutable_prerequisite_groups()->CopyFrom(*prerequisite_groups());
    }

    gbuf->set_crc(EventClass::CurrentFrameCRC);
    gbuf->set_current_frame(Unsorted::CurrentFrame);
    gbuf->set_tech_level(Game::TechLevel);
    // Beacons only exist on the multiplayer engine path, so the mode decides
    // whether a beacon reading means anything at all.
    gbuf->set_game_mode(static_cast<int>(SessionClass::Instance->GameMode));
    ra2::parse_HouseClasses(gbuf);
    ra2::parse_Beacons(gbuf, abi());
    ra2::parse_Objects(gbuf, abi());
    ra2::parse_Factories(gbuf->mutable_factories());
    ra2::parse_MatchScores(gbuf);

    gbuf->set_stage(ra2yrproto::ra2yr::LoadStage::STAGE_INGAME);

    // Initialize MapData
    if (gbuf->current_frame() > 0U && sval->map_data().cells_size() == 0U) {
      ra2::parse_MapData(sval->mutable_map_data(), MapClass::Instance.get(),
                         abi());
    }

    if (cells.empty() && gbuf->current_frame() > 0U) {
      auto valid_cells = ra2::get_valid_cells(MapClass::Instance.get());
      cells = std::vector<ra2::Cell>(valid_cells.size());
    }

    // Parse cells
    if (!cells.empty() &&
        (gbuf->current_frame() %
             ra2yrcpp::Main::get()->config().c().parse_map_data_interval ==
         0U)) {
      gbuf->clear_cells_difference();
      ra2::parse_map(&cells, MapClass::Instance.get(),
                     gbuf->mutable_cells_difference());
      update_MapData(sval->mutable_map_data(), gbuf->cells_difference());
    }

    ra2::mark_visible_objects(gbuf, sval->map_data());
    ra2::update_object_diff(gbuf, sval->mutable_object_diff());

    if (initial_state == nullptr) {
      initial_state = data()->sv.mutable_initial_game_state();
      initial_state->CopyFrom(*gbuf);
    }

    ra2::parse_EventLists(gbuf, sval->mutable_event_buffer(),
                          cfg::EVENT_BUFFER_SIZE);

    if (!copy_for_recording) {
      return nullptr;
    }
    return std::make_shared<ra2yrproto::ra2yr::GameState>(*gbuf);
  }

  static std::unique_ptr<StateSave> create(std::string record_path) {
    std::shared_ptr<std::ofstream> record_out = nullptr;
    if (!record_path.empty()) {
      iprintf("record state to {}", record_path);
      record_out = std::make_shared<std::ofstream>(
          record_path, std::ios_base::out | std::ios_base::binary);
    }
    return std::make_unique<StateSave>(record_out, std::move(record_path));
  }

  void finish_recording() {
    // Run after all queued snapshots on the recording worker, never race it.
    work.push(nullptr, [this](auto&) {
      out.s_g.reset();
      out.s_o.reset();
      out.os.reset();
    });
  }

  void reset_scenario() {
    initial_state = nullptr;
    cells.clear();
    ra2::reset_map_parse_state();
  }

  void execute() {
    // The worker only feeds the recorder, so an unrecorded match keeps the
    // snapshot in place instead of deep-copying it once per frame.
    const bool recording = !record_path.empty();
    auto st = state_to_protobuf(type_classes()->empty(), recording);
    if (st != nullptr) {
      work.push(st);
    }
  }

  static StateSave* get() { return get_service_data<StateSave>(); }
};

struct SaveTrafficData : ServiceData {
  static constexpr ServiceDataId id = ServiceDataId::RECORD_TRAFFIC;
  using writer_t = std::shared_ptr<ra2yrcpp::protocol::MessageOstream>;
  writer_t out;
  std::string record_path;
  bool recording_active{true};

  struct packet_buffer {
    void* data;
    i32 size;  // set to -1 on error
    // these indicate just the packet direction: if receiving, source=1, if
    // sending, destination=1
    u32 source;
    u32 destination;
  };

  SaveTrafficData(writer_t out, std::string path)
      : out(out), record_path(std::move(path)) {}

  void start_recording() { recording_active = true; }
  void finish_recording() {
    recording_active = false;
    out.reset();
  }

  packet_buffer recv_buffer(const X86Regs* cpu_state) {
    return {reinterpret_cast<void*>(cpu_state->ebp + 0x3f074),
            static_cast<i32>(cpu_state->esi), 1U, 0U};
  }

  packet_buffer send_buffer(const X86Regs* cpu_state) {
    return {reinterpret_cast<void*>(cpu_state->ecx),
            static_cast<i32>(cpu_state->eax), 0U, 1U};
  }

  void write_packet(u32 source, u32 dest, const void* buf, std::size_t len) {
    // dprintf("source={} dest={}, buf={}, len={}", source, dest, buf, len);
    if (!recording_active || record_path.empty()) {
      return;
    }
    if (out == nullptr) {
      out = std::make_shared<ra2yrcpp::protocol::MessageOstream>(
          std::make_shared<std::ofstream>(record_path,
              std::ios_base::out | std::ios_base::binary | std::ios_base::app), true);
    }
    ra2yrproto::ra2yr::TunnelPacket P;
    P.set_source(source);
    P.set_destination(dest);
    P.mutable_data()->assign(static_cast<const char*>(buf), len);
    if (!out->write(P)) {
      throw std::runtime_error("write_packet failed");
    }
  }

  void write_packet(packet_buffer b) {
    if (b.size > 0) {
      write_packet(b.source, b.destination, b.data, b.size);
    }
  }

  static std::unique_ptr<SaveTrafficData> create(std::string traffic_out) {
    writer_t out = nullptr;
    if (!traffic_out.empty()) {
      out = std::make_shared<ra2yrcpp::protocol::MessageOstream>(
          std::make_shared<std::ofstream>(
              traffic_out, std::ios_base::out | std::ios_base::binary),
          true);
      iprintf("record traffic to {}", traffic_out);
    }

    return std::make_unique<SaveTrafficData>(out, std::move(traffic_out));
  }

  static SaveTrafficData* get() { return get_service_data<SaveTrafficData>(); }
};

void MainData::initialize_service_datas() {
  const auto& C = ra2yrcpp::Main::get()->config().c();
  service_datas_.try_emplace(ServiceDataId::STATE_SAVE,
                             StateSave::create(C.record_filename));
  service_datas_.try_emplace(ServiceDataId::GAME_COMMAND,
                             GameCommandData::create());
  service_datas_.try_emplace(ServiceDataId::RECORD_TRAFFIC,
                             SaveTrafficData::create(C.traffic_filename));
}

GameCommandData::GameCommandData() = default;

void GameCommandData::put_work(work_t fn) { work.push(std::move(fn)); }

void GameCommandData::consume_work() { work.consume(); }

void GameCommandData::start_work() { work.start(); }

void GameCommandData::stop_work() { work.stop(); }

GameCommandData* GameCommandData::get() {
  return get_service_data<GameCommandData>();
}

std::unique_ptr<GameCommandData> GameCommandData::create() {
  return std::make_unique<GameCommandData>();
}

MainData* MainData::instance_ = nullptr;
std::recursive_mutex MainData::lock_;

MainData::MainData() : data_(std::make_unique<GameDataYR>()) {}

MainData& MainData::get() {
  if (instance_ == nullptr) {
    instance_ = new MainData();
  }
  return *instance_;
}

GameDataYR* MainData::data() { return data_.get(); }

void MainData::lock() { lock_.lock(); }

void MainData::unlock() { lock_.unlock(); }

std::map<ServiceDataId, std::unique_ptr<ServiceData>>&
MainData::service_datas() {
  return service_datas_;
}

util::acquire_t<MainData, std::recursive_mutex> MainData::acquire() {
  return util::acquire(&get(), &lock_);
}

namespace {

bool valid_house(const HouseClass* house) {
  if (house == nullptr) {
    return false;
  }
  // Loading/cleanup can leave CurrentPlayer pointing at a retired house. Check
  // membership before dereferencing that pointer, not only its stored index.
  for (int index = 0; index < HouseClass::Array->Count; ++index) {
    if ((*HouseClass::Array)[index] == house) {
      return house->ArrayIndex == index;
    }
  }
  return false;
}

void publish_game_event(const ra2yrproto::GameEvent& event) {
  auto* service = ra2yrcpp::Main::get()->service_;
  if (service != nullptr) {
    (void)service->publish_event(event);
  }
}

void publish_match_event(const char* name, const char* stage,
                         const char* result = nullptr) {
  auto* data = MainData::get().data();
  ra2yrproto::GameEvent event;
  event.set_event(name);
  event.set_frame(std::max(0, static_cast<int>(Unsorted::CurrentFrame)));
  auto* fields = event.mutable_data()->mutable_fields();
  (*fields)["match_id"].set_number_value(data->match_events.match_id);
  (*fields)["stage"].set_string_value(stage);
  if (valid_house(HouseClass::CurrentPlayer.get())) {
    (*fields)["house_id"].set_number_value(HouseClass::CurrentPlayer->ArrayIndex);
  }
  if (result != nullptr) {
    (*fields)["result"].set_string_value(result);
  }
  publish_game_event(event);
}

// Names the sidebar line a factory belongs to, or nullptr when it is not one of
// the owner's primary factories. Buildings keep their own BuildCat fallback in
// the completion hook, so this is only used for unit products.
const char* production_line(const HouseClass* owner, const FactoryClass* factory) {
  if (owner == nullptr || factory == nullptr) {
    return nullptr;
  }
  if (factory == owner->Primary_ForInfantry) {
    return "infantry";
  }
  if (factory == owner->Primary_ForVehicles) {
    return "vehicles";
  }
  if (factory == owner->Primary_ForShips) {
    return "naval";
  }
  if (factory == owner->Primary_ForAircraft) {
    return "aircraft";
  }
  return nullptr;
}

/// Copies a product's rule ID and name. WhatAmI is vtable slot 11 in this build,
/// so the shared ABI call is used instead of the YRpp virtual shorthand.
bool product_type(const TechnoClass* product, ra2::abi::ABIGameMD* abi,
                  std::string* id, std::string* name) {
  if (product == nullptr) {
    return false;
  }
  const AbstractTypeClass* type = nullptr;
  switch (ra2::abi::AbstractClass_WhatAmI::call(
      abi, reinterpret_cast<AbstractClass*>(const_cast<TechnoClass*>(product)))) {
    case AbstractType::Building:
      type = static_cast<const BuildingClass*>(product)->Type;
      break;
    case AbstractType::Infantry:
      type = static_cast<const InfantryClass*>(product)->Type;
      break;
    case AbstractType::Unit:
      type = static_cast<const UnitClass*>(product)->Type;
      break;
    case AbstractType::Aircraft:
      type = static_cast<const AircraftClass*>(product)->Type;
      break;
    default:
      return false;
  }
  if (type == nullptr) {
    return false;
  }
  *id = std::string(type->ID, strnlen(type->ID, sizeof(type->ID)));
  *name = std::string(type->Name, strnlen(type->Name, sizeof(type->Name)));
  return true;
}

namespace {

//: Outcome the game decided while the match was still running. The engine clears
//: IsWinner when the victory delay expires, so the exit frame alone cannot tell
//: a win from an abort; this latch is sampled every frame instead.
enum class MatchOutcome { pending, won, lost };
MatchOutcome g_match_outcome = MatchOutcome::pending;

void reset_match_outcome() {
  g_match_outcome = MatchOutcome::pending;
}

void publish_match_outcome(const HouseClass* player, const char* result) {
  if (!valid_house(player) || result == nullptr) {
    return;
  }
  ra2yrproto::GameEvent event;
  event.set_event("match_outcome");
  event.set_frame(Unsorted::CurrentFrame);
  auto* fields = event.mutable_data()->mutable_fields();
  (*fields)["house_id"].set_number_value(player->ArrayIndex);
  (*fields)["result"].set_string_value(result);
  publish_game_event(event);
}

void sample_match_outcome(HouseClass* player) {
  if (!valid_house(player) || g_match_outcome != MatchOutcome::pending) {
    return;
  }
  if (player->IsWinner) {
    g_match_outcome = MatchOutcome::won;
    publish_match_outcome(player, "won");
  } else if (player->IsLoser || player->Defeated || player->IsGiverUpper ||
             player->IsResigner) {
    g_match_outcome = MatchOutcome::lost;
    publish_match_outcome(player, "lost");
  }
}

const char* match_outcome_name(MatchOutcome outcome) {
  switch (outcome) {
    case MatchOutcome::won:
      return "won";
    case MatchOutcome::lost:
      return "lost";
    default:
      return "unknown";
  }
}

}  // namespace

void prepare_match(MainData* main) {
  trace("match.prepare");
  auto* data = main->data();
  reset_match_outcome();
  // The command queue and recording sinks live for the entire service lifetime.
  // Cancel callbacks before invalidating their scenario data; never run them in
  // the next match and never truncate the existing recording streams.
  GameCommandData::get()->stop_work();
  ra2yrcpp::commands_game::ui_sequence_reset("scenario changed");
  StateSave::get()->reset_scenario();
  SaveTrafficData::get()->start_recording();
  data->sv.Clear();
  data->ctx = std::make_unique<ra2::StateContext>(&data->abi, &data->sv);
  data->defeated_houses.clear();
  data->building_attacked_at.clear();
  data->harvester_attacked_at.clear();
  data->buildings_destroyed.clear();
  data->insufficient_funds_announced = false;
}

}  // namespace

u32 __cdecl ra2yrcpp::hooks_yr::insufficient_funds(X86Regs* regs) noexcept {
  trace("hook insufficient_funds",
        regs == nullptr ? 0U
                       : static_cast<unsigned long long>(regs->esi),
        regs == nullptr ? 0U
                       : static_cast<unsigned long long>(regs->esp));
  // 0x4F8B74 is after the native HouseClass::AI money check; EAX still holds
  // Available_Money and ESI is the local House. Avoid calling Available_Money
  // from this early AI path.
  try {
    if (regs == nullptr) {
      return 0U;
    }
    auto* data = MainData::get().data();
    if (data == nullptr || data->match_events.stage != MatchEvents::Stage::ingame) {
      return 0U;
    }
    const auto* owner = reinterpret_cast<const HouseClass*>(regs->esi);
    if (!valid_house(owner) || owner != HouseClass::CurrentPlayer.get()) {
      return 0U;
    }
    const int money = static_cast<int>(regs->eax);
    if (money >= 100) {
      data->insufficient_funds_announced = false;
      return 0U;
    }
    int factory_count = 0;
    auto* factories = FactoryClass::Array.get();
    if (factories != nullptr) {
      for (int index = 0; index < factories->Count; ++index) {
        const auto* factory = factories->Items[index];
        if (factory != nullptr && factory->Owner == owner) {
          ++factory_count;
        }
      }
    }
    if (factory_count <= 0) {
      data->insufficient_funds_announced = false;
      return 0U;
    }
    if (data->insufficient_funds_announced) {
      return 0U;
    }
    data->insufficient_funds_announced = true;
    ra2yrproto::GameEvent event;
    event.set_event("insufficient_funds");
    event.set_frame(Unsorted::CurrentFrame);
    auto* fields = event.mutable_data()->mutable_fields();
    (*fields)["house_id"].set_number_value(owner->ArrayIndex);
    (*fields)["money"].set_number_value(money);
    (*fields)["factory_count"].set_number_value(factory_count);
    publish_game_event(event);
  } catch (...) {
    OutputDebugStringA("ra2yrcpp: insufficient_funds callback failed\n");
  }
  return 0U;
}

u32 __cdecl ra2yrcpp::hooks_yr::low_power(X86Regs* regs) noexcept {
  trace("hook low_power",
        regs == nullptr ? 0U
                       : static_cast<unsigned long long>(regs->esi),
        regs == nullptr ? 0U
                       : static_cast<unsigned long long>(regs->esp));
  // 0x4F8D02 is the native one-shot low-power gate in HouseClass::AI. ESI is
  // the local House; 0xA8F040 is the engine's already-announced latch.
  try {
    if (regs == nullptr) {
      return 0U;
    }
    auto* data = MainData::get().data();
    if (data == nullptr || data->match_events.stage != MatchEvents::Stage::ingame) {
      return 0U;
    }
    const auto* owner = reinterpret_cast<const HouseClass*>(regs->esi);
    if (!valid_house(owner) || owner != HouseClass::CurrentPlayer.get()) {
      return 0U;
    }
    const auto* announced = reinterpret_cast<const int*>(0xA8F040);
    if (announced == nullptr || *announced != 0 ||
        owner->PowerDrain == 0 || owner->PowerOutput >= owner->PowerDrain) {
      return 0U;
    }
    ra2yrproto::GameEvent event;
    event.set_event("low_power");
    event.set_frame(Unsorted::CurrentFrame);
    auto* fields = event.mutable_data()->mutable_fields();
    (*fields)["house_id"].set_number_value(owner->ArrayIndex);
    (*fields)["power_output"].set_number_value(owner->PowerOutput);
    (*fields)["power_drain"].set_number_value(owner->PowerDrain);
    publish_game_event(event);
  } catch (...) {
    OutputDebugStringA("ra2yrcpp: low_power callback failed\n");
  }
  return 0U;
}

u32 __cdecl ra2yrcpp::hooks_yr::unit_lost(X86Regs* regs) noexcept {
  trace("hook unit_lost",
        regs == nullptr ? 0U
                       : static_cast<unsigned long long>(regs->esi),
        regs == nullptr ? 0U
                       : static_cast<unsigned long long>(regs->esp));
  // The native local UnitLost branch, immediately before RadarEvent::Create.
  // Original push ecx / mov ecx,7 have executed; ESI retains the dying techno.
  try {
    if (regs == nullptr) {
      return 0U;
    }
    const auto* object = reinterpret_cast<const TechnoClass*>(regs->esi);
    const auto* owner = HouseClass::CurrentPlayer.get();
    if (object == nullptr || !valid_house(owner) || object->Owner != owner ||
        Unsorted::CurrentFrame < 0) {
      return 0U;
    }
    const TechnoTypeClass* type = nullptr;
    const char* kind = nullptr;
    auto* abi = &MainData::get().data()->abi;
    switch (ra2::abi::AbstractClass_WhatAmI::call(
        abi, reinterpret_cast<AbstractClass*>(const_cast<TechnoClass*>(object)))) {
      case AbstractType::Unit:
        type = static_cast<const UnitClass*>(object)->Type;
        kind = "vehicle";
        break;
      case AbstractType::Infantry:
        type = static_cast<const InfantryClass*>(object)->Type;
        kind = "infantry";
        break;
      case AbstractType::Aircraft:
        type = static_cast<const AircraftClass*>(object)->Type;
        kind = "aircraft";
        break;
      default:
        return 0U;
    }
    if (type == nullptr) {
      return 0U;
    }
    ra2yrproto::GameEvent event;
    event.set_event("unit_lost");
    event.set_frame(Unsorted::CurrentFrame);
    auto* fields = event.mutable_data()->mutable_fields();
    (*fields)["house_id"].set_number_value(owner->ArrayIndex);
    (*fields)["type_id"].set_string_value(
        std::string(type->ID, strnlen(type->ID, sizeof(type->ID))));
    (*fields)["type_name"].set_string_value(
        std::string(type->Name, strnlen(type->Name, sizeof(type->Name))));
    (*fields)["kind"].set_string_value(kind);
    const auto& location = object->Location;
    (*fields)["cell_x"].set_number_value(location.X / 256);
    (*fields)["cell_y"].set_number_value(location.Y / 256);
    publish_game_event(event);
  } catch (...) {
    OutputDebugStringA("ra2yrcpp: unit_lost callback failed\n");
  }
  return 0U;
}

u32 __cdecl ra2yrcpp::hooks_yr::player_defeated(X86Regs* regs) noexcept {
  trace("hook player_defeated",
        regs == nullptr ? 0U
                       : static_cast<unsigned long long>(regs->esi),
        regs == nullptr ? 0U
                       : static_cast<unsigned long long>(regs->esp));
  // AcceptDefeat has just stored Defeated=true at [ESI+0x1F5].
  try {
    if (regs == nullptr) {
      return 0U;
    }
    const auto* house = reinterpret_cast<const HouseClass*>(regs->esi);
    auto* data = MainData::get().data();
    if (!valid_house(house) || !house->Defeated || Unsorted::CurrentFrame < 0 ||
        data->match_events.stage != MatchEvents::Stage::ingame) {
      return 0U;
    }
    auto& seen = data->defeated_houses;
    if (std::find(seen.begin(), seen.end(), house->ArrayIndex) != seen.end()) {
      return 0U;
    }
    seen.push_back(house->ArrayIndex);
    ra2yrproto::GameEvent event;
    event.set_event("player_defeated");
    event.set_frame(Unsorted::CurrentFrame);
    auto* fields = event.mutable_data()->mutable_fields();
    (*fields)["house_id"].set_number_value(house->ArrayIndex);
    (*fields)["is_local"].set_bool_value(house == HouseClass::CurrentPlayer.get());
    publish_game_event(event);
  } catch (...) {
    OutputDebugStringA("ra2yrcpp: player_defeated callback failed\n");
  }
  return 0U;
}

namespace {

//: Attack notifications repeat on every hit, so each object keeps a quiet window.
constexpr int BUILDING_ATTACK_QUIET_FRAMES = 45;
constexpr int HARVESTER_ATTACK_QUIET_FRAMES = 90;

/// Leptons to a cell index, rounding toward negative infinity.
int to_cell(int leptons) {
  return leptons >= 0 ? leptons / 256 : -((-leptons + 255) / 256);
}

/// Records one publication; false while the object is still inside its window.
bool publish_window(std::map<int, int>* seen, int key, int window) {
  const int frame = static_cast<int>(Unsorted::CurrentFrame);
  const auto found = seen->find(key);
  if (found != seen->end() && frame - found->second < window) {
    return false;
  }
  (*seen)[key] = frame;
  return true;
}

/// Own objects only, and only while a match is running.
bool publishable(GameDataYR* data, const HouseClass* house) {
  return data != nullptr && valid_house(house) &&
         house == HouseClass::CurrentPlayer.get() &&
         Unsorted::CurrentFrame >= 0 &&
         data->match_events.stage == MatchEvents::Stage::ingame;
}

/// Radar notifications worth exposing on top of the dedicated events.
///
/// RadarEventType 0-2 (Combat, Noncombat, DropZone) only come from map
/// triggers, and 3, 4, 6 and 7 already have building_under_attack,
/// harvester_under_attack, unit_ready and unit_lost, so the rest is published
/// as `radar_event`.
bool publishable_radar_event(int type) {
  switch (static_cast<RadarEventType>(type)) {
    case RadarEventType::EnemySensed:
    case RadarEventType::UnitRepaired:
    case RadarEventType::BuildingInfiltrated:
    case RadarEventType::BuildingCaptured:
    case RadarEventType::BeaconPlaced:
    case RadarEventType::SuperweaponDetected:
    case RadarEventType::SuperweaponActivated:
    case RadarEventType::BridgeRepaired:
    case RadarEventType::GarrisonAbandoned:
    case RadarEventType::AllyBaseAttacked:
      return true;
    default:
      return false;
  }
}

}  // namespace

u32 __cdecl ra2yrcpp::hooks_yr::building_under_attack(X86Regs* regs) noexcept {
  trace("hook building_under_attack",
        regs == nullptr ? 0U
                       : static_cast<unsigned long long>(regs->esi),
        regs == nullptr ? 0U
                       : static_cast<unsigned long long>(regs->esp));
  // 0x4F93E0 is HouseClass::BuildingUnderAttack. Its eight-byte prologue loads
  // the building argument into ESI; ECX still holds the notified house. No
  // attacker argument exists, so nothing about the enemy can leak here.
  try {
    if (regs == nullptr) {
      return 0U;
    }
    auto* data = MainData::get().data();
    const auto* house = reinterpret_cast<const HouseClass*>(regs->ecx);
    const auto* building = reinterpret_cast<const BuildingClass*>(regs->esi);
    if (building == nullptr || !publishable(data, house)) {
      return 0U;
    }
    const auto* type = building->Type;
    if (type == nullptr) {
      return 0U;
    }
    const int key = static_cast<int>(reinterpret_cast<uintptr_t>(building));
    if (!publish_window(&data->building_attacked_at, key,
                        BUILDING_ATTACK_QUIET_FRAMES)) {
      return 0U;
    }
    ra2yrproto::GameEvent event;
    event.set_event("building_under_attack");
    event.set_frame(Unsorted::CurrentFrame);
    auto* fields = event.mutable_data()->mutable_fields();
    (*fields)["house_id"].set_number_value(house->ArrayIndex);
    (*fields)["type_id"].set_string_value(
        std::string(type->ID, strnlen(type->ID, sizeof(type->ID))));
    (*fields)["type_name"].set_string_value(
        std::string(type->Name, strnlen(type->Name, sizeof(type->Name))));
    (*fields)["cell_x"].set_number_value(to_cell(building->Location.X));
    (*fields)["cell_y"].set_number_value(to_cell(building->Location.Y));
    publish_game_event(event);
  } catch (...) {
    OutputDebugStringA("ra2yrcpp: building_under_attack callback failed\n");
  }
  return 0U;
}

u32 __cdecl ra2yrcpp::hooks_yr::harvester_under_attack(X86Regs* regs) noexcept {
  trace("hook harvester_under_attack",
        regs == nullptr ? 0U
                       : static_cast<unsigned long long>(regs->esi),
        regs == nullptr ? 0U
                       : static_cast<unsigned long long>(regs->esp));
  // 0x7384DC sits inside the damage path after the engine's own checks: the
  // object is a harvester and its owner is the current player. ESI is that unit.
  try {
    if (regs == nullptr) {
      return 0U;
    }
    auto* data = MainData::get().data();
    const auto* unit = reinterpret_cast<const UnitClass*>(regs->esi);
    if (unit == nullptr || !publishable(data, unit->Owner)) {
      return 0U;
    }
    const auto* type = unit->Type;
    if (type == nullptr) {
      return 0U;
    }
    const int key = static_cast<int>(reinterpret_cast<uintptr_t>(unit));
    if (!publish_window(&data->harvester_attacked_at, key,
                        HARVESTER_ATTACK_QUIET_FRAMES)) {
      return 0U;
    }
    ra2yrproto::GameEvent event;
    event.set_event("harvester_under_attack");
    event.set_frame(Unsorted::CurrentFrame);
    auto* fields = event.mutable_data()->mutable_fields();
    (*fields)["house_id"].set_number_value(unit->Owner->ArrayIndex);
    (*fields)["type_id"].set_string_value(
        std::string(type->ID, strnlen(type->ID, sizeof(type->ID))));
    (*fields)["type_name"].set_string_value(
        std::string(type->Name, strnlen(type->Name, sizeof(type->Name))));
    (*fields)["kind"].set_string_value("vehicle");
    (*fields)["cell_x"].set_number_value(to_cell(unit->Location.X));
    (*fields)["cell_y"].set_number_value(to_cell(unit->Location.Y));
    publish_game_event(event);
  } catch (...) {
    OutputDebugStringA("ra2yrcpp: harvester_under_attack callback failed\n");
  }
  return 0U;
}





u32 __cdecl ra2yrcpp::hooks_yr::building_captured(X86Regs* regs) noexcept {
  trace("hook building_captured",
        regs == nullptr ? 0U
                       : static_cast<unsigned long long>(regs->esi),
        regs == nullptr ? 0U
                       : static_cast<unsigned long long>(regs->esp));
  // 0x4483FB is BuildingClass::ChangeOwner after the announce/human gate.
  // ESI is the building, EBX is the new owner, [ESI+0x21c] is the old owner.
  try {
    if (regs == nullptr) {
      return 0U;
    }
    auto* data = MainData::get().data();
    if (data == nullptr || data->match_events.stage != MatchEvents::Stage::ingame) {
      return 0U;
    }
    const auto* building = reinterpret_cast<const BuildingClass*>(regs->esi);
    auto* new_owner = reinterpret_cast<HouseClass*>(regs->ebx);
    if (building == nullptr || !valid_house(new_owner)) {
      return 0U;
    }
    const auto* old_owner = building->Owner;
    const auto* current = HouseClass::CurrentPlayer.get();
    if (!valid_house(old_owner) || !valid_house(current) ||
        (old_owner != current && new_owner != current)) {
      return 0U;
    }
    const auto* type = building->Type;
    if (type == nullptr) {
      return 0U;
    }
    ra2yrproto::GameEvent event;
    event.set_event("building_captured");
    event.set_frame(Unsorted::CurrentFrame);
    auto* fields = event.mutable_data()->mutable_fields();
    (*fields)["old_house_id"].set_number_value(old_owner->ArrayIndex);
    (*fields)["new_house_id"].set_number_value(new_owner->ArrayIndex);
    (*fields)["type_id"].set_string_value(
        std::string(type->ID, strnlen(type->ID, sizeof(type->ID))));
    (*fields)["type_name"].set_string_value(
        std::string(type->Name, strnlen(type->Name, sizeof(type->Name))));
    (*fields)["cell_x"].set_number_value(to_cell(building->Location.X));
    (*fields)["cell_y"].set_number_value(to_cell(building->Location.Y));
    (*fields)["tech_building"].set_bool_value(type->NeedsEngineer);
    (*fields)["role"].set_string_value(
        old_owner == current ? "old_owner" : "new_owner");
    publish_game_event(event);
  } catch (...) {
    OutputDebugStringA("ra2yrcpp: building_captured callback failed\n");
  }
  return 0U;
}


namespace {

// The engine's infiltration routine (FUN_004571e0) branches on the building
// type flags itself: Radar, PowerBonus, Storage and SuperWeapon decide which
// effect it applies, so classification follows those flags instead of a
// type-id table. A battle lab has no such flag, so it stays an id check.
const char* infiltration_effect(const BuildingTypeClass* type) {
  if (type == nullptr || type->ID == nullptr) {
    return "unknown";
  }
  if (type->Radar) {
    // Radar towers, the Allied Air Force Command and Yuri's Psychic Sensor
    // reset the owner's shroud: the explored map turns black again.
    return "radar";
  }
  if (type->PowerBonus > 0) {
    return "power";
  }
  if (type->Storage > 0) {
    return "cash";
  }
  if (type->GDIBarracks || type->NODBarracks || type->YuriBarracks) {
    // Every infantry produced from now on leaves the barracks at veteran.
    return "infantry_veteran";
  }
  if (type->WeaponsFactory) {
    // Every vehicle produced from now on leaves the factory at veteran.
    return "vehicle_veteran";
  }
  const std::string id(type->ID, strnlen(type->ID, sizeof(type->ID)));
  if (id == "GATECH" || id == "NATECH" || id == "YATECH") {
    // A battle lab unlocks its owner's hidden units.
    return "unlock";
  }
  if (type->SuperWeapon >= 0 || type->SuperWeapon2 >= 0) {
    return "superweapon";
  }
  return "unknown";
}

}  // namespace

u32 __cdecl ra2yrcpp::hooks_yr::building_infiltrated(X86Regs* regs) noexcept {
  trace("hook building_infiltrated",
        regs == nullptr ? 0U
                       : static_cast<unsigned long long>(regs->edi),
        regs == nullptr ? 0U
                       : static_cast<unsigned long long>(regs->esp));
  // 0x457234 is after RadarEventClass::Create(9) accepted the local
  // notification. EBP is the building; EDI is the infiltrator HouseClass*.
  try {
    if (regs == nullptr || (regs->eax & 0xFF) == 0) {
      return 0U;
    }
    auto* data = MainData::get().data();
    if (data == nullptr || data->match_events.stage != MatchEvents::Stage::ingame) {
      return 0U;
    }
    const auto* building = reinterpret_cast<const BuildingClass*>(regs->ebp);
    auto* infiltrator = reinterpret_cast<HouseClass*>(regs->edi);
    if (building == nullptr || !valid_house(building->Owner) ||
        !valid_house(infiltrator)) {
      return 0U;
    }
    const auto* current = HouseClass::CurrentPlayer.get();
    if (!valid_house(current) ||
        (building->Owner != current && infiltrator != current)) {
      return 0U;
    }
    const auto* type = building->Type;
    if (type == nullptr) {
      return 0U;
    }
    ra2yrproto::GameEvent event;
    event.set_event("building_infiltrated");
    event.set_frame(Unsorted::CurrentFrame);
    auto* fields = event.mutable_data()->mutable_fields();
    (*fields)["owner_house_id"].set_number_value(building->Owner->ArrayIndex);
    (*fields)["infiltrator_house_id"].set_number_value(infiltrator->ArrayIndex);
    (*fields)["type_id"].set_string_value(
        std::string(type->ID, strnlen(type->ID, sizeof(type->ID))));
    (*fields)["type_name"].set_string_value(
        std::string(type->Name, strnlen(type->Name, sizeof(type->Name))));
    (*fields)["cell_x"].set_number_value(to_cell(building->Location.X));
    (*fields)["cell_y"].set_number_value(to_cell(building->Location.Y));
    (*fields)["role"].set_string_value(
        building->Owner == current ? "owner" : "infiltrator");
    (*fields)["effect"].set_string_value(infiltration_effect(type));
    publish_game_event(event);
  } catch (...) {
    OutputDebugStringA("ra2yrcpp: building_infiltrated callback failed\n");
  }
  return 0U;
}

u32 __cdecl ra2yrcpp::hooks_yr::superweapon_detected(X86Regs* regs) noexcept {
  trace("hook superweapon_detected",
        regs == nullptr ? 0U
                       : static_cast<unsigned long long>(regs->ebp),
        regs == nullptr ? 0U
                       : static_cast<unsigned long long>(regs->esp));
  // 0x4468AD is the superweapon-detection block of
  // BuildingClass::OnConstructionComplete. EBP is the building.
  try {
    if (regs == nullptr) {
      return 0U;
    }
    auto* data = MainData::get().data();
    if (data == nullptr || data->match_events.stage != MatchEvents::Stage::ingame) {
      return 0U;
    }
    const auto* building = reinterpret_cast<const BuildingClass*>(regs->ebp);
    if (building == nullptr) {
      return 0U;
    }
    const auto* type = building->Type;
    // Only the six HUD superweapons are reported. Buildings whose primary
    // slot holds a support power or another skill (for example a Tech
    // Airport or Battle Lab) are not superweapon-detection facts.
    if (type == nullptr) {
      return 0U;
    }
    const int sw_index = type->SuperWeapon;
    if (sw_index != 0 && sw_index != 1 && sw_index != 2 && sw_index != 3 &&
        sw_index != 7 && sw_index != 9) {
      return 0U;
    }
    if (!valid_house(building->Owner)) {
      return 0U;
    }
    const auto* current = HouseClass::CurrentPlayer.get();
    // Call the engine function through the ABI stub: YRpp's inline
    // IsAlliedWith is a JMP_THIS body that rewrites the caller's stack frame
    // and is unsafe when the compiler inlines it without a frame pointer.
    if (!valid_house(current) || building->Owner == current ||
        ra2::abi::House_IsAlliedWith::call(
            &data->abi,
            reinterpret_cast<std::uintptr_t>(
                const_cast<HouseClass*>(current)),
            building->Owner->ArrayIndex)) {
      return 0U;
    }
    ra2yrproto::GameEvent event;
    event.set_event("superweapon_detected");
    event.set_frame(Unsorted::CurrentFrame);
    auto* fields = event.mutable_data()->mutable_fields();
    (*fields)["owner_house_id"].set_number_value(building->Owner->ArrayIndex);
    (*fields)["type_id"].set_string_value(
        std::string(type->ID, strnlen(type->ID, sizeof(type->ID))));
    (*fields)["type_name"].set_string_value(
        std::string(type->Name, strnlen(type->Name, sizeof(type->Name))));
    (*fields)["cell_x"].set_number_value(to_cell(building->Location.X));
    (*fields)["cell_y"].set_number_value(to_cell(building->Location.Y));
    (*fields)["sw_type"].set_number_value(type->SuperWeapon);
    (*fields)["list_index"].set_number_value(type->SuperWeapon);
    publish_game_event(event);
  } catch (...) {
    OutputDebugStringA("ra2yrcpp: superweapon_detected callback failed\n");
  }
  return 0U;
}

u32 __cdecl ra2yrcpp::hooks_yr::building_sold(X86Regs* regs) noexcept {
  trace("hook building_sold",
        regs == nullptr ? 0U
                       : static_cast<unsigned long long>(regs->ebp),
        regs == nullptr ? 0U
                       : static_cast<unsigned long long>(regs->esp));
  // 0x449CDB is the local completed-sale branch immediately before the native
  // EVA_StructureSold call. EBP is the building.
  try {
    if (regs == nullptr) {
      return 0U;
    }
    auto* data = MainData::get().data();
    const auto* building = reinterpret_cast<const BuildingClass*>(regs->ebp);
    if (building == nullptr || !publishable(data, building->Owner)) {
      return 0U;
    }
    const auto* type = building->Type;
    if (type == nullptr) {
      return 0U;
    }
    ra2yrproto::GameEvent event;
    event.set_event("building_sold");
    event.set_frame(Unsorted::CurrentFrame);
    auto* fields = event.mutable_data()->mutable_fields();
    (*fields)["type_id"].set_string_value(
        std::string(type->ID, strnlen(type->ID, sizeof(type->ID))));
    (*fields)["type_name"].set_string_value(
        std::string(type->Name, strnlen(type->Name, sizeof(type->Name))));
    (*fields)["cell_x"].set_number_value(to_cell(building->Location.X));
    (*fields)["cell_y"].set_number_value(to_cell(building->Location.Y));
    publish_game_event(event);
  } catch (...) {
    OutputDebugStringA("ra2yrcpp: building_sold callback failed\n");
  }
  return 0U;
}


namespace {

void publish_unit_promoted(X86Regs* regs, const char* rank) {
  if (regs == nullptr) {
    return;
  }
  auto* data = MainData::get().data();
  const auto* unit = reinterpret_cast<const TechnoClass*>(regs->esi);
  if (unit == nullptr || !publishable(data, unit->Owner)) {
    return;
  }
  const TechnoTypeClass* type = nullptr;
  auto* abi = &data->abi;
  switch (ra2::abi::AbstractClass_WhatAmI::call(
      abi, reinterpret_cast<AbstractClass*>(const_cast<TechnoClass*>(unit)))) {
    case AbstractType::Unit:
      type = static_cast<const UnitClass*>(unit)->Type;
      break;
    case AbstractType::Infantry:
      type = static_cast<const InfantryClass*>(unit)->Type;
      break;
    case AbstractType::Aircraft:
      type = static_cast<const AircraftClass*>(unit)->Type;
      break;
    default:
      return;
  }
  if (type == nullptr) {
    return;
  }
  ra2yrproto::GameEvent event;
  event.set_event("unit_promoted");
  event.set_frame(Unsorted::CurrentFrame);
  auto* fields = event.mutable_data()->mutable_fields();
  (*fields)["house_id"].set_number_value(unit->Owner->ArrayIndex);
  (*fields)["type_id"].set_string_value(
      std::string(type->ID, strnlen(type->ID, sizeof(type->ID))));
  (*fields)["type_name"].set_string_value(
      std::string(type->Name, strnlen(type->Name, sizeof(type->Name))));
  (*fields)["cell_x"].set_number_value(to_cell(unit->Location.X));
  (*fields)["cell_y"].set_number_value(to_cell(unit->Location.Y));
  (*fields)["rank"].set_string_value(rank);
  publish_game_event(event);
}

}  // namespace

u32 __cdecl ra2yrcpp::hooks_yr::unit_promoted_veteran(X86Regs* regs) noexcept {
  trace("hook unit_promoted_veteran",
        regs == nullptr ? 0U
                       : static_cast<unsigned long long>(regs->esi),
        regs == nullptr ? 0U
                       : static_cast<unsigned long long>(regs->esp));
  try {
    publish_unit_promoted(regs, "veteran");
  } catch (...) {
    OutputDebugStringA("ra2yrcpp: unit_promoted_veteran callback failed\n");
  }
  return 0U;
}

u32 __cdecl ra2yrcpp::hooks_yr::unit_promoted_elite(X86Regs* regs) noexcept {
  trace("hook unit_promoted_elite",
        regs == nullptr ? 0U
                       : static_cast<unsigned long long>(regs->esi),
        regs == nullptr ? 0U
                       : static_cast<unsigned long long>(regs->esp));
  try {
    publish_unit_promoted(regs, "elite");
  } catch (...) {
    OutputDebugStringA("ra2yrcpp: unit_promoted_elite callback failed\n");
  }
  return 0U;
}

u32 __cdecl ra2yrcpp::hooks_yr::superweapon_launched(
    X86Regs* regs) noexcept {
  trace("hook superweapon_launched",
        regs == nullptr ? 0U
                       : static_cast<unsigned long long>(regs->ecx),
        regs == nullptr ? 0U
                       : static_cast<unsigned long long>(regs->esp));
  // 0x6CC390 is SuperClass::Launch, the per-type effect dispatcher every launch
  // goes through. ECX is the SuperClass. The target cell is deliberately not
  // published: a player only learns where a super landed once it takes effect.
  try {
    if (regs == nullptr) {
      return 0U;
    }
    auto* data = MainData::get().data();
    const auto* super = reinterpret_cast<const SuperClass*>(regs->ecx);
    if (super == nullptr || data == nullptr ||
        Unsorted::CurrentFrame < 0 ||
        data->match_events.stage != MatchEvents::Stage::ingame) {
      return 0U;
    }
    const auto* owner = super->Owner;
    if (!valid_house(owner)) {
      return 0U;
    }
    const auto* type = super->Type;
    if (type == nullptr) {
      return 0U;
    }
    ra2yrproto::GameEvent event;
    event.set_event("superweapon_launched");
    event.set_frame(Unsorted::CurrentFrame);
    auto* fields = event.mutable_data()->mutable_fields();
    (*fields)["house_id"].set_number_value(owner->ArrayIndex);
    (*fields)["type"].set_number_value(
        static_cast<int>(type->Type));
    const int type_index = static_cast<int>(type->Type);
    // Type 3 is only source-cell selection; it can be cancelled and is not a
    // confirmed launch. Type 4 is the target/commit stage.
    if (type_index == 3) {
      return 0U;
    }
    (*fields)["id"].set_string_value(
        std::string(type->ID, strnlen(type->ID, sizeof(type->ID))));
    publish_game_event(event);
  } catch (...) {
    OutputDebugStringA("ra2yrcpp: superweapon_launched callback failed\n");
  }
  return 0U;
}

u32 __cdecl ra2yrcpp::hooks_yr::superweapon_ready(X86Regs* regs) noexcept {
  trace("hook superweapon_ready",
        regs == nullptr ? 0U
                       : static_cast<unsigned long long>(regs->esi),
        regs == nullptr ? 0U
                       : static_cast<unsigned long long>(regs->esp));
  // 0x6CBDD7 runs after the engine's own "is this our player" gate and before
  // the per-type announcement dispatch. ESI is the SuperClass and EAX holds the
  // superweapon type, so the readiness transition is already decided here.
  try {
    if (regs == nullptr) {
      return 0U;
    }
    auto* data = MainData::get().data();
    const auto* super = reinterpret_cast<const SuperClass*>(regs->esi);
    const auto type_index = static_cast<int>(regs->eax);
    if (super == nullptr || type_index < 0 || type_index > 11 ||
        !publishable(data, super->Owner)) {
      return 0U;
    }
    ra2yrproto::GameEvent event;
    event.set_event("superweapon_ready");
    event.set_frame(Unsorted::CurrentFrame);
    auto* fields = event.mutable_data()->mutable_fields();
    (*fields)["house_id"].set_number_value(super->Owner->ArrayIndex);
    (*fields)["type"].set_number_value(type_index);
    if (const auto* type = super->Type) {
      (*fields)["id"].set_string_value(
          std::string(type->ID, strnlen(type->ID, sizeof(type->ID))));
    }
    publish_game_event(event);
  } catch (...) {
    OutputDebugStringA("ra2yrcpp: superweapon_ready callback failed\n");
  }
  return 0U;
}

u32 __cdecl ra2yrcpp::hooks_yr::building_destroyed(X86Regs* regs) noexcept {
  trace("hook building_destroyed",
        regs == nullptr ? 0U
                       : static_cast<unsigned long long>(regs->esi),
        regs == nullptr ? 0U
                       : static_cast<unsigned long long>(regs->esp));
  // 0x441F60 is BuildingClass::AfterDestruction, whose only caller chain runs
  // after a building is removed. Selling and capture keep positive health, so
  // the health test below is what separates destruction from removal.
  try {
    if (regs == nullptr) {
      return 0U;
    }
    auto* data = MainData::get().data();
    const auto* building = reinterpret_cast<const BuildingClass*>(regs->ecx);
    if (building == nullptr || building->Health > 0 ||
        !publishable(data, building->Owner)) {
      return 0U;
    }
    const auto* type = building->Type;
    if (type == nullptr) {
      return 0U;
    }
    const int key = static_cast<int>(reinterpret_cast<uintptr_t>(building));
    if (data->buildings_destroyed.find(key) != data->buildings_destroyed.end()) {
      return 0U;
    }
    data->buildings_destroyed[key] = true;
    ra2yrproto::GameEvent event;
    event.set_event("building_destroyed");
    event.set_frame(Unsorted::CurrentFrame);
    auto* fields = event.mutable_data()->mutable_fields();
    (*fields)["house_id"].set_number_value(building->Owner->ArrayIndex);
    (*fields)["type_id"].set_string_value(
        std::string(type->ID, strnlen(type->ID, sizeof(type->ID))));
    (*fields)["type_name"].set_string_value(
        std::string(type->Name, strnlen(type->Name, sizeof(type->Name))));
    (*fields)["cell_x"].set_number_value(to_cell(building->Location.X));
    (*fields)["cell_y"].set_number_value(to_cell(building->Location.Y));
    publish_game_event(event);
  } catch (...) {
    OutputDebugStringA("ra2yrcpp: building_destroyed callback failed\n");
  }
  return 0U;
}

u32 __cdecl ra2yrcpp::hooks_yr::radar_event_created(X86Regs* regs) noexcept {
  trace("hook radar_event_created",
        regs == nullptr ? 0U
                       : static_cast<unsigned long long>(regs->ecx),
        regs == nullptr ? 0U
                       : static_cast<unsigned long long>(regs->esp));
  // 0x65FA70 is RadarEventClass::Create(RadarEventType, CellStruct), the only
  // funnel every radar notification the player sees goes through. The trampoline
  // already ran the prologue, so ECX still holds the type and EBP is the frame
  // base: the cell argument lives at [EBP+8]. ESP is unusable here because that
  // same prologue aligns it. Create suppresses repeats only after this point, so
  // consumers still see the attempts it will drop.
  try {
    if (regs == nullptr) {
      return 0U;
    }
    auto* data = MainData::get().data();
    const int type = static_cast<int>(regs->ecx);
    if (data == nullptr || Unsorted::CurrentFrame < 0 ||
        data->match_events.stage != MatchEvents::Stage::ingame ||
        !publishable_radar_event(type)) {
      return 0U;
    }
    const auto* cell = reinterpret_cast<const CellStruct*>(regs->ebp + 8);
    ra2yrproto::GameEvent event;
    event.set_event("radar_event");
    event.set_frame(Unsorted::CurrentFrame);
    auto* fields = event.mutable_data()->mutable_fields();
    (*fields)["type"].set_number_value(type);
    (*fields)["cell_x"].set_number_value(cell->X);
    (*fields)["cell_y"].set_number_value(cell->Y);
    publish_game_event(event);
  } catch (...) {
    OutputDebugStringA("ra2yrcpp: radar_event callback failed\n");
  }
  return 0U;
}

u32 __cdecl ra2yrcpp::hooks_yr::factory_product_completed(
    X86Regs* regs) noexcept {
  trace("hook factory_product_completed",
        regs == nullptr ? 0U
                       : static_cast<unsigned long long>(regs->esi),
        regs == nullptr ? 0U
                       : static_cast<unsigned long long>(regs->esp));
  // 0x4C9C34 is the normal tick's one-shot completion branch. Our trampoline
  // executes its seven-byte Balance=0 store first, then resumes at 0x4C9C3B.
  // ESI (not ECX) still identifies the factory, which retains its product.
  // Loading a save or SetObject does not pass this branch: resnapshot on attach.
  try {
    if (regs == nullptr) {
      return 0U;
    }

    const auto* factory = reinterpret_cast<const FactoryClass*>(regs->esi);
    const auto* owner = HouseClass::CurrentPlayer.get();
    if (factory == nullptr || owner == nullptr || factory->Owner != owner ||
        !factory->IsSuspended ||
        factory->Production.Value != cfg::PRODUCTION_STEPS ||
        Unsorted::CurrentFrame < 0) {
      return 0U;
    }
    const auto* product = factory->Object;
    if (product == nullptr || product->Owner != owner) {
      return 0U;
    }
    const auto house_id = owner->ArrayIndex;
    if (house_id < 0 || house_id >= HouseClass::Array->Count ||
        (*HouseClass::Array)[house_id] != owner) {
      return 0U;
    }
    // WhatAmI is vtable slot 11 in this build; the YRpp virtual shorthand
    // reads slot 0 and returns a wrong value, so use the shared ABI call.
    auto* abi = &MainData::get().data()->abi;
    const auto abstract_type = ra2::abi::AbstractClass_WhatAmI::call(
        abi, reinterpret_cast<AbstractClass*>(const_cast<TechnoClass*>(product)));
    std::string type_id;
    std::string type_name;
    if (!product_type(product, abi, &type_id, &type_name)) {
      return 0U;
    }
    // A building waits for placement; a unit product is a finished item in the
    // factory. Neither event claims the object is spawned or on the map.
    const char* event_name = "unit_ready";
    const char* line = production_line(owner, factory);
    if (abstract_type == AbstractType::Building) {
      event_name = "building_ready_to_place";
      const auto* type = static_cast<const BuildingClass*>(product)->Type;
      if (factory == owner->Primary_ForBuildings) {
        line = "structures";
      } else if (factory == owner->Primary_ForDefenses) {
        line = "defense";
      } else {
        // Match list_buildable's sidebar categorization, not IsBaseDefense.
        line = type->BuildCat == BuildCat::Combat ? "defense" : "structures";
      }
    } else if (abstract_type != AbstractType::Infantry &&
               abstract_type != AbstractType::Unit &&
               abstract_type != AbstractType::Aircraft) {
      return 0U;
    }
    if (line == nullptr) {
      return 0U;
    }
    auto* service = ra2yrcpp::Main::get()->service_;
    if (service == nullptr) {
      return 0U;
    }
    ra2yrproto::GameEvent event;
    event.set_event(event_name);
    event.set_frame(Unsorted::CurrentFrame);
    event.set_interrupt(false);
    auto* fields = event.mutable_data()->mutable_fields();
    // Bounded copies: no game pointers or operable object IDs leave this hook.
    (*fields)["type_id"].set_string_value(type_id);
    (*fields)["type_name"].set_string_value(type_name);
    (*fields)["line"].set_string_value(line);
    (*fields)["house_id"].set_number_value(house_id);
    // Only copies scalar data into the bounded event queue; no network I/O.
    // The installer enables full FP preservation, including protobuf doubles.
    (void)service->publish_event(event);
  } catch (...) {
    // Logging here must not allocate/throw while unwinding across game frames.
    OutputDebugStringA("ra2yrcpp: product completed callback failed\n");
  }
  return 0U;
}

DEFINE_HOOK(0x7b3d6f, TunnelSendTo, 0x6) {
  auto [mut, M] = MainData::acquire();

  try {
    auto* C = SaveTrafficData::get();
    C->write_packet(C->send_buffer(reinterpret_cast<X86Regs*>(R)));
  } catch (const std::out_of_range& e) {
    eprintf("ServiceData doesn't exist");
  }
  return 0U;
}

DEFINE_HOOK(0x7b3f15, TunnelRecvFrom, 0x6) {
  auto [mut, M] = MainData::acquire();

  try {
    auto* C = SaveTrafficData::get();
    C->write_packet(C->recv_buffer(reinterpret_cast<X86Regs*>(R)));
  } catch (const std::out_of_range& e) {
    eprintf("ServiceData doesn't exist");
  }
  return 0U;
}

DEFINE_HOOK(0x643c62, UpdateLoadProgress, 0x6) {
  (void)R;
  auto [mut, M] = MainData::acquire();

  try {
    if (M->data()->match_events.loading()) {
      prepare_match(M);
      publish_match_event("match_loading", "loading");
    }
  } catch (...) {
    OutputDebugStringA("ra2yrcpp: match_loading callback failed\n");
  }

  auto* B = ProgressScreenClass::Instance().PlayerProgresses;

  auto* data = M->data();
  auto* sv = &data->sv;
  auto* local_state = sv->mutable_load_state();
  if (local_state->load_progresses().empty()) {
    for (auto i = 0U; i < (sizeof(*B) / sizeof(B)); i++) {
      local_state->add_load_progresses(0.0);
    }
  }
  for (int i = 0; i < local_state->load_progresses().size(); i++) {
    local_state->set_load_progresses(i, B[i]);
  }
  sv->mutable_game_state()->set_stage(
      ra2yrproto::ra2yr::LoadStage::STAGE_LOADING);
  return 0U;
}


DEFINE_HOOK(0x72dfb0, ExitGameLoop, 0x6) {
  (void)R;
  auto [mut, M] = MainData::acquire();

  try {
    auto* data = M->data();
    GameCommandData::get()->stop_work();
    ra2yrcpp::commands_game::ui_sequence_reset("match exited");
    const auto was_loading = data->match_events.stage == MatchEvents::Stage::loading;
    if (data->match_events.ended()) {
      const auto* player = HouseClass::CurrentPlayer.get();
      const char* result = "unknown";
      if (was_loading) {
        result = "aborted";
      } else {
        // The per-frame latch saw the verdict before the engine cleared it.
        sample_match_outcome(const_cast<HouseClass*>(player));
        result = match_outcome_name(g_match_outcome);
      }
      publish_match_event("match_ended", "exited", result);
      trace("match.exit");
      StateSave::get()->finish_recording();
      SaveTrafficData::get()->finish_recording();
    }
    data->sv.mutable_game_state()->set_stage(ra2yrproto::ra2yr::STAGE_EXIT_GAME);
  } catch (...) {
    OutputDebugStringA("ra2yrcpp: match_ended callback failed\n");
  }
  // Service data remains stable for command threads and cleanup tunnel hooks;
  // prepare_match resets only scenario-specific storage at the next boundary.

  return 0U;
}

DEFINE_HOOK(0x55de4f, GameLoopBegin, 0x7) {
  (void)R;
  auto [mut, M] = MainData::acquire();
  bool started = false;

  // Bracket the crash point even when no event hook fires: one trace line
  // about every two seconds of game time.
  if (const auto beat = static_cast<unsigned>(Unsorted::CurrentFrame);
      beat != 0U && beat % 60U == 0U) {
    unsigned probe = 0U;
    trace("frame", beat, reinterpret_cast<std::uintptr_t>(&probe));
  }
  if (stack_pointer_outside()) {
    unsigned probe = 0U;
    trace("esp.outside", Unsorted::CurrentFrame,
          reinterpret_cast<std::uintptr_t>(&probe));
  }

  try {
    auto* data = M->data();
    const auto needs_prepare = data->match_events.stage == MatchEvents::Stage::idle;
    if (data->match_events.started()) {
      // Some load paths do not visit the progress screen (for example saves).
      if (needs_prepare) {
        prepare_match(M);
      }
      started = true;
    }
  } catch (...) {
    OutputDebugStringA("ra2yrcpp: match_started callback failed\n");
  }

  // Save state
  if (!state_save_disabled()) {
    StateSave::get()->execute();
  }
  GameCommandData::get()->start_work();
  if (started) {
    try {
      publish_match_event("match_started", "ingame");
    } catch (...) {
      OutputDebugStringA("ra2yrcpp: match_started publication failed\n");
    }
  }
  try {
    auto* data = M->data();
    if (data->match_events.stage == MatchEvents::Stage::ingame) {
      sample_match_outcome(HouseClass::CurrentPlayer.get());
    }
  } catch (...) {
    OutputDebugStringA("ra2yrcpp: economy event callback failed\n");
  }

  // If in single-step mode, release storage lock and wait for game to be
  // unlocked.
  auto* D = M->data();

  // FIXME: Using cfg this way isnt thread safe
  if (ra2yrcpp::Main::get()->config().c().single_step) {
    M->unlock();
    D->game_paused.store(true);
    D->game_paused.wait(false);
    M->lock();
  }

  GameCommandData::get()->consume_work();
  ra2yrcpp::commands_game::ui_sequence_tick();

  return 0U;
};

DEFINE_HOOK(0x7cd84d, ExeRun, 0x9) {
  (void)R;
  auto [mut, M] = MainData::acquire();
  ra2yrcpp::Main::get()->load_configuration(cfg::CONFIG_FILE_NAME);
  M->initialize_service_datas();
  ra2yrcpp::Main::get()->start_service();

#ifndef NDEBUG
  (void)windows_utils::debugger_detach();
#endif
  return 0U;
}
