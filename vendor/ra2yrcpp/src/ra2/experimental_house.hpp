#pragma once

#include <map>
#include <string>

#include "command/is_command.hpp"

namespace commands_experimental {

/// Local opt-in experiment command. Not part of the observation API.
std::map<std::string, ra2yrcpp::command::iservice_cmd::handler_t> get_commands();

}  // namespace commands_experimental
