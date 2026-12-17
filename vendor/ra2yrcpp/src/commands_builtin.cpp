#include "commands_builtin.hpp"

#include "ra2yrproto/commands_builtin.pb.h"

#include "asio_utils.hpp"
#include "command/is_command.hpp"
#include "hook.hpp"
#include "instrumentation_service.hpp"
#include "process.hpp"
#include "types.h"
#include "util_string.hpp"

#include <xbyak/xbyak.h>

#include <cstddef>

#include <map>
#include <string>
#include <utility>
#include <vector>

using ra2yrcpp::command::get_cmd;

std::map<std::string, ra2yrcpp::cmd_t::handler_t>
ra2yrcpp::commands_builtin::get_commands() {
  return {
      get_cmd<ra2yrproto::commands::StoreValue>([](auto* Q) {
        // NB: ensure correct radix
        auto& a = Q->command_data();
        auto [lk, s] = Q->I()->aq_storage();
        Q->I()->template store_value<vecu8>(a.key(), a.value().begin(),
                                            a.value().end());
      }),
      get_cmd<ra2yrproto::commands::GetSystemState>([](auto* Q) {
        auto* state = Q->command_data().mutable_state();
        auto* srv = Q->I()->ws_server_.get();
        // Do not wait for the IO thread here: it may be blocked accepting or
        // closing a connection while waiting for this command worker. The
        // snapshot keeps the worker independent of that thread.
        for (const auto& [socket_id, timestamp] : srv->connection_snapshot()) {
          auto* conn = state->add_connections();
          conn->set_socket_id(socket_id);
          conn->set_timestamp(timestamp);
        }
        auto [l, rq] = Q->I()->cmd_manager().aq_results_queue();
        for (const auto& [k, v] : *rq) {
          state->add_queues()->set_queue_id(k);
        }
        state->set_directory(process::getcwd());
        state->set_instance_id(srv->instance_id());
      }),
      get_cmd<ra2yrproto::commands::GetValue>([](auto* Q) {
        // NB: ensure correct radix
        // FIXME: proper locking
        auto [lk, s] = Q->I()->aq_storage();
        auto& c = Q->command_data();
        c.set_value(ra2yrcpp::to_string(
            *reinterpret_cast<vecu8*>(Q->I()->get_value(c.key(), false))));
      }),
  };
}
