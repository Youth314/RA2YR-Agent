#include "websocket_server.hpp"

#include "asio_utils.hpp"
#include "logging.hpp"
#include "ra2yrproto/core.pb.h"
#include "utility/time.hpp"

#include <websocketpp/common/asio.hpp>
#include <websocketpp/config/asio_no_tls.hpp>
#include <websocketpp/logger/levels.hpp>
#include <websocketpp/server.hpp>

#include <atomic>
#include <cstddef>
#include <deque>
#include <exception>
#include <functional>
#include <iomanip>
#include <memory>
#include <mutex>
#include <random>
#include <regex>
#include <sstream>
#include <string>
#include <utility>
#include <vector>

using namespace ra2yrcpp::websocket_server;
using namespace ra2yrcpp::asio_utils;
namespace lib = websocketpp::lib;
using server = websocketpp::server<websocketpp::config::asio>;

namespace {
constexpr std::size_t event_queue_capacity = 256;
constexpr std::size_t max_event_bytes = 64 * 1024;
constexpr std::size_t max_event_buffered_bytes = 256 * 1024;

std::string make_stream_id() {
  static std::atomic<std::uint64_t> instances{0};
  std::random_device random;
  std::ostringstream out;
  out << std::hex << std::chrono::high_resolution_clock::now()
                         .time_since_epoch().count()
      << '-' << ++instances;
  for (unsigned i = 0; i < 4; ++i) {
    out << '-' << std::setw(8) << std::setfill('0') << random();
  }
  return out.str();
}
}  // namespace

class WebsocketServer::server_impl : public server {
 public:
  struct EventRecord {
    std::uint64_t sequence;
    ra2yrproto::GameEvent event;
  };

  auto get_socket_id(connection_hdl h) {
    return get_con_from_hdl(h)->get_socket().native_handle();
  }

  // Only this bounded ingress state is shared with publishers. Connections,
  // cursors, serialization and sends belong exclusively to the IO thread.
  std::mutex event_mutex;
  std::deque<EventRecord> pending_events;
  std::uint64_t sequence = 0;
  bool stopping = false;
  const std::string stream_id = make_stream_id();
  std::map<connection_hdl, std::uint64_t, std::owner_less<connection_hdl>> events;
  std::unique_ptr<lib::asio::steady_timer> event_timer;
  bool stopped = false;

  bool send_event(connection_hdl h, const ra2yrproto::EventStreamMessage& msg) {
    lib::error_code ec;
    auto con = get_con_from_hdl(h, ec);
    if (ec || con->get_state() != websocketpp::session::state::open) {
      return false;
    }
    std::string payload;
    if (!msg.SerializeToString(&payload)) {
      return false;
    }
    if (con->get_buffered_amount() + payload.size() >
        max_event_buffered_bytes) {
      // No per-client backlog or replay. A reconnect starts with a new hello
      // baseline, and clients must refresh their authoritative snapshot.
      close(h, websocketpp::close::status::policy_violation,
            "event consumer too slow; resnapshot after reconnect", ec);
      return false;
    }
    send(h, payload, websocketpp::frame::opcode::binary, ec);
    return !ec;
  }

  void drain_events() {
    std::deque<EventRecord> batch;
    std::uint64_t latest;
    {
      std::lock_guard<std::mutex> lock(event_mutex);
      batch.swap(pending_events);
      latest = sequence;
    }
    for (auto it = events.begin(); it != events.end();) {
      auto& cursor = it->second;
      bool alive = true;
      auto gap = [&](std::uint64_t end) {
        if (end <= cursor) {
          return true;
        }
        ra2yrproto::EventStreamMessage msg;
        msg.set_stream_id(stream_id);
        msg.set_sequence(end);
        msg.mutable_gap()->set_dropped(end - cursor);
        cursor = end;
        return send_event(it->first, msg);
      };
      for (const auto& record : batch) {
        // A hello fences off all already-published events, even if they are
        // still queued when the subscriber connects.
        if (record.sequence <= cursor) {
          continue;
        }
        if (!gap(record.sequence - 1)) {
          alive = false;
          break;
        }
        ra2yrproto::EventStreamMessage msg;
        msg.set_stream_id(stream_id);
        msg.set_sequence(record.sequence);
        msg.mutable_event()->CopyFrom(record.event);
        if (!send_event(it->first, msg)) {
          alive = false;
          break;
        }
        cursor = record.sequence;
      }
      if (alive) {
        alive = gap(latest);
      }
      if (alive) {
        ++it;
      } else {
        it = events.erase(it);
      }
    }
  }

  void schedule_events() {
    event_timer->expires_after(std::chrono::milliseconds(10));
    event_timer->async_wait([this](const lib::error_code& ec) {
      if (ec || stopped) {
        return;
      }
      drain_events();
      schedule_events();
    });
  }
};

WebsocketServer::~WebsocketServer() {}

WSReply::WSReply() {}

struct WSReplyImpl : public WSReply {
  explicit WSReplyImpl(server::message_ptr msg) : msg(msg) {}
  const std::string& get_payload() const override { return msg->get_payload(); }
  int get_opcode() const override { return msg->get_opcode(); }
  server::message_ptr msg;
};

WebsocketServer::WebsocketServer(WebsocketServer::Options o,
                                 ra2yrcpp::asio_utils::IOService* service,
                                 Callbacks cb)
    : opts(o), service_(service), cb_(cb),
      server_(std::make_unique<server_impl>()) {
  auto& s = *server_;
  s.set_close_handshake_timeout(1000);
  s.set_message_handler([this](connection_hdl h, auto msg) {
    try {
      // Test the resource, not membership: a slow subscriber may already have
      // been removed from the fanout set while its close handshake is pending.
      if (server_->get_con_from_hdl(h)->get_resource() == "/events") {
        lib::error_code ec;
        server_->close(h, websocketpp::close::status::policy_violation,
                       "events is receive-only", ec);
        server_->events.erase(h);
        return;
      }
      if (msg->get_opcode() == websocketpp::frame::opcode::text) {
        eprintf("got text message, expecting binary");
        return;
      }
      WSReplyImpl reply(msg);
      send_response(h, &reply);
    } catch (const std::exception& e) {
      eprintf("error while handling message: {}", e.what());
    }
  });
  s.set_socket_init_handler([](auto, auto& socket) {
    socket.set_option(asio::ip::tcp::no_delay(true));
  });
  s.set_tcp_pre_init_handler([this](connection_hdl h) {
    auto con = server_->get_con_from_hdl(h);
    std::smatch match;
    auto remote = con->get_raw_socket().remote_endpoint().address().to_string();
    if (!std::regex_search(remote, match,
                           std::regex(opts.allowed_hosts_regex))) {
      iprintf("address {} doesn't match pattern \"{}\", rejecting.", remote,
              opts.allowed_hosts_regex);
      return;
    }
    iprintf("connection from {}", remote);
  });
  s.set_validate_handler([this](connection_hdl) {
    return !server_->stopped && ws_conns.size() + server_->events.size() <
                                    opts.max_connections;
  });
  s.set_close_handler([this](connection_hdl h) {
    server_->events.erase(h);
    unsigned int closed_id = 0;
    bool found = false;
    // native_handle may already be invalid at close; identify by ownership.
    for (auto it = ws_conns.begin(); it != ws_conns.end(); ++it) {
      if (!it->second.hdl.owner_before(h) &&
          !h.owner_before(it->second.hdl)) {
        closed_id = it->first;
        ws_conns.erase(it);
        found = true;
        break;
      }
    }
    if (found) {
      {
        std::lock_guard<std::mutex> lock(connection_snapshot_mutex);
        connection_timestamps.erase(closed_id);
      }
      cb_.close(closed_id);
    }
  });
  s.set_open_handler([this](connection_hdl h) {
    try {
      if (server_->get_con_from_hdl(h)->get_resource() == "/events") {
        std::uint64_t latest;
        {
          std::lock_guard<std::mutex> lock(server_->event_mutex);
          latest = server_->sequence;
        }
        ra2yrproto::EventStreamMessage hello;
        hello.set_stream_id(server_->stream_id);
        hello.set_sequence(latest);
        hello.mutable_hello()->set_protocol_version(1);
        // The IO thread enqueues hello before admitting this subscriber to
        // fanout, so a subsequent event cannot overtake it.
        if (server_->send_event(h, hello)) {
          server_->events.emplace(h, latest);
        }
        return;
      }
      add_connection(h);
      cb_.accept(server_->get_socket_id(h));
    } catch (const std::exception& e) {
      eprintf("open_handler: {}", e.what());
    }
  });
  s.set_interrupt_handler([this](connection_hdl h) {
    const auto socket_id = server_->get_socket_id(h);
    ws_conns.erase(socket_id);
    {
      std::lock_guard<std::mutex> lock(connection_snapshot_mutex);
      connection_timestamps.erase(socket_id);
    }
  });
  s.set_http_handler([this](connection_hdl h) {
    auto con = server_->get_con_from_hdl(h);
    if (con->get_resource() == "/events") {
      con->set_status(websocketpp::http::status_code::upgrade_required);
      con->set_body("/events requires a WebSocket connection");
      return;
    }
    const unsigned int id = server_->get_socket_id(h);
    if (ws_conns.find(id) != ws_conns.end()) {
      return;
    }
    add_connection(h);
    cb_.accept(id);
    auto payload = con->get_request_body();
    con->defer_http_response();
    ws_conns.at(id).executor->push(0, [this, con, id, payload](int) mutable {
      auto resp = cb_.receive(id, &payload);
      service_->post([this, con, resp, id]() {
        if (server_->stopped) {
          return;
        }
        try {
          con->set_body(resp);
          con->set_status(websocketpp::http::status_code::ok);
          con->send_http_response();
          cb_.close(id);
          con->interrupt();
        } catch (const std::exception& e) {
          eprintf("couldn't send http response: {}", e.what());
        }
      }, false);
    });
  });
  s.clear_access_channels(websocketpp::log::alevel::frame_payload |
                          websocketpp::log::alevel::frame_header);
#ifdef DEBUG_WEBSOCKETPP
  s.set_access_channels(websocketpp::log::alevel::all);
  s.set_error_channels(websocketpp::log::elevel::all);
#endif
}

bool WebsocketServer::publish_event(const ra2yrproto::GameEvent& event) {
  if (event.event().find_first_not_of(" \t\r\n\f\v") == std::string::npos ||
      event.event().size() > 64 ||
      // Reserve the epoch string, tags, length varints and uint64 sequence so
      // the complete EventStreamMessage (not just GameEvent) fits in 64 KiB.
      event.ByteSizeLong() + server_->stream_id.size() + 32 > max_event_bytes) {
    return false;
  }
  std::lock_guard<std::mutex> lock(server_->event_mutex);
  if (server_->stopping) {
    return false;
  }
  ++server_->sequence;
  if (server_->pending_events.size() >= event_queue_capacity) {
    return false;
  }
  server_->pending_events.push_back({server_->sequence, event});
  return true;
}

void WebsocketServer::shutdown() {
  {
    std::lock_guard<std::mutex> lock(server_->event_mutex);
    server_->stopping = true;
    server_->pending_events.clear();
  }
  std::vector<std::pair<unsigned int,
                        std::unique_ptr<utility::worker_util<int>>>> retired;
  auto stop = [this, &retired]() {
    if (server_->stopped) {
      return;
    }
    server_->stopped = true;
    lib::error_code ec;
    server_->event_timer->cancel(ec);
    server_->stop_listening(ec);
    for (const auto& entry : server_->events) {
      server_->close(entry.first, websocketpp::close::status::going_away,
                     "service stopped; resnapshot after reconnect", ec);
    }
    server_->events.clear();
    for (auto& entry : ws_conns) {
      auto con = server_->get_con_from_hdl(entry.second.hdl, ec);
      if (!ec && con->get_state() == websocketpp::session::state::open) {
        server_->close(entry.second.hdl,
                       websocketpp::close::status::going_away, "", ec);
      } else if (!ec) {
        con->get_raw_socket().close(ec);
      }
      // Only worker ownership leaves the IO thread, never connection state.
      // A finishing command callback may itself still need the IO thread.
      retired.emplace_back(entry.first, std::move(entry.second.executor));
    }
    ws_conns.clear();
    {
      std::lock_guard<std::mutex> lock(connection_snapshot_mutex);
      connection_timestamps.clear();
    }
  };
  auto* io = static_cast<lib::asio::io_service*>(service_->get_service());
  if (io->get_executor().running_in_this_thread()) {
    stop();
  } else {
    service_->post(stop, true);
  }
  for (const auto& entry : retired) {
    cb_.close(entry.first);
  }
  retired.clear();
}

void WebsocketServer::send_response(connection_hdl h, WSReply* msg) {
  auto op = static_cast<websocketpp::frame::opcode::value>(msg->get_opcode());
  auto id = server_->get_socket_id(h);
  auto it = ws_conns.find(id);
  if (it == ws_conns.end() || server_->stopped) {
    return;
  }
  // Never retain a map entry or caller-owned payload across threads.
  auto payload = msg->get_payload();
  it->second.executor->push(0, [this, op, id, h, payload](int) mutable {
    auto resp = cb_.receive(id, &payload);
    service_->post([this, h, resp, op]() {
      if (server_->stopped) {
        return;
      }
      lib::error_code ec;
      server_->send(h, resp, op, ec);
      if (ec) {
        eprintf("failed to send: {}", ec.message());
      }
    }, false);
  });
}

const std::string& WebsocketServer::instance_id() const {
  return server_->stream_id;
}

void WebsocketServer::start() {
  auto* io = static_cast<lib::asio::io_service*>(service_->get_service());
  auto initialize = [this, io]() {
    dprintf("init asio, port={}", opts.port);
    server_->init_asio(io);
    server_->set_reuse_addr(true);
    server_->listen(lib::asio::ip::tcp::v4(), opts.port);
    server_->start_accept();
    server_->event_timer = std::make_unique<lib::asio::steady_timer>(*io);
    server_->schedule_events();
  };
  if (io->get_executor().running_in_this_thread()) {
    initialize();
  } else {
    std::exception_ptr failure;
    service_->post([&]() {
      try {
        initialize();
      } catch (...) {
        failure = std::current_exception();
      }
    }, true);
    if (failure) {
      std::rethrow_exception(failure);
    }
  }
}

void WebsocketServer::add_connection(connection_hdl h) {
  const auto socket_id = server_->get_socket_id(h);
  const auto timestamp = util::current_time();
  ws_conns[socket_id] = {
      h, timestamp, "",
      std::make_unique<utility::worker_util<int>>(nullptr, 5)};
  std::lock_guard<std::mutex> lock(connection_snapshot_mutex);
  connection_timestamps[socket_id] =
      duration_t(timestamp.time_since_epoch()).count();
}

std::vector<std::pair<unsigned int, double>>
WebsocketServer::connection_snapshot() const {
  std::lock_guard<std::mutex> lock(connection_snapshot_mutex);
  return {connection_timestamps.begin(), connection_timestamps.end()};
}

std::unique_ptr<WebsocketServer> ra2yrcpp::websocket_server::create_server(
    WebsocketServer::Options o, ra2yrcpp::asio_utils::IOService* service,
    WebsocketServer::Callbacks cb) {
  return std::make_unique<WebsocketServer>(o, service, cb);
}
