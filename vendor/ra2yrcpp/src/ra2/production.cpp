#include "production.hpp"

#include "command/is_command.hpp"
#include "hooks_yr.hpp"
#include "logging.hpp"
#include "ra2/abi.hpp"
#include "ra2/yrpp_export.hpp"
#include "ra2yrproto/production.pb.h"
#include "ra2yrproto/ra2yr.pb.h"
#include "ra2yrcpp.hpp"
#include "types.h"

#include <fmt/core.h>

#include <algorithm>
#include <cstdint>
#include <map>
#include <stdexcept>
#include <string>

namespace {

using ra2yrproto::commands::ProductionControl;
using Action = ProductionControl::Action;
using Line = ProductionControl::Line;

/// Upper bound on the items one call may request.
constexpr int MAX_ITEMS = 64;

HouseClass* current_house() {
  auto* H = HouseClass::CurrentPlayer.get();
  if (H == nullptr) {
    throw std::runtime_error("no local player house");
  }
  return H;
}

/// The player's primary factory for one line. The engine assigns one factory
/// per line for the whole match, so this is null only before the line is used.
FactoryClass* find_factory(HouseClass* H, Line line) {
  switch (line) {
    case ProductionControl::LINE_STRUCTURES:
      return H->Primary_ForBuildings;
    case ProductionControl::LINE_DEFENSE:
      return H->Primary_ForDefenses;
    case ProductionControl::LINE_INFANTRY:
      return H->Primary_ForInfantry;
    case ProductionControl::LINE_VEHICLES:
      return H->Primary_ForVehicles;
    case ProductionControl::LINE_NAVAL:
      return H->Primary_ForShips;
    case ProductionControl::LINE_AIRCRAFT:
      return H->Primary_ForAircraft;
    default:
      throw std::runtime_error("line is required for this action");
  }
}

FactoryClass* require_factory(HouseClass* H, Line line) {
  if (line == ProductionControl::LINE_UNSPECIFIED) {
    throw std::runtime_error("line is required for this action");
  }
  auto* F = find_factory(H, line);
  if (F == nullptr) {
    throw std::runtime_error("the selected line has no factory yet");
  }
  return F;
}

int item_count(const ProductionControl& A) {
  const int count = A.count() > 0 ? A.count() : 1;
  if (count > MAX_ITEMS) {
    throw std::runtime_error(
        fmt::format("count must be at most {}", MAX_ITEMS));
  }
  return count;
}

TechnoTypeClass* require_type(ra2::StateContext* ctx,
                              const ra2yrproto::ra2yr::ObjectTypeClass& T) {
  if (T.pointer_self() == 0U) {
    throw std::runtime_error("object_type.pointer_self is required");
  }
  const auto* tc = ctx->get_type_class(T.pointer_self());
  return reinterpret_cast<TechnoTypeClass*>(tc->pointer_self());
}

/// Submits one production request per item. Each request is a separate engine
/// event, so a queued unit line receives them in submission order.
int produce(ra2::abi::ABIGameMD* abi, ra2::StateContext* ctx,
            const ProductionControl& A) {
  auto* H = current_house();
  auto* item = require_type(ctx, A.object_type());
  const auto verdict = ra2::abi::HouseClass_CanBuild::call(abi, H, item, false,
                                                           false);
  if (verdict != CanBuildResult::Buildable) {
    throw std::runtime_error(
        fmt::format("unbuildable {}", A.object_type().ShortDebugString()));
  }

  const int count = item_count(A);
  for (int i = 0; i < count; i++) {
    ra2yrproto::ra2yr::Event E;
    E.set_event_type(ra2yrproto::ra2yr::NETWORK_EVENT_Produce);
    auto* P = E.mutable_production();
    P->set_heap_id(A.object_type().array_index());
    P->set_rtti_id(static_cast<i32>(A.object_type().type()));
    P->set_is_naval(item->Naval ? 1 : 0);
    // Deliberately not de-duplicated: the queue is a list and the player may
    // ask for the same item repeatedly. The increasing frame keeps the order.
    (void)ctx->add_event(E, static_cast<u32>(i + 1), false, false);
  }
  return count;
}

TechnoTypeClass* current_type(FactoryClass* F) {
  if (F->Object != nullptr) {
    return F->Object->GetTechnoType();
  }
  if (F->QueuedObjects.Count > 0) {
    return F->QueuedObjects.Items[0];
  }
  throw std::runtime_error("the selected line has no current product");
}

void add_production_event(ra2::StateContext* ctx,
                          ra2yrproto::ra2yr::NetworkEvent kind,
                          TechnoTypeClass* item, u32 frame_delay) {
  ra2yrproto::ra2yr::Event E;
  E.set_event_type(kind);
  auto* P = E.mutable_production();
  P->set_heap_id(item->GetArrayIndex());
  P->set_rtti_id(static_cast<i32>(item->WhatAmI()));
  P->set_is_naval(item->Naval ? 1 : 0);
  (void)ctx->add_event(E, frame_delay, false, false);
}

bool control(ra2::abi::ABIGameMD* abi, ra2::StateContext* ctx,
             const ProductionControl& A) {
  auto* H = current_house();
  switch (A.action()) {
    case ProductionControl::ACTION_SUSPEND:
    case ProductionControl::ACTION_RESUME: {
      auto* F = require_factory(H, A.line());
      const bool want_suspended = A.action() == ProductionControl::ACTION_SUSPEND;
      if (F->IsSuspended == want_suspended) {
        return false;
      }
      auto* item = current_type(F);
      // Suspend is a network event: the engine applies the toggle on every
      // seat. Calling FactoryClass::Suspend directly would only change this
      // client and desync the match.
      add_production_event(ctx, ra2yrproto::ra2yr::NETWORK_EVENT_Suspend,
                            item, 1);
      return true;
    }
    case ProductionControl::ACTION_CANCEL_CURRENT: {
      // Abandoning through the engine's own event keeps the factory usable and
      // restarts a queued item; the direct call leaves it suspended for good.
      require_factory(H, A.line());
      auto* item = require_type(ctx, A.object_type());
      ra2yrproto::ra2yr::Event E;
      E.set_event_type(ra2yrproto::ra2yr::NETWORK_EVENT_Abandon);
      auto* P = E.mutable_production();
      P->set_heap_id(A.object_type().array_index());
      P->set_rtti_id(static_cast<i32>(A.object_type().type()));
      P->set_is_naval(item->Naval ? 1 : 0);
      (void)ctx->add_event(E, 1, false, false);
      return true;
    }
    case ProductionControl::ACTION_REMOVE_QUEUED: {
      auto* F = require_factory(H, A.line());
      auto* item = require_type(ctx, A.object_type());
      int queued = 0;
      for (int i = 0; i < F->QueuedObjects.Count; i++) {
        if (F->QueuedObjects.Items[i] == item) {
          queued++;
        }
      }
      if (queued == 0) {
        return false;
      }
      const int count = item_count(A);
      if (count != queued) {
        throw std::runtime_error(
            "remove_queued can only clear the whole queued batch of this type; "
            "request count equal to the queued count, or cancel_current first");
      }
      // AbandonAll removes every queued item of the type and skips the
      // current product. A single Abandon event also touches the current
      // product when the type matches and can crash the engine; the direct
      // FactoryClass call would desync.
      add_production_event(ctx, ra2yrproto::ra2yr::NETWORK_EVENT_AbandonAll,
                           item, 1);
      return true;
    }
    default:
      throw std::runtime_error("unsupported action");
  }
}

auto production_control() {
  return ra2yrcpp::command::get_async_cmd<ProductionControl>([](auto* Q) {
    auto args = Q->command_data();
    auto* C = Q->c;

    ra2yrcpp::hooks_yr::get_gameloop_command(Q, [args, C](auto* cb) {
      auto* ctx = cb->get_state_context();
      ProductionControl result;
      result.set_action(args.action());
      result.set_line(args.line());
      if (args.action() == ProductionControl::ACTION_PRODUCE) {
        result.set_accepted(produce(cb->abi(), ctx, args));
      } else {
        result.set_changed(control(cb->abi(), ctx, args));
      }
      C->command_data()->M.PackFrom(result);
    });
  });
}

}  // namespace

std::map<std::string, ra2yrcpp::command::iservice_cmd::handler_t>
commands_production::get_commands() {
  return {
      production_control(),  //
  };
}
