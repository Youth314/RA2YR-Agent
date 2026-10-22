#include "list_buildable.hpp"

#include "command/is_command.hpp"
#include "hooks_yr.hpp"
#include "ra2/abi.hpp"
#include "ra2/yrpp_export.hpp"
#include "ra2yrproto/list_buildable.pb.h"
#include "ra2yrproto/ra2yr.pb.h"
#include "ra2yrcpp.hpp"
#include "types.h"

#include <stdexcept>
#include <string>
#include <type_traits>

namespace {

using ra2yrproto::commands::ListBuildable;

/// Which independent production line serves this type. The engine runs one
/// queue per line; buildings split by BuildCat, units by Naval.
template <typename TypeClass>
ListBuildable::Line production_line(TypeClass* item) {
  if constexpr (std::is_same_v<TypeClass, BuildingTypeClass>) {
    return item->BuildCat == BuildCat::Combat ? ListBuildable::LINE_DEFENSE
                                              : ListBuildable::LINE_STRUCTURES;
  } else if constexpr (std::is_same_v<TypeClass, InfantryTypeClass>) {
    return ListBuildable::LINE_INFANTRY;
  } else if constexpr (std::is_same_v<TypeClass, UnitTypeClass>) {
    return item->Naval ? ListBuildable::LINE_NAVAL : ListBuildable::LINE_VEHICLES;
  } else {
    return ListBuildable::LINE_AIRCRAFT;
  }
}

/// Appends the types this house may build. Permanently unavailable entries are
/// dropped; temporarily unavailable ones are kept only when asked for.
template <typename TypeClass>
void collect(ra2::abi::ABIGameMD* abi, HouseClass* house,
             ra2yrproto::ra2yr::AbstractType kind,
             DynamicVectorClass<TypeClass*>* array, ListBuildable* result) {
  if (array == nullptr) {
    return;
  }
  for (int i = 0; i < array->Count; i++) {
    auto* item = array->Items[i];
    if (item == nullptr) {
      continue;
    }
    const auto verdict = ra2::abi::HouseClass_CanBuild::call(
        abi, house, reinterpret_cast<TechnoTypeClass*>(item), false, false);
    if (verdict == CanBuildResult::Unbuildable) {
      continue;
    }
    if (verdict == CanBuildResult::TemporarilyUnbuildable &&
        !result->include_unavailable()) {
      continue;
    }
    auto* entry = result->add_entries();
    entry->set_type(kind);
    entry->set_array_index(item->ArrayIndex);
    entry->set_pointer_self(reinterpret_cast<u32>(item));
    entry->set_id(item->ID);
    entry->set_name(item->Name);
    entry->set_cost(item->Cost);
    entry->set_tech_level(item->TechLevel);
    entry->set_can_build(static_cast<int>(verdict));
    entry->set_line(production_line(item));
    if (verdict == CanBuildResult::Buildable) {
      result->set_buildable_count(result->buildable_count() + 1);
    }
  }
}

HouseClass* resolve_house(u32 unique_id) {
  if (unique_id == 0U) {
    auto* current = HouseClass::CurrentPlayer.get();
    if (current == nullptr) {
      throw std::runtime_error("no local player house");
    }
    return current;
  }
  auto* houses = HouseClass::Array.get();
  for (int i = 0; houses != nullptr && i < houses->Count; i++) {
    auto* candidate = houses->Items[i];
    if (candidate != nullptr && candidate->UniqueID == unique_id) {
      return candidate;
    }
  }
  throw std::runtime_error(fmt::format("house {} not found", unique_id));
}

auto list_buildable() {
  return ra2yrcpp::command::get_async_cmd<ListBuildable>([](auto* Q) {
    const auto args = Q->command_data();
    auto* C = Q->c;
    ra2yrcpp::hooks_yr::get_gameloop_command(Q, [args, C](auto* cb) {
      auto* abi = cb->abi();
      auto* house = resolve_house(args.house_unique_id());

      ListBuildable result;
      result.set_house_unique_id(args.house_unique_id());
      result.set_include_unavailable(args.include_unavailable());
      result.set_result_house_unique_id(house->UniqueID);

      collect(abi, house, ra2yrproto::ra2yr::ABSTRACT_TYPE_BUILDINGTYPE,
              BuildingTypeClass::Array.get(), &result);
      collect(abi, house, ra2yrproto::ra2yr::ABSTRACT_TYPE_UNITTYPE,
              UnitTypeClass::Array.get(), &result);
      collect(abi, house, ra2yrproto::ra2yr::ABSTRACT_TYPE_INFANTRYTYPE,
              InfantryTypeClass::Array.get(), &result);
      collect(abi, house, ra2yrproto::ra2yr::ABSTRACT_TYPE_AIRCRAFTTYPE,
              AircraftTypeClass::Array.get(), &result);

      C->command_data()->M.PackFrom(result);
    });
  });
}

}  // namespace

std::map<std::string, ra2yrcpp::command::iservice_cmd::handler_t>
commands_queries::get_commands() {
  return {
      list_buildable(),
  };
}
