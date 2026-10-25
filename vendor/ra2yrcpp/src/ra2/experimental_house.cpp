#include "experimental_house.hpp"

#include "command/is_command.hpp"
#include "hooks_yr.hpp"
#include "logging.hpp"
#include "ra2/abi.hpp"
#include "ra2/yrpp_export.hpp"
#include "ra2yrproto/experimental_house.pb.h"
#include "ra2yrproto/ra2yr.pb.h"
#include "ra2yrcpp.hpp"
#include "types.h"

#include <fmt/core.h>

#include <map>
#include <stdexcept>
#include <string>

namespace {

using ra2yrproto::commands::ExperimentalHouseControl;
using Action = ExperimentalHouseControl::Action;

/// Upper bound on units listed by one inspection.
constexpr int MAX_LISTED_UNITS = 64;

struct SavedPolicy {
  bool production;
  bool autocreate;
  bool ai_triggers;
  bool auto_base;
  int iq;
  int iq2;
};

struct Lease {
  u64 id;
  u32 house_address;
  DWORD house_unique_id;
  SavedPolicy saved;
  bool unit_released;
  DWORD unit_unique_id;
  u32 unit_address;
  bool saved_recruitable;
};

/// Indexed by HouseClass::ArrayIndex. Every access happens in a game-loop callback.
std::map<int, Lease> leases;
u64 next_lease_id = 1;

using TeamClass_LiberateMember =
    ra2::abi::Caller<0x6EA870U,
                     char __cdecl (*)(TeamClass*, FootClass*, int, char)>;

void fill_policy(ExperimentalHouseControl::Policy* P, const HouseClass* H) {
  P->set_production(H->Production);
  P->set_autocreate(H->AutocreateAllowed);
  P->set_ai_triggers(H->AITriggersActive);
  P->set_auto_base(H->AutoBaseBuilding);
  P->set_iq(H->IQLevel);
  P->set_iq2(H->IQLevel2);
}

SavedPolicy save_policy(const HouseClass* H) {
  return SavedPolicy{H->Production,      H->AutocreateAllowed,
                     H->AITriggersActive, H->AutoBaseBuilding,
                     H->IQLevel,         H->IQLevel2};
}

/// Clears the flags that drive native AI decisions. Factory execution, movement,
/// combat and timers are untouched.
void apply_takeover(HouseClass* H) {
  H->Production = false;
  H->AutocreateAllowed = false;
  H->AITriggersActive = false;
  H->AutoBaseBuilding = false;
  H->IQLevel = 0;
  H->IQLevel2 = 0;
}

void apply_saved(HouseClass* H, const SavedPolicy& S) {
  H->Production = S.production;
  H->AutocreateAllowed = S.autocreate;
  H->AITriggersActive = S.ai_triggers;
  H->AutoBaseBuilding = S.auto_base;
  H->IQLevel = S.iq;
  H->IQLevel2 = S.iq2;
}

HouseClass* find_house(int index, DWORD unique_id) {
  auto* A = HouseClass::Array.get();
  if (A == nullptr || index < 0 || index >= A->Count) {
    throw std::runtime_error(
        fmt::format("house index {} is out of range", index));
  }
  auto* H = A->Items[index];
  if (H == nullptr) {
    throw std::runtime_error(fmt::format("house {} is empty", index));
  }
  if (H->ArrayIndex != index) {
    throw std::runtime_error(fmt::format("house {} index mismatch", index));
  }
  if (unique_id != 0U && H->UniqueID != unique_id) {
    throw std::runtime_error(fmt::format(
        "house {} identity changed ({} != {})", index, H->UniqueID, unique_id));
  }
  return H;
}

TechnoClass* find_techno(DWORD unique_id) {
  auto* A = TechnoClass::Array.get();
  if (A == nullptr) {
    return nullptr;
  }
  for (int i = 0; i < A->Count; i++) {
    auto* O = A->Items[i];
    if (O != nullptr && O->UniqueID == unique_id) {
      return O;
    }
  }
  return nullptr;
}

bool is_unit(ra2::abi::ABIGameMD* abi, AbstractClass* p) {
  const auto t = ra2::abi::AbstractClass_WhatAmI::call(abi, p);
  return t == UnitClass::AbsID || t == InfantryClass::AbsID;
}

const char* type_id(ra2::abi::ABIGameMD* abi, TechnoClass* O) {
  const auto t = ra2::abi::AbstractClass_WhatAmI::call(abi, O);
  if (t == UnitClass::AbsID) {
    auto* T = reinterpret_cast<UnitClass*>(O)->Type;
    return T == nullptr ? "" : T->ID;
  }
  if (t == InfantryClass::AbsID) {
    auto* T = reinterpret_cast<InfantryClass*>(O)->Type;
    return T == nullptr ? "" : T->ID;
  }
  if (t == BuildingClass::AbsID) {
    auto* T = reinterpret_cast<BuildingClass*>(O)->Type;
    return T == nullptr ? "" : T->ID;
  }
  if (t == AircraftClass::AbsID) {
    auto* T = reinterpret_cast<AircraftClass*>(O)->Type;
    return T == nullptr ? "" : T->ID;
  }
  return "";
}

void fill_unit(ra2::abi::ABIGameMD* abi, TechnoClass* O,
               ExperimentalHouseControl::Unit* U) {
  auto* F = reinterpret_cast<FootClass*>(O);
  U->set_unique_id(O->UniqueID);
  U->set_address(reinterpret_cast<u32>(O));
  U->set_type_name(type_id(abi, O));
  U->set_team_unique_id(F->Team == nullptr ? 0U : F->Team->UniqueID);
  U->set_team_count(F->Team == nullptr ? 0 : F->Team->TotalObjects);
  U->set_recruitable(O->RecruitableA);
  U->set_mission(static_cast<int>(O->CurrentMission));
  U->set_x(O->Location.X);
  U->set_y(O->Location.Y);
}

void fill_result(ra2::abi::ABIGameMD* abi, HouseClass* H,
                 ExperimentalHouseControl::Result* R) {
  R->set_frame(Unsorted::CurrentFrame);
  R->set_house_unique_id(H->UniqueID);
  auto* CP = HouseClass::CurrentPlayer.get();
  R->set_global_player_address(reinterpret_cast<u32>(CP));
  R->set_global_player_unique_id(CP == nullptr ? 0U : CP->UniqueID);
  R->set_human(H->IsHumanPlayer);
  R->set_player_control(H->IsInPlayerControl);
  fill_policy(R->mutable_policy(), H);

  auto* A = TechnoClass::Array.get();
  if (A == nullptr) {
    return;
  }
  int listed = 0;
  for (int i = 0; i < A->Count && listed < MAX_LISTED_UNITS; i++) {
    auto* O = A->Items[i];
    if (O == nullptr || O->Owner != H || !is_unit(abi, O)) {
      continue;
    }
    fill_unit(abi, O, R->add_units());
    listed++;
  }
}

Lease& require_lease(int index, const HouseClass* H, u64 lease_id) {
  auto it = leases.find(index);
  if (it == leases.end()) {
    throw std::runtime_error(
        fmt::format("house {} has no active experiment lease", index));
  }
  auto& L = it->second;
  if (lease_id == 0U || L.id != lease_id) {
    throw std::runtime_error(fmt::format("house {} lease mismatch", index));
  }
  if (L.house_unique_id != H->UniqueID ||
      L.house_address != reinterpret_cast<u32>(H)) {
    throw std::runtime_error(fmt::format("house {} identity changed", index));
  }
  return L;
}

void reject_unusable(HouseClass* H, int index) {
  if (H->Defeated) {
    throw std::runtime_error(fmt::format("house {} is defeated", index));
  }
  if (H->Type != nullptr && H->Type->MultiplayPassive) {
    throw std::runtime_error(
        fmt::format("house {} is a multiplayer passive house", index));
  }
  if (H->IsHumanPlayer || H->IsInPlayerControl) {
    throw std::runtime_error(
        fmt::format("house {} is under player control", index));
  }
  if (HouseClass::CurrentPlayer.get() == H) {
    throw std::runtime_error(
        fmt::format("house {} is the local player house", index));
  }
  // Implausible values indicate a layout mismatch; never write in that case.
  if (H->IQLevel < 0 || H->IQLevel > 100 || H->IQLevel2 < 0 ||
      H->IQLevel2 > 100) {
    throw std::runtime_error(
        fmt::format("house {} has implausible AI levels ({}, {})", index,
                    H->IQLevel, H->IQLevel2));
  }
  if (leases.count(index) != 0) {
    throw std::runtime_error(
        fmt::format("house {} already has an active lease; restore it first",
                    index));
  }
}

void inspect(ra2::abi::ABIGameMD* abi, const ExperimentalHouseControl& A,
             ExperimentalHouseControl::Result* R) {
  auto* H = find_house(static_cast<int>(A.house_index()), A.house_unique_id());
  fill_result(abi, H, R);
  auto it = leases.find(static_cast<int>(A.house_index()));
  if (it != leases.end()) {
    R->set_lease_id(it->second.id);
    R->set_requires_restart(it->second.unit_released);
  }
}

void acquire(ra2::abi::ABIGameMD* abi, const ExperimentalHouseControl& A,
             ExperimentalHouseControl::Result* R) {
  const int index = static_cast<int>(A.house_index());
  auto* H = find_house(index, A.house_unique_id());
  reject_unusable(H, index);

  Lease L{};
  L.id = next_lease_id++;
  L.house_address = reinterpret_cast<u32>(H);
  L.house_unique_id = H->UniqueID;
  L.saved = save_policy(H);
  L.unit_released = false;
  L.unit_unique_id = 0U;
  L.unit_address = 0U;
  L.saved_recruitable = false;
  leases[index] = L;

  apply_takeover(H);
  fill_result(abi, H, R);
  auto* O = R->mutable_original_policy();
  O->set_production(L.saved.production);
  O->set_autocreate(L.saved.autocreate);
  O->set_ai_triggers(L.saved.ai_triggers);
  O->set_auto_base(L.saved.auto_base);
  O->set_iq(L.saved.iq);
  O->set_iq2(L.saved.iq2);
  R->set_lease_id(L.id);
}

/// Walks the team member chain. Returns how often `target` appears, up to a
/// bound, so a corrupt chain cannot loop forever.
int count_in_team(TeamClass* T, FootClass* target) {
  constexpr int MAX_MEMBERS = 512;
  int seen = 0;
  int found = 0;
  FootClass* cur = T->FirstUnit;
  while (cur != nullptr && seen < MAX_MEMBERS) {
    if (cur == target) {
      found++;
    }
    if (cur->Team != T) {
      break;
    }
    cur = cur->NextTeamMember;
    seen++;
  }
  return found;
}

void release_unit(ra2::abi::ABIGameMD* abi, const ExperimentalHouseControl& A,
                  ExperimentalHouseControl::Result* R) {
  const int index = static_cast<int>(A.house_index());
  auto* H = find_house(index, A.house_unique_id());
  auto& L = require_lease(index, H, A.lease_id());
  if (L.unit_released) {
    throw std::runtime_error(
        fmt::format("house {} already released unit {} in this lease", index,
                    L.unit_unique_id));
  }
  if (A.unit_unique_id() == 0U) {
    throw std::runtime_error("unit_unique_id is required");
  }

  auto* O = find_techno(A.unit_unique_id());
  if (O == nullptr) {
    throw std::runtime_error(
        fmt::format("unit {} is not present", A.unit_unique_id()));
  }
  if (O->Owner != H) {
    throw std::runtime_error(
        fmt::format("unit {} does not belong to house {}", O->UniqueID, index));
  }
  if (!O->IsOnMap || O->InLimbo || O->Health <= 0) {
    throw std::runtime_error(
        fmt::format("unit {} is not an on-map object", O->UniqueID));
  }
  auto* F = reinterpret_cast<FootClass*>(O);
  auto* T = F->Team;
  if (T == nullptr) {
    throw std::runtime_error(
        fmt::format("unit {} is already outside a team", O->UniqueID));
  }
  if (T->Owner != H) {
    throw std::runtime_error(
        fmt::format("team {} belongs to another house", T->UniqueID));
  }
  if (A.expected_team_unique_id() != 0U &&
      T->UniqueID != A.expected_team_unique_id()) {
    throw std::runtime_error(fmt::format("unit {} team identity changed",
                                        O->UniqueID));
  }
  // Removing the last member may destroy the team and leave raw pointers elsewhere.
  if (T->TotalObjects < 2) {
    throw std::runtime_error(
        fmt::format("team {} has {} member(s); refusing to empty it",
                    T->UniqueID, T->TotalObjects));
  }
  if (count_in_team(T, F) != 1) {
    throw std::runtime_error(
        fmt::format("unit {} is not a consistent member of team {}", O->UniqueID,
                    T->UniqueID));
  }

  L.saved_recruitable = O->RecruitableA;
  L.unit_unique_id = O->UniqueID;
  L.unit_address = reinterpret_cast<u32>(O);

  (void)TeamClass_LiberateMember::call(abi, T, F, -1, static_cast<char>(0));
  if (F->Team != nullptr) {
    throw std::runtime_error(
        fmt::format("unit {} could not be detached from its team", O->UniqueID));
  }
  // Prevents another team from pulling the unit back under its control.
  O->RecruitableA = false;
  L.unit_released = true;

  fill_result(abi, H, R);
  R->set_lease_id(L.id);
  R->set_requires_restart(true);
}

void restore(ra2::abi::ABIGameMD* abi, const ExperimentalHouseControl& A,
             ExperimentalHouseControl::Result* R) {
  const int index = static_cast<int>(A.house_index());
  auto* H = find_house(index, A.house_unique_id());
  auto& L = require_lease(index, H, A.lease_id());

  apply_saved(H, L.saved);
  bool recruitable_restored = false;
  if (L.unit_released) {
    auto* O = find_techno(L.unit_unique_id);
    if (O != nullptr && reinterpret_cast<u32>(O) == L.unit_address &&
        O->Owner == H) {
      O->RecruitableA = L.saved_recruitable;
      recruitable_restored = true;
    }
  }
  const bool requires_restart = L.unit_released;
  leases.erase(index);

  fill_result(abi, H, R);
  R->set_restored(true);
  R->set_unit_recruitable_restored(recruitable_restored);
  R->set_requires_restart(requires_restart);
}

auto experimental_house_control() {
  return ra2yrcpp::command::get_async_cmd<ExperimentalHouseControl>(
      [](auto* Q) {
        const auto args = Q->command_data();
        auto* C = Q->c;
        ra2yrcpp::hooks_yr::get_gameloop_command(Q, [args, C](auto* cb) {
          auto* abi = cb->abi();
          ExperimentalHouseControl result;
          result.set_action(args.action());
          result.set_house_index(args.house_index());
          result.set_lease_id(args.lease_id());
          auto* R = result.mutable_result();
          switch (args.action()) {
            case ExperimentalHouseControl::INSPECT:
              inspect(abi, args, R);
              break;
            case ExperimentalHouseControl::ACQUIRE:
              acquire(abi, args, R);
              break;
            case ExperimentalHouseControl::RELEASE_UNIT:
              release_unit(abi, args, R);
              break;
            case ExperimentalHouseControl::RESTORE:
              restore(abi, args, R);
              break;
            default:
              throw std::runtime_error(
                  fmt::format("unsupported action {}", static_cast<int>(
                                                        args.action())));
          }
          C->command_data()->M.PackFrom(result);
        });
      });
}

}  // namespace

std::map<std::string, ra2yrcpp::command::iservice_cmd::handler_t>
commands_experimental::get_commands() {
  return {
      experimental_house_control(),
  };
}
