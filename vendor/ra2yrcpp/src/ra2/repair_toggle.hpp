#pragma once

#include <cstddef>
#include <cstdint>

namespace ra2 {

enum class RepairToggleDecision { no_op, enqueue };

inline constexpr std::int32_t kRepairObjectTargetRtti = 52;

struct RepairTargetIdentity {
  std::int32_t id;
  std::int32_t rtti;
};

constexpr RepairTargetIdentity repair_target_identity(
    std::int32_t unique_id) noexcept {
  return {unique_id, kRepairObjectTargetRtti};
}

constexpr RepairToggleDecision repair_toggle_decision(bool current_state,
                                                       std::size_t pending_toggles,
                                                       bool desired_state) {
  const bool projected_state =
      current_state != ((pending_toggles % 2U) != 0U);
  return projected_state == desired_state ? RepairToggleDecision::no_op
                                          : RepairToggleDecision::enqueue;
}

}  // namespace ra2
