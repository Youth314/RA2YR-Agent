#include "commands_yr.hpp"

#include "ra2yrproto/commands_yr.pb.h"
#include "ra2yrproto/ra2yr.pb.h"

#include "command/is_command.hpp"
#include "constants.hpp"
#include "hooks_yr.hpp"
#include "is_context.hpp"
#include "logging.hpp"
#include "protocol/helpers.hpp"
#include "ra2/abi.hpp"
#include "ra2/common.hpp"
#include "ra2/state_parser.hpp"
#include "ra2/yrpp_export.hpp"
#include "ra2yrcpp.hpp"
#include "types.h"

#include <fmt/core.h>

#include <algorithm>
#include <map>
#include <stdexcept>
#include <string>

using ra2yrcpp::command::get_async_cmd;
using ra2yrcpp::command::get_cmd;
using ra2yrcpp::command::message_result;

using ra2yrcpp::hooks_yr::get_gameloop_command;

// TODO(shmocz): don't allow deploying of already deployed object
static void unit_action(u32 p_object, ra2yrproto::ra2yr::UnitAction a,
                        ra2::abi::ABIGameMD* abi) {
  using ra2yrproto::ra2yr::UnitAction;
  switch (a) {
    case UnitAction::UNIT_ACTION_DEPLOY:
      abi->DeployObject(p_object);  // NB. doesn't work online
      break;
    case UnitAction::UNIT_ACTION_SELL:
      abi->SellBuilding(p_object);
      break;
    case UnitAction::UNIT_ACTION_SELECT:
      (void)abi->SelectObject(p_object);
      break;
    default:
      break;
  }
}

namespace cmd {
auto click_event() {
  return get_cmd<ra2yrproto::commands::ClickEvent>([](auto* Q) {
    auto args = Q->command_data();

    get_gameloop_command(Q, [args](auto* cb) {
      for (auto k : args.object_addresses()) {
        auto* OE = cb->get_state_context()->get_object([&](const auto& v) {
          return v.pointer_self() == k && !v.in_limbo();
        });
        if (OE == nullptr) {
          continue;
        }

        dprintf("clickevent {} {}", k,
                ra2yrproto::ra2yr::NetworkEvent_Name(args.event()));
        if (!cb->abi()->ClickEvent(k, args.event())) {
          throw std::runtime_error(
              fmt::format("ClickEvent failed. object={},event={}", k,
                          static_cast<int>(args.event())));
        }
      }
    });
  });
}

auto unit_command() {
  return get_cmd<ra2yrproto::commands::UnitCommand>([](auto* Q) {
    auto args = Q->command_data();

    get_gameloop_command(Q, [args](auto* cb) {
      if (args.action() != ra2yrproto::ra2yr::UnitAction::UNIT_ACTION_SELECT &&
          !ra2::is_local(cb->game_state()->houses())) {
        throw std::runtime_error(fmt::format("invalid local action: {}",
                                             static_cast<int>(args.action())));
      }

      for (auto k : args.object_addresses()) {
        if (cb->get_state_context()->get_object([&](const auto& v) {
              return v.pointer_self() == k && !v.in_limbo();
            }) != nullptr) {
          unit_action(k, args.action(), cb->abi());
        }
      }
    });
  });
}

auto get_game_state() {
  return get_cmd<ra2yrproto::commands::GetGameState>([](auto* Q) {
    auto& M = ra2yrcpp::hooks_yr::MainData::get();
    M.lock();
    auto* D = M.data();
    bool single_step = ra2yrcpp::Main::get()->config().c().single_step;
    // Unpause game if single-step mode.
    if (single_step && D->game_paused.get()) {
      M.unlock();
      D->game_paused.wait(true);
      M.lock();
    }

    // The score screen appears after the game loop stops, so its totals must be
    // read at request time rather than taken from the last per-frame snapshot.
    ra2::parse_MatchScores(D->sv.mutable_game_state());
    Q->command_data().mutable_state()->CopyFrom(D->sv.game_state());
    if (single_step) {
      D->game_paused.store(false);
    }
    M.unlock();
  });
}

auto inspect_configuration() {
  return get_cmd<ra2yrproto::commands::InspectConfiguration>([](auto* Q) {
    auto [mut, M] = ra2yrcpp::hooks_yr::MainData::acquire();
    auto& res = Q->command_data();
    if (res.update()) {
      M->update_config(
          ra2yrcpp::config::Config(ra2yrcpp::protocol::to_json(res.config())));
    }
    (void)ra2yrcpp::protocol::from_json(
        ra2yrcpp::Main::get()->config().to_json(), res.mutable_config());
  });
}

// NB. CellClicked not called for moving units, but for attack (and what
// else?) ClickedMission seems to be used for various other events
auto mission_clicked() {
  return get_cmd<ra2yrproto::commands::MissionClicked>([](auto* Q) {
    auto args = Q->command_data();

    // TODO(shmocz): Figure out a way to avoid copies. the command protobuf
    // message is already stored in the Command object, but since it's of type
    // `Any`, a message object with appropriate type needs to be allocated for
    // unpacking.
    get_gameloop_command(Q, [args](auto* cb) {
      for (const auto k : args.object_addresses()) {
        auto* OE = cb->get_state_context()->get_object([&](const auto& v) {
          return v.pointer_self() == k && !v.in_limbo();
        });
        if (OE == nullptr) {
          continue;
        }

        auto c = args.coordinates();
        if (!ra2::abi::ClickMission::call(
                cb->abi(), k, static_cast<Mission>(args.event()),
                args.target_object(), ra2::get_map_cell(c), nullptr)) {
          throw std::runtime_error("ClickMission error");
        }
      }
    });
  });
}

auto add_event() {
  return get_async_cmd<ra2yrproto::commands::AddEvent>([](auto* Q) {
    auto args = Q->command_data();
    auto* cmd = Q->c;

    get_gameloop_command(Q, [args, cmd](auto* it) {
      auto E = it->get_state_context()->add_event(
          args.event(), args.frame_delay(), args.spoof(), false);

      auto r = message_result<ra2yrproto::commands::AddEvent>(cmd);
      auto* ev = r.mutable_event();
      ev->CopyFrom(args.event());
      // FIXME(shmocz): properly get the timing
      ev->set_timing(E.timing);
      cmd->command_data()->M.PackFrom(r);
    });
  });
}

auto place_query() {
  return get_async_cmd<ra2yrproto::commands::PlaceQuery>([](auto* Q) {
    auto args = Q->command_data();
    auto* C = Q->c;
    if (ra2yrcpp::protocol::truncate(args.mutable_coordinates(),
                                     cfg::PLACE_QUERY_MAX_LENGTH)) {
      wrprintf("truncated place query to size {}", args.coordinates().size());
    }

    get_gameloop_command(Q, [args, C](auto* cb) {
      auto* SC = cb->get_state_context();
      auto* B = SC->get_type_class(args.type_class());
      auto* house = SC->get_house(args.house_class());
      if (house == nullptr) {
        throw std::runtime_error(
            fmt::format("invalid house {}", args.house_class()));
      }

      auto r = args;
      r.clear_coordinates();
      r.clear_verdicts();

      // Call for each cell
      if (B != nullptr) {
        auto* P = reinterpret_cast<BuildingTypeClass*>(B->pointer_self());
        auto* fnd = P == nullptr ? nullptr :
            ra2::abi::BuildingTypeClass_GetFoundationData::call(
                cb->abi(), P, true);
        // The engine stores the clicked cell and derives the foundation's
        // top-left from it. The native checks (and the real click path) all
        // expect that top-left, not the clicked cell. Derive the bounding box
        // from the foundation list instead of calling the width/height natives:
        // this keeps the query on the already-proven read-only path.
        int min_x = 0x7FFFFFFF;
        int min_y = 0x7FFFFFFF;
        int max_x = -0x7FFFFFFF;
        int max_y = -0x7FFFFFFF;
        if (fnd != nullptr) {
          for (auto* f = fnd; !(f->X == 0x7FFF && f->Y == 0x7FFF); ++f) {
            min_x = std::min(min_x, static_cast<int>(f->X));
            min_y = std::min(min_y, static_cast<int>(f->Y));
            max_x = std::max(max_x, static_cast<int>(f->X));
            max_y = std::max(max_y, static_cast<int>(f->Y));
          }
        }
        const int width = (max_x >= min_x) ? max_x - min_x + 1 : 1;
        const int height = (max_y >= min_y) ? max_y - min_y + 1 : 1;
        const int offset_x = -((width - 1) >> 1);
        const int offset_y = -((height - 1) >> 1);
        const auto p_DisplayClass = 0x87F7E8u;
        for (auto& c : args.coordinates()) {
          const auto click = ra2::coord_to_cell(c);
          auto* v = r.add_verdicts();
          v->mutable_cell()->CopyFrom(c);
          if (click.X < 0 || click.Y < 0 || fnd == nullptr || P == nullptr) {
            continue;
          }
          CellStruct top_left{};
          top_left.X = static_cast<short>(click.X + offset_x);
          top_left.Y = static_cast<short>(click.Y + offset_y);
          auto* cs = &top_left;
          const bool proximity = ra2::abi::DisplayClass_Passes_Proximity_Check::call(
              cb->abi(), p_DisplayClass, P, house->array_index(), fnd, cs);
          const bool proximity_extra = ra2::abi::DisplayClass_SomeCheck::call(
              cb->abi(), p_DisplayClass, P, house->array_index(), fnd, cs);
          const bool can_place = ra2::abi::BuildingTypeClass_CanPlaceHere::call(
              cb->abi(), B->pointer_self(), cs, house->self());
          v->set_proximity(proximity);
          v->set_proximity_extra(proximity_extra);
          v->set_can_place(can_place);
          // The native proximity check marks the whole footprint red when it
          // fails, so there is no per-cell overlay to evaluate in that case;
          // report it once on the verdict and skip the foundation loop.
          // Otherwise mirror the preview: a cell stays green when it is not
          // hidden and no object occupies it. This is the visual check only;
          // the click additionally requires can_place (see the legal gate).
          if (!proximity) {
            v->set_reason("out_of_range");
          } else {
            for (auto* f = fnd; !(f->X == 0x7FFF && f->Y == 0x7FFF); ++f) {
              CellStruct map_cell{};
              map_cell.X = static_cast<short>(top_left.X + f->X);
              map_cell.Y = static_cast<short>(top_left.Y + f->Y);
              CoordStruct coord = CellClass::Cell2Coord(map_cell);
              const bool shrouded = cb->abi()->DisplayClass_IsCellShrouded(
                  p_DisplayClass, &coord);
              auto* cell = cb->abi()->DisplayClass_GetCellClass(
                  p_DisplayClass, &map_cell);
              const bool occupied = cell != nullptr &&
                  (cell->FirstObject != nullptr || cell->AltObject != nullptr);
              const bool can_exist = cell != nullptr &&
                  cb->abi()->CellClass_CanThisExistHere(
                      reinterpret_cast<std::uintptr_t>(cell),
                      static_cast<int>(P->SpeedType),
                      reinterpret_cast<std::uintptr_t>(P),
                      house->self());
              auto* fc = v->add_foundation();
              fc->mutable_cell()->set_x(coord.X);
              fc->mutable_cell()->set_y(coord.Y);
              fc->set_shrouded(shrouded);
              fc->set_green(!shrouded && !occupied);
              fc->set_can_exist(can_exist);
              if (occupied) {
                fc->set_reason("occupied");
              } else if (shrouded) {
                fc->set_reason("shrouded");
              } else if (!can_exist) {
                fc->set_reason("blocked");
              }
            }
          }
          if (proximity && proximity_extra && can_place) {
            auto* cnew = r.add_coordinates();
            cnew->CopyFrom(c);
          }
        }
      }
      // copy results
      C->command_data()->M.PackFrom(r);
    });
  });
}

auto send_message() {
  return get_cmd<ra2yrproto::commands::AddMessage>([](auto* Q) {
    auto args = Q->command_data();

    get_gameloop_command(Q, [args](auto* cb) {
      cb->abi()->AddMessage(1, args.message(), args.color(), 0x4046,
                            args.duration_frames(), false);
    });
  });
}

static void convert_map_data(ra2yrproto::ra2yr::MapDataSoA* dst,
                             ra2yrproto::ra2yr::MapData* src) {
  const auto sz = src->cells().size();

  for (int i = 0U; i < sz; i++) {
    dst->add_land_type(src->cells(i).land_type());
    dst->add_radiation_level(src->cells(i).radiation_level());
    dst->add_height(src->cells(i).height());
    dst->add_level(src->cells(i).level());
    dst->add_overlay_data(src->cells(i).overlay_data());
    dst->add_tiberium_value(src->cells(i).tiberium_value());
    dst->add_shrouded(src->cells(i).shrouded());
    dst->add_passability(src->cells(i).passability());
  }
  dst->set_map_width(src->width());
  dst->set_map_height(src->height());
}

// windows.h idiotism
#undef GetMessage

///
/// Read a protobuf message from storage determined by command argument type.
auto read_value() {
  return get_cmd<ra2yrproto::commands::ReadValue>([](auto* Q) {
    auto [mut, M] = ra2yrcpp::hooks_yr::MainData::acquire();
    auto& A = Q->command_data();
    // find the first field that's been set
    auto sf = ra2yrcpp::protocol::find_set_fields(A.data());
    if (sf.empty()) {
      throw std::runtime_error("no field specified");
    }
    auto* fld = sf[0];
    auto* D = A.mutable_data();

    if (fld->name() == "current_frame") {
      D->set_current_frame(static_cast<unsigned>(Unsorted::CurrentFrame));
      return;
    }
    if (fld->name() == "game_state") {
      // The score screen appears after the game loop stops, so read its totals
      // now instead of serving the snapshot captured on the last frame.
      ra2::parse_MatchScores(M->data()->sv.mutable_game_state());
    }
    if (fld->name() == "map_data_soa") {
      convert_map_data(D->mutable_map_data_soa(),
                       M->data()->sv.mutable_map_data());
    } else {
      // TODO(shmocz): use oneof
      ra2yrcpp::protocol::copy_field(D, &M->data()->sv, fld);
    }
  });
}

}  // namespace cmd

std::map<std::string, ra2yrcpp::command::iservice_cmd::handler_t>
commands_yr::get_commands() {
  return {
      cmd::click_event(),            //
      cmd::unit_command(),           //
      cmd::get_game_state(),         //
      cmd::inspect_configuration(),  //
      cmd::mission_clicked(),        //
      cmd::add_event(),              //
      cmd::place_query(),            //
      cmd::send_message(),           //
      cmd::read_value(),             //
  };
}
