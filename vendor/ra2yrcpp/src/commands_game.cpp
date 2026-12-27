#include "commands_game.hpp"

#include "ra2yrproto/commands_game.pb.h"
#include "ra2yrproto/ra2yr.pb.h"

#include "chronosphere.hpp"
#include "command/is_command.hpp"
#include "hooks_yr.hpp"
#include "logging.hpp"
#include "ra2/abi.hpp"
#include "ra2/common.hpp"
#include "ra2/state_context.hpp"
#include "ra2/state_parser.hpp"
#include "ra2/repair_toggle.hpp"
#include "ra2/yrpp_export.hpp"
#include "types.h"

#include <SessionClass.h>
#include <BuildingClass.h>
#include <DisplayClass.h>
#include <CommandClass.h>
#include <FactoryClass.h>
#include <TechnoClass.h>
#include <WaypointPathClass.h>

#include <fmt/core.h>

#include <cstddef>
#include <cstdint>
#include <cstring>

#include <map>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>
#include <atomic>
#include <chrono>
#include <deque>
#include <functional>
#include <mutex>
#include <optional>
#include <set>

using namespace ra2yrcpp::commands_game;

using ra2yrcpp::command::get_async_cmd;
using ra2yrcpp::command::get_cmd;
using ra2yrcpp::hooks_yr::GameCommandData;
using ra2yrcpp::hooks_yr::get_gameloop_command;

namespace r2p = ra2yrproto::ra2yr;

struct UnitOrderCtx {
  UnitOrderCtx(ra2::StateContext* ctx, const ra2yrproto::commands::UnitOrder* o)
      : ctx_(ctx), o_(o) {}

  const ra2yrproto::commands::UnitOrder& uo() { return *o_; }

  std::uintptr_t p_obj() const {
    return src_object_ == nullptr ? 0U : src_object_->pointer_self();
  }

  bool click_event(ra2yrproto::ra2yr::NetworkEvent e) {
    return ctx_->abi_->ClickEvent(p_obj(), e);
  }

  // The engine answers every dispatched order with a verdict. A refused order
  // must reach the caller instead of looking like an accepted one.
  void require_accepted(bool accepted, const char* what) {
    if (!accepted) {
      throw std::runtime_error(
          fmt::format("the engine refused to {}", what));
    }
  }

  // Actions whose order carries the target object instead of a map cell.
  bool requires_target_object() {
    switch (uo().action()) {
      case r2p::UnitAction::UNIT_ACTION_ATTACK:
      case r2p::UnitAction::UNIT_ACTION_CAPTURE:
      case r2p::UnitAction::UNIT_ACTION_REPAIR:
      case r2p::UnitAction::UNIT_ACTION_ENTER:
      case r2p::UnitAction::UNIT_ACTION_GUARD_TARGET:
        return true;
      default:
        return false;
    }
  }

  bool requires_target_cell() {
    switch (uo().action()) {
      case r2p::UnitAction::UNIT_ACTION_STOP:
      case r2p::UnitAction::UNIT_ACTION_CAPTURE:
      case r2p::UnitAction::UNIT_ACTION_REPAIR:
      case r2p::UnitAction::UNIT_ACTION_GUARD:
      case r2p::UnitAction::UNIT_ACTION_UNLOAD:
      case r2p::UnitAction::UNIT_ACTION_ATTACK:
      case r2p::UnitAction::UNIT_ACTION_GUARD_TARGET:
        return false;
      default:
        return true;
    }
    return true;
  }

  bool click_mission(ra2yrproto::ra2yr::Mission m) {
    CellClass* cell = nullptr;
    std::uintptr_t p_target = 0U;
    if (requires_target_object()) {
      p_target = uo().target_object();
    }
    // TODO(shmocz): figure out events where the cell should be null
    if (requires_target_cell()) {
      auto c = uo().coordinates();
      if (p_target != 0U && !uo().has_coordinates()) {
        c = ctx_->get_object_entry(p_target).o->coordinates();
      }
      if ((cell = ra2::get_map_cell(c)) == nullptr) {
        throw std::runtime_error("invalid cell");
      }
    }
    return ra2::abi::ClickMission::call(
        ctx_->abi_, p_obj(), static_cast<Mission>(m), p_target, cell, nullptr);
  }

  // Apply action to single object
  void unit_action() {
    using r2p::UnitAction;
    switch (uo().action()) {
      case UnitAction::UNIT_ACTION_DEPLOY:
        require_accepted(click_event(r2p::NETWORK_EVENT_Deploy), "deploy");
        break;
      case UnitAction::UNIT_ACTION_SELL:
        require_accepted(click_event(r2p::NETWORK_EVENT_Sell), "sell");
        break;
      case UnitAction::UNIT_ACTION_SCATTER:
        require_accepted(click_event(r2p::NETWORK_EVENT_Scatter), "scatter");
        break;
      case UnitAction::UNIT_ACTION_SELL_CELL: {
        ra2yrproto::ra2yr::Event E;
        E.set_event_type(ra2yrproto::ra2yr::NETWORK_EVENT_SellCell);
        E.mutable_sell_cell()->mutable_cell()->CopyFrom(uo().coordinates());
        (void)ctx_->add_event(E);
      } break;
      case UnitAction::UNIT_ACTION_SELECT:
        require_accepted(ctx_->abi_->SelectObject(p_obj()), "select");
        break;
      case UnitAction::UNIT_ACTION_MOVE:
        require_accepted(click_mission(r2p::Mission_Move), "move");
        break;
      case UnitAction::UNIT_ACTION_CAPTURE:
        require_accepted(click_mission(r2p::Mission_Capture), "capture");
        break;
      case UnitAction::UNIT_ACTION_ATTACK:
        require_accepted(click_mission(r2p::Mission_Attack), "attack");
        break;
      case UnitAction::UNIT_ACTION_ATTACK_MOVE:
        require_accepted(click_mission(r2p::Mission_AttackMove), "attack-move");
        break;
      case UnitAction::UNIT_ACTION_REPAIR:
        require_accepted(click_mission(r2p::Mission_Capture), "repair");
        break;
      case UnitAction::UNIT_ACTION_ENTER: {
        auto* target =
            reinterpret_cast<ObjectClass*>(uo().target_object());
        if (target == nullptr) {
          throw std::runtime_error("enter needs a target object");
        }
        // The UI recomputes the action from the hovered object instead of
        // trusting the click, so do the same and refuse anything that is not an
        // enter-family order.
        auto* unit = reinterpret_cast<TechnoClass*>(p_obj());
        const int action = ra2::abi::TechnoClass_GetActionForTarget::call(
            ctx_->abi_, unit, target, false);
        constexpr int ACTION_ENTER = 3;
        constexpr int ACTION_CAPTURE = 9;
        if (action != ACTION_ENTER && action != ACTION_CAPTURE) {
          throw std::runtime_error(
              "the engine would not enter this target (action " +
              std::to_string(action) + ")");
        }
        const bool handled = ra2::abi::TechnoClass_ObjectClickedAction::call(
            ctx_->abi_, unit, action, target, false);
        if (!handled) {
          throw std::runtime_error("the engine refused to enter this target");
        }
        break;
      }
      case UnitAction::UNIT_ACTION_STOP:
        // The UI's stop command sends the idle event, not a Stop mission.
        require_accepted(click_event(r2p::NETWORK_EVENT_Idle), "stop");
        break;
      case UnitAction::UNIT_ACTION_UNLOAD:
        require_accepted(click_mission(r2p::Mission_Unload), "unload");
        break;
      case UnitAction::UNIT_ACTION_ATTACK_GROUND: {
        // The UI passes the cell in the target-object slot when attacking
        // ground; the mission stays Attack and no target cell is supplied.
        auto* cell = ra2::get_map_cell(uo().coordinates());
        if (cell == nullptr) {
          throw std::runtime_error("invalid attack cell");
        }
        require_accepted(
            ra2::abi::ClickMission::call(
                ctx_->abi_, p_obj(), static_cast<Mission>(r2p::Mission_Attack),
                reinterpret_cast<std::uintptr_t>(cell),
                static_cast<CellClass*>(nullptr), static_cast<CellClass*>(nullptr)),
            "attack ground");
        break;
      }
      case UnitAction::UNIT_ACTION_REDEPLOY: {
        // Only the building's own cell-click handler performs the repack; the
        // mission and deploy paths are ignored by it.
        auto* cell = ra2::get_map_cell(uo().coordinates());
        if (cell == nullptr) {
          throw std::runtime_error("invalid redeploy cell");
        }
        auto target = cell->MapCoords;
        const bool handled = ra2::abi::TechnoClass_CellClickedAction::call(
            ctx_->abi_, reinterpret_cast<TechnoClass*>(p_obj()), 1, &target, nullptr,
            false);
        require_accepted(handled, "redeploy this building");
        break;
      }
      case UnitAction::UNIT_ACTION_GUARD_TARGET: {
        // The protect cursor sends Area_Guard with the hovered friendly object
        // in the third argument slot; mirroring it keeps the engine's own call.
        auto* target = reinterpret_cast<ObjectClass*>(uo().target_object());
        if (target == nullptr) {
          throw std::runtime_error("protect needs a target object");
        }
        require_accepted(
            ra2::abi::ClickMission::call(
                ctx_->abi_, p_obj(), static_cast<Mission>(r2p::Mission_Area_Guard), 0,
                reinterpret_cast<CellClass*>(target),
                static_cast<CellClass*>(nullptr)),
            "protect");
        break;
      }
      case UnitAction::UNIT_ACTION_GUARD:
        // Guard(5) and the guard command differ: the command sends
        // Area_Guard(11), whose handler also resumes harvesting.
        require_accepted(click_mission(r2p::Mission_Area_Guard), "guard");
        break;

      default:
        throw std::runtime_error("invalid unit action");
        break;
    }
  }

  std::vector<u32> perform() {
    using r2p::UnitAction;
    const std::set<UnitAction> allowed = {
        UnitAction::UNIT_ACTION_DEPLOY, UnitAction::UNIT_ACTION_SELL,
        UnitAction::UNIT_ACTION_SELL_CELL, UnitAction::UNIT_ACTION_SELECT,
        UnitAction::UNIT_ACTION_MOVE, UnitAction::UNIT_ACTION_CAPTURE,
        UnitAction::UNIT_ACTION_ATTACK, UnitAction::UNIT_ACTION_ATTACK_MOVE,
        UnitAction::UNIT_ACTION_REPAIR, UnitAction::UNIT_ACTION_STOP,
        UnitAction::UNIT_ACTION_ENTER, UnitAction::UNIT_ACTION_UNLOAD,
        UnitAction::UNIT_ACTION_GUARD, UnitAction::UNIT_ACTION_SCATTER,
        UnitAction::UNIT_ACTION_ATTACK_GROUND,
        UnitAction::UNIT_ACTION_GUARD_TARGET, UnitAction::UNIT_ACTION_REDEPLOY};
    if (allowed.count(uo().action()) == 0) {
      throw std::runtime_error("invalid unit action");
    }
    const auto* house = ctx_->current_player();
    if (house == nullptr) {
      throw std::runtime_error("no local player house");
    }
    if (requires_target_object()) {
      const auto* target = ctx_->get_object_entry(uo().target_object()).o;
      if (target->in_limbo() || !target->on_map()) {
        throw std::runtime_error("target is no longer on the map");
      }
    }
    if (uo().action() == UnitAction::UNIT_ACTION_MOVE ||
        uo().action() == UnitAction::UNIT_ACTION_ATTACK_MOVE ||
        uo().action() == UnitAction::UNIT_ACTION_SELL_CELL) {
      if (!uo().has_coordinates() ||
          uo().coordinates().x() < 0 || uo().coordinates().y() < 0 ||
          ra2::get_map_cell(uo().coordinates()) == nullptr) {
        throw std::runtime_error(
            "destination cell is outside the playable map");
      }
    }
    if (uo().action() == UnitAction::UNIT_ACTION_SELL_CELL) {
      unit_action();
      return {};
    }
    if (uo().object_addresses().empty()) {
      throw std::runtime_error("source objects must not be empty");
    }
    // Resolve the entire batch before issuing anything. Capabilities and task
    // outcomes are left to the game, not inferred from the current mission.
    // A partial request reports a source that vanished after the caller's
    // snapshot instead of failing every other unit in the same batch.
    std::vector<const r2p::Object*> sources;
    std::vector<u32> rejected;
    std::set<u32> seen;
    for (const auto address : uo().object_addresses()) {
      const auto* object = ctx_->get_object(
          [address](const auto& candidate) {
            return candidate.pointer_self() == address;
          });
      if (object == nullptr) {
        if (uo().allow_partial()) {
          rejected.push_back(address);
          continue;
        }
        throw std::runtime_error(fmt::format("object {} not found", address));
      }
      if (!seen.insert(address).second || object->in_limbo() ||
          !object->on_map() || object->pointer_house() != house->self()) {
        if (uo().allow_partial()) {
          rejected.push_back(address);
          continue;
        }
        throw std::runtime_error("source must be unique, on-map and locally owned");
      }
      sources.push_back(object);
    }
    if (sources.empty()) {
      return rejected;
    }
    std::size_t issued = 0;
    try {
      for (const auto* source : sources) {
        src_object_ = source;
        unit_action();
        ++issued;
      }
    } catch (const std::exception& error) {
      throw std::runtime_error(fmt::format(
          "unit order interrupted after {} dispatches; submission may be partial; "
          "do not automatically retry: {}", issued, error.what()));
    }
    return rejected;
  }

  ra2::StateContext* ctx_;
  const ra2yrproto::commands::UnitOrder* o_;
  const ra2yrproto::ra2yr::Object* src_object_{nullptr};
};

auto unit_order() {
  return get_async_cmd<ra2yrproto::commands::UnitOrder>([](auto* Q) {
    auto args = Q->command_data();
    auto* command = Q->c;
    get_gameloop_command(Q, [args, command](auto* cb) {
      UnitOrderCtx ctx(cb->get_state_context(), &args);
      const auto rejected = ctx.perform();
      auto result = args;
      result.set_submitted(true);
      result.clear_rejected_addresses();
      for (const auto address : rejected) {
        result.add_rejected_addresses(address);
      }
      command->command_data()->M.PackFrom(result);
    });
  });
}

auto produce_order() {
  return get_async_cmd<ra2yrproto::commands::ProduceOrder>([](auto* Q) {
    auto args = Q->command_data();

    get_gameloop_command(Q, [args](auto* cb) {
      auto* ctx = cb->get_state_context();
      const auto* tc = ctx->get_type_class(args.object_type().pointer_self());
      auto can_build = ra2::abi::HouseClass_CanBuild::call(
          cb->abi(),
          reinterpret_cast<HouseClass*>(ctx->current_player()->self()),
          reinterpret_cast<TechnoTypeClass*>(tc->pointer_self()), false, false);
      if (can_build != CanBuildResult::Buildable) {
        throw std::runtime_error(
            fmt::format("unbuildable {}", args.ShortDebugString()));
      }
      dprintf("can build={}", static_cast<int>(can_build));

      ra2yrproto::ra2yr::Event E;
      E.set_event_type(ra2yrproto::ra2yr::NETWORK_EVENT_Produce);
      auto* P = E.mutable_production();
      P->set_heap_id(args.object_type().array_index());
      P->set_rtti_id(static_cast<i32>(args.object_type().type()));
      (void)ctx->add_event(E);
    });
  });
}

auto place_building() {
  return get_async_cmd<ra2yrproto::commands::PlaceBuilding>([](auto* Q) {
    auto args = Q->command_data();

    get_gameloop_command(Q, [args](auto* cb) {
      auto* ctx = cb->get_state_context();
      auto& O = args.building();
      ra2::ObjectEntry OE = ctx->get_object_entry(O);
      const auto* factory = ctx->find_factory([&](const auto& v) {
        return v.completed() && v.object() == OE.o->pointer_self() &&
               v.owner() == ctx->current_player()->self();
      });
      if (factory == nullptr) {
        throw std::runtime_error(
            fmt::format("completed object {} not found from any factory",
                        O.pointer_self()));
      }

      ctx->place_building(*ctx->current_player(), *OE.tc, args.coordinates());
    });
  });
}

static_assert(static_cast<std::int32_t>(AbstractType::Abstract) ==
              ra2::kRepairObjectTargetRtti);

TargetClass repair_target_for(const BuildingClass& building) {
  const auto identity = ra2::repair_target_identity(
      static_cast<std::int32_t>(building.UniqueID));
  TargetClass target;
  target.m_ID = identity.id;
  target.m_RTTI = static_cast<unsigned char>(identity.rtti);
  return target;
}

void validate_repair_event_list(const ra2::EventListCtx& list) {
  if (list.length <= 0 || (list.length & (list.length - 1)) != 0 ||
      list.count < 0 || list.count > list.length || list.list == nullptr) {
    throw std::runtime_error("cannot safely inspect the multiplayer event queue");
  }
}

std::size_t pending_repair_toggles(const TargetClass& target,
                                   char house_index) {
  constexpr ra2::EventListType kLists[] = {
      ra2::OUT_LIST, ra2::DO_LIST, ra2::MEGAMISSION_LIST};
  std::size_t count = 0;
  for (const auto list_type : kLists) {
    auto list = ra2::EventListUtil::from_eventlist(list_type);
    validate_repair_event_list(list);
    for (int i = 0; i < list.count; ++i) {
      const auto index =
          (static_cast<std::uint32_t>(list.head) + static_cast<std::uint32_t>(i)) &
          static_cast<std::uint32_t>(list.length - 1);
      const auto* event = &list.list[index];
      if (event->Type == EventType::REPAIR && !event->IsExecuted &&
          event->HouseIndex == house_index &&
          event->Data.Target.Whom.m_ID == target.m_ID &&
          event->Data.Target.Whom.m_RTTI == target.m_RTTI) {
        ++count;
      }
    }
  }
  return count;
}

auto building_repair() {
  return get_async_cmd<ra2yrproto::commands::BuildingRepair>([](auto* Q) {
    auto args = Q->command_data();
    auto* command = Q->c;

    get_gameloop_command(Q, [args, command](auto* cb) {
      auto* ctx = cb->get_state_context();
      auto* abi = cb->abi();
      const auto* house = ctx->current_player();
      if (house == nullptr) {
        throw std::runtime_error("no local player house");
      }
      if (args.object_addresses().empty()) {
        throw std::runtime_error("source objects must not be empty");
      }
      // Resolve the whole batch first: single-player uses SetRepairState at
      // ObjectClass slot 103, so a non-building would reach an unrelated entry.
      std::vector<u32> sources;
      std::set<u32> seen;
      for (const auto address : args.object_addresses()) {
        const auto* object = ctx->get_object_entry(address).o;
        if (!seen.insert(address).second || object->in_limbo() ||
            !object->on_map() || object->pointer_house() != house->self()) {
          throw std::runtime_error("source must be unique, on-map and locally owned");
        }
        auto* live = reinterpret_cast<AbstractClass*>(
            static_cast<std::uintptr_t>(address));
        if (ra2::abi::AbstractClass_WhatAmI::call(abi, live) !=
            AbstractType::Building) {
          throw std::runtime_error("repair state applies to buildings only");
        }
        sources.push_back(address);
      }
      const bool multiplayer = SessionClass::IsMultiplayer();
      if (!multiplayer && !ra2::is_local(ctx->current_state()->houses())) {
        throw std::runtime_error(
            "repair is disabled for a non-local session with an unknown mode");
      }
      if (multiplayer) {
        const auto house_index = static_cast<char>(house->array_index());
        std::vector<u32> events_to_dispatch;
        for (const auto address : sources) {
          auto* building = reinterpret_cast<BuildingClass*>(
              static_cast<std::uintptr_t>(address));
          const auto target = repair_target_for(*building);
          const auto pending = pending_repair_toggles(target, house_index);
          if (ra2::repair_toggle_decision(building->IsBeingRepaired, pending,
                                          args.on()) ==
              ra2::RepairToggleDecision::enqueue) {
            events_to_dispatch.push_back(address);
          }
        }

        auto out_list = ra2::EventListCtx::out_list();
        validate_repair_event_list(out_list);
        if (events_to_dispatch.size() > static_cast<std::size_t>(
                                           out_list.length - out_list.count)) {
          throw std::runtime_error("repair events exceed OutList capacity");
        }

        std::size_t issued = 0;
        try {
          for (const auto address : events_to_dispatch) {
            auto* building = reinterpret_cast<BuildingClass*>(
                static_cast<std::uintptr_t>(address));
            const auto target = repair_target_for(*building);
            ra2yrproto::ra2yr::Event event;
            event.set_event_type(ra2yrproto::ra2yr::NETWORK_EVENT_Repair);
            auto* whom = event.mutable_target()->mutable_whom();
            whom->set_m_id(target.m_ID);
            whom->set_m_rtti(target.m_RTTI);
            (void)ctx->add_event(event, 0U, false, false);
            ++issued;
          }
        } catch (const std::exception& error) {
          throw std::runtime_error(fmt::format(
              "repair event batch may be partial after {} dispatches; do not "
              "automatically retry: {}",
              issued, error.what()));
        }
      } else {
        for (const auto address : sources) {
          abi->SetBuildingRepairState(address, args.on());
        }
      }
      auto result = args;
      result.set_submitted(true);
      command->command_data()->M.PackFrom(result);
    });
  });
}

auto set_primary_factory() {
  return get_async_cmd<ra2yrproto::commands::SetPrimaryFactory>([](auto* Q) {
    auto args = Q->command_data();
    auto* command = Q->c;

    get_gameloop_command(Q, [args, command](auto* cb) {
      auto* ctx = cb->get_state_context();
      auto* abi = cb->abi();
      const auto* house = ctx->current_player();
      if (house == nullptr) {
        throw std::runtime_error("no local player house");
      }
      const auto address = args.object_address();
      const auto* object = ctx->get_object_entry(address).o;
      if (object->in_limbo() || !object->on_map() ||
          object->pointer_house() != house->self()) {
        throw std::runtime_error(
            "primary factory must be an on-map, locally owned building");
      }
      auto* live = reinterpret_cast<AbstractClass*>(
          static_cast<std::uintptr_t>(address));
      if (ra2::abi::AbstractClass_WhatAmI::call(abi, live) !=
          AbstractType::Building) {
        throw std::runtime_error("primary factory must be a building");
      }
      // The network Primary event toggles; the UI capability only sets a
      // non-primary factory. Toggling an already-primary building off leaves
      // the line's factory pointer inconsistent and a later Suspend can crash
      // the engine, so report the no-op instead of queueing the event.
      if (object->is_primary_factory()) {
        auto result = args;
        result.set_submitted(true);
        command->command_data()->M.PackFrom(result);
        return;
      }
      // The engine's own click path derives the line from the building type and
      // decides whether this building can lead one at all.
      if (!abi->ClickEvent(address, ra2yrproto::ra2yr::NETWORK_EVENT_Primary)) {
        throw std::runtime_error(
            "the engine rejected this building as a primary factory");
      }
      auto result = args;
      result.set_submitted(true);
      command->command_data()->M.PackFrom(result);
    });
  });
}

auto set_rally_point() {
  return get_async_cmd<ra2yrproto::commands::SetRallyPoint>([](auto* Q) {
    auto args = Q->command_data();
    auto* command = Q->c;

    get_gameloop_command(Q, [args, command](auto* cb) {
      auto* ctx = cb->get_state_context();
      auto* abi = cb->abi();
      const auto* house = ctx->current_player();
      if (house == nullptr) {
        throw std::runtime_error("no local player house");
      }
      const auto address = args.object_address();
      const auto* object = ctx->get_object_entry(address).o;
      if (object->in_limbo() || !object->on_map() ||
          object->pointer_house() != house->self()) {
        throw std::runtime_error(
            "rally point needs an on-map, locally owned building");
      }
      auto* live = reinterpret_cast<AbstractClass*>(
          static_cast<std::uintptr_t>(address));
      if (ra2::abi::AbstractClass_WhatAmI::call(abi, live) !=
          AbstractType::Building) {
        throw std::runtime_error("rally point applies to buildings only");
      }
      CellClass* cell = ra2::get_map_cell(args.coordinates());
      if (cell == nullptr) {
        throw std::runtime_error("invalid rally cell");
      }
      // play_eva is off: the engine's announcement is for a human click, and a
      // caller may move the rally repeatedly.
      abi->SetBuildingRallyPoint(address, &cell->MapCoords, false);
      auto result = args;
      result.set_submitted(true);
      command->command_data()->M.PackFrom(result);
    });
  });
}

// Validate leptons before Coord2Cell narrows to signed shorts. TryGetCellAt
// alone accepts allocated cells outside the legal diamond-shaped map area.
CellStruct chronosphere_cell(const r2p::Coordinates& coordinates) {
  constexpr int CELL_SIZE = 256;
  constexpr int MAP_SIDE = 512;
  if (coordinates.x() < 0 || coordinates.y() < 0 || coordinates.z() != 0 ||
      coordinates.x() / CELL_SIZE >= MAP_SIDE ||
      coordinates.y() / CELL_SIZE >= MAP_SIDE) {
    throw std::runtime_error("invalid Chronosphere cell coordinates");
  }
  return ra2::coord_to_cell(coordinates);
}

auto launch_chronosphere() {
  return get_async_cmd<ra2yrproto::commands::LaunchChronosphere>([](auto* Q) {
    auto args = Q->command_data();
    auto* command = Q->c;
    get_gameloop_command(Q, [args, command](auto* cb) {
      auto* ctx = cb->get_state_context();
      auto* abi = cb->abi();
      const auto* player = ctx->current_player();
      if (player == nullptr) {
        throw std::runtime_error("no local player house");
      }
      // Multiplayer sends the two stages as the engine's SPECIAL_PLACE events
      // so every seat executes them; single-player keeps the direct sequence.
      const bool multiplayer = SessionClass::IsMultiplayer();
      if (!multiplayer && !ra2::is_local(cb->game_state()->houses())) {
        throw std::runtime_error(
            "Chronosphere dispatch requires a single-human session");
      }
      // The pooled roster is not sufficient authorization for native mutation.
      // Recheck the live roster and current player inside this same closure.
      auto* houses = HouseClass::Array.get();
      ra2yrcpp::chronosphere::validate_vector(*houses);
      auto* house = HouseClass::CurrentPlayer.get();
      int human_count = 0;
      bool local_present = false;
      for (int i = 0; i < houses->Count; ++i) {
        auto* candidate = houses->Items[i];
        if (candidate != nullptr) {
          human_count += candidate->IsHumanPlayer ? 1 : 0;
          local_present = local_present || candidate == house;
        }
      }
      if (house == nullptr || !local_present ||
          (!multiplayer && human_count != 1) ||
          reinterpret_cast<std::uintptr_t>(house) != player->self() ||
          !house->IsHumanPlayer || house->Defeated || house->IsObserver()) {
        throw std::runtime_error(
            "Chronosphere requires the live, undefeated local human player");
      }
      // Do not interrupt an outstanding UI action (including a pending warp),
      // and never clear or modify the engine's selection globals ourselves.
      if (Unsorted::CurrentSWType.get() != -1) {
        throw std::runtime_error("a superweapon UI action is already pending");
      }
      if (!args.has_source() || !args.has_destination()) {
        throw std::runtime_error("Chronosphere needs source and destination cells");
      }
      const auto source = chronosphere_cell(args.source());
      const auto destination = chronosphere_cell(args.destination());
      auto* map = MapClass::Instance.get();
      if (map == nullptr) {
        throw std::runtime_error("no live map for Chronosphere");
      }
      using CoordinatesLegal = ra2::abi::Caller<
          0x568300U, bool __cdecl (*)(MapClass*, const CellStruct*)>;
      for (const auto& cell : {source, destination}) {
        auto* live = map->TryGetCellAt(cell);
        if (live == nullptr || live->MapCoords.X != cell.X ||
            live->MapCoords.Y != cell.Y ||
            !CoordinatesLegal::call(abi, map, &cell)) {
          throw std::runtime_error("Chronosphere cell is outside the legal map");
        }
      }
      // The roster checks above never mutate; resolve only validates and names
      // the two positions inside HouseClass::Supers.
      const auto pair = ra2yrcpp::chronosphere::resolve(
          house, *SuperWeaponTypeClass::Array.get(),
          [abi](auto* super) {
            return ra2::abi::SuperClass_CanFire::call(abi, super) != 0;
          });
      auto result = args;
      result.set_submitted(true);
      if (multiplayer) {
        // Event ids are house-vector positions on every seat. The pair came
        // from that same vector, so the type array index must agree.
        if (house->Supers.Items[pair.source_index]->Type->ArrayIndex !=
                pair.source_index ||
            house->Supers.Items[pair.warp_index]->Type->ArrayIndex !=
                pair.warp_index) {
          throw std::runtime_error(
              "Chronosphere vector index does not match its type array index");
        }
        auto out_list = ra2::EventListCtx::out_list();
        if (out_list.count > out_list.length - 2) {
          throw std::runtime_error("Chronosphere events exceed OutList capacity");
        }
        try {
          ra2yrproto::ra2yr::Event event;
          event.set_event_type(ra2yrproto::ra2yr::NETWORK_EVENT_SpecialPlace);
          auto* place = event.mutable_special_place();
          place->set_id(pair.source_index);
          place->mutable_location()->CopyFrom(args.source());
          (void)ctx->add_event(event, 0U, false, false);
          place->set_id(pair.warp_index);
          place->mutable_location()->CopyFrom(args.destination());
          (void)ctx->add_event(event, 0U, false, false);
        } catch (const std::exception& error) {
          throw std::runtime_error(
              std::string("Chronosphere submission may be partial/unknown; no "
                          "rollback; do not automatically retry: ") + error.what());
        }
        // Both stages are only queued; the effect runs on the scheduled frame.
        result.set_source_activated(true);
        result.set_destination_dispatched(true);
        command->command_data()->M.PackFrom(result);
      } else {
        // Both Fire_SW calls use HOUSE vector indexes, never the type enum.
        ra2yrcpp::chronosphere::launch(
            house, *SuperWeaponTypeClass::Array.get(), source, destination,
            [abi](auto* super) {
              return ra2::abi::SuperClass_CanFire::call(abi, super) != 0;
            },
            [abi, house](int index, const auto& cell) {
              (void)ra2::abi::HouseClass_Fire_SW::call(abi, house, index, &cell);
            });
        result.set_source_activated(true);
        result.set_destination_dispatched(true);
        command->command_data()->M.PackFrom(result);
      }
    });
  });
}

auto launch_superweapon() {
  return get_async_cmd<ra2yrproto::commands::LaunchSuperweapon>([](auto* Q) {
    auto args = Q->command_data();
    auto* command = Q->c;

    get_gameloop_command(Q, [args, command](auto* cb) {
      if (args.superweapon() == 3 || args.superweapon() == 4) {
        throw std::runtime_error(
            "Chronosphere requires the two-stage LaunchChronosphere command");
      }
      if (!args.has_coordinates()) {
        throw std::runtime_error("superweapon needs a target cell");
      }
      auto* ctx = cb->get_state_context();
      auto* abi = cb->abi();
      const auto* player = ctx->current_player();
      if (player == nullptr) {
        throw std::runtime_error("no local player house");
      }
      // Fire_SW only mutates the calling process. Multiplayer therefore goes
      // through the engine's own SPECIAL_PLACE event, which every seat
      // executes; single-player keeps the direct native call.
      const bool multiplayer = SessionClass::IsMultiplayer();
      if (!multiplayer && !ra2::is_local(cb->game_state()->houses())) {
        throw std::runtime_error(
            "superweapon dispatch requires a single-human session");
      }
      auto* houses = HouseClass::Array.get();
      ra2yrcpp::chronosphere::validate_vector(*houses);
      auto* house = HouseClass::CurrentPlayer.get();
      int human_count = 0;
      bool local_present = false;
      for (int i = 0; i < houses->Count; ++i) {
        auto* candidate = houses->Items[i];
        if (candidate != nullptr) {
          human_count += candidate->IsHumanPlayer ? 1 : 0;
          local_present = local_present || candidate == house;
        }
      }
      if (house == nullptr || !local_present ||
          (!multiplayer && human_count != 1) ||
          reinterpret_cast<std::uintptr_t>(house) != player->self() ||
          !house->IsHumanPlayer || house->Defeated || house->IsObserver()) {
        throw std::runtime_error(
            "superweapon requires the live, undefeated local human player");
      }
      // Fire_SW indexes the house's own vector, which is not the type enum.
      int index = 0;
      SuperClass* found = nullptr;
      for (auto* S : ra2::abi::DVCIterator(&house->Supers)) {
        if (S != nullptr && S->Type != nullptr &&
            static_cast<int>(S->Type->Type) == args.superweapon()) {
          found = S;
          break;
        }
        ++index;
      }
      if (found == nullptr) {
        throw std::runtime_error("this superweapon is not held by the player");
      }
      if (!found->Granted) {
        throw std::runtime_error("this superweapon has not been granted");
      }
      if (found->IsOnHold) {
        throw std::runtime_error("this superweapon is on hold");
      }
      if (!ra2::abi::SuperClass_CanFire::call(abi, found)) {
        throw std::runtime_error("this superweapon is not ready");
      }
      CellClass* cell = ra2::get_map_cell(args.coordinates());
      if (cell == nullptr) {
        throw std::runtime_error("invalid target cell");
      }
      auto result = args;
      result.set_submitted(true);
      if (multiplayer) {
        // The executor indexes HouseClass::Supers on every seat, so the
        // borrowed identifier must agree with the type's own array index.
        if (found->Type->ArrayIndex != index) {
          throw std::runtime_error(
              "superweapon vector index does not match its type array index");
        }
        auto out_list = ra2::EventListCtx::out_list();
        if (out_list.count >= out_list.length) {
          throw std::runtime_error("superweapon event exceeds OutList capacity");
        }
        ra2yrproto::ra2yr::Event event;
        event.set_event_type(ra2yrproto::ra2yr::NETWORK_EVENT_SpecialPlace);
        auto* place = event.mutable_special_place();
        place->set_id(index);
        place->mutable_location()->CopyFrom(args.coordinates());
        (void)ctx->add_event(event, 0U, false, false);
        // Enqueue-only receipt: the effect runs on the scheduled frame.
        result.set_launched(true);
        command->command_data()->M.PackFrom(result);
      } else {
        const bool launched = ra2::abi::HouseClass_Fire_SW::call(
            abi, house, index, &cell->MapCoords);
        result.set_launched(launched);
        command->command_data()->M.PackFrom(result);
        if (!launched) {
          throw std::runtime_error(
              "the engine refused to launch this superweapon");
        }
      }
    });
  });
}

namespace {

// The engine keeps every beacon in one manager object and addresses the slots
// by (HouseClass::ArrayIndex, slot). YRpp has no BeaconClass header, so the
// fields used here are restated; the layout is documented in
// docs/engine/beacons.md and read the same way by state_parser.cpp.
constexpr std::uintptr_t BEACON_MANAGER = 0x89C3B0U;
constexpr int BEACON_HOUSES = 8;
constexpr int BEACON_SLOTS = 3;
constexpr std::size_t BEACON_OWNER_OFFSET = 0x110U;
//: The engine's setter copies at most 127 UTF-16 units plus the terminator.
constexpr std::size_t BEACON_TEXT_LIMIT = 127U;
//: Runtime leptons per terrain height level, as the UI click path reads it.
constexpr std::uintptr_t BEACON_HEIGHT_SCALE = 0x8A0740U;

std::uintptr_t beacon_slot_address(int house, int slot) {
  return serialize::read_obj<std::uintptr_t>(
      BEACON_MANAGER +
      sizeof(std::uintptr_t) *
          static_cast<std::size_t>(house * BEACON_SLOTS + slot));
}

/// One of the local player's beacons, resolved inside the game loop.
struct BeaconTarget {
  int slot;
  std::uintptr_t address;
  int x;
  int y;
  int z;
};

/// Read the slot the request names. The engine has no lookup by cell, so the
/// caller resolves cells from the state snapshot and passes a slot.
BeaconTarget local_beacon(int house_index, int slot) {
  if (house_index < 0 || house_index >= BEACON_HOUSES) {
    throw std::runtime_error(
        fmt::format("house array index {} has no beacon row", house_index));
  }
  if (slot < 0 || slot >= BEACON_SLOTS) {
    throw std::runtime_error(
        fmt::format("beacon slot must be 0, 1 or 2 (got {})", slot));
  }
  const auto address = beacon_slot_address(house_index, slot);
  if (address == 0) {
    throw std::runtime_error(fmt::format("no beacon in slot {}", slot));
  }
  if (serialize::read_obj<int>(address + BEACON_OWNER_OFFSET) != house_index) {
    throw std::runtime_error(
        fmt::format("beacon slot {} does not belong to the local player", slot));
  }
  return {slot,
          address,
          serialize::read_obj<int>(address),
          serialize::read_obj<int>(address + sizeof(int)),
          serialize::read_obj<int>(address + 2 * sizeof(int))};
}

/// The engine deletes or retitles the beacon it has selected and keeps one
/// selection globally, so every mutation selects its own target first.
void select_beacon(ra2::abi::ABIGameMD* abi, int house_index,
                   const BeaconTarget& target) {
  ra2::abi::Beacon_ClearSelection::call(abi, BEACON_MANAGER);
  // The hit test compares 3-D distances, so the recorded position (not the
  // requested cell) is what makes the target the nearest beacon.
  if (!ra2::abi::Beacon_HitTest::call(abi, BEACON_MANAGER, target.x, target.y,
                                      target.z)) {
    throw std::runtime_error(
        "the engine did not find a beacon at the recorded position");
  }
  if (ra2::abi::Beacon_FindSelected::call(abi, BEACON_MANAGER, house_index) !=
      target.address) {
    // Another beacon shares the cell and wins the distance test. Dropping the
    // selection keeps the engine's UI in its previous state.
    ra2::abi::Beacon_ClearSelection::call(abi, BEACON_MANAGER);
    throw std::runtime_error(
        "another player's beacon is closer to that cell; nothing was changed");
  }
}

void drop_selection(ra2::abi::ABIGameMD* abi) {
  ra2::abi::Beacon_ClearSelection::call(abi, BEACON_MANAGER);
}

/// Reject out-of-map requests before CellClass::Coord2Cell narrows to shorts.
CellClass* beacon_cell(const r2p::Coordinates& coordinates) {
  constexpr int CELL_SIZE = 256;
  constexpr int MAP_SIDE = 512;
  if (coordinates.x() < 0 || coordinates.y() < 0 || coordinates.z() != 0 ||
      coordinates.x() / CELL_SIZE >= MAP_SIDE ||
      coordinates.y() / CELL_SIZE >= MAP_SIDE) {
    throw std::runtime_error("invalid beacon cell coordinates");
  }
  auto* cell = ra2::get_map_cell(coordinates);
  if (cell == nullptr) {
    throw std::runtime_error("beacon cell is outside the map");
  }
  return cell;
}

/// Decode and validate the wire text before the engine copies it, because the
/// engine would silently truncate instead of reporting a limit.
std::wstring beacon_text(const std::string& text) {
  std::wstring wide;
  if (!text.empty()) {
    const int length = static_cast<int>(text.size());
    const int size = ::MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS,
                                           text.data(), length, nullptr, 0);
    if (size <= 0) {
      throw std::runtime_error("beacon text is not valid UTF-8");
    }
    wide.resize(static_cast<std::size_t>(size));
    if (::MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, text.data(), length,
                              wide.data(), size) <= 0) {
      throw std::runtime_error("beacon text is not valid UTF-8");
    }
  }
  if (wide.size() > BEACON_TEXT_LIMIT) {
    throw std::runtime_error(
        fmt::format("beacon text is {} UTF-16 units; the engine keeps at most {}",
                    wide.size(), BEACON_TEXT_LIMIT));
  }
  for (const wchar_t unit : wide) {
    if (unit == L'\0' || unit == L'\r' || unit == L'\n') {
      throw std::runtime_error("beacon text cannot contain NUL, CR or LF");
    }
  }
  return wide;
}

}  // namespace

auto place_beacon() {
  return get_async_cmd<ra2yrproto::commands::PlaceBeacon>([](auto* Q) {
    auto args = Q->command_data();
    auto* command = Q->c;

    get_gameloop_command(Q, [args, command](auto* cb) {
      auto* abi = cb->abi();
      const auto* player = cb->get_state_context()->current_player();
      if (player == nullptr) {
        throw std::runtime_error("no local player house");
      }
      // Placement is only meaningful where the engine broadcasts it and lifts
      // it to a radar event; single-player would create an unshared object.
      if (!SessionClass::IsMultiplayer()) {
        throw std::runtime_error("beacons require a LAN or internet session");
      }
      const int house_index = player->array_index();
      if (house_index < 0 || house_index >= BEACON_HOUSES) {
        throw std::runtime_error(
            fmt::format("house array index {} has no beacon row", house_index));
      }
      if (!ra2::abi::Beacon_HasFreeSlot::call(abi, BEACON_MANAGER, house_index)) {
        throw std::runtime_error("this house already holds three beacons");
      }
      if (!args.has_coordinates()) {
        throw std::runtime_error("beacon placement needs a target cell");
      }
      auto* cell = beacon_cell(args.coordinates());
      const int z = static_cast<int>(static_cast<signed char>(cell->Level)) *
                    serialize::read_obj<int>(BEACON_HEIGHT_SCALE);
      // The native call returns nothing and fills the first free slot itself,
      // so the row is sampled before and after to name the slot in the receipt.
      std::uintptr_t before[BEACON_SLOTS] = {};
      for (int slot = 0; slot < BEACON_SLOTS; ++slot) {
        before[slot] = beacon_slot_address(house_index, slot);
      }
      ra2::abi::Beacon_Place::call(abi, BEACON_MANAGER, house_index,
                                   args.coordinates().x(),
                                   args.coordinates().y(), z, -1);
      int placed = -1;
      for (int slot = 0; slot < BEACON_SLOTS; ++slot) {
        if (before[slot] == 0 && beacon_slot_address(house_index, slot) != 0) {
          placed = slot;
          break;
        }
      }
      if (placed < 0) {
        throw std::runtime_error("the engine did not create the beacon");
      }
      auto result = args;
      result.set_slot(placed);
      result.set_submitted(true);
      command->command_data()->M.PackFrom(result);
    });
  });
}

auto remove_beacon() {
  return get_async_cmd<ra2yrproto::commands::RemoveBeacon>([](auto* Q) {
    auto args = Q->command_data();
    auto* command = Q->c;

    get_gameloop_command(Q, [args, command](auto* cb) {
      auto* abi = cb->abi();
      const auto* player = cb->get_state_context()->current_player();
      if (player == nullptr) {
        throw std::runtime_error("no local player house");
      }
      if (!SessionClass::IsMultiplayer()) {
        throw std::runtime_error("beacons require a LAN or internet session");
      }
      const auto target = local_beacon(player->array_index(), args.slot());
      select_beacon(abi, player->array_index(), target);
      // -1/-1 is the engine's "delete the selected beacon" form; it is also the
      // only form that broadcasts the removal to the other seats.
      ra2::abi::Beacon_Remove::call(abi, BEACON_MANAGER, -1, -1);
      drop_selection(abi);
      if (beacon_slot_address(player->array_index(), target.slot) != 0) {
        throw std::runtime_error(
            fmt::format("the engine kept beacon slot {}", target.slot));
      }
      auto result = args;
      result.set_submitted(true);
      command->command_data()->M.PackFrom(result);
    });
  });
}

auto set_beacon_text() {
  return get_async_cmd<ra2yrproto::commands::SetBeaconText>([](auto* Q) {
    auto args = Q->command_data();
    auto* command = Q->c;

    get_gameloop_command(Q, [args, command](auto* cb) {
      auto* abi = cb->abi();
      const auto* player = cb->get_state_context()->current_player();
      if (player == nullptr) {
        throw std::runtime_error("no local player house");
      }
      if (!SessionClass::IsMultiplayer()) {
        throw std::runtime_error("beacons require a LAN or internet session");
      }
      const auto target = local_beacon(player->array_index(), args.slot());
      // Validate before touching the selection: a rejected text must not leave
      // a beacon selected for the next command.
      const auto wide = beacon_text(args.text());
      select_beacon(abi, player->array_index(), target);
      ra2::abi::Beacon_SetText::call(abi, BEACON_MANAGER, wide.c_str(), -1, -1,
                                     true);
      drop_selection(abi);
      auto result = args;
      result.set_submitted(true);
      command->command_data()->M.PackFrom(result);
    });
  });
}



namespace {

class ScopedForceKeys {
 public:
  explicit ScopedForceKeys(unsigned modifiers) {
    if (modifiers == 0) {
      return;
    }
    auto* mode = reinterpret_cast<unsigned*>(0xAA0444);
    if (*mode != 0) {
      throw std::runtime_error(
          "keyboard recording/replay mode blocks forced modifiers");
    }
    old_mode_ = *mode;
    *mode = 1;
    active_ = true;

    // Ctrl = force fire, Alt = force move, Shift = force select.
    const unsigned pairs[] = {0xA8EC00, 0xA8EBF8, 0xA8EC08};
    const unsigned bits[] = {1u, 2u, 4u};
    for (unsigned group = 0; group < 3; ++group) {
      if ((modifiers & bits[group]) == 0) {
        continue;
      }
      for (unsigned offset = 0; offset < 2; ++offset) {
        const auto address = pairs[group] + offset * 4;
        const unsigned vk = *reinterpret_cast<unsigned*>(address);
        if (vk == 0 || vk > 255) {
          continue;
        }
        auto* entry = reinterpret_cast<unsigned short*>(0xAA0168 + vk * 2);
        saved_[saved_count_] = {entry, *entry};
        ++saved_count_;
        *entry = 0x8000;
      }
    }
  }

  ~ScopedForceKeys() {
    for (unsigned i = 0; i < saved_count_; ++i) {
      *saved_[i].entry = saved_[i].value;
    }
    if (active_) {
      *reinterpret_cast<unsigned*>(0xAA0444) = old_mode_;
    }
  }

  ScopedForceKeys(const ScopedForceKeys&) = delete;
  ScopedForceKeys& operator=(const ScopedForceKeys&) = delete;

 private:
  struct Saved {
    unsigned short* entry;
    unsigned short value;
  };
  Saved saved_[6]{};
  unsigned saved_count_ = 0;
  unsigned old_mode_ = 0;
  bool active_ = false;
};

}  // namespace

namespace {

ObjectClass* find_object(unsigned address) {
  auto* array = TechnoClass::Array.get();
  for (int i = 0; i < array->Count; ++i) {
    auto* object = array->GetItem(i);
    if (object != nullptr &&
        reinterpret_cast<unsigned>(object) == address) {
      return object;
    }
  }
  return nullptr;
}

ObjectClass* find_object_by_unique_id(unsigned unique_id) {
  if (unique_id == 0 || unique_id == 0xFFFFFFFFu) {
    return nullptr;
  }
  auto* array = TechnoClass::Array.get();
  for (int i = 0; i < array->Count; ++i) {
    auto* object = array->GetItem(i);
    if (object != nullptr && object->UniqueID == unique_id) {
      return object;
    }
  }
  return nullptr;
}

bool apply_selection(const std::set<unsigned>& wanted) {
  using SelectFn = bool(__thiscall*)(void*);
  using DeselectFn = void(__thiscall*)(void*);
  auto select = reinterpret_cast<SelectFn>(0x5F4520);
  auto deselect = reinterpret_cast<DeselectFn>(0x5F44A0);

  bool changed = true;
  auto* array = TechnoClass::Array.get();
  for (int i = 0; i < array->Count; ++i) {
    auto* object = array->GetItem(i);
    if (object == nullptr) {
      continue;
    }
    const unsigned address = reinterpret_cast<unsigned>(object);
    const bool should_select = wanted.count(address) != 0;
    if (should_select && !object->IsSelected) {
      if (object->Owner == nullptr || !select(object)) {
        changed = false;
      }
    } else if (!should_select && object->IsSelected) {
      deselect(object);
    }
  }
  return changed;
}

void apply_mode(void* display, int mode, bool on) {
  const int value = on ? 1 : 0;
  switch (mode) {
    case ra2yrproto::commands::UI_MODE_REPAIR: {
      using Fn = void(__thiscall*)(void*, int);
      reinterpret_cast<Fn>(0x4AC8C0)(display, value);
      break;
    }
    case ra2yrproto::commands::UI_MODE_SELL: {
      using Fn = void(__thiscall*)(void*, int);
      reinterpret_cast<Fn>(0x4AC660)(display, value);
      break;
    }
    case ra2yrproto::commands::UI_MODE_WAYPOINT: {
      using Fn = void(__stdcall*)(unsigned);
      reinterpret_cast<Fn>(0x536750)(on ? 0x5Au : 0x85Au);
      break;
    }
    case ra2yrproto::commands::UI_MODE_BEACON: {
      using Fn = void(__thiscall*)(void*, int);
      reinterpret_cast<Fn>(0x4AC960)(display, value);
      break;
    }
    default:
      throw std::runtime_error("unknown UI mode");
  }
}

int dispatch_click(void* display, const CellStruct& cell, ObjectClass* target) {
  auto* bytes = reinterpret_cast<unsigned char*>(display);
  *reinterpret_cast<CellStruct*>(bytes + 0x1174) = cell;
  // The click handler recomputes 0x1180 for the click cell but reads 0x1181
  // from the last hover update, which is keyed to the real mouse cell. Refresh
  // it for the click cell so a valid target is not rejected because the mouse
  // happens to rest on a shrouded cell.
  auto* current_building = *reinterpret_cast<void**>(bytes + 0x11A4);
  auto* current_type = *reinterpret_cast<BuildingTypeClass**>(bytes + 0x11A8);
  auto* foundation = *reinterpret_cast<CellStruct**>(bytes + 0x117C);
  if (current_building != nullptr && current_type != nullptr &&
      foundation != nullptr) {
    const unsigned house_index = *reinterpret_cast<unsigned*>(bytes + 0x11AC);
    CellStruct top_left{};
    top_left.X = static_cast<short>(
        cell.X + *reinterpret_cast<short*>(bytes + 0x1178));
    top_left.Y = static_cast<short>(
        cell.Y + *reinterpret_cast<short*>(bytes + 0x117A));
    using SomeCheckFn = bool(__thiscall*)(
        void*, BuildingTypeClass*, unsigned, CellStruct*, CellStruct*);
    bytes[0x1181] = reinterpret_cast<SomeCheckFn>(0x4A9070)(
        display, current_type, house_index, foundation, &top_left) ? 1 : 0;
  }
  const CoordStruct coord = CellClass::Cell2Coord(cell);
  using DecideFn = int(__thiscall*)(void*, const CellStruct*, void*, unsigned);
  const int action = reinterpret_cast<DecideFn>(0x692610)(
      display, &cell, target, 0);
  using LeftUpFn = void(__thiscall*)(
      void*, const CoordStruct*, const CellStruct*, void*, int, unsigned);
  reinterpret_cast<LeftUpFn>(0x4AB9B0)(
      display, &coord, &cell, target, action, 0);
  return action;
}


void* find_planning_node(const CellStruct& cell) {
  auto* items = *reinterpret_cast<void***>(0xAC4B34);
  const int count = *reinterpret_cast<int*>(0xAC4B40);
  if (items == nullptr || count <= 0) {
    return nullptr;
  }
  using CoordFn = void(__thiscall*)(void*, CoordStruct*);
  for (int i = 0; i < count; ++i) {
    void* node = items[i];
    if (node == nullptr) {
      continue;
    }
    CoordStruct coord{};
    reinterpret_cast<CoordFn>(0x6343C0)(node, &coord);
    if ((coord.X >> 8) == cell.X && (coord.Y >> 8) == cell.Y) {
      return node;
    }
  }
  return nullptr;
}

constexpr int kPlanningPathLimit = 12;

// HouseClass::CanAddWaypoint at 0x5090F0: the selected planning path must be
// below RulesClass::MaxWaypointPathLength and not already following a loop.
bool planning_path_can_add(HouseClass* house) {
  if (house == nullptr) {
    return false;
  }
  const int index = house->SelectedPathIndex;
  if (index < 0 || index >= kPlanningPathLimit ||
      house->PlanningPaths[index] == nullptr) {
    return false;
  }
  using CanAddFn = bool(__thiscall*)(HouseClass*);
  return reinterpret_cast<CanAddFn>(0x5090F0)(house);
}

void loop_planning_path(const CellStruct& cell) {
  if (!planning_path_can_add(HouseClass::CurrentPlayer.get())) {
    throw std::runtime_error(
        "planning path cannot accept another point (full or already active)");
  }
  void* node = find_planning_node(cell);
  if (node == nullptr) {
    throw std::runtime_error("no planning node at this cell");
  }
  *reinterpret_cast<void**>(0xAC4C38) = node;
  reinterpret_cast<void(*)()>(0x63AD50)();
}
}  // namespace

namespace {

template <typename T>
void get_ui_gameloop_command(ra2yrcpp::command::ISCommand<T>* Q,
                             std::function<void(GameCommandData*)> fn);

}  // namespace

auto ui_click() {
  return get_async_cmd<ra2yrproto::commands::UiClick>([](auto* Q) {
    auto args = Q->command_data();
    auto* command = Q->c;

    get_ui_gameloop_command(Q, [args, command](auto* cb) {
      auto* display = DisplayClass::Instance.get();
      if (display == nullptr) {
        throw std::runtime_error("no display instance");
      }
      if (args.cell_x() < 0 || args.cell_x() > 32767 ||
          args.cell_y() < 0 || args.cell_y() > 32767) {
        throw std::runtime_error("cell coordinates do not fit CellStruct");
      }
      CellStruct cell{};
      cell.X = static_cast<short>(args.cell_x());
      cell.Y = static_cast<short>(args.cell_y());
      ObjectClass* target = nullptr;
      if (args.object_unique_id() != 0) {
        target = find_object_by_unique_id(args.object_unique_id());
        if (target == nullptr) {
          throw std::runtime_error("target object is no longer available");
        }
      } else if (args.has_object()) {
        target = find_object(args.object_address());
        if (target == nullptr) {
          throw std::runtime_error("target object is not available");
        }
      }
      (void)dispatch_click(display, cell, target);
      auto result = args;
      result.set_clicked(true);
      result.set_submitted(true);
      command->command_data()->M.PackFrom(result);
    });
  });
}

namespace {

struct UiSequenceJob {
  std::shared_ptr<ra2yrcpp::command::iservice_cmd> command;
  ra2yrproto::commands::UiSequence args;
  std::function<void(GameCommandData*)> once;
  bool is_sequence = false;
  bool started = false;
  int index = 0;
  unsigned modifiers = 0;
  int wait_start = 0;
  int wait_frames = 0;
  int wait_index = 0;
  int last_action = -1;
  std::chrono::steady_clock::time_point deadline;
  std::chrono::steady_clock::time_point wait_deadline;
};

std::deque<UiSequenceJob> ui_sequence_queue;
std::optional<UiSequenceJob> ui_sequence_active;
std::mutex ui_cancel_mutex;
std::string ui_cancel_reason;
std::atomic_bool ui_cancel_all_requested{false};
std::vector<std::pair<std::uint64_t, std::string>> ui_cancel_queue_requests;

constexpr int kMaxUiWaitFrames = 600;
constexpr int kMaxUiJobsPerTick = 8;
constexpr std::size_t kMaxUiQueue = 64;
constexpr int kMaxUiOperationsPerSequence = 256;
constexpr int kMaxUiWaitsPerSequence = 32;
constexpr auto kMaxUiTotalWallTime = std::chrono::seconds(20);
constexpr auto kMaxUiWaitWallTime = std::chrono::seconds(15);

std::string current_ui_cancel_reason() {
  std::lock_guard<std::mutex> guard(ui_cancel_mutex);
  return ui_cancel_reason.empty() ? "UI sequence cancelled" : ui_cancel_reason;
}

void request_ui_cancel_all(const char* reason) {
  {
    std::lock_guard<std::mutex> guard(ui_cancel_mutex);
    ui_cancel_reason = reason == nullptr ? "UI sequence cancelled" : reason;
  }
  ui_cancel_all_requested.store(true, std::memory_order_release);
}

void request_ui_cancel_queue(std::uint64_t queue_id, const char* reason) {
  std::lock_guard<std::mutex> guard(ui_cancel_mutex);
  ui_cancel_queue_requests.emplace_back(
      queue_id, reason == nullptr ? "connection closed" : reason);
}

bool take_ui_cancel_all(std::string* reason) {
  if (!ui_cancel_all_requested.exchange(false, std::memory_order_acquire)) {
    return false;
  }
  *reason = current_ui_cancel_reason();
  return true;
}

void finish_ui_sequence(UiSequenceJob& job, bool ok, const std::string& error,
                        int failed_step, int completed_steps) {
  auto result = job.args;
  result.set_submitted(true);
  result.set_failed_step(failed_step);
  result.set_error(error);
  result.set_outcome(ok ? "ok" : "failed");
  result.set_completed_steps(completed_steps);
  result.set_last_action(job.last_action);
  job.command->command_data()->M.PackFrom(result);
  const auto frame = static_cast<std::int64_t>(Unsorted::CurrentFrame);
  // Domain failures are part of the typed result; keep the transport result OK
  // so the caller can read failed_step/error/outcome.
  job.command->finish_domain(ok, frame);
  if (!ok) {
    eprintf("ui sequence: {}", error);
  }
}

bool ui_sequence_over_budget(const ra2yrproto::commands::UiSequence& args) {
  if (args.operations_size() > kMaxUiOperationsPerSequence) {
    return true;
  }
  int waits = 0;
  for (int index = 0; index < args.operations_size(); ++index) {
    if (args.operations(index).op_case() ==
        ra2yrproto::commands::UiOperation::kWait) {
      ++waits;
      if (waits > kMaxUiWaitsPerSequence) {
        return true;
      }
    }
  }
  return false;
}

void cancel_ui_job(UiSequenceJob& job, const std::string& reason) {
  if (job.is_sequence) {
    const int failed_step = job.started ? job.wait_index : -1;
    const int completed_steps = job.started ? job.wait_index : 0;
    finish_ui_sequence(job, false, reason, failed_step, completed_steps);
    return;
  }
  job.command->cancel(reason.c_str());
}

void cancel_ui_jobs_for_queue(std::uint64_t queue_id, const std::string& reason) {
  if (ui_sequence_active.has_value() &&
      ui_sequence_active->command->queue_id() == queue_id) {
    cancel_ui_job(*ui_sequence_active, reason);
    ui_sequence_active.reset();
  }
  for (auto it = ui_sequence_queue.begin(); it != ui_sequence_queue.end();) {
    if (it->command->queue_id() == queue_id) {
      cancel_ui_job(*it, reason);
      it = ui_sequence_queue.erase(it);
    } else {
      ++it;
    }
  }
}

void drain_ui_cancel_requests() {
  std::vector<std::pair<std::uint64_t, std::string>> requests;
  {
    std::lock_guard<std::mutex> guard(ui_cancel_mutex);
    requests.swap(ui_cancel_queue_requests);
  }
  for (auto& [queue_id, reason] : requests) {
    cancel_ui_jobs_for_queue(queue_id, reason);
  }
}

void enqueue_ui_job(UiSequenceJob job) {
  job.command->suspend();
  if (ui_cancel_all_requested.load(std::memory_order_acquire)) {
    cancel_ui_job(job, current_ui_cancel_reason());
    return;
  }
  if (job.is_sequence && ui_sequence_over_budget(job.args)) {
    cancel_ui_job(job, "UI sequence exceeds the operation or wait limit");
    return;
  }
  if (ui_sequence_queue.size() >= kMaxUiQueue) {
    cancel_ui_job(job, "UI sequence queue is full");
    return;
  }
  ui_sequence_queue.push_back(std::move(job));
}

bool run_ui_sequence(UiSequenceJob& job) {
  auto* display = DisplayClass::Instance.get();
  if (display == nullptr) {
    finish_ui_sequence(job, false, "no display instance", job.index, job.index);
    return true;
  }
  for (; job.index < job.args.operations_size(); ++job.index) {
    const auto& op = job.args.operations(job.index);
    try {
      switch (op.op_case()) {
        case ra2yrproto::commands::UiOperation::kSetSelection: {
          std::set<unsigned> wanted;
          if (op.set_selection().object_unique_ids_size() > 0) {
            for (const auto unique_id : op.set_selection().object_unique_ids()) {
              auto* object = find_object_by_unique_id(unique_id);
              if (object == nullptr) {
                throw std::runtime_error(
                    "selected object is no longer available");
              }
              wanted.insert(reinterpret_cast<unsigned>(object));
            }
          } else {
            for (const auto address : op.set_selection().object_addresses()) {
              wanted.insert(address);
            }
          }
          if (!apply_selection(wanted)) {
            throw std::runtime_error("selection was not fully applied");
          }
          break;
        }
        case ra2yrproto::commands::UiOperation::kSetMode:
          apply_mode(display, static_cast<int>(op.set_mode().mode()),
                     op.set_mode().on());
          break;
        case ra2yrproto::commands::UiOperation::kSetModifiers:
          job.modifiers = 0;
          if (op.set_modifiers().ctrl()) job.modifiers |= 1u;
          if (op.set_modifiers().alt()) job.modifiers |= 2u;
          if (op.set_modifiers().shift()) job.modifiers |= 4u;
          break;
        case ra2yrproto::commands::UiOperation::kPathLoop: {
          const auto& loop = op.path_loop();
          if (loop.cell_x() < 0 || loop.cell_x() > 32767 ||
              loop.cell_y() < 0 || loop.cell_y() > 32767) {
            throw std::runtime_error("cell coordinates do not fit CellStruct");
          }
          CellStruct cell{};
          cell.X = static_cast<short>(loop.cell_x());
          cell.Y = static_cast<short>(loop.cell_y());
          loop_planning_path(cell);
          break;
        }
        case ra2yrproto::commands::UiOperation::kClick: {
          const auto& click = op.click();
          if (click.cell_x() < 0 || click.cell_x() > 32767 ||
              click.cell_y() < 0 || click.cell_y() > 32767) {
            throw std::runtime_error("cell coordinates do not fit CellStruct");
          }
          CellStruct cell{};
          cell.X = static_cast<short>(click.cell_x());
          cell.Y = static_cast<short>(click.cell_y());
          ObjectClass* target = nullptr;
          if (click.object_unique_id() != 0) {
            target = find_object_by_unique_id(click.object_unique_id());
            if (target == nullptr) {
              throw std::runtime_error("target object is no longer available");
            }
          } else if (click.has_object()) {
            target = find_object(click.object_address());
            if (target == nullptr) {
              throw std::runtime_error("target object is not available");
            }
          }
          ScopedForceKeys force_keys(job.modifiers);
          job.last_action = dispatch_click(display, cell, target);
          break;
        }
        case ra2yrproto::commands::UiOperation::kWait: {
          int frames = static_cast<int>(op.wait().frames());
          if (frames < 1) {
            frames = 1;
          }
          if (frames > kMaxUiWaitFrames) {
            throw std::runtime_error("wait exceeds the frame limit");
          }
          job.wait_index = job.index;
          job.wait_start = static_cast<int>(Unsorted::CurrentFrame);
          job.wait_frames = frames;
          job.wait_deadline =
              std::chrono::steady_clock::now() + kMaxUiWaitWallTime;
          ++job.index;
          job.command->suspend();
          return false;
        }
        case ra2yrproto::commands::UiOperation::OP_NOT_SET:
        default:
          throw std::runtime_error("unknown UI operation");
      }
    } catch (const std::exception& error) {
      finish_ui_sequence(job, false, error.what(), job.index, job.index);
      return true;
    }
  }
  finish_ui_sequence(job, true, "", -1, job.args.operations_size());
  return true;
}

bool run_ui_job(UiSequenceJob& job) {
  if (!job.is_sequence) {
    try {
      if (!job.once) {
        throw std::runtime_error("empty UI action");
      }
      job.once(GameCommandData::get());
      job.command->finish(true);
    } catch (const std::exception& error) {
      job.command->cancel(error.what());
    }
    return true;
  }
  return run_ui_sequence(job);
}

void start_next_ui_jobs() {
  int budget = kMaxUiJobsPerTick;
  while (!ui_sequence_active.has_value() && !ui_sequence_queue.empty() &&
         budget-- > 0) {
    ui_sequence_active.emplace(std::move(ui_sequence_queue.front()));
    ui_sequence_queue.pop_front();
    auto& job = *ui_sequence_active;
    if (std::chrono::steady_clock::now() >= job.deadline) {
      cancel_ui_job(job, "UI queue deadline exceeded");
      ui_sequence_active.reset();
      continue;
    }
    job.started = true;
    if (!run_ui_job(job)) {
      return;
    }
    ui_sequence_active.reset();
  }
}

void reset_ui_jobs(const std::string& reason) {
  if (ui_sequence_active.has_value()) {
    cancel_ui_job(*ui_sequence_active, reason);
    ui_sequence_active.reset();
  }
  while (!ui_sequence_queue.empty()) {
    cancel_ui_job(ui_sequence_queue.front(), reason);
    ui_sequence_queue.pop_front();
  }
}

template <typename T>
void get_ui_gameloop_command(ra2yrcpp::command::ISCommand<T>* Q,
                             std::function<void(GameCommandData*)> fn) {
  auto* ctx = GameCommandData::get();
  auto* cmd = Q->c;
  try {
    auto shared = cmd->shared_from_this();
    auto cancelled = std::make_shared<bool>(false);
    cmd->set_async_handler(
        [shared, fn = std::move(fn), cancelled](auto*) {
          if (*cancelled) {
            throw std::runtime_error(
                "scenario ended before command dispatch");
          }
          UiSequenceJob job;
          job.command = shared;
          job.once = fn;
          job.is_sequence = false;
          job.deadline =
              std::chrono::steady_clock::now() + kMaxUiTotalWallTime;
          enqueue_ui_job(std::move(job));
        });
    ctx->put_work([shared, cancelled](bool cancel) {
      *cancelled = cancel;
      const auto frame = static_cast<std::int64_t>(Unsorted::CurrentFrame);
      if (cancel) {
        shared->log(ra2yrcpp::native_log::Phase::Error,
                    ra2yrcpp::native_log::Result::Cancelled,
                    ra2yrcpp::native_log::Error::Cancelled, frame);
      }
      shared->run_async_handler(frame);
    });
  } catch (...) {
    cmd->pending().store(false);
    throw;
  }
}

}  // namespace

namespace ra2yrcpp {
namespace commands_game {

void ui_sequence_tick() {
  try {
    drain_ui_cancel_requests();
    std::string cancel_reason;
    if (take_ui_cancel_all(&cancel_reason)) {
      reset_ui_jobs(cancel_reason);
    }
    if (!ui_sequence_active.has_value()) {
      start_next_ui_jobs();
      return;
    }
    auto& job = *ui_sequence_active;
    const auto now = std::chrono::steady_clock::now();
    if (now >= job.deadline) {
      cancel_ui_job(job, "UI sequence deadline exceeded");
      ui_sequence_active.reset();
      start_next_ui_jobs();
      return;
    }
    const int frame = static_cast<int>(Unsorted::CurrentFrame);
    if (frame < job.wait_start) {
      cancel_ui_job(job, "UI frame counter reset");
      ui_sequence_active.reset();
      start_next_ui_jobs();
      return;
    }
    if (now >= job.wait_deadline ||
        frame - job.wait_start > kMaxUiWaitFrames) {
      cancel_ui_job(job, "UI wait timed out");
      ui_sequence_active.reset();
      start_next_ui_jobs();
      return;
    }
    if (frame < job.wait_start + job.wait_frames) {
      return;
    }
    if (run_ui_sequence(job)) {
      ui_sequence_active.reset();
      start_next_ui_jobs();
    }
  } catch (const std::exception& error) {
    OutputDebugStringA("ra2yrcpp: ui_sequence_tick failed\n");
    if (ui_sequence_active.has_value()) {
      cancel_ui_job(*ui_sequence_active, error.what());
      ui_sequence_active.reset();
    }
    start_next_ui_jobs();
  }
}

void ui_sequence_reset(const char* reason) {
  ui_cancel_all_requested.store(false, std::memory_order_release);
  reset_ui_jobs(reason == nullptr ? "UI sequence reset" : reason);
}

void ui_sequence_cancel_all(const char* reason) {
  request_ui_cancel_all(reason);
}

void ui_sequence_cancel_queue(std::uint64_t queue_id, const char* reason) {
  request_ui_cancel_queue(queue_id, reason);
}

}  // namespace commands_game
}  // namespace ra2yrcpp

auto ui_sequence() {
  return get_async_cmd<ra2yrproto::commands::UiSequence>([](auto* Q) {
    auto args = Q->command_data();
    auto* command = Q->c;
    get_gameloop_command(Q, [args, command](auto* cb) {
      auto shared = command->shared_from_this();
      UiSequenceJob job;
      job.command = std::move(shared);
      job.args = args;
      job.is_sequence = true;
      job.deadline =
          std::chrono::steady_clock::now() + kMaxUiTotalWallTime;
      enqueue_ui_job(std::move(job));
    });
  });
}

auto ui_waypoint_check() {
  return get_async_cmd<ra2yrproto::commands::UiWaypointCheck>([](auto* Q) {
    auto args = Q->command_data();
    auto* command = Q->c;
    get_ui_gameloop_command(Q, [args, command](auto* cb) {
      auto* house = HouseClass::CurrentPlayer.get();
      if (house == nullptr) {
        throw std::runtime_error("no local player house");
      }
      const int raw_max = RulesClass::Instance->MaxWaypointPathLength;
      const int max_points = raw_max > 0 ? raw_max : 0;
      int free_paths = 0;
      for (int index = 0; index < kPlanningPathLimit; ++index) {
        auto* path = house->PlanningPaths[index];
        if (path == nullptr || path->Waypoints.Count == 0) {
          ++free_paths;
        }
      }
      const int selected_index = house->SelectedPathIndex;
      WaypointPathClass* selected = nullptr;
      if (selected_index >= 0 && selected_index < kPlanningPathLimit) {
        selected = house->PlanningPaths[selected_index];
      }
      const bool selected_can_add =
          selected != nullptr && planning_path_can_add(house);

      auto result = args;
      result.set_submitted(true);
      result.set_max_points(max_points);
      result.set_planning_path_limit(kPlanningPathLimit);
      result.set_used_paths(kPlanningPathLimit - free_paths);
      result.set_free_paths(free_paths);
      result.set_selected_path_index(selected_index);
      result.set_selected_path_points(
          selected == nullptr ? 0 : selected->Waypoints.Count);
      result.set_selected_path_current_index(
          selected == nullptr ? -1 : selected->CurrentWaypointIndex);
      result.set_selected_can_add(selected_can_add);
      result.set_can_start_path(max_points > 0 && free_paths > 0);
      command->command_data()->M.PackFrom(result);
    });
  });
}

auto ui_select() {
  return get_async_cmd<ra2yrproto::commands::UiSelect>([](auto* Q) {
    auto args = Q->command_data();
    auto* command = Q->c;

    get_ui_gameloop_command(Q, [args, command](auto* cb) {
      using SelectFn = bool(__thiscall*)(void*);
      using DeselectFn = void(__thiscall*)(void*);
      auto select = reinterpret_cast<SelectFn>(0x5F4520);
      auto deselect = reinterpret_cast<DeselectFn>(0x5F44A0);

      std::set<unsigned> wanted;
      for (const auto address : args.object_addresses()) {
        wanted.insert(address);
      }

      bool changed = true;
      auto* array = TechnoClass::Array.get();
      for (int i = 0; i < array->Count; ++i) {
        auto* object = array->GetItem(i);
        if (object == nullptr) {
          continue;
        }
        const unsigned address = reinterpret_cast<unsigned>(object);
        const bool should_select = wanted.count(address) != 0;
        if (should_select && !object->IsSelected) {
          if (object->Owner == nullptr) {
            changed = false;
          } else if (!select(object)) {
            changed = false;
          }
        } else if (!should_select && object->IsSelected) {
          deselect(object);
        }
      }
      auto result = args;
      result.set_changed(changed);
      result.set_submitted(true);
      command->command_data()->M.PackFrom(result);
    });
  });
}


auto ui_command() {
  return get_async_cmd<ra2yrproto::commands::UiCommand>([](auto* Q) {
    auto args = Q->command_data();
    auto* command = Q->c;

    get_ui_gameloop_command(Q, [args, command](auto* cb) {
      using GetNameFn = const char*(__thiscall*)(const void*);
      using ExecuteFn = void(__thiscall*)(const void*, int);
      auto* commands = CommandClass::Array.get();
      CommandClass* match = nullptr;
      auto result = args;
      for (int i = 0; i < commands->Count; ++i) {
        auto* candidate = commands->GetItem(i);
        if (candidate == nullptr) {
          continue;
        }
        const auto* vtable = *reinterpret_cast<void* const* const*>(candidate);
        auto get_name = reinterpret_cast<GetNameFn>(vtable[1]);
        const char* name = get_name(candidate);
        if (name == nullptr) {
          continue;
        }
        if (args.name().empty()) {
          result.add_available(name);
        } else if (args.name() == name) {
          match = candidate;
          break;
        }
      }
      if (args.name().empty()) {
        result.set_submitted(true);
        command->command_data()->M.PackFrom(result);
        return;
      }
      if (match == nullptr) {
        throw std::runtime_error("unknown UI command");
      }
      const auto* vtable = *reinterpret_cast<void* const* const*>(match);
      auto execute = reinterpret_cast<ExecuteFn>(vtable[8]);
      execute(match, static_cast<int>(args.wwkey()));
      result.set_executed(true);
      result.set_submitted(true);
      command->command_data()->M.PackFrom(result);
    });
  });
}


auto ui_right_click() {
  return get_async_cmd<ra2yrproto::commands::UiRightClick>([](auto* Q) {
    auto args = Q->command_data();
    auto* command = Q->c;

    get_ui_gameloop_command(Q, [args, command](auto* cb) {
      auto* display = DisplayClass::Instance.get();
      if (display == nullptr) {
        throw std::runtime_error("no display instance");
      }
      using RightClickFn = void(__thiscall*)(void*, unsigned);
      reinterpret_cast<RightClickFn>(0x693840)(display, 0);
      auto result = args;
      result.set_clicked(true);
      result.set_submitted(true);
      command->command_data()->M.PackFrom(result);
    });
  });
}


auto ui_sidebar_tab() {
  return get_async_cmd<ra2yrproto::commands::UiSidebarTab>([](auto* Q) {
    auto args = Q->command_data();
    auto* command = Q->c;

    get_ui_gameloop_command(Q, [args, command](auto* cb) {
      if (args.tab() < 0 || args.tab() > 3) {
        throw std::runtime_error("sidebar tab must be 0..3");
      }
      auto* display = DisplayClass::Instance.get();
      if (display == nullptr) {
        throw std::runtime_error("no display instance");
      }
      using SetTabFn = void(__thiscall*)(void*, int);
      reinterpret_cast<SetTabFn>(0x6A7590)(display, args.tab());
      auto result = args;
      result.set_submitted(true);
      command->command_data()->M.PackFrom(result);
    });
  });
}


auto ui_place_building() {
  return get_async_cmd<ra2yrproto::commands::UiPlaceBuilding>([](auto* Q) {
    auto args = Q->command_data();
    auto* command = Q->c;

    get_ui_gameloop_command(Q, [args, command](auto* cb) {
      auto* display = DisplayClass::Instance.get();
      if (display == nullptr) {
        throw std::runtime_error("no display instance");
      }
      if (args.cell_x() < 0 || args.cell_x() > 32767 ||
          args.cell_y() < 0 || args.cell_y() > 32767) {
        throw std::runtime_error("cell coordinates do not fit CellStruct");
      }
      auto* ctx = cb->get_state_context();
      const auto* player = ctx->current_player();
      if (player == nullptr) {
        throw std::runtime_error("no local player house");
      }
      const auto* factory = ctx->find_factory([&](const auto& v) {
        return v.object() == args.object_address();
      });
      if (factory == nullptr) {
        throw std::runtime_error("completed building has no factory");
      }
      // 0x4FB840 takes (player, FactoryClass*, BuildingClass*): the factory
      // provides the build data and the building provides the type. Passing
      // the building in the factory slot leaves CurrentBuildingType null and
      // the next placement tick dereferences it.
      auto* building = reinterpret_cast<BuildingClass*>(
          static_cast<std::uintptr_t>(args.object_address()));
      auto* house = reinterpret_cast<HouseClass*>(player->self());
      // The engine keeps the placement type in 0x880990. A rejected click
      // leaves it set so the player can try another cell; reuse that mode
      // instead of failing the begin call.
      auto* active_type = *reinterpret_cast<BuildingTypeClass**>(0x880990);
      if (active_type != nullptr) {
        if (active_type != building->Type) {
          throw std::runtime_error(
              "another building is already being placed; right-click to cancel it");
        }
      } else {
        FactoryClass* native_factory = nullptr;
        if (auto* factories = FactoryClass::Array.get()) {
          for (auto* candidate : *factories) {
            if (candidate != nullptr && candidate->Object == building &&
                candidate->Owner == house) {
              native_factory = candidate;
              break;
            }
          }
        }
        if (native_factory == nullptr) {
          throw std::runtime_error("completed building has no live factory");
        }
        using BeginPlaceFn = bool(__thiscall*)(void*, void*, void*);
        const bool begun = reinterpret_cast<BeginPlaceFn>(0x4FB840)(
            reinterpret_cast<void*>(house),
            reinterpret_cast<void*>(native_factory),
            reinterpret_cast<void*>(building));
        if (!begun) {
          throw std::runtime_error("cannot begin building placement");
        }
      }
      CellStruct cell{};
      cell.X = static_cast<short>(args.cell_x());
      cell.Y = static_cast<short>(args.cell_y());
      // Let the engine's own click decision validate the cell; an invalid
      // cell keeps the placement mode so the caller can try another cell.
      const int action = dispatch_click(display, cell, nullptr);
      auto result = args;
      result.set_placed(action != 0);
      result.set_submitted(true);
      command->command_data()->M.PackFrom(result);
    });
  });
}


auto ui_superweapon() {
  return get_async_cmd<ra2yrproto::commands::UiSuperweapon>([](auto* Q) {
    auto args = Q->command_data();
    auto* command = Q->c;

    get_ui_gameloop_command(Q, [args, command](auto* cb) {
      auto* display = DisplayClass::Instance.get();
      if (display == nullptr) {
        throw std::runtime_error("no display instance");
      }
      auto* player = *reinterpret_cast<HouseClass**>(0xA83D4C);
      if (player == nullptr) {
        throw std::runtime_error("no local player house");
      }
      const int count = *reinterpret_cast<int*>(
          reinterpret_cast<unsigned char*>(player) + 0x264);
      if (args.index() < 0 || args.index() >= count) {
        throw std::runtime_error("superweapon index is out of range");
      }
      if (args.cell_x() < 0 || args.cell_x() > 32767 ||
          args.cell_y() < 0 || args.cell_y() > 32767) {
        throw std::runtime_error("cell coordinates do not fit CellStruct");
      }
      ObjectClass* target = nullptr;
      if (args.has_object()) {
        auto* array = TechnoClass::Array.get();
        for (int i = 0; i < array->Count; ++i) {
          auto* object = array->GetItem(i);
          if (object != nullptr &&
              reinterpret_cast<unsigned>(object) == args.object_address()) {
            target = object;
            break;
          }
        }
        if (target == nullptr) {
          throw std::runtime_error("superweapon target is not available");
        }
      }
      auto* bytes = reinterpret_cast<unsigned char*>(display);
      // Keep the superweapon slot armed only for this dispatch. Any early exit
      // (including DecideAction returning 0) must restore the idle -1 state.
      struct SuperIndexReset {
        unsigned char* bytes;
        ~SuperIndexReset() {
          *reinterpret_cast<int*>(bytes + 0x11B8) = -1;
        }
      } super_index_reset{bytes};
      // A residual sidebar mode (repair/sell/beacon/waypoint) can consume the
      // click and make DecideAction look successful without launching.
      apply_mode(display, ra2yrproto::commands::UI_MODE_REPAIR, false);
      apply_mode(display, ra2yrproto::commands::UI_MODE_SELL, false);
      apply_mode(display, ra2yrproto::commands::UI_MODE_BEACON, false);
      apply_mode(display, ra2yrproto::commands::UI_MODE_WAYPOINT, false);
      *reinterpret_cast<int*>(bytes + 0x11B8) = args.index();
      bytes[0x11B0] = 0;
      bytes[0x11B1] = 0;
      bytes[0x11B2] = 0;
      bytes[0x11B3] = 0;
      bytes[0x11B4] = 0;

      CellStruct cell{};
      cell.X = static_cast<short>(args.cell_x());
      cell.Y = static_cast<short>(args.cell_y());
      const CoordStruct coord = CellClass::Cell2Coord(cell);
      using DecideFn = int(__thiscall*)(void*, const CellStruct*, void*, unsigned);
      const int action = reinterpret_cast<DecideFn>(0x692610)(
          display, &cell, target, 0);
      if (action == 0) {
        throw std::runtime_error("superweapon has no action for this target");
      }
      using LeftUpFn = void(__thiscall*)(
          void*, const CoordStruct*, const CellStruct*, void*, int, unsigned);
      reinterpret_cast<LeftUpFn>(0x4AB9B0)(
          display, &coord, &cell, target, action, 0);
      auto result = args;
      result.set_fired(true);
      result.set_submitted(true);
      command->command_data()->M.PackFrom(result);
    });
  });
}


auto ui_sidebar_cameo() {
  return get_async_cmd<ra2yrproto::commands::UiSidebarCameo>([](auto* Q) {
    auto args = Q->command_data();
    auto* command = Q->c;

    get_ui_gameloop_command(Q, [args, command](auto* cb) {
      if (args.tab() < 0 || args.tab() > 3) {
        throw std::runtime_error("sidebar tab must be 0..3");
      }
      auto* display = DisplayClass::Instance.get();
      if (display == nullptr) {
        throw std::runtime_error("no display instance");
      }
      // Enumeration must not change the active tab: switching through every
      // tab leaves the empty last tab visible and makes the cameo icons vanish.
      // Only a real click needs the tab active; the cameo objects exist for all
      // tabs, so the scan itself is side-effect free.
      if (args.item_type() >= 0) {
        using SetTabFn = void(__thiscall*)(void*, int);
        reinterpret_cast<SetTabFn>(0x6A7590)(display, args.tab());
      }

      auto* base = reinterpret_cast<unsigned char*>(0xB07E80);
      auto* parent = reinterpret_cast<unsigned char*>(display) + 0x1544 +
                     args.tab() * 0xF94;
      // The tab owns one build entry per buildable type; the cameo objects are
      // only the slots that display the page the tab is scrolled to.
      const int count = *reinterpret_cast<int*>(parent + 0x54);
      auto* entries = parent + 0x58;
      auto type_of = [entries](int idx) {
        return *reinterpret_cast<const int*>(entries + idx * 0x34 + 4);
      };
      auto index_of = [entries](int idx) {
        return *reinterpret_cast<const int*>(entries + idx * 0x34);
      };

      if (args.item_type() < 0) {
        auto result = args;
        if (args.all_pages()) {
          for (int idx = 0; idx < count; ++idx) {
            result.add_available(std::to_string(type_of(idx)) + ":" +
                                 std::to_string(index_of(idx)));
          }
        } else {
          const int row = *reinterpret_cast<int*>(parent + 0x44);
          for (int i = 0; i < 0xF0; ++i) {
            auto* cameo = base + i * 0x38;
            if (*reinterpret_cast<unsigned*>(cameo) != 0x7F2FCCu) {
              continue;
            }
            if (*reinterpret_cast<unsigned char**>(cameo + 0x2C) != parent) {
              continue;
            }
            const int pos = *reinterpret_cast<int*>(cameo + 0x30);
            const int idx = pos + row * 2;
            if (idx < 0 || idx >= count) {
              continue;
            }
            result.add_available(std::to_string(type_of(idx)) + ":" +
                                 std::to_string(index_of(idx)));
          }
        }
        result.set_submitted(true);
        command->command_data()->M.PackFrom(result);
        return;
      }

      int target = -1;
      for (int idx = 0; idx < count; ++idx) {
        if (type_of(idx) == args.item_type() &&
            index_of(idx) == args.item_index()) {
          target = idx;
          break;
        }
      }
      if (target < 0) {
        throw std::runtime_error("sidebar cameo is not available");
      }
      // A cameo slot reports entry `pos + row * 2`, so scrolling the tab to
      // target / 2 puts the entry on screen at pos 0 or 1. The action reads the
      // row when it runs, so no redraw is needed before the click.
      const int wanted_row = target / 2;
      if (*reinterpret_cast<int*>(parent + 0x44) != wanted_row) {
        *reinterpret_cast<int*>(parent + 0x44) = wanted_row;
      }
      const int wanted_pos = target - wanted_row * 2;
      void* match = nullptr;
      for (int i = 0; i < 0xF0; ++i) {
        auto* cameo = base + i * 0x38;
        if (*reinterpret_cast<unsigned*>(cameo) != 0x7F2FCCu) {
          continue;
        }
        if (*reinterpret_cast<unsigned char**>(cameo + 0x2C) != parent) {
          continue;
        }
        if (*reinterpret_cast<int*>(cameo + 0x30) == wanted_pos) {
          match = cameo;
          break;
        }
      }
      if (match == nullptr) {
        throw std::runtime_error("sidebar has no cameo slot on that page");
      }

      using ActionFn = bool(__thiscall*)(void*, unsigned, unsigned*, unsigned);
      unsigned key = 0;
      auto action = reinterpret_cast<ActionFn>(0x6AAD00);
      const unsigned flags = args.right_click() ? 0x10u : 0x1u;
      const unsigned modifier = args.shift() ? 1u : 0u;
      const bool clicked = action(match, flags, &key, modifier);
      if (!args.right_click()) {
        // Real mouse input sends a matching left-up after left-press; without
        // it the cameo can keep its pressed visual state until a redraw.
        action(match, 0x8u, &key, 0u);
      }
      auto result = args;
      result.set_clicked(clicked);
      result.set_submitted(true);
      command->command_data()->M.PackFrom(result);
    });
  });
}


std::map<std::string, ra2yrcpp::command::iservice_cmd::handler_t>
ra2yrcpp::commands_game::get_commands() {
  return {
      unit_order(),          //
      produce_order(),       //
      place_building(),      //
      building_repair(),     //
      set_primary_factory(), //
      set_rally_point(),     //
      launch_superweapon(),  //
      launch_chronosphere(), //
      place_beacon(),        //
      remove_beacon(),       //
      set_beacon_text(),     //
      ui_click(),            //
      ui_sequence(),         //
      ui_waypoint_check(),   //
      ui_select(),           //
      ui_command(),          //
      ui_right_click(),      //
      ui_sidebar_tab(),      //
      ui_place_building(),   //
      ui_superweapon(),      //
      ui_sidebar_cameo(),    //
  };
}
