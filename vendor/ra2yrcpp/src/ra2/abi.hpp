#pragma once

#include "ra2/yrpp_export.hpp"
#include "types.h"
#include "utility/array_iterator.hpp"
#include "utility/function_traits.hpp"
#include "utility/serialize.hpp"

#include <xbyak/xbyak.h>

#include <cstddef>
#include <cstdint>

#include <map>
#include <memory>
#include <mutex>
#include <string>
#include <utility>

namespace ra2 {
namespace abi {

using codegen_store = std::map<u32, std::unique_ptr<Xbyak::CodeGenerator>>;

class ABIGameMD {
 public:
  // JIT the functions here
  ABIGameMD();

  bool SelectObject(u32 address);

  void SellBuilding(u32 address);

  void DeployObject(u32 address);

  bool ClickEvent(u32 address, u8 event);

  // Sets the native repair state from an explicit on/off, never a toggle.
  void SetBuildingRepairState(u32 address, bool on);

  // Sets a factory's rally point; the engine queues it as a game event.
  void SetBuildingRallyPoint(u32 address, CellStruct* cell, bool play_eva);

  bool BuildingTypeClass_CanPlaceHere(std::uintptr_t p_this, CellStruct* cell,
                                      std::uintptr_t house_owner);

  void AddMessage(int id, std::string message, i32 color, i32 style,
                  u32 duration_frames, bool single_player);

  u32 timeGetTime();

  bool DisplayClass_Passes_Proximity_Check(std::uintptr_t p_this,
                                           BuildingTypeClass* p_object,
                                           u32 house_index, CellStruct* cell);

  bool DisplayClass_IsCellShrouded(std::uintptr_t p_this, CoordStruct* coord);

  CellClass* DisplayClass_GetCellClass(std::uintptr_t p_this,
                                       CellStruct* cell);

  bool CellClass_CanThisExistHere(std::uintptr_t cell, int speed_type,
                                  std::uintptr_t type, std::uintptr_t house);

  Xbyak::CodeGenerator* add_entry(std::uintptr_t address,
                                  std::unique_ptr<Xbyak::CodeGenerator> c) {
    return code_generators_.insert_or_assign(address, std::move(c))
        .first->second.get();
  }

  template <typename CodeT, typename... Args>
  Xbyak::CodeGenerator* add_entry(std::uintptr_t address, Args... args) {
    return add_entry(address, std::make_unique<CodeT>(address, args...));
  }

  template <typename CodeT, typename... Args>
  Xbyak::CodeGenerator* add_virtual(int index, std::uintptr_t address,
                                    Args... args) {
    return add_entry(address, std::make_unique<CodeT>(index, args...));
  }

  // FIXME: is this unused?
  template <typename E>
  void add_entry() {
    code_generators_[E::ptr] =
        std::make_unique<typename E::gen_t>(E::ptr, E::stack_size);
  }

  Xbyak::CodeGenerator* find_codegen(u32 address);

  codegen_store& code_generators();

  template <typename T, typename... Args>
  auto call(Args... args) {
    return T::call(this, args...);
  }

 private:
  std::map<u32, std::unique_ptr<Xbyak::CodeGenerator>> code_generators_;
  std::recursive_mutex mut_code_generators_;
};

struct VirtualCall : Xbyak::CodeGenerator {
  explicit VirtualCall(u32 vtable_index, std::size_t stack_size = 0u) {
    mov(ecx, ptr[esp + 0x4]);  // this

    // copy stack after this (push args)
    for (auto i = 0u; i * 4u < stack_size; i++) {
      mov(eax, ptr[esp + 0x4 + (stack_size - i * 4u)]);
      mov(ptr[esp - (i + 1) * 4u], eax);
    }
    sub(esp, stack_size);
    mov(eax, ptr[ecx]);  // vtable addres
    mov(eax, ptr[eax + (vtable_index * 0x4)]);
    call(eax);  // callee cleans the stack for __thiscall
    ret();      // stack size is maintained, we are safe to return
  }
};

struct ThisCall : Xbyak::CodeGenerator {
  explicit ThisCall(u32 p_fn, std::size_t stack_size = 0u) {
    mov(ecx, ptr[esp + 0x4]);  // this

    // copy stack after this (push args)
    for (auto i = 0u; i * 4u < stack_size; i++) {
      mov(eax, ptr[esp + 0x4 + (stack_size - i * 4u)]);
      mov(ptr[esp - (i + 1) * 4u], eax);
    }
    sub(esp, stack_size);
    mov(eax, p_fn);  // target function
    call(eax);       // callee cleans the stack for __thiscall
    ret();           // stack size is maintained, we are safe to return
  }
};

// Call a varargs function such as printf by creating a empty area in the stack
// and copying original arguments. NB. possibly unsafe.
struct FastCall : Xbyak::CodeGenerator {
  explicit FastCall(u32 p_fn) {  // fn(args_begin, count)
    // args_begin
    mov(esi, ptr[esp + 0x4]);
    // number of bytes to copy from args_begin
    mov(ecx, ptr[esp + 0x8]);
    push(ebp);
    mov(ebp, esp);
    sub(esp, ecx);
    mov(edi, esp);
    rep();
    movsb();
    mov(eax, p_fn);
    call(eax);  // cdecl - calling function cleans the stack
    mov(esp, ebp);
    pop(ebp);  // restore stack
    ret();
  }
};

template <std::uintptr_t address, typename CallT, typename GenT = ThisCall,
          bool IsImport = false>
struct Caller {
  using Traits = utility::FunctionTraits<CallT>;
  using gen_t = GenT;
  using FirstArg = typename std::tuple_element<0, typename Traits::ArgsT>::type;
  static constexpr bool IsVirtual = std::is_same_v<GenT, VirtualCall>;
  static constexpr bool IsThisCall = std::is_same_v<GenT, ThisCall>;
  static constexpr auto stack_size = (Traits::NumArgs - 1) * 4u;
  static constexpr auto ptr = address;

  static auto addr() {
    return IsImport ? serialize::read_obj_le<std::uintptr_t>(address) : address;
  }

  static auto vaddr(FirstArg object) {
    return serialize::read_obj<std::uintptr_t>(
        serialize::read_obj<std::uintptr_t>(object) + 0x4 * addr());
  }

  template <typename... Args>
  static auto* get_function(ra2::abi::ABIGameMD* A) {
    auto* CC = A->find_codegen(addr());
    if (CC == nullptr) {
      if constexpr (IsThisCall) {
        CC = A->add_entry<GenT>(addr(), stack_size);
      } else {
        CC = A->add_entry<GenT>(addr());
      }
    }

    return CC->template getCode<CallT>();
  }

  // TODO(shmocz): be more explicit of the index param!
  template <typename... Args>
  static auto call_virtual(ra2::abi::ABIGameMD* A, FirstArg object,
                           Args... args) {
    auto p_virtual_function = vaddr(object);
    auto* C = A->find_codegen(p_virtual_function);
    if (C == nullptr) {
      // The generated stub must copy the stack arguments; without stack_size the
      // callee reads the object pointer as its first argument.
      C = A->add_virtual<VirtualCall>(addr(), p_virtual_function, stack_size);
    }
    return C->template getCode<CallT>()(object, args...);
  }

  template <typename... Args>
  static auto call_noacquire(ra2::abi::ABIGameMD* A, Args... args) {
    if constexpr (IsVirtual) {
      return call_virtual(A, args...);
    } else {
      return get_function(A)(args...);
    }
  }

  template <typename... Args>
  static auto call(ra2::abi::ABIGameMD* A, Args... args) {
    return call_noacquire(A, args...);
  }
};

using ClickMission =
    Caller<0x6FFBE0U, bool __cdecl (*)(std::uintptr_t object, Mission m,
                                       std::uintptr_t target_object,
                                       CellClass* target_cell,
                                       CellClass* nearest_target_cell)>;

using ClickEvent = Caller<0x6FFE00U, bool __cdecl (*)(u32, u8)>;

using DeployObject = Caller<0x7393C0U, void __cdecl (*)(u32)>;

using SellBuilding = Caller<0x447110U, bool __cdecl (*)(u32, u32)>;

using SelectObject = Caller<0x6FBFA0u, bool __cdecl (*)(u32)>;

using BuildingTypeClass_CanPlaceHere =
    Caller<0x464AC0U,
           bool __cdecl (*)(std::uintptr_t, CellStruct*, std::uintptr_t)>;

using DisplayClass_Passes_Proximity_Check =
    Caller<0x4A8EB0U,
           bool __cdecl (*)(  // NOLINT
               std::uintptr_t p_this, BuildingTypeClass* p_object,
               u32 house_index, CellStruct* foundation, CellStruct* cell)>;

using DisplayClass_SomeCheck =
    Caller<0x4A9070,
           bool __cdecl (*)(  // NOLINT
               std::uintptr_t p_this, BuildingTypeClass* p_object,
               u32 house_index, CellStruct* foundation, CellStruct* cell)>;

using DisplayClass_IsCellShrouded =
    Caller<0x586360U,
           bool __cdecl (*)(std::uintptr_t p_this, CoordStruct* coord)>;

using DisplayClass_GetCellClass =
    Caller<0x5657A0U,
           CellClass* __cdecl (*)(std::uintptr_t p_this, CellStruct* cell)>;

using CellClass_CanThisExistHere =
    Caller<0x47C620U,
           bool __cdecl (*)(  // NOLINT
               std::uintptr_t cell, int speed_type, std::uintptr_t type,
               std::uintptr_t house)>;

// TODO: dynamic dispatch
using BuildingTypeClass_GetFoundationData =
    Caller<0x45EC20U, CellStruct* __cdecl (*)(  // NOLINT
                          BuildingTypeClass* p_this, bool includeBib)>;

using AddMessage =
    Caller<0x5D3BA0U, bool __cdecl (*)(std::uintptr_t, const wchar_t*, int,
                                       const wchar_t*, i32, i32, u32, bool)>;

using sprintf = Caller<0x7E14B0U, void __cdecl (*)(const char*, std::uintptr_t),
                       FastCall, true>;

using CellClass_GetContainedTiberiumValue =
    Caller<0x485020U, int __cdecl (*)(std::uintptr_t)>;

using AbstractClass_WhatAmI =
    Caller<11, AbstractType __cdecl (*)(AbstractClass*), VirtualCall>;

// ObjectClass vtable slot 103; YRpp declares SetRepairState but the header body
// is an empty stub, so only a slot call reaches the game. Explicit 0/1 rather
// than -1 keeps the write idempotent.
using ObjectClass_SetRepairState =
    Caller<103, void __cdecl (*)(ObjectClass*, int), VirtualCall>;

// UI order dispatch: the action the cursor would show for a target, and the
// per-object handler that turns it into an order. Slots are vtable indices.
using TechnoClass_GetActionForTarget =
    Caller<29, int __cdecl (*)(TechnoClass*, ObjectClass*, bool), VirtualCall>;
// BuildingClass overrides this slot: clicking a cell makes a deployed
// construction yard repack and move there.
using TechnoClass_CellClickedAction =
    Caller<80, bool __cdecl (*)(TechnoClass*, int, CellStruct*, CellStruct*, bool),
           VirtualCall>;
using TechnoClass_ObjectClickedAction =
    Caller<81, bool __cdecl (*)(TechnoClass*, int, ObjectClass*, bool),
           VirtualCall>;

// SuperClass::CanFire() and HouseClass::Fire_SW(idx, cell).
using SuperClass_CanFire = Caller<0x6CC360U, char __cdecl (*)(SuperClass*)>;
using HouseClass_Fire_SW =
    Caller<0x4FAE50U, bool __cdecl (*)(HouseClass*, int, const CellStruct*)>;

// BuildingClass::SetRallypoint(CellStruct*, bool); thiscall at a fixed address.
using BuildingClass_SetRallypoint =
    Caller<0x443860U, void __cdecl (*)(BuildingClass*, CellStruct*, bool)>;

using FactoryClass_DemandProduction =
    Caller<0x4C9C70,
           bool __cdecl (*)(FactoryClass*, TechnoTypeClass const* pType,
                            HouseClass* pOwner, bool shouldQueue)>;

using FactoryClass_Suspend =
    Caller<0x4C9E60, bool __cdecl (*)(FactoryClass*, bool manual)>;

using FactoryClass_Unsuspend =
    Caller<0x4C9EA0, bool __cdecl (*)(FactoryClass*, bool manual)>;

using FactoryClass_RemoveOneFromQueue =
    Caller<0x4CA620,
           bool __cdecl (*)(FactoryClass*, TechnoTypeClass const* pItem)>;

using ObjectTypeClass_GetOwners =
    Caller<28, DWORD __cdecl (*)(ObjectTypeClass*), VirtualCall>;

using CellClass_IsShrouded = Caller<0x487950, bool __cdecl (*)(CellClass*)>;

using AbstractClass_GetDestination =
    Caller<19,
           CoordStruct* __cdecl (*)(AbstractClass*, CoordStruct* pCrd,
                                    TechnoClass* pDocker),
           VirtualCall>;

using SHPStruct_GetPixels =
    Caller<0x69E740U,
           unsigned char* __cdecl (*)(SHPStruct* p_this, int idxFrame)>;

using HouseClass_CanBuild =
    Caller<0x4F7870U,
           CanBuildResult __cdecl (*)(  // NOLINT
               HouseClass* p_this, TechnoTypeClass const* pItem, bool, bool)>;

int get_tiberium_value(const CellClass& cell);
int get_tiberium_type(int overlayTypeIndex);

template <typename T>
auto DVCIterator(DynamicVectorClass<T>* I) {
  return utility::ArrayIterator(I->Items, I->Count);
}

// YRpp has no BeaconClass, but the engine keeps every beacon in one manager
// object (0x89C3B0) whose first argument is the manager itself. Slots are
// addressed by (house array index, slot): eight houses of three beacons each.
// Place, delete and set-text also broadcast to the other seats, so these calls
// mutate what allies see even when only the local player's row is touched.
using Beacon_Place =
    Caller<0x430BA0U,
           void __cdecl (*)(std::uintptr_t p_this, int house_index, int x, int y,
                            int z, int slot_hint)>;
using Beacon_Remove =
    Caller<0x4311C0U,
           void __cdecl (*)(std::uintptr_t p_this, int house_index, int slot)>;
using Beacon_SetText =
    Caller<0x431450U,
           void __cdecl (*)(std::uintptr_t p_this, const wchar_t* text,
                            int house_index, int slot, bool announce)>;
// Picks the nearest beacon within 128 leptons and marks it selected; the
// engine offers no way to delete or retitle a beacon without selecting it.
using Beacon_HitTest =
    Caller<0x430F70U,
           bool __cdecl (*)(std::uintptr_t p_this, int x, int y, int z)>;
using Beacon_ClearSelection =
    Caller<0x431060U, void __cdecl (*)(std::uintptr_t p_this)>;
using Beacon_FindSelected =
    Caller<0x431170U,
           std::uintptr_t __cdecl (*)(std::uintptr_t p_this, int house_index)>;
using Beacon_HasFreeSlot =
    Caller<0x430F30U,
           bool __cdecl (*)(std::uintptr_t p_this, int house_index)>;
using Beacon_FromPoint =
    Caller<0x431090U,
           std::uintptr_t __cdecl (*)(std::uintptr_t p_this, int x, int y,
                                      int z)>;
// YRpp's inline IsAlliedWith is a JMP_THIS body whose epilogue rewrites the
// caller's stack frame. The state parser runs inside the game loop, so it must
// call the game function through this generated stub instead of inlining it.
using House_IsAlliedWith =
    Caller<0x4F9A10U, bool __cdecl (*)(std::uintptr_t p_this, int house_index)>;

}  // namespace abi
}  // namespace ra2
