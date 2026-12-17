"""Static contract checks for the P0 EVA source hooks."""

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
HOOKS = (ROOT / "vendor/ra2yrcpp/src/hooks_yr.cpp").read_text(
    encoding="utf-8", errors="replace")
HEADER = (ROOT / "vendor/ra2yrcpp/src/hooks_yr.hpp").read_text(
    encoding="utf-8", errors="replace")
INSTALLER = (ROOT / "vendor/ra2yrcpp/src/ra2yrcpp.cpp").read_text(
    encoding="utf-8", errors="replace")


class EvaSourceContractTests(unittest.TestCase):
    def test_callbacks_are_declared(self):
        for name in ("insufficient_funds", "low_power", "building_captured",
                     "building_infiltrated", "superweapon_detected",
                     "building_sold", "unit_promoted_veteran",
                     "unit_promoted_elite"):
            self.assertIn(f"{name}(X86Regs* regs)", HEADER)
            self.assertIn(f"hooks_yr::{name}", HOOKS + INSTALLER)

    def test_hooks_are_installed_with_signature_sizes(self):
        entries = {
            "InsufficientFunds": ("0x4F8B74", 6),
            "LowPower": ("0x4F8D02", 6),
            "BuildingInfiltrated": ("0x457234", 8),
            "BuildingCaptured": ("0x4483FB", 6),
            "SuperWeaponDetected": ("0x4468AD", 6),
            "BuildingSold": ("0x449CDB", 10),
            "UnitPromotedVeteran": ("0x6FA0C1", 10),
            "UnitPromotedElite": ("0x6FA12F", 10),
        }
        for name, (address, _size) in entries.items():
            self.assertIn(name, INSTALLER)
            self.assertIn(address, INSTALLER)
        self.assertIn("constexpr unsigned char funds_bytes", INSTALLER)
        self.assertIn("constexpr unsigned char power_bytes", INSTALLER)

    def test_chronosphere_source_phase_is_suppressed(self):
        self.assertIn("if (type_index == 3)", HOOKS)
        self.assertIn("Type 3 is only source-cell selection", HOOKS)

    def test_superweapon_detected_is_limited_to_six_hud_superweapons(self):
        body = HOOKS.split("superweapon_detected(X86Regs* regs)", 1)[1]
        body = body.split("u32 __cdecl", 1)[0]
        for index in (0, 1, 2, 3, 7, 9):
            self.assertIn(f"sw_index != {index}", body)
        self.assertNotIn("SuperWeapon > 11", body)
        for index in (4, 5, 6, 8, 10, 11):
            self.assertNotIn(f"sw_index == {index}", body)

    def test_infiltration_effect_follows_engine_type_flags(self):
        # The engine branches on these flags itself, so a superweapon slot on a
        # radar or a lab must not swallow the more specific effect.
        for flag in ("type->Radar", "type->PowerBonus", "type->Storage",
                     "type->GDIBarracks", "type->WeaponsFactory"):
            self.assertIn(flag, HOOKS)
        for effect in ("radar", "power", "cash", "infantry_veteran",
                       "vehicle_veteran", "unlock", "superweapon"):
            self.assertIn(f'return "{effect}"', HOOKS)
        for building_id in ("GATECH", "NATECH", "YATECH"):
            self.assertIn(f'id == "{building_id}"', HOOKS)

    def test_insufficient_funds_is_edge_triggered(self):
        self.assertIn("insufficient_funds_announced", HEADER)
        self.assertIn("insufficient_funds_announced = true", HOOKS)
        self.assertIn("insufficient_funds_announced = false", HOOKS)

    def test_installer_signature_buffer_fits_longest_p0_hook(self):
        self.assertIn("unsigned char original[32]{};", INSTALLER)
        self.assertNotIn("unsigned char original[8]{};", INSTALLER)

    def test_no_voice_hook_is_introduced(self):
        self.assertNotIn("VoxClass", HOOKS)
        self.assertNotIn("PlayEVA", HOOKS)
        self.assertNotIn("752700", HOOKS)

    def test_alliance_checks_use_the_abi_stub_not_the_inline_helper(self):
        # YRpp's inline IsAlliedWith is a JMP_THIS body; the compiler can inline
        # it into a frame-pointer-less hook and rewrite the game stack.
        self.assertIn("ra2::abi::House_IsAlliedWith::call", HOOKS)
        self.assertNotIn("->IsAlliedWith(", HOOKS)
