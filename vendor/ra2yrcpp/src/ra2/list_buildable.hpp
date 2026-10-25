#pragma once

#include <map>
#include <string>

#include "command/is_command.hpp"

namespace commands_queries {

/// Read-only queries over engine state.
std::map<std::string, ra2yrcpp::command::iservice_cmd::handler_t> get_commands();

}  // namespace commands_queries
