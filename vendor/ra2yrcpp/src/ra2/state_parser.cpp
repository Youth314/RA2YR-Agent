#include "ra2/state_parser.hpp"

#include "ra2yrproto/ra2yr.pb.h"

#include "constants.hpp"
#include "logging.hpp"
#include "protocol/helpers.hpp"
#include "ra2/abi.hpp"
#include "ra2/event_list.hpp"
#include "ra2/yrpp_export.hpp"
#include "utility/array_iterator.hpp"
#include "utility/serialize.hpp"

#include <fmt/core.h>

#undef GetMessage

#include <cstdint>
#include <cstring>

#include <algorithm>
#include <array>
#include <map>
#include <set>
#include <stdexcept>
#include <vector>

using namespace ra2;

namespace {

//: Score screen table, filled by the game when a match ends and shown in its
//: dialog. The game loop is stopped by then, so it is read on demand instead.
constexpr std::uintptr_t SCORE_TABLE = 0xA8D1FC;
constexpr std::uintptr_t SCORE_COUNT = 0xA8D580;
constexpr std::uintptr_t SCORE_WINNER = 0xA8D584;
constexpr std::size_t SCORE_ENTRY_SIZE = 0x70;
constexpr int SCORE_MAX_ENTRIES = 8;
constexpr std::size_t SCORE_NAME_CHARS = 0x28 / sizeof(wchar_t);

template <typename T>
T score_value(std::uintptr_t address) {
  return *reinterpret_cast<const T*>(address);
}

std::string score_name(const wchar_t* text, std::size_t capacity) {
  std::string out;
  for (std::size_t i = 0; i < capacity && text[i] != L'\0'; ++i) {
    const auto unit = static_cast<std::uint32_t>(text[i]);
    if (unit < 0x80) {
      out.push_back(static_cast<char>(unit));
    } else if (unit < 0x800) {
      out.push_back(static_cast<char>(0xC0 | (unit >> 6)));
      out.push_back(static_cast<char>(0x80 | (unit & 0x3F)));
    } else {
      out.push_back(static_cast<char>(0xE0 | (unit >> 12)));
      out.push_back(static_cast<char>(0x80 | ((unit >> 6) & 0x3F)));
      out.push_back(static_cast<char>(0x80 | (unit & 0x3F)));
    }
  }
  return out;
}

}  // namespace

void ra2::parse_MatchScores(ra2yrproto::ra2yr::GameState* dst) {
  dst->clear_match_scores();
  dst->set_match_scores_winner(-1);
  const int count = score_value<int>(SCORE_COUNT);
  if (count <= 0 || count > SCORE_MAX_ENTRIES) {
    return;
  }
  dst->set_match_scores_winner(score_value<int>(SCORE_WINNER));
  for (int i = 0; i < count; ++i) {
    const auto base = SCORE_TABLE + static_cast<std::uintptr_t>(i) * SCORE_ENTRY_SIZE;
    auto* row = dst->add_match_scores();
    row->set_name(score_name(reinterpret_cast<const wchar_t*>(base), SCORE_NAME_CHARS));
    row->set_color_scheme(score_value<int>(base + 0x28));
    row->set_alive(score_value<int>(base + 0x2C) != 0);
    row->set_kills(score_value<int>(base + 0x40));
    row->set_lost(score_value<int>(base + 0x30));
    row->set_built(score_value<int>(base + 0x50));
    row->set_score(score_value<int>(base + 0x60));
  }
}

namespace {

//: Passenger chains are bounded by the transport's own slot count; a longer
//: chain in a mod is reported as unavailable rather than truncated.
constexpr int MAX_PASSENGER_DETAIL = 32;

struct PassengerRow {
  std::string name;
  ra2yrproto::ra2yr::AbstractType kind;
};

// The engine's own classifier is used instead of a C++ virtual call so the
// dispatch does not depend on this header's idea of the vtable layout.
const char* passenger_type_name(ra2::abi::ABIGameMD* abi, AbstractClass* node,
                                ra2yrproto::ra2yr::AbstractType* kind) {
  switch (ra2::abi::AbstractClass_WhatAmI::call(abi, node)) {
    case AbstractType::Unit: {
      *kind = ra2yrproto::ra2yr::ABSTRACT_TYPE_UNIT;
      auto* unit = reinterpret_cast<UnitClass*>(node);
      return unit->Type == nullptr ? nullptr : unit->Type->Name;
    }
    case AbstractType::Infantry: {
      *kind = ra2yrproto::ra2yr::ABSTRACT_TYPE_INFANTRY;
      auto* infantry = reinterpret_cast<InfantryClass*>(node);
      return infantry->Type == nullptr ? nullptr : infantry->Type->Name;
    }
    case AbstractType::Aircraft: {
      *kind = ra2yrproto::ra2yr::ABSTRACT_TYPE_AIRCRAFT;
      auto* aircraft = reinterpret_cast<AircraftClass*>(node);
      return aircraft->Type == nullptr ? nullptr : aircraft->Type->Name;
    }
    default:
      return nullptr;
  }
}

// Passenger chains link through ObjectClass::NextObject, not a dedicated
// passenger pointer. Anything unexpected ends the walk, and an incomplete walk
// publishes nothing: a partial list would misstate the transport's contents.
std::vector<PassengerRow> read_passengers(ra2::abi::ABIGameMD* abi, TechnoClass* P) {
  std::vector<PassengerRow> rows;
  ObjectClass* node = P->Passengers.FirstPassenger;
  std::array<AbstractClass*, MAX_PASSENGER_DETAIL> seen{};
  for (int count = 0; node != nullptr; ++count) {
    if (count >= P->Passengers.NumPassengers || count >= MAX_PASSENGER_DETAIL) {
      return {};
    }
    if (std::find(seen.begin(), seen.begin() + count, node) != seen.begin() + count) {
      return {};
    }
    seen[count] = node;
    PassengerRow row{};
    const char* name = passenger_type_name(abi, node, &row.kind);
    if (name == nullptr) {
      return {};
    }
    row.name = name;
    rows.push_back(row);
    node = node->NextObject;
  }
  return rows;
}

}  // namespace

ClassParser::ClassParser(Cookie c, ra2yrproto::ra2yr::Object* T) : c(c), T(T) {}

void Cell::copy_to(ra2yrproto::ra2yr::Cell* dst, const Cell* src) {
  dst->set_land_type(static_cast<ra2yrproto::ra2yr::LandType>(src->land_type));
  dst->set_radiation_level(src->radiation_level);
  dst->set_height(static_cast<i32>(src->height));
  dst->set_level(static_cast<i32>(src->level));
  dst->set_overlay_data(src->overlay_data);
  dst->set_tiberium_value(src->tiberium_value);
  dst->set_shrouded(src->shrouded);
  dst->set_passability(src->passability);
  dst->set_index(src->index);
  if (src->first_object != 0U) {
    dst->mutable_objects()->Clear();
    dst->add_objects()->set_pointer_self(src->first_object);
  }
  dst->set_wall_owner_index(src->wall_owner_index);
  dst->set_overlay_type_index(src->overlay_type_index);
  dst->set_visibility(src->visibility);
  dst->set_shroud_state(src->shroud_state);
}

void ClassParser::Object() {
  auto* P = reinterpret_cast<ObjectClass*>(c.src);
  T->set_health(P->Health);
  T->set_selected(P->IsSelected);
  T->set_in_limbo(P->InLimbo);
  T->set_on_map(P->IsOnMap);
  if (P->IsOnMap ||
      T->object_type() == ra2yrproto::ra2yr::ABSTRACT_TYPE_OVERLAY) {
    auto* q = T->mutable_coordinates();
    auto L = P->Location;
    q->set_x(L.X);
    q->set_y(L.Y);
    q->set_z(L.Z);
  }
}

void ClassParser::Mission() {
  Object();

  auto* P = reinterpret_cast<MissionClass*>(c.src);
  T->set_current_mission(
      static_cast<ra2yrproto::ra2yr::Mission>(P->CurrentMission));
}

void ClassParser::Radio() { Mission(); }

void ClassParser::Techno() {
  Radio();
  auto* P = reinterpret_cast<TechnoClass*>(c.src);
  T->set_pointer_house(reinterpret_cast<u32>(P->Owner));
  T->set_pointer_initial_owner(reinterpret_cast<u32>(P->InitialOwner));
  T->set_passengers(P->Passengers.NumPassengers);
  T->set_in_transport(P->Transporter != nullptr);
  T->set_current_weapon_index(static_cast<i32>(P->CurrentWeaponNumber));
  // The message is reused across frames, so an empty list must be written every
  // frame; otherwise a sold or unloaded transport keeps reporting old passengers.
  T->clear_target();
  T->set_pointer_target(0);
  if (P->Owner != nullptr && P->Owner->IsInPlayerControl && P->Target != nullptr) {
    // The engine keeps this as a bare pointer; only its kind and identity leave
    // this process, never the address itself.
    const auto kind = ra2::abi::AbstractClass_WhatAmI::call(c.abi, P->Target);
    auto* target = T->mutable_target();
    T->set_pointer_target(reinterpret_cast<std::uintptr_t>(P->Target));
    if (kind == AbstractType::Cell) {
      const auto& cell = reinterpret_cast<CellClass*>(P->Target)->MapCoords;
      target->set_m_rtti(static_cast<int>(AbstractType::Cell));
      target->set_m_id(static_cast<int>(cell.X) + 1000 * static_cast<int>(cell.Y));
    } else {
      target->set_m_rtti(static_cast<int>(AbstractType::Abstract));
      target->set_m_id(static_cast<int>(P->Target->UniqueID));
    }
  }
  T->clear_passenger_details();
  if (P->Owner != nullptr && P->Owner->IsInPlayerControl &&
      P->Passengers.NumPassengers > 0) {
    const auto rows = read_passengers(c.abi, P);
    for (const auto& row : rows) {
      auto* detail = T->add_passenger_details();
      detail->set_type_name(row.name);
      detail->set_object_type(row.kind);
    }
  }
  if (P->Veterancy.IsElite()) {
    T->set_veterancy(2);
  } else if (P->Veterancy.IsVeteran()) {
    T->set_veterancy(1);
  } else if (P->Veterancy.IsRookie()) {
    T->set_veterancy(0);
  } else {
    T->set_veterancy(-1);
  }
  // TODO: armor multiplier
}

void ClassParser::Foot() {
  Techno();
  auto* P = reinterpret_cast<FootClass*>(c.src);
  if (P->Destination != nullptr) {
    auto t = ra2::abi::AbstractClass_WhatAmI::call(c.abi, P->Destination);

    if (t == CellClass::AbsID) {
      auto* dest = reinterpret_cast<CellClass*>(P->Destination);
      auto coord = dest->Cell2Coord(dest->MapCoords);
      auto dd = T->mutable_destination();
      dd->set_x(coord.X);
      dd->set_y(coord.Y);
      dd->set_z(coord.Z);
    }
  }
}

void ClassParser::Aircraft() {
  Foot();
  auto* P = reinterpret_cast<AircraftClass*>(c.src);
  set_type_class(P->Type, ra2yrproto::ra2yr::ABSTRACT_TYPE_AIRCRAFT);
  if (P->Type != nullptr) {
    T->set_max_passengers(P->Type->Passengers);
  }
}

void ClassParser::Unit() {
  Foot();
  auto* P = reinterpret_cast<UnitClass*>(c.src);
  set_type_class(P->Type, ra2yrproto::ra2yr::ABSTRACT_TYPE_UNIT);
  if (P->Type != nullptr) {
    T->set_max_passengers(P->Type->Passengers);
  }
  T->set_deployed(P->Deployed);
  T->set_deploying(P->IsDeploying);
}

void ClassParser::Building() {
  Techno();
  auto* P = reinterpret_cast<BuildingClass*>(c.src);
  set_type_class(P->Type, ra2yrproto::ra2yr::ABSTRACT_TYPE_BUILDING);
  T->set_occupants(static_cast<i32>(P->Occupants.Count));
  T->set_being_repaired(P->IsBeingRepaired);
  T->set_is_primary_factory(P->IsPrimaryFactory);
  T->set_can_be_primary_factory(
      P->Type != nullptr &&
      (P->Type->Factory != AbstractType::None || P->Type->ConstructionYard));
  // TechnoClass::Focus (+0x218) is the engine's rally/focus pointer. For a
  // factory it is the destination of newly produced units; the engine applies a
  // rally point by queueing an asynchronous ARCHIVE event that eventually calls
  // SetFocus, so this value can lag the command by a frame. Focus is generic
  // (units also use it as a guard focus), so only a cell target is reported.
  // -1 means "no cell focus", not "no rally point": a factory may create a
  // default rally point, and units otherwise fall back to the exit cell.
  T->set_rally_x(-1);
  T->set_rally_y(-1);
  auto* focus = P->Focus;
  if (focus != nullptr &&
      ra2::abi::AbstractClass_WhatAmI::call(c.abi, focus) ==
          AbstractType::Cell) {
    const auto& cell = reinterpret_cast<CellClass*>(focus)->MapCoords;
    T->set_rally_x(static_cast<i32>(cell.X));
    T->set_rally_y(static_cast<i32>(cell.Y));
  }
  // Native MapClass/GetBuilding lookups are unsafe while a scenario is still
  // loading. The Python projection derives a building's footprint visibility
  // from the already-parsed map cells instead.
  T->set_footprint_visible(false);
  if (P->Type != nullptr) {
    T->set_max_occupants(P->Type->MaxNumberOccupants);
  }
}

void ClassParser::Infantry() {
  Foot();
  auto* P = reinterpret_cast<InfantryClass*>(c.src);
  set_type_class(P->Type, ra2yrproto::ra2yr::ABSTRACT_TYPE_INFANTRY);
  // IsDeployed is not a virtual in this binary (the YRpp virtual declaration
  // uses the wrong slot). The real 0x522510 reads SequenceAnim at +0x6C4 and
  // reports sequences 27..30 as deployed; read that field directly.
  const int sequence = *reinterpret_cast<const int*>(
      reinterpret_cast<const char*>(P) + 0x6C4);
  T->set_deployed(sequence >= 27 && sequence <= 30);
}

void ClassParser::parse() {
  T->set_pointer_self(reinterpret_cast<u32>(c.src));
  T->set_unique_id(reinterpret_cast<AbstractClass*>(c.src)->UniqueID);
  auto t = ra2::abi::AbstractClass_WhatAmI::call(
      c.abi, reinterpret_cast<AbstractClass*>(c.src));

  if (t == UnitClass::AbsID) {
    Unit();
  } else if (t == BuildingClass::AbsID) {
    Building();
  } else if (t == InfantryClass::AbsID) {
    Infantry();
  } else if (t == AircraftClass::AbsID) {
    Aircraft();
  } else {
    // eprintf("unknown ObjectClass: {}", static_cast<int>(t));
  }
}

void ClassParser::set_type_class(void* ttc, ra2yrproto::ra2yr::AbstractType t) {
  T->set_object_type(t);
  T->set_pointer_technotypeclass(reinterpret_cast<u32>(ttc));
}

TypeClassParser::TypeClassParser(Cookie c,
                                 ra2yrproto::ra2yr::ObjectTypeClass* T)
    : c(c), T(T) {}

void TypeClassParser::AbstractType() {
  auto* P = reinterpret_cast<AbstractTypeClass*>(c.src);
  T->set_name(P->Name);
  T->set_id(P->ID);
}

void TypeClassParser::AircraftType() {
  TechnoType();
  auto* P = reinterpret_cast<AircraftTypeClass*>(c.src);

  T->set_array_index(P->ArrayIndex);
  T->set_type(ra2yrproto::ra2yr::ABSTRACT_TYPE_AIRCRAFTTYPE);
}

void TypeClassParser::TechnoType() {
  ObjectType();
  auto* P = reinterpret_cast<TechnoTypeClass*>(c.src);
  T->set_cost(P->Cost);
  T->set_soylent(P->Soylent);
  auto A = abi::DVCIterator(&P->Prerequisite);
  T->mutable_prerequisites()->Clear();
  for (auto r : A) {
    T->add_prerequisites(static_cast<int>(r));
  }
  T->set_required_houses(P->RequiredHouses);
  T->set_forbidden_houses(P->ForbiddenHouses);
  T->set_owner_flags(P->OwnerFlags);
  T->set_tech_level(P->TechLevel);
  T->set_build_limit(P->BuildLimit);
  T->set_naval(P->Naval);
  T->set_requires_stolen_allied_tech(P->RequiresStolenAlliedTech);
  T->set_requires_stolen_soviet_tech(P->RequiresStolenSovietTech);
  T->set_requires_stolen_third_tech(P->RequiresStolenThirdTech);
  T->set_strength(P->Strength);
  T->set_gunner(P->Gunner);
  T->set_is_gattling(P->IsGattling);
  T->set_turret_count(P->TurretCount);
  T->clear_weapons();
  T->clear_elite_weapons();
  // Only filled slots are reported; WeaponCount is not trusted because the
  // arrays always hold MaxWeapons entries and empty ones stay null.
  for (int index = 0; index < TechnoTypeClass::MaxWeapons; ++index) {
    if (P->Weapon[index].WeaponType != nullptr) {
      auto* slot = T->add_weapons();
      slot->set_index(index);
      slot->set_id(P->Weapon[index].WeaponType->ID);
      slot->set_name(P->Weapon[index].WeaponType->Name);
    }
    if (P->EliteWeapon[index].WeaponType != nullptr) {
      auto* slot = T->add_elite_weapons();
      slot->set_index(index);
      slot->set_id(P->EliteWeapon[index].WeaponType->ID);
      slot->set_name(P->EliteWeapon[index].WeaponType->Name);
    }
  }
}

void TypeClassParser::UnitType() {
  TechnoType();
  auto* P = reinterpret_cast<UnitTypeClass*>(c.src);

  T->set_array_index(P->ArrayIndex);
  T->set_type(ra2yrproto::ra2yr::ABSTRACT_TYPE_UNITTYPE);
}

void TypeClassParser::InfantryType() {
  TechnoType();
  auto* P = reinterpret_cast<InfantryTypeClass*>(c.src);

  T->set_array_index(P->ArrayIndex);
  T->set_type(ra2yrproto::ra2yr::ABSTRACT_TYPE_INFANTRYTYPE);
}

void TypeClassParser::ObjectType() {
  AbstractType();
  auto* P = reinterpret_cast<ObjectTypeClass*>(c.src);
  T->set_armor_type(static_cast<ra2yrproto::ra2yr::Armor>(P->Armor));
}

void TypeClassParser::BuildingType() {
  TechnoType();
  auto* P = reinterpret_cast<BuildingTypeClass*>(c.src);
  T->set_array_index(P->ArrayIndex);
  T->set_power_drain(P->PowerDrain);
  T->set_power_bonus(P->PowerBonus);
  T->set_type(ra2yrproto::ra2yr::ABSTRACT_TYPE_BUILDINGTYPE);
  T->set_is_base_defense(P->IsBaseDefense);
  T->set_wall(P->Wall);
  T->set_build_category(
      static_cast<ra2yrproto::ra2yr::BuildCategory>(P->BuildCat));
}

void TypeClassParser::OverlayType() {
  ObjectType();
  auto* P = reinterpret_cast<OverlayTypeClass*>(c.src);
  T->set_array_index(P->ArrayIndex);
  T->set_wall(P->Wall);
  T->set_strength(P->Strength);
  T->set_type(ra2yrproto::ra2yr::ABSTRACT_TYPE_OVERLAYTYPE);
}

void TypeClassParser::parse() {
  T->set_pointer_self(reinterpret_cast<u32>(c.src));
  auto t = ra2::abi::AbstractClass_WhatAmI::call(
      c.abi, reinterpret_cast<AbstractClass*>(c.src));

  if (t == BuildingTypeClass::AbsID) {
    BuildingType();
  } else if (t == AircraftTypeClass::AbsID) {
    AircraftType();
  } else if (t == InfantryTypeClass::AbsID) {
    InfantryType();
  } else if (t == UnitTypeClass::AbsID) {
    UnitType();
  } else if (t == OverlayTypeClass::AbsID) {
    OverlayType();
  } else {
    // The abstract type array also contains Campaign, House and other
    // non-ObjectType classes. They have no ObjectType fields; skip them
    // instead of logging every entry on every snapshot.
  }
}

EventParser::EventParser(const EventClass* src, ra2yrproto::ra2yr::Event* T,
                         u32 time)
    : src(src), T(T), time(time) {}

static void parse_TargetClass(const TargetClass& s,
                              ra2yrproto::ra2yr::TargetClass* d) {
  d->set_m_id(s.m_ID);
  d->set_m_rtti(s.m_RTTI);
}

template <typename EventT, typename MessageT>
static auto parse_MegaMission_common(const EventT& e, MessageT* m) {
  parse_TargetClass(e.Whom, m->mutable_whom());
  m->set_mission(static_cast<ra2yrproto::ra2yr::Mission>(e.Mission));
  parse_TargetClass(e.Target, m->mutable_target());
  parse_TargetClass(e.Destination, m->mutable_destination());
  return std::make_tuple(e, m);
}

void EventParser::MegaMission() {
  if (src->Type == EventType::MEGAMISSION) {
    auto [x, m] = parse_MegaMission_common(src->Data.MegaMission,
                                           T->mutable_mega_mission());
    parse_TargetClass(x.Follow, m->mutable_follow());
    m->set_is_planning_event(x.IsPlanningEvent);
  } else if (src->Type == EventType::MEGAMISSION_F) {
    auto [x, m] = parse_MegaMission_common(src->Data.MegaMission_F,
                                           T->mutable_mega_mission_f());
    m->set_speed(x.Speed);
    m->set_max_speed(x.MaxSpeed);
  } else {
    throw std::runtime_error(fmt::format(
        "invalid event type: {}", static_cast<unsigned char>(src->Type)));
  }
}

void EventParser::Deploy() {
  auto* d = T->mutable_deploy();
  parse_TargetClass(src->Data.Deploy.Whom, d->mutable_whom());
}

void EventParser::Sell() {
  const auto& x = src->Data.Sell;
  auto* d = T->mutable_sell();
  parse_TargetClass(x.Whom, d->mutable_whom());
}

void EventParser::Production() {
  const auto& x = src->Data.Production;
  auto* d = T->mutable_production();
  d->set_rtti_id(x.RTTI_ID);
  d->set_heap_id(x.Heap_ID);
  d->set_is_naval(x.IsNaval);
}

void EventParser::Place() {
  const auto& x = src->Data.Place;
  auto* d = T->mutable_place();
  d->set_rtti_type(static_cast<ra2yrproto::ra2yr::AbstractType>(x.RTTIType));
  d->set_heap_id(x.HeapID);
  d->set_is_naval(x.IsNaval);
  auto& ll = x.Location;
  auto* loc = d->mutable_location();
  loc->set_x(ll.X);
  loc->set_y(ll.Y);
}

void EventParser::parse() {
  T->set_event_type(static_cast<ra2yrproto::ra2yr::NetworkEvent>(src->Type));
  T->set_is_executed(src->IsExecuted);
  T->set_house_index(src->HouseIndex);
  T->set_frame(src->Frame);
  T->set_timing(time);
  switch (src->Type) {
    case EventType::DEPLOY:
      Deploy();
      break;
    case EventType::PRODUCE:
      Production();
      break;
    case EventType::PLACE:
      Place();
      break;
    case EventType::SELL:
      Sell();
      break;
    case EventType::MEGAMISSION:
      MegaMission();
      break;
    case EventType::MEGAMISSION_F:
      MegaMission();
      break;
    default:
      break;
  }
}

//: Authoritative "explored" bit (CopyFlags/AltCellFlags::Mapped). The
//: IsShrouded helper adds level and neighbour relaxation, so both paths use
//: this strict form instead.
static bool cell_shrouded(const CellClass& cc) {
  return (static_cast<int>(cc.AltFlags) & 0x8) == 0;
}

static void parse_Cell(Cell* C, int ix, const CellClass& cc) {
  C->radiation_level = cc.RadLevel;
  C->land_type = static_cast<i32>(cc.LandType);
  C->height = cc.Height;
  C->level = cc.Level;
  C->overlay_data = cc.OverlayData;
  C->tiberium_value = 0;
  C->shrouded = cell_shrouded(cc);
  C->visibility = static_cast<i32>(cc.Visibility);
  C->shroud_state = cc.ShroudCounter;
  C->passability = cc.Passability;
  C->index = ix;
  if (C->land_type ==
      static_cast<int>(ra2yrproto::ra2yr::LandType::LAND_TYPE_Tiberium)) {
    C->tiberium_value = ra2::abi::get_tiberium_value(cc);
  }
  C->first_object = reinterpret_cast<std::uintptr_t>(cc.FirstObject);
  C->wall_owner_index = cc.WallOwnerIndex;
  C->overlay_type_index = cc.OverlayTypeIndex;
}

std::vector<CellClass*> ra2::get_valid_cells(MapClass* M) {
  std::vector<CellClass*> res;
  auto L = M->MapCoordBounds;
  // Initialize valid cells
  for (int j = 0; j <= L.Bottom; j++) {
    for (int i = 0; i <= L.Right; i++) {
      CellStruct coords{static_cast<i16>(i), static_cast<i16>(j)};
      auto* cc = M->TryGetCellAt(coords);
      if (cc != nullptr) {
        res.push_back(cc);
      }
    }
  }
  return res;
}

static void parse_cells(Cell* dest, CellClass** src, std::size_t c,
                        const LTRBStruct& L) {
  for (std::size_t k = 0; k < c; k++) {
    auto* cc = src[k];
    const int ix = (L.Right + 1) * (cc->MapCoords.Y) + (cc->MapCoords.X);

    auto& C = dest[k];
    parse_Cell(&C, ix, *cc);
  }
}

static void update_modified_cells(
    const Cell* current, Cell* previous, std::size_t c,
    gpb::RepeatedPtrField<ra2yrproto::ra2yr::Cell>* difference) {
  for (std::size_t k = 0; k < c; k++) {
    auto& C = current[k];
    if (!serialize::bytes_equal(&C, &previous[k])) {
      C.copy_to(difference->Add(), &C);
      previous[k] = C;
    }
  }
}

template <int N>
static void apply_cell_stride(
    Cell* previous, Cell* cell_buf, CellClass** cells,
    gpb::RepeatedPtrField<ra2yrproto::ra2yr::Cell>* difference, MapClass* M) {
  const auto& L = M->MapCoordBounds;
  parse_cells(cell_buf, cells, N, L);
  if (!serialize::bytes_equal(cell_buf, previous, sizeof(Cell) * N)) {
    update_modified_cells(cell_buf, previous, N, difference);
  }
}

namespace {

//: Cached map cell pointers and scratch buffer for the per-frame diff.
struct MapParseState {
  std::vector<CellClass*> cells;
  LTRBStruct bounds{};
  bool initialized = false;
  std::array<Cell, 128> buffer{};
};

MapParseState g_map_parse;

bool same_bounds(const LTRBStruct& a, const LTRBStruct& b) {
  return a.Left == b.Left && a.Right == b.Right && a.Top == b.Top &&
         a.Bottom == b.Bottom;
}

}  // namespace

void ra2::reset_map_parse_state() { g_map_parse = MapParseState{}; }

// TODO(shmocz): objects
void ra2::parse_map(
    std::vector<Cell>* previous, MapClass* D,
    gpb::RepeatedPtrField<ra2yrproto::ra2yr::Cell>* difference) {
  static constexpr int chunk = 128;
  const auto bounds = D->MapCoordBounds;

  // Rebuild when the map changes, so cached CellClass pointers never outlive
  // the scenario they were taken from.
  if (!g_map_parse.initialized || !same_bounds(g_map_parse.bounds, bounds) ||
      g_map_parse.cells.size() != previous->size()) {
    g_map_parse.cells = get_valid_cells(D);
    g_map_parse.bounds = bounds;
    g_map_parse.initialized = true;
    previous->assign(g_map_parse.cells.size(), Cell{});
  }

  auto* cellbuf = g_map_parse.buffer.data();
  auto* cells = g_map_parse.cells.data();
  Cell* prev_cells = previous->data();

  const auto sz = static_cast<int>(g_map_parse.cells.size());
  const auto cnt = sz / chunk;
  for (int i = 0; i < cnt * chunk; i += chunk) {
    apply_cell_stride<chunk>(&prev_cells[i], cellbuf, &cells[i], difference, D);
  }

  for (int i = cnt * chunk; i < sz; i += chunk) {
    const auto& L = D->MapCoordBounds;
    auto c = std::min(chunk, (sz - cnt * chunk));
    parse_cells(cellbuf, &cells[i], c, L);
    if (!(std::memcmp(cellbuf, &prev_cells[i], c * sizeof(Cell)) == 0)) {
      update_modified_cells(cellbuf, &prev_cells[i], c, difference);
    }
  }
}

// TODO(shmocz): save only the utilized cells
void ra2::parse_MapData(ra2yrproto::ra2yr::MapData* dst, MapClass* src,
                        ra2::abi::ABIGameMD* abi) {
  auto* M = src;
  auto L = M->MapCoordBounds;
  auto sz = (L.Right + 1) * (L.Bottom + 1);
  auto* map_data = dst;
  map_data->set_width(L.Right + 1);
  map_data->set_height(L.Bottom + 1);
  auto* m = map_data->mutable_cells();
  if (m->size() != sz) {
    m->Clear();
    for (int i = 0; i < sz; i++) {
      m->Add();
    }
  }

  for (int j = 0; j <= L.Bottom; j++) {
    for (int i = 0; i <= L.Right; i++) {
      CellStruct coords{static_cast<i16>(i), static_cast<i16>(j)};
      auto* src_cell = M->TryGetCellAt(coords);

      if (src_cell != nullptr) {
        auto& c = m->at((L.Right + 1) * j + i);
        c.set_land_type(
            static_cast<ra2yrproto::ra2yr::LandType>(src_cell->LandType));
        c.set_height(src_cell->Height);
        c.set_level(src_cell->Level);
        c.set_radiation_level(src_cell->RadLevel);
        c.set_overlay_data(src_cell->OverlayData);
        if (src_cell->FirstObject != nullptr) {
          c.mutable_objects()->Clear();
          auto* o = c.add_objects();
          o->set_pointer_self(reinterpret_cast<u32>(src_cell->FirstObject));
        }
        if (c.land_type() == ra2yrproto::ra2yr::LandType::LAND_TYPE_Tiberium) {
          c.set_tiberium_value(
              ra2::abi::CellClass_GetContainedTiberiumValue::call(
                  abi, reinterpret_cast<std::uintptr_t>(src_cell)));
        }
        c.set_shrouded(cell_shrouded(*src_cell));
        c.set_visibility(static_cast<i32>(src_cell->Visibility));
        c.set_shroud_state(src_cell->ShroudCounter);
        c.set_passability(src_cell->Passability);
        c.set_wall_owner_index(src_cell->WallOwnerIndex);
        c.set_overlay_type_index(src_cell->OverlayTypeIndex);
      }
    }
  }
}

template <typename T>
static void parse_EventList(
    gpb::RepeatedPtrField<ra2yrproto::ra2yr::Event>* dst, T* list) {
  if (dst->size() != list->Count) {
    dst->Clear();

    for (auto i = 0; i < list->Count; i++) {
      (void)dst->Add();
    }
  }
  EventListUtil::apply(list, [dst](const EventEntry& e) {
    auto& it = dst->at(e.index);
    ra2::EventParser P(e.e, &it, e.timing);
    P.parse();
    return false;
  });
}

void ra2::parse_EventLists(ra2yrproto::ra2yr::GameState* G,
                           ra2yrproto::ra2yr::EventListsSnapshot* ES,
                           std::size_t max_size) {
  parse_EventList(G->mutable_out_list(), &EventClass::OutList.get());
  parse_EventList(G->mutable_do_list(), &EventClass::DoList.get());
  parse_EventList(G->mutable_megamission_list(),
                  &EventClass::MegaMissionList.get());
  auto* L = ES->mutable_lists();
  auto* F = ES->mutable_frame();

  // append
  ra2yrproto::ra2yr::EventLists EL;
  EL.mutable_out_list()->CopyFrom(G->out_list());
  EL.mutable_do_list()->CopyFrom(G->do_list());
  EL.mutable_megamission_list()->CopyFrom(G->megamission_list());
  // remove first if size exceeded
  if (L->size() >= static_cast<int>(max_size)) {
    L->erase(L->begin());
    F->erase(F->begin());
  }
  L->Add()->CopyFrom(EL);
  F->Add(G->current_frame());
}

void ra2::parse_prerequisiteGroups(ra2yrproto::ra2yr::PrerequisiteGroups* T) {
  auto& R = RulesClass::Instance;
  auto f = [](auto& L, auto* d) {
    auto IT = abi::DVCIterator(&L);
    for (auto id : IT) {
      d->Add(id);
    }
  };

  f(R->PrerequisiteProc, T->mutable_proc());
  f(R->PrerequisiteTech, T->mutable_tech());
  f(R->PrerequisiteRadar, T->mutable_radar());
  f(R->PrerequisiteBarracks, T->mutable_barracks());
  f(R->PrerequisiteFactory, T->mutable_factory());
  f(R->PrerequisitePower, T->mutable_power());
}

void ra2::parse_HouseClass(ra2yrproto::ra2yr::House* dst,
                           const HouseClass* src) {
  dst->set_array_index(src->ArrayIndex);
  dst->set_current_player(src->IsInPlayerControl);
  dst->set_defeated(src->Defeated);
  dst->set_is_game_over(src->IsGameOver);
  dst->set_is_loser(src->IsLoser);
  dst->set_is_winner(src->IsWinner);
  dst->set_money(src->Balance);
  dst->set_power_drain(src->PowerDrain);
  dst->set_power_output(src->PowerOutput);
  dst->set_start_credits(src->StartingCredits);
  dst->set_self(reinterpret_cast<std::uintptr_t>(src));
  dst->set_name(src->PlainName);
  dst->set_faction(src->Type->ID);
  dst->set_type_array_index(src->Type->ArrayIndex);
  dst->set_allied_infiltrated(src->Side0TechInfiltrated);
  dst->set_soviet_infiltrated(src->Side1TechInfiltrated);
  dst->set_third_infiltrated(src->Side2TechInfiltrated);
  dst->set_is_human_player(src->IsHumanPlayer);
  auto* color = dst->mutable_color();
  color->set_r(src->Color.R);
  color->set_g(src->Color.G);
  color->set_b(src->Color.B);
  dst->set_color_scheme(src->ColorSchemeIndex);
  // House protobuf rows are reused between frames. Replace the repeated field
  // so removed powers and previous charge states cannot survive a refresh.
  dst->clear_superweapons();
  // DVCIterator only reads the vector, despite requiring a mutable pointer.
  auto* supers = const_cast<DynamicVectorClass<SuperClass*>*>(&src->Supers);
  for (const auto* S : ra2::abi::DVCIterator(supers)) {
    if (S == nullptr || S->Type == nullptr) {
      continue;
    }
    auto* out = dst->add_superweapons();
    out->set_type(static_cast<i32>(S->Type->Type));
    out->set_id(S->Type->ID);
    out->set_granted(S->Granted);
    out->set_charged(S->IsCharged);
    out->set_on_hold(S->IsOnHold);
    // The timer counts down to zero and then stops.
    const auto remaining = S->RechargeTimer.GetTimeLeft();
    out->set_charge_remaining_frames(remaining > 0 ? remaining : 0);
    out->set_recharge_frames(S->Type->RechargeTime);
  }
}

/// The house keeps one primary factory per production line, so comparing the
/// factory against those pointers names its line for the whole match.
static ra2yrproto::ra2yr::Factory::Line line_of(const HouseClass* H,
                                                const FactoryClass* F) {
  using Line = ra2yrproto::ra2yr::Factory;
  if (H == nullptr || F == nullptr) {
    return Line::LINE_UNSPECIFIED;
  }
  if (F == H->Primary_ForBuildings) {
    return Line::LINE_STRUCTURES;
  }
  if (F == H->Primary_ForDefenses) {
    return Line::LINE_DEFENSE;
  }
  if (F == H->Primary_ForInfantry) {
    return Line::LINE_INFANTRY;
  }
  if (F == H->Primary_ForVehicles) {
    return Line::LINE_VEHICLES;
  }
  if (F == H->Primary_ForShips) {
    return Line::LINE_NAVAL;
  }
  if (F == H->Primary_ForAircraft) {
    return Line::LINE_AIRCRAFT;
  }
  return Line::LINE_UNSPECIFIED;
}

void ra2::parse_Factories(
    gpb::RepeatedPtrField<ra2yrproto::ra2yr::Factory>* dst) {
  auto* D = FactoryClass::Array.get();
  if (dst->size() != D->Count) {
    ra2yrcpp::protocol::fill_repeated_empty(dst, D->Count);
  }

  for (int i = 0; i < D->Count; i++) {
    auto* I = D->Items[i];
    auto& O = dst->at(i);
    O.set_object(reinterpret_cast<u32>(I->Object));
    O.set_owner(reinterpret_cast<u32>(I->Owner));
    O.set_progress_timer(I->Production.Value);
    O.set_on_hold(I->OnHold);
    O.set_completed(O.progress_timer() == cfg::PRODUCTION_STEPS);
    O.set_is_suspended(I->IsSuspended);
    O.set_is_manual(I->IsManual);
    O.set_line(line_of(I->Owner, I));
    auto A = ra2::abi::DVCIterator(&I->QueuedObjects);
    O.clear_queued_objects();
    for (auto* p : A) {
      O.add_queued_objects(reinterpret_cast<u32>(p));
    }
  }
}

gpb::RepeatedPtrField<ra2yrproto::ra2yr::ObjectTypeClass>*
ra2::parse_AbstractTypeClasses(
    gpb::RepeatedPtrField<ra2yrproto::ra2yr::ObjectTypeClass>* T,
    ra2::abi::ABIGameMD* abi) {
  auto [D, T_] = init_arrays<AbstractTypeClass>(T);

  for (int i = 0; i < D->Count; i++) {
    // One malformed type must not leave the whole catalog half-filled: the
    // snapshot keeps retrying only while this list is empty, so an aborted
    // parse would silently hide every later type.
    try {
      ra2::TypeClassParser P({abi, D->Items[i]}, &T->at(i));
      P.parse();
    } catch (const std::exception& e) {
      eprintf("failed to parse type class {}: {}", i, e.what());
    } catch (...) {
      eprintf("failed to parse type class {}", i);
    }
  }
  return T;
}

// Insert msg to repeated ptr field, resizing the field if necessary
template <typename T>
static T* try_get_message(gpb::RepeatedPtrField<T>* f, int index,
                          int capacity_increment = 10) {
  if (f->size() < (index + 1)) {
    ra2yrcpp::protocol::fill_repeated(f, capacity_increment);
  }
  return &f->at(index);
}

// TODO: const corr
template <typename T, typename D>
int parse_object_array(ra2::abi::ABIGameMD* abi, T* src,
                       gpb::RepeatedPtrField<D>* dst, int j) {
  ra2yrproto::ra2yr::Object* O = nullptr;
  for (int i = 0; i < src->Count; i++) {
    if (O == nullptr) {
      O = try_get_message(dst, j);
    }
    try {
      ra2::ClassParser P({abi, src->Items[i]}, O);
      P.parse();
      j++;
      O = nullptr;
    } catch (...) {
    }
  }
  return j;
}

void ra2::parse_Objects(ra2yrproto::ra2yr::GameState* G,
                        ra2::abi::ABIGameMD* abi) {
  auto* H = G->mutable_objects();
  (void)ra2yrcpp::protocol::truncate(
      H, parse_object_array(abi, TechnoClass::Array.get(), H, 0));
}

void ra2::mark_visible_objects(ra2yrproto::ra2yr::GameState* G,
                               const ra2yrproto::ra2yr::MapData& map) {
  if (map.width() == 0 || map.height() == 0 || map.cells_size() == 0) {
    return;
  }
  std::set<std::uintptr_t> attached;
  for (const auto& cell : map.cells()) {
    if (cell.shrouded()) {
      continue;
    }
    for (const auto& object : cell.objects()) {
      if (object.pointer_self() != 0) {
        attached.insert(object.pointer_self());
      }
    }
  }
  const auto width = static_cast<int>(map.width());
  const auto height = static_cast<int>(map.height());
  std::uint32_t own_house = 0;
  for (const auto& house : G->houses()) {
    if (house.current_player() && house.self() != 0) {
      own_house = house.self();
      break;
    }
  }
  for (auto& object : *G->mutable_objects()) {
    const bool own = own_house != 0 && object.pointer_house() == own_house;
    const bool own_visible =
        own && object.on_map() && !object.in_limbo() &&
        object.health() > 0;
    const int cell_x = object.coordinates().x() / 256;
    const int cell_y = object.coordinates().y() / 256;
    bool visible = false;
    if (cell_x >= 0 && cell_y >= 0 && cell_x < width && cell_y < height) {
      const auto index = static_cast<std::size_t>(cell_y) * width + cell_x;
      if (index < static_cast<std::size_t>(map.cells_size())) {
        visible = !map.cells(static_cast<int>(index)).shrouded();
      }
    }
    if (object.object_type() == 6) {
      visible = visible ||
          attached.count(object.pointer_self()) > 0;
    }
    // Own live objects on the map stay observable even when the map's
    // Mapped bitmap lags or omits the cell under them.
    if (own_visible) {
      visible = true;
    }
    object.set_visibility(visible ? 1u : 2u);
  }
}

namespace {

struct ObjectDiffCache {
  std::map<std::uint32_t, std::string> rows;
  std::uint32_t frame = 0;
  std::uint32_t revision = 0;
  bool initialized = false;
};

ObjectDiffCache object_diff_cache;

}  // namespace

void ra2::update_object_diff(ra2yrproto::ra2yr::GameState* G,
                             ra2yrproto::ra2yr::ObjectDiff* diff) {
  const bool in_game =
      G->stage() == ra2yrproto::ra2yr::LoadStage::STAGE_INGAME;
  const bool rollback = object_diff_cache.initialized &&
      G->current_frame() < object_diff_cache.frame;
  const bool reset = !in_game || rollback || !object_diff_cache.initialized;

  diff->set_frame(G->current_frame());
  diff->set_revision(++object_diff_cache.revision);
  diff->set_full(reset);
  diff->clear_added();
  diff->clear_updated();
  diff->clear_removed();

  std::map<std::uint32_t, const ra2yrproto::ra2yr::Object*> current;
  std::map<std::uint32_t, std::string> current_rows;
  if (in_game) {
    for (const auto& object : G->objects()) {
      if (object.visibility() != 1 || object.unique_id() == 0 ||
          object.unique_id() == 0xFFFFFFFFu) {
        continue;
      }
      const auto id = object.unique_id();
      if (current.count(id) != 0) {
        continue;
      }
      current.emplace(id, &object);
      current_rows.emplace(id, object.SerializeAsString());
    }
  }

  if (reset) {
    for (const auto& [id, object] : current) {
      (void)id;
      diff->add_added()->CopyFrom(*object);
    }
  } else {
    for (const auto& [id, object] : current) {
      const auto old = object_diff_cache.rows.find(id);
      if (old == object_diff_cache.rows.end()) {
        diff->add_added()->CopyFrom(*object);
      } else if (old->second != current_rows.at(id)) {
        diff->add_updated()->CopyFrom(*object);
      }
    }
    for (const auto& [id, _] : object_diff_cache.rows) {
      (void)_;
      if (current.count(id) == 0) {
        diff->add_removed(id);
      }
    }
  }

  object_diff_cache.rows = std::move(current_rows);
  object_diff_cache.frame = G->current_frame();
  // Leaving IN_GAME forces the next in-game snapshot to be full.
  object_diff_cache.initialized = in_game;
}

void ra2::parse_HouseClasses(ra2yrproto::ra2yr::GameState* G) {
  auto [D, H] = init_arrays<HouseClass>(G->mutable_houses());

  for (int i = 0; i < D->Count; i++) {
    ra2::parse_HouseClass(&H->at(i), D->Items[i]);
  }
}

namespace {

// The engine keeps every beacon in one manager object and addresses the slots
// by (HouseClass::ArrayIndex, slot). YRpp has no BeaconClass header, so the few
// fields this runtime reports are spelled out here; the manager layout is
// documented in docs/engine/beacons.md.
constexpr std::uintptr_t BEACON_MANAGER = 0x89C3B0U;
constexpr int BEACON_HOUSES = 8;
constexpr int BEACON_SLOTS = 3;
constexpr std::size_t BEACON_TEXT_OFFSET = 0x0EU;
constexpr std::size_t BEACON_OWNER_OFFSET = 0x110U;
//: The engine stores the text in a 128-unit UTF-16 buffer.
constexpr int BEACON_TEXT_UNITS = 128;

std::uintptr_t beacon_slot_address(int house, int slot) {
  return serialize::read_obj<std::uintptr_t>(
      BEACON_MANAGER +
      sizeof(std::uintptr_t) *
          static_cast<std::size_t>(house * BEACON_SLOTS + slot));
}

/// Project the engine's UTF-16 text; unpaired surrogates become U+FFFD instead
/// of failing the whole snapshot.
std::string wide_to_utf8(const wchar_t* text, int units) {
  if (text == nullptr || units <= 0) {
    return {};
  }
  const int size = ::WideCharToMultiByte(CP_UTF8, 0, text, units, nullptr, 0,
                                         nullptr, nullptr);
  if (size <= 0) {
    return {};
  }
  std::string result(static_cast<std::size_t>(size), '\0');
  if (::WideCharToMultiByte(CP_UTF8, 0, text, units, result.data(), size, nullptr,
                            nullptr) <= 0) {
    return {};
  }
  return result;
}

std::string beacon_text(std::uintptr_t beacon) {
  const auto* units =
      reinterpret_cast<const wchar_t*>(beacon + BEACON_TEXT_OFFSET);
  int length = 0;
  while (length < BEACON_TEXT_UNITS && units[length] != L'\0') {
    ++length;
  }
  return wide_to_utf8(units, length);
}

}  // namespace

void ra2::parse_Beacons(ra2yrproto::ra2yr::GameState* G,
                        ra2::abi::ABIGameMD* abi) {
  auto* rows = G->mutable_beacons();
  // Beacons are freed by the engine, so previous rows must not survive a
  // refresh the way house rows do.
  rows->Clear();
  auto* houses = HouseClass::Array.get();
  const auto* current = HouseClass::CurrentPlayer.get();
  if (houses == nullptr) {
    return;
  }
  const int house_count = houses->Count;
  for (int house = 0; house < BEACON_HOUSES; ++house) {
    for (int slot = 0; slot < BEACON_SLOTS; ++slot) {
      const auto address = beacon_slot_address(house, slot);
      if (address == 0) {
        continue;
      }
      const int owner = serialize::read_obj<int>(address + BEACON_OWNER_OFFSET);
      // A slot only counts when the owner index still matches its row; anything
      // else is a stale or half-built entry the engine will never act on.
      if (owner != house) {
        continue;
      }
      auto* row = rows->Add();
      row->set_slot(slot);
      row->set_owner_index(owner);
      const int x = serialize::read_obj<int>(address);
      const int y = serialize::read_obj<int>(address + sizeof(int));
      row->set_cell_x(x >> 8);
      row->set_cell_y(y >> 8);
      row->set_cell_z(serialize::read_obj<int>(address + 2 * sizeof(int)));
      const bool mine = current != nullptr && owner == current->ArrayIndex;
      row->set_mine(mine);
      // IsAlliedWith(int) indexes the house array, so an index outside the live
      // roster is reported as not allied rather than queried. Call it through the
      // ABI stub: YRpp's inline body rewrites the caller's stack frame.
      const bool allied = current != nullptr && owner >= 0 &&
                          owner < house_count &&
                          ra2::abi::House_IsAlliedWith::call(
                              abi,
                              reinterpret_cast<std::uintptr_t>(
                                  const_cast<HouseClass*>(current)),
                              owner);
      row->set_allied(allied);
      row->set_text(beacon_text(address));
    }
  }
}

ra2yrproto::ra2yr::ObjectTypeClass* ra2::find_type_class(
    gpb::RepeatedPtrField<ra2yrproto::ra2yr::ObjectTypeClass>* types,
    ra2yrproto::ra2yr::AbstractType rtti_id, int array_index) {
  auto e = std::find_if(types->begin(), types->end(), [&](const auto& v) {
    return v.array_index() == array_index && v.type() == rtti_id;
  });
  return e != types->end() ? &(*e) : nullptr;
}

bool ra2::is_local(const gpb::RepeatedPtrField<ra2yrproto::ra2yr::House>& H) {
  return std::count_if(H.begin(), H.end(),
                       [](const auto& h) { return h.is_human_player(); }) == 1;
}
