#include "ra2/repair_toggle.hpp"

using ra2::RepairToggleDecision;
using ra2::repair_target_identity;
using ra2::repair_toggle_decision;

constexpr auto kRepairTarget = repair_target_identity(12345);
static_assert(kRepairTarget.id == 12345);
static_assert(kRepairTarget.rtti == 52);

static_assert(repair_toggle_decision(false, 0U, true) ==
              RepairToggleDecision::enqueue);
static_assert(repair_toggle_decision(false, 1U, true) ==
              RepairToggleDecision::no_op);
static_assert(repair_toggle_decision(false, 1U, false) ==
              RepairToggleDecision::enqueue);
static_assert(repair_toggle_decision(true, 0U, true) ==
              RepairToggleDecision::no_op);
static_assert(repair_toggle_decision(true, 0U, false) ==
              RepairToggleDecision::enqueue);
static_assert(repair_toggle_decision(true, 2U, true) ==
              RepairToggleDecision::no_op);
static_assert(repair_toggle_decision(true, 3U, false) ==
              RepairToggleDecision::no_op);
static_assert(repair_toggle_decision(false, 2U, true) ==
              RepairToggleDecision::enqueue);

int main() {}
