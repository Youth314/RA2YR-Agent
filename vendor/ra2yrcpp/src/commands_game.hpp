#pragma once
#include "command/is_command.hpp"

#include <map>
#include <string>

namespace ra2yrcpp {

namespace commands_game {

std::map<std::string, ra2yrcpp::command::iservice_cmd::handler_t>
get_commands();

void ui_sequence_tick();
void ui_sequence_reset(const char* reason);
// Thread-safe: may be called from the connection/IO thread. Marks every UI
// job for cancellation on the next game-loop tick.
void ui_sequence_cancel_all(const char* reason);
void ui_sequence_cancel_queue(std::uint64_t queue_id, const char* reason);

}  // namespace commands_game

}  // namespace ra2yrcpp
