#include "ra2yrcpp.hpp"

#include "hooks_yr.hpp"
#include "instrumentation_service.hpp"
#include "is_context.hpp"
#include "win32/windows_utils.hpp"

#include <windows.h>

#include <cstring>
#include <memory>
#include <string>

using namespace ra2yrcpp;

void Main::create_hook(hook::HookEntry h, hook::hook_fn f, bool preserve_fp) {
  iprintf("name={},target={:#x},size_bytes={}", h.name, h.address, h.size);
  if (hooks_.find(h.address) != hooks_.end()) {
    throw std::runtime_error(
        fmt::format("Can't overwrite existing hook (name={} address={})",
                    h.name, reinterpret_cast<void*>(h.address)));
  }
  hooks_.try_emplace(h.address, h, f, preserve_fp);
}

void Main::create_all_hooks(char* hooks_section, std::size_t section_size,
                            void* dll_handle) {
  // For each hook entry
  const char* hooks_end = hooks_section + section_size;
  for (char* p = hooks_section; p < hooks_end; p += sizeof(hook::HookEntry)) {
    auto* H = reinterpret_cast<hook::HookEntry*>(p);
    // Get corresponding function
    // std::string fn_name = "_" + std::string(H->hookName);
    std::string fn_name = std::string(H->name);
    auto* proc_address = reinterpret_cast<hook::hook_fn>(
        windows_utils::get_proc_address(fn_name, dll_handle));
    if (proc_address == nullptr) {
      throw std::runtime_error(
          fmt::format("couldn't find hook function: {}", fn_name));
    }
    // Patch target code
    const bool event_hook = fn_name == "UpdateLoadProgress" ||
                            fn_name == "GameLoopBegin" || fn_name == "ExitGameLoop";
    if (event_hook && !IsProcessorFeaturePresent(PF_XMMI_INSTRUCTIONS_AVAILABLE)) {
      throw std::runtime_error("Lifecycle hooks require SSE/FXSAVE support");
    }
    create_hook(*H, proc_address, event_hook);
  }
}

// Not a .syhks00 entry: only our self-loader can enforce this pre-patch guard.
static void install_product_completed_hook(Main* main) {
  constexpr hook::HookEntry entry{0x4C9C34, 7, "FactoryProductCompleted"};
  constexpr unsigned char expected[]{0xC7, 0x46, 0x60, 0, 0, 0, 0};
  unsigned char original[sizeof(expected)]{};
  if (windows_utils::read_memory(process::get_current_process_handle(), original,
                                reinterpret_cast<const void*>(entry.address),
                                sizeof(original)) == 0 ||
      std::memcmp(original, expected, sizeof(expected)) != 0) {
    eprintf("Skipping {} at {:#x}: original 7-byte signature unreadable or "
            "mismatched; product completion events are disabled", entry.name,
            entry.address);
    return;
  }
  // OS-enabled SSE implies FXSAVE/FXRSTOR support for this x86 trampoline.
  if (!IsProcessorFeaturePresent(PF_XMMI_INSTRUCTIONS_AVAILABLE)) {
    eprintf("Skipping {}: SSE/FXSAVE unavailable; product completion events "
            "are disabled", entry.name);
    return;
  }
  main->create_hook(entry, hooks_yr::factory_product_completed, true);
}

static void install_loss_hooks(Main* main) {
  if (!IsProcessorFeaturePresent(PF_XMMI_INSTRUCTIONS_AVAILABLE)) {
    eprintf("Skipping loss hooks: SSE/FXSAVE unavailable");
    return;
  }
  const auto install = [main](hook::HookEntry entry, hook::hook_fn callback,
                              const unsigned char* expected) {
    unsigned char original[7]{};
    if (windows_utils::read_memory(process::get_current_process_handle(), original,
                                  reinterpret_cast<const void*>(entry.address),
                                  entry.size) == 0 ||
        std::memcmp(original, expected, entry.size) != 0) {
      eprintf("Skipping {} at {:#x}: original signature unreadable or mismatched",
              entry.name, entry.address);
      return;
    }
    main->create_hook(entry, callback, true);
  };
  // Only position-independent whole instructions may be copied by Hook.
  constexpr unsigned char unit_bytes[]{0x51, 0xB9, 0x07, 0, 0, 0};
  constexpr unsigned char defeat_bytes[]{0xC6, 0x86, 0xF5, 0x01, 0, 0, 0x01};
  install({0x4D98F8, sizeof(unit_bytes), "UnitLost"}, hooks_yr::unit_lost, unit_bytes);
  install({0x4FC0C2, sizeof(defeat_bytes), "PlayerDefeated"},
          hooks_yr::player_defeated, defeat_bytes);
}

static void install_attack_hooks(Main* main) {
  if (hooks_yr::event_hooks_disabled()) {
    eprintf("Skipping event hooks: ra2yrcpp-no-event-hooks marker present");
    return;
  }
  if (!IsProcessorFeaturePresent(PF_XMMI_INSTRUCTIONS_AVAILABLE)) {
    eprintf("Skipping attack hooks: SSE/FXSAVE unavailable");
    return;
  }
  const auto install = [main](hook::HookEntry entry, hook::hook_fn callback,
                              const unsigned char* expected) {
    // The prologue jump is push imm32; ret, which is six bytes. A shorter site
    // would underflow the padding calculation inside Hook.
    if (entry.size < 6) {
      eprintf("Skipping {}: a {}-byte site is too short to patch", entry.name,
              entry.size);
      return;
    }
    unsigned char original[32]{};
    if (windows_utils::read_memory(process::get_current_process_handle(), original,
                                  reinterpret_cast<const void*>(entry.address),
                                  entry.size) == 0 ||
        std::memcmp(original, expected, entry.size) != 0) {
      eprintf("Skipping {} at {:#x}: original signature unreadable or mismatched",
              entry.name, entry.address);
      return;
    }
    main->create_hook(entry, callback, true);
  };
  // 0x4F93E0 HouseClass::BuildingUnderAttack: sub esp,0xc; push esi;
  // mov esi,[esp+0x14]. After these the building is in ESI and the house in ECX.
  constexpr unsigned char building_bytes[]{0x83, 0xEC, 0x0C, 0x56, 0x8B,
                                           0x74, 0x24, 0x14};
  // 0x7384DC sits after the engine's harvester and owner checks; ESI is the unit.
  // mov eax,[esi]; lea ecx,[esp+0x38] - six whole bytes, both position-free.
  constexpr unsigned char harvester_bytes[]{0x8B, 0x06, 0x8D, 0x4C, 0x24, 0x38};
  // 0x441F60 BuildingClass::AfterDestruction: sub esp,0x40; push ebx; push ebp;
  // mov ebx,ecx. ECX still holds the building.
  constexpr unsigned char destroyed_bytes[]{0x83, 0xEC, 0x40, 0x53,
                                           0x55, 0x8B, 0xD9};
  install({0x4F93E0, sizeof(building_bytes), "BuildingUnderAttack"},
          hooks_yr::building_under_attack, building_bytes);
  install({0x7384DC, sizeof(harvester_bytes), "HarvesterUnderAttack"},
          hooks_yr::harvester_under_attack, harvester_bytes);
  install({0x441F60, sizeof(destroyed_bytes), "BuildingAfterDestruction"},
          hooks_yr::building_destroyed, destroyed_bytes);
  // 0x6CBDD7 mov eax,[eax+0xB4]: absolute, so the trampoline can copy it. It
  // runs only after the engine's own "our player" gate has passed.
  constexpr unsigned char ready_bytes[]{0x8B, 0x80, 0xB4, 0x00, 0x00, 0x00};
  install({0x6CBDD7, sizeof(ready_bytes), "SuperWeaponReady"},
          hooks_yr::superweapon_ready, ready_bytes);
  // 0x6CC390 SuperClass::Launch, where every launch arrives; ECX is the super.
  constexpr unsigned char launch_bytes[]{0x81, 0xEC, 0xD4, 0x01, 0x00, 0x00};
  install({0x6CC390, sizeof(launch_bytes), "SuperWeaponLaunched"},
          hooks_yr::superweapon_launched, launch_bytes);

  // 0x4F8B74: HouseClass::AI funds gate after the native money check.
  constexpr unsigned char funds_bytes[]{0x8B, 0x96, 0x88, 0x53, 0x00, 0x00};
  install({0x4F8B74, sizeof(funds_bytes), "InsufficientFunds"},
          hooks_yr::insufficient_funds, funds_bytes);

  // 0x4F8D02: HouseClass::AI one-shot low-power gate; six whole bytes.
  constexpr unsigned char power_bytes[]{0x39, 0x2D, 0x40, 0xF0, 0xA8, 0x00};
  install({0x4F8D02, sizeof(power_bytes), "LowPower"},
          hooks_yr::low_power, power_bytes);

  // 0x457234: after RadarEventClass::Create(9) accepted the notification.
  // EBP is the building and EDI is the infiltrator HouseClass*.
  constexpr unsigned char infiltrated_bytes[]{
      0x84, 0xC0, 0x74, 0x04, 0x88, 0x5C, 0x24, 0x13};
  install({0x457234, sizeof(infiltrated_bytes), "BuildingInfiltrated"},
          hooks_yr::building_infiltrated, infiltrated_bytes);

  // 0x4483FB: ChangeOwner after the announce and human-player gates.
  constexpr unsigned char captured_bytes[]{0x8B, 0x86, 0x20, 0x05, 0x00, 0x00};
  install({0x4483FB, sizeof(captured_bytes), "BuildingCaptured"},
          hooks_yr::building_captured, captured_bytes);

  // 0x4468AD: start of the superweapon-detected block.
  constexpr unsigned char detected_bytes[]{0x8B, 0x8D, 0x1C, 0x02, 0x00, 0x00};
  if (!hooks_yr::superweapon_hook_disabled()) {
    install({0x4468AD, sizeof(detected_bytes), "SuperWeaponDetected"},
            hooks_yr::superweapon_detected, detected_bytes);
  }

  // 0x449CDB: local completed sale before EVA_StructureSold.
  constexpr unsigned char sold_bytes[]{
      0x6A, 0xFF, 0x83, 0xCA, 0xFF, 0xB9, 0x30, 0x90, 0x81, 0x00};
  install({0x449CDB, sizeof(sold_bytes), "BuildingSold"},
          hooks_yr::building_sold, sold_bytes);

  // 0x6FA0C1 / 0x6FA12F: veteran / elite promotion EVA points. ESI is Techno.
  constexpr unsigned char promoted_bytes[]{
      0x6A, 0xFF, 0x83, 0xCA, 0xFF, 0xB9, 0x38, 0x31, 0x84, 0x00};
  install({0x6FA0C1, sizeof(promoted_bytes), "UnitPromotedVeteran"},
          hooks_yr::unit_promoted_veteran, promoted_bytes);
  install({0x6FA12F, sizeof(promoted_bytes), "UnitPromotedElite"},
          hooks_yr::unit_promoted_elite, promoted_bytes);
}

static void install_radar_event_hook(Main* main) {
  if (hooks_yr::event_hooks_disabled()) {
    eprintf("Skipping radar hook: ra2yrcpp-no-event-hooks marker present");
    return;
  }
  // 0x65FA70 RadarEventClass::Create: push ebp; mov ebp,esp; and esp,-8;
  // sub esp,0xc; push ebx; push esi; push edi. All twelve bytes are whole
  // instructions without absolute operands, which is what Hook copies. The
  // callback reads the type from ECX and the cell from [EBP+8]; ESP cannot be
  // used because the same prologue aligns it.
  constexpr unsigned char expected[]{0x55, 0x8B, 0xEC, 0x83, 0xE4, 0xF8,
                                     0x83, 0xEC, 0x0C, 0x53, 0x56, 0x57};
  constexpr hook::HookEntry entry{0x65FA70, sizeof(expected), "RadarEventCreate"};
  unsigned char original[sizeof(expected)]{};
  if (windows_utils::read_memory(process::get_current_process_handle(), original,
                                 reinterpret_cast<const void*>(entry.address),
                                 sizeof(original)) == 0 ||
      std::memcmp(original, expected, sizeof(expected)) != 0) {
    eprintf("Skipping {} at {:#x}: original signature unreadable or mismatched; "
            "radar events are disabled", entry.name, entry.address);
    return;
  }
  if (!IsProcessorFeaturePresent(PF_XMMI_INSTRUCTIONS_AVAILABLE)) {
    eprintf("Skipping {}: SSE/FXSAVE unavailable; radar events are disabled",
            entry.name);
    return;
  }
  main->create_hook(entry, hooks_yr::radar_event_created, true);
}

void Main::create_all_hooks() {
  auto P = process::get_current_process();
  void* dll = windows_utils::find_dll(cfg::DLL_NAME);
  if (dll == nullptr) {
    throw std::runtime_error("ra2yrcpp main DLL not loaded");
  }

  // Get syringe section
  auto section = windows_utils::find_section(dll, ".syhks00");
  if (section.data == nullptr) {
    throw std::runtime_error(".syhks00 section not found from DLL");
  }

  create_all_hooks(reinterpret_cast<char*>(section.data), section.length, dll);
  install_product_completed_hook(this);
  install_loss_hooks(this);
  install_attack_hooks(this);
  install_radar_event_hook(this);
}

Main* Main::get() {
  static Main* I = nullptr;
  if (I == nullptr) {
    I = new Main();
  }
  return I;
}

void Main::load_configuration(const char* config_path) {
  std::string json = "{}";
  if (config_path != nullptr) {
    std::ifstream ifs(config_path);
    json = std::string((std::istreambuf_iterator<char>(ifs)),
                       std::istreambuf_iterator<char>());
  }
  cfg_ = std::make_unique<ra2yrcpp::config::Config>(json);

  if (cfg_->c().log_filename.empty()) {
    ra2yrcpp::logging::close_output_handle();
    // TODO: Check errors
    (void)ra2yrcpp::logging::set_output_handle(nullptr);
  }
}

void Main::start_service() {
  if (service_ == nullptr) {
    InstrumentationService::Options o;
    o.server.allowed_hosts_regex = cfg_->c().allowed_hosts_regex;
    o.server.port = cfg_->c().port;
    o.server.max_connections = cfg_->c().max_connections;
    service_ = is_context::make_is(o);
  }
}

ra2yrcpp::config::Config& Main::config() { return *cfg_; }
