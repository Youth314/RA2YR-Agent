// L2 decision capture for the UI action layer. Disabled unless
// RA2YRCPP_UI_CAPTURE=1 or a `ui-capture.on` marker exists.
#include "hook.hpp"
#include "types.h"

#include <FootClass.h>
#include <CellClass.h>
#include <Fundamentals.h>
#include <TechnoClass.h>
#include <HouseClass.h>
#include <ObjectTypeClass.h>

#include <atomic>
#include <cstddef>
#include <cstdio>
#include <cstdlib>
#include <mutex>
#include <string>

#include <windows.h>

using hook::HookEntry;

namespace {

std::mutex& capture_mutex() {
  static std::mutex value;
  return value;
}

bool capture_enabled() {
  static const bool value = [] {
    const char* env = std::getenv("RA2YRCPP_UI_CAPTURE");
    if (env != nullptr && std::string(env) == "1") {
      return true;
    }
    auto* marker = std::fopen("ui-capture.on", "rb");
    if (marker != nullptr) {
      std::fclose(marker);
      return true;
    }
    return false;
  }();
  return value;
}

std::FILE* capture_file() {
  static std::FILE* value = [] {
    const char* path = std::getenv("RA2YRCPP_UI_CAPTURE_PATH");
    return std::fopen(path != nullptr ? path : "ui-capture.jsonl", "a");
  }();
  return value;
}

u32 stack_arg(X86Regs* regs, std::size_t offset) {
  return *reinterpret_cast<u32*>(regs->esp + offset);
}

bool key_down(int key) {
  return (GetAsyncKeyState(key) & 0x8000) != 0;
}

void append_mods(std::string& out) {
  out += "\"ctrl\":";
  out += key_down(VK_CONTROL) ? "true" : "false";
  out += ",\"alt\":";
  out += key_down(VK_MENU) ? "true" : "false";
  out += ",\"shift\":";
  out += key_down(VK_SHIFT) ? "true" : "false";
}

using IsKeyPressedFn = bool(__thiscall*)(void*, int);

bool force_key(int address) {
  auto* input = *reinterpret_cast<void**>(0x87F770);
  auto is_pressed = reinterpret_cast<IsKeyPressedFn>(0x54F5C0);
  const u32 key = *reinterpret_cast<u32*>(address);
  if (key == 0 || key > 255) {
    return false;
  }
  return input != nullptr && is_pressed(input, static_cast<int>(key));
}

TechnoClass* find_object(u32 pointer) {
  if (pointer == 0) {
    return nullptr;
  }
  auto* array = TechnoClass::Array.get();
  for (int i = 0; i < array->Count; ++i) {
    auto* object = array->GetItem(i);
    if (reinterpret_cast<u32>(object) == pointer) {
      return object;
    }
  }
  return nullptr;
}

void append_object(std::string& out, u32 pointer) {
  if (pointer == 0) {
    out += "null";
    return;
  }
  auto* object = find_object(pointer);
  if (object == nullptr) {
    out += "{\"ptr\":";
    out += std::to_string(pointer);
    out += ",\"valid\":false,\"error\":\"not_found\"}";
    return;
  }
  const bool valid = !object->InLimbo && object->UniqueID != 0;
  out += "{\"ptr\":";
  out += std::to_string(pointer);
  out += ",\"valid\":";
  out += valid ? "true" : "false";
  out += ",\"error\":";
  out += valid ? "null" : (object->InLimbo ? "\"limbo\"" : "\"no_id\"");
  out += ",\"unique_id\":";
  out += std::to_string(static_cast<unsigned>(object->UniqueID));
  out += ",\"health\":";
  out += std::to_string(object->Health);
  out += ",\"in_limbo\":";
  out += object->InLimbo ? "true" : "false";
  out += "}";
}


void append_display_state(std::string& out, const unsigned char* display) {
  const auto cell = *reinterpret_cast<const short*>(display + 0x1174);
  const auto cell_y = *reinterpret_cast<const short*>(display + 0x1176);
  const auto off_x = *reinterpret_cast<const short*>(display + 0x1178);
  const auto off_y = *reinterpret_cast<const short*>(display + 0x117A);
  const auto foundation = *reinterpret_cast<const u32*>(display + 0x117C);
  const auto building = *reinterpret_cast<const u32*>(display + 0x11A4);
  const auto building_type = *reinterpret_cast<const u32*>(display + 0x11A8);
  const auto building_extra = *reinterpret_cast<const u32*>(display + 0x11AC);
  const auto anchor_ptr = *reinterpret_cast<const u32*>(display + 0x11BC);
  const auto anchor_x = *reinterpret_cast<const int*>(display + 0x11C0);
  const auto anchor_y = *reinterpret_cast<const int*>(display + 0x11C4);
  const auto anchor_z = *reinterpret_cast<const int*>(display + 0x11C8);
  const auto selected = *reinterpret_cast<const int*>(0xA8ECC8);
  out += ",\"state\":{\"cell\":[";
  out += std::to_string(cell);
  out += ",";
  out += std::to_string(cell_y);
  out += "],\"offset\":[";
  out += std::to_string(off_x);
  out += ",";
  out += std::to_string(off_y);
  out += "],\"foundation\":";
  out += std::to_string(foundation);
  out += ",\"can_place\":[";
  out += display[0x1180] ? "true" : "false";
  out += ",";
  out += display[0x1181] ? "true" : "false";
  out += "],\"building\":";
  out += std::to_string(building);
  out += ",\"building_type\":";
  out += std::to_string(building_type);
  out += ",\"building_extra\":";
  out += std::to_string(building_extra);
  out += ",\"anchor\":[";
  out += std::to_string(anchor_x);
  out += ",";
  out += std::to_string(anchor_y);
  out += ",";
  out += std::to_string(anchor_z);
  out += "],\"anchor_ptr\":";
  out += std::to_string(anchor_ptr);
  out += ",\"selected\":";
  out += std::to_string(selected);
  out += "}";
}

void append_selection(std::string& out) {
  out += "[";
  auto* array = TechnoClass::Array.get();
  bool first = true;
  for (int i = 0; i < array->Count; ++i) {
    auto* object = array->GetItem(i);
    if (object == nullptr || !object->IsSelected) {
      continue;
    }
    if (!first) {
      out += ",";
    }
    out += std::to_string(static_cast<unsigned>(object->UniqueID));
    first = false;
  }
  out += "]";
}

void emit(const std::string& body) {
  if (!capture_enabled()) {
    return;
  }
  std::lock_guard<std::mutex> lock(capture_mutex());
  auto* out = capture_file();
  if (out == nullptr) {
    return;
  }
  std::fprintf(out, "{\"t\":%lu,\"frame\":%d,",
               static_cast<unsigned long>(GetTickCount()),
               static_cast<int>(Unsorted::CurrentFrame));
  std::fwrite(body.data(), 1, body.size(), out);
  std::fputc('}', out);
  std::fputc('\n', out);
  std::fflush(out);
}

}  // namespace

DEFINE_HOOK(0x4AE750, UiClickCapture, 0x8) {
  if (!capture_enabled()) {
    return 0;
  }
  auto* regs = reinterpret_cast<X86Regs*>(R);
  static std::atomic<unsigned> sequence{0};
  const unsigned seq = ++sequence;

  const u32 caller = stack_arg(regs, 0x10);
  const u32 target_pointer = stack_arg(regs, 0x14);
  const u32 packed_cell = stack_arg(regs, 0x18);
  const short cell_x = static_cast<short>(packed_cell & 0xFFFFu);
  const short cell_y = static_cast<short>((packed_cell >> 16) & 0xFFFFu);

  auto* player = *reinterpret_cast<HouseClass**>(0xA83D4C);
  auto* display = reinterpret_cast<unsigned char*>(0x87F7E8);
  const int super_index = *reinterpret_cast<int*>(display + 0x11B8);
  const u32 unknown_11bc = *reinterpret_cast<u32*>(display + 0x11BC);

  char buffer[256];
  std::snprintf(buffer, sizeof(buffer),
                "\"kind\":\"click\",\"seq\":%u,\"caller\":%u,\"cell\":"
                "{\"x\":%d,\"y\":%d},\"target\":",
                seq, caller, static_cast<int>(cell_x),
                static_cast<int>(cell_y));
  std::string body(buffer);
  append_object(body, target_pointer);
  body += ",\"player\":";
  body += player != nullptr ? std::to_string(player->ArrayIndex) : "-1";
  body += ",\"modes\":{\"repair\":";
  body += display[0x11B0] ? "true" : "false";
  body += ",\"sell\":";
  body += display[0x11B1] ? "true" : "false";
  body += ",\"power\":";
  body += display[0x11B2] ? "true" : "false";
  body += ",\"planning\":";
  body += display[0x11B3] ? "true" : "false";
  body += ",\"beacon\":";
  body += display[0x11B4] ? "true" : "false";
  body += ",\"super_index\":";
  body += std::to_string(super_index);
  body += ",\"unknown_11bc\":";
  body += std::to_string(unknown_11bc);
  body += "},\"keys\":{";
  append_mods(body);
  body += ",\"force_fire\":";
  body += force_key(0xA8EC00) || force_key(0xA8EC04) ? "true" : "false";
  body += ",\"force_move\":";
  body += force_key(0xA8EBF8) || force_key(0xA8EBFC) ? "true" : "false";
  body += ",\"force_select\":";
  body += force_key(0xA8EC08) || force_key(0xA8EC0C) ? "true" : "false";
  body += "},\"selection\":";
  append_selection(body);
  append_display_state(body, display);
  emit(body);
  return 0;
}

DEFINE_HOOK(0x4AB9B0, UiLeftUpProbe, 0x6) {
  if (!capture_enabled()) {
    return 0;
  }
  auto* regs = reinterpret_cast<X86Regs*>(R);
  static unsigned count = 0;
  if (++count > 50) {
    return 0;
  }
  const u32 caller = stack_arg(regs, 0x88);
  const u32 coord = stack_arg(regs, 0x8C);
  const u32 cell = stack_arg(regs, 0x90);
  const u32 object = stack_arg(regs, 0x94);
  const u32 action = stack_arg(regs, 0x98);
  const u32 unk = stack_arg(regs, 0x9C);
  auto* display = reinterpret_cast<unsigned char*>(0x87F7E8);
  char buffer[256];
  std::snprintf(buffer, sizeof(buffer),
                "\"kind\":\"leftup_probe\",\"caller\":%u,\"coord\":%u,"
                "\"cell\":%u,\"object\":%u,\"action\":%u,\"unk\":%u",
                caller, coord, cell, object, action, unk);
  std::string body(buffer);
  body += ",\"modes\":{\"repair\":";
  body += display[0x11B0] ? "true" : "false";
  body += ",\"sell\":";
  body += display[0x11B1] ? "true" : "false";
  body += "},\"keys\":{";
  append_mods(body);
  body += ",\"force_fire\":";
  body += force_key(0xA8EC00) || force_key(0xA8EC04) ? "true" : "false";
  body += ",\"force_move\":";
  body += force_key(0xA8EBF8) || force_key(0xA8EBFC) ? "true" : "false";
  body += ",\"force_select\":";
  body += force_key(0xA8EC08) || force_key(0xA8EC0C) ? "true" : "false";
  body += "},\"selection\":";
  append_selection(body);
  emit(body);
  return 0;
}


DEFINE_HOOK(0x4AC700, UiModeProbe, 0x6) {
  if (!capture_enabled()) {
    return 0;
  }
  auto* regs = reinterpret_cast<X86Regs*>(R);
  const u32 mode = stack_arg(regs, 0x4);
  auto* display = reinterpret_cast<unsigned char*>(0x87F7E8);
  char buffer[160];
  std::snprintf(buffer, sizeof(buffer),
                "\"kind\":\"mode_probe\",\"mode\":%u,\"planning_before\":%s",
                mode, display[0x11B3] ? "true" : "false");
  std::string body(buffer);
  append_display_state(body, display);
  emit(body);
  return 0;
}


DEFINE_HOOK(0x4AAE90, UiDownProbe, 0x8) {
  if (!capture_enabled()) {
    return 0;
  }
  auto* regs = reinterpret_cast<X86Regs*>(R);
  const u32 a1 = stack_arg(regs, 0x4);
  const u32 a2 = stack_arg(regs, 0x8);
  const u32 a3 = stack_arg(regs, 0xC);
  const u32 a4 = stack_arg(regs, 0x10);
  const u32 a5 = stack_arg(regs, 0x14);
  auto* display = reinterpret_cast<unsigned char*>(0x87F7E8);
  char buffer[256];
  std::snprintf(buffer, sizeof(buffer),
                "\"kind\":\"down_probe\",\"a1\":%u,\"a2\":%u,\"a3\":%u,"
                "\"a4\":%u,\"a5\":%u,\"planning\":%s",
                a1, a2, a3, a4, a5, display[0x11B3] ? "true" : "false");
  std::string body(buffer);
  append_display_state(body, display);
  emit(body);
  return 0;
}


DEFINE_HOOK(0x54F5C0, UiKeyProbe, 0xB) {
  if (!capture_enabled()) {
    return 0;
  }
  auto* regs = reinterpret_cast<X86Regs*>(R);
  const u32 key = stack_arg(regs, 0x4) & 0xFFu;
  if (key != 0x5A) {
    return 0;
  }
  static unsigned count = 0;
  if (++count > 200) {
    return 0;
  }
  const u32 caller = stack_arg(regs, 0x0);
  char buffer[128];
  std::snprintf(buffer, sizeof(buffer),
                "\"kind\":\"key_probe\",\"key\":%u,\"caller\":%u", key, caller);
  emit(buffer);
  return 0;
}


DEFINE_HOOK(0x54F790, UiKeyboardProbe, 0x7) {
  if (!capture_enabled()) {
    return 0;
  }
  auto* regs = reinterpret_cast<X86Regs*>(R);
  static unsigned count = 0;
  if (++count > 100) {
    return 0;
  }
  const u32 a1 = stack_arg(regs, 0x4);
  const u32 a2 = stack_arg(regs, 0x8);
  const u32 a3 = stack_arg(regs, 0xC);
  const u32 a4 = stack_arg(regs, 0x10);
  char buffer[160];
  std::snprintf(buffer, sizeof(buffer),
                "\"kind\":\"keyboard_probe\",\"a1\":%u,\"a2\":%u,"
                "\"a3\":%u,\"a4\":%u", a1, a2, a3, a4);
  emit(buffer);
  return 0;
}
