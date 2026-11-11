#pragma once

#include <cstring>
#include <stdexcept>
#include <string>
#include <type_traits>

namespace ra2yrcpp::chronosphere {

// Kept independent of YRpp so the validation and two-stage sequencing can be
// exercised without loading the game. Callers validate locality and both cells
// before entering this function; all remaining validation precedes Fire_SW.
template <typename Vector>
void validate_vector(const Vector& vector) {
  if (vector.Count < 0 || vector.Capacity < vector.Count ||
      (vector.Count != 0 && vector.Items == nullptr)) {
    throw std::runtime_error("invalid native Chronosphere vector");
  }
}

//: Positions of the two stages inside HouseClass::Supers, which is also the
//: identifier the engine's SPECIAL_PLACE event carries.
struct Pair {
  int source_index = -1;
  int warp_index = -1;
};

// Validate the pair without dispatching anything. Both the direct single-player
// calls and the multiplayer events use the same indexes, so the checks live
// here instead of being duplicated at each entry point.
template <typename House, typename Types, typename CanFire>
Pair resolve(House* house, const Types& types, CanFire can_fire) {
  validate_vector(house->Supers);
  validate_vector(types);
  using SuperPointer = std::remove_reference_t<decltype(house->Supers.Items[0])>;
  SuperPointer source = nullptr;
  SuperPointer warp = nullptr;
  Pair pair;
  for (int i = 0; i < house->Supers.Count; ++i) {
    auto* super = house->Supers.Items[i];
    if (super == nullptr || super->Type == nullptr) {
      continue;
    }
    const auto* type = super->Type;
    const bool source_id = std::strncmp(type->ID, "ChronoSphereSpecial",
                                        sizeof(type->ID)) == 0;
    const bool warp_id = std::strncmp(type->ID, "ChronoWarpSpecial",
                                      sizeof(type->ID)) == 0;
    const int kind = static_cast<int>(type->Type);
    if (kind != 3 && kind != 4 && !source_id && !warp_id) {
      continue;
    }
    if (super->Owner != house || type->ArrayIndex < 0 ||
        type->ArrayIndex >= types.Count ||
        types.Items[type->ArrayIndex] != type) {
      throw std::runtime_error("invalid Chronosphere ownership or type index");
    }
    if (kind == 3 && source_id && !warp_id) {
      if (source != nullptr) {
        throw std::runtime_error("ambiguous Chronosphere source");
      }
      source = super;
      pair.source_index = i;
    } else if (kind == 4 && warp_id && !source_id) {
      if (warp != nullptr) {
        throw std::runtime_error("ambiguous Chronosphere destination");
      }
      warp = super;
      pair.warp_index = i;
    } else {
      throw std::runtime_error("unsupported Chronosphere type or rules ID");
    }
  }
  if (source == nullptr || warp == nullptr) {
    throw std::runtime_error("Chronosphere source/destination pair not found");
  }
  if (!source->Type->PreClick || source->Type->PostClick ||
      warp->Type->PreClick || !warp->Type->PostClick ||
      source->Type->UseChargeDrain || warp->Type->UseChargeDrain) {
    throw std::runtime_error("unsupported Chronosphere click/charge configuration");
  }
  const int dependent = warp->Type->PreDependent;
  if (dependent < 0 || dependent >= house->Supers.Count ||
      house->Supers.Items[dependent] != source ||
      dependent != pair.source_index) {
    throw std::runtime_error("Chronosphere destination has the wrong predecessor");
  }
  if (!source->Granted || source->IsOnHold || !can_fire(source)) {
    throw std::runtime_error("Chronosphere source is not granted and ready");
  }
  return pair;
}

template <typename House, typename Types, typename Cell, typename CanFire,
          typename Fire>
void launch(House* house, const Types& types, const Cell& source_cell,
            const Cell& destination_cell, CanFire can_fire, Fire fire) {
  const Pair pair = resolve(house, types, can_fire);
  auto* source = house->Supers.Items[pair.source_index];
  // The destination is a hidden post-click action: Granted/IsCharged/CanFire
  // are deliberately NOT prerequisites. Fire_SW's bool is always true and is
  // deliberately ignored; only the observed source transition gates stage two.
  try {
    fire(pair.source_index, source_cell);
    if (source->ChronoMapCoords.X != source_cell.X ||
        source->ChronoMapCoords.Y != source_cell.Y || source->IsCharged) {
      throw std::runtime_error(
          "source activation transition not observed; destination not dispatched");
    }
    fire(pair.warp_index, destination_cell);
  } catch (const std::exception& error) {
    throw std::runtime_error(
        std::string("Chronosphere submission may be partial/unknown; no rollback; "
                    "do not automatically retry: ") + error.what());
  } catch (...) {
    throw std::runtime_error(
        "Chronosphere submission may be partial/unknown; no rollback; "
        "do not automatically retry: native stage threw");
  }
}

}  // namespace ra2yrcpp::chronosphere
