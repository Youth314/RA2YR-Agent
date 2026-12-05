// UI context capture for boundary mapping. Disabled unless
// RA2YRCPP_UI_CAPTURE=1; appends JSON Lines to RA2YRCPP_UI_CAPTURE_PATH
// (default: ui-capture.jsonl).
#include "hook.hpp"
#include "types.h"

#include <cstdarg>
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

void emit(const char* format, ...) {
  if (!capture_enabled()) {
    return;
  }
  std::lock_guard<std::mutex> lock(capture_mutex());
  auto* out = capture_file();
  if (out == nullptr) {
    return;
  }
  std::fprintf(out, "{\"t\":%lu,", static_cast<unsigned long>(GetTickCount()));
  va_list args;
  va_start(args, format);
  std::vfprintf(out, format, args);
  va_end(args);
  std::fputc('}', out);
  std::fputc('\n', out);
  std::fflush(out);
}

}  // namespace

// Action dispatch switch: EBP holds Action, ESI the clicked/own object.
DEFINE_HOOK(0x4D7DCC, UiCaptureAction, 0x6) {
  if (capture_enabled()) {
    auto* regs = reinterpret_cast<X86Regs*>(R);
    emit("\"kind\":\"action\",\"action\":%u,\"object\":%u,\"aux\":%u",
         regs->ebp, regs->esi, regs->edi);
  }
  return 0;
}

// ClickMission(object, Mission, target_object, target_cell, nearest_cell):
// the overwritten `sub esp, 0x88` has already run when the hook fires.
DEFINE_HOOK(0x6FFBE0, UiCaptureMission, 0x6) {
  if (capture_enabled()) {
    auto* regs = reinterpret_cast<X86Regs*>(R);
    emit("\"kind\":\"mission\",\"object\":%u,\"mission\":%u,\"target\":%u,"
         "\"cell\":%u,\"nearest\":%u,\"caller\":%u",
         regs->ecx, stack_arg(regs, 0x8C), stack_arg(regs, 0x90),
         stack_arg(regs, 0x94), stack_arg(regs, 0x98), stack_arg(regs, 0x88));
  }
  return 0;
}

// ClickEvent(object, event): the overwritten prologue has already run.
DEFINE_HOOK(0x6FFE00, UiCaptureEvent, 0x6) {
  if (capture_enabled()) {
    auto* regs = reinterpret_cast<X86Regs*>(R);
    emit("\"kind\":\"event\",\"object\":%u,\"event\":%u,\"caller\":%u",
         regs->ecx, stack_arg(regs, 0x88), stack_arg(regs, 0x84));
  }
  return 0;
}
