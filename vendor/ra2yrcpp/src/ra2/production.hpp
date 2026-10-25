#pragma once

#include <map>
#include <string>

#include "command/is_command.hpp"

namespace commands_production {

/// Commands that change the local player's production lines.
std::map<std::string, ra2yrcpp::command::iservice_cmd::handler_t>
get_commands();

}  // namespace commands_production
