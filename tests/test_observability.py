"""Bounded logging never changes game-command semantics or leaks payloads."""
import io
import json
import os
from pathlib import Path
import sys
import shutil
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from ra2yr_agent import observability as obs
from ra2yr_agent.paths import AgentHome, StorageError


ROOT = Path(__file__).resolve().parents[1]


def _seed_actions(home):
    target = Path(home) / "learning" / "actions"
    target.mkdir(parents=True, exist_ok=True)
    shutil.copytree(ROOT / "src/ra2yr_agent/actions/default", target / "default")


class LoggingTests(unittest.TestCase):
    def tearDown(self):
        obs.close_logs()

    def test_no_home_disables_file_output(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(obs.get_log())
            obs.record("command.begin", command="UnitOrder")

    def test_event_schema_trace_context_and_payload_redaction(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = obs.EventLog(AgentHome(Path(tmp)), run_id="run", seat="p1", instance="proc")
            with obs.trace_context("trace-1"):
                log.emit("command.begin", command="UnitOrder", frame=12,
                         arguments={"key": "secret"}, result="ok", error_code="secret with spaces")
            log.flush()
            log.close()
            text = log.writer.path.read_text()
            row = json.loads(text)
            self.assertEqual(row["trace_id"], "trace-1")
            self.assertEqual(row["schema_version"], 1)
            self.assertEqual(row["frame"], 12)
            self.assertNotIn("secret", text)
            self.assertNotIn("arguments", row)
            self.assertIn("mono_ns", row)

    def test_rotation_only_replaces_owned_stream_fragments(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = AgentHome(Path(tmp))
            limits = obs.LogLimits(max_bytes=50, files=3, total_bytes=1000)
            writer = obs.JsonlWriter(home, "run", "p1", "proc", "python", limits)
            historical = home.directory("logs", create=True) / "history.jsonl"
            historical.write_bytes(b"old evidence")
            for _ in range(7):
                writer.write(b"x" * 40 + b"\n")
            self.assertEqual(len(list(writer.path.parent.glob("python.jsonl*"))), 3)
            self.assertEqual(historical.read_bytes(), b"old evidence")
            self.assertFalse((writer.root / ".quota-lock").exists())

    def test_quota_accounting_stays_consistent_across_rotation(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = AgentHome(Path(tmp))
            limits = obs.LogLimits(max_bytes=100, files=3, total_bytes=100000)
            writer = obs.JsonlWriter(home, "run", "p1", "proc", "python", limits)
            for _ in range(20):
                writer.write(b"y" * 40 + b"\n")
            on_disk = sum(p.stat().st_size for p in writer.path.parent.glob("python.jsonl*"))
            self.assertEqual(writer._cached_total, on_disk)
            # A second stream starts from a scan, so it sees the first stream's bytes.
            other = obs.JsonlWriter(home, "run", "p2", "proc", "python", limits)
            other.write(b"z" * 40 + b"\n")
            self.assertGreater(other._cached_total, on_disk)

    def test_soft_quota_stops_new_bytes_without_deleting_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = AgentHome(Path(tmp))
            writer = obs.JsonlWriter(home, "run", "p1", "proc", "python",
                                     obs.LogLimits(max_bytes=30, total_bytes=30))
            writer.write(b"x" * 20)
            with self.assertRaisesRegex(OSError, "quota"):
                writer.write(b"x" * 20)
            self.assertEqual(writer.path.read_bytes(), b"x" * 20)

    def test_symlink_and_dot_identity_cannot_redirect_logs(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            home = AgentHome(base / "home")
            outside = base / "outside"
            outside.mkdir()
            root = home.directory("logs", create=True)
            (root / "run").symlink_to(outside, target_is_directory=True)
            writer = obs.JsonlWriter(home, "run", "p1", "proc", "python", obs.LogLimits())
            with self.assertRaises(StorageError):
                writer.write(b"{}\n")
            self.assertEqual(list(outside.iterdir()), [])
            for bad in ("..", ".", "x/y", "x:y"):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    obs.JsonlWriter(home, bad, "p1", "proc", "python", obs.LogLimits())

    def test_write_failure_is_counted_without_exposing_error_body(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(obs.JsonlWriter, "write", side_effect=PermissionError("secret")), \
                 patch("sys.stderr", new_callable=io.StringIO) as stderr:
                log = obs.EventLog(AgentHome(Path(tmp)))
                log.emit("command.begin")
                with self.assertRaises(StorageError):
                    log.flush()
                log.close()
                self.assertEqual(log.status()["write_errors"], 1)
                self.assertNotIn("secret", stderr.getvalue())

    def test_full_queue_drops_new_event_without_waiting(self):
        entered, release = Event(), Event()
        def blocked(_writer, _line):
            entered.set()
            release.wait(2)
        with tempfile.TemporaryDirectory() as tmp, patch.object(obs.JsonlWriter, "write", blocked):
            log = obs.EventLog(AgentHome(Path(tmp)), limits=obs.LogLimits(queue_size=1))
            try:
                log.emit("one")
                self.assertTrue(entered.wait(1))
                log.emit("two")
                log.emit("three")
                self.assertEqual(log.status()["dropped"], 1)
            finally:
                release.set()
                log.close()

    def test_mcp_metadata_trace_flows_without_recording_arguments(self):
        from ra2yr_agent.mcp.server import MCPServer
        class Port:
            def get_game_info(self):
                return {"frame": 23}
            def set_notice_sink(self, sink):
                pass
            def subscribe_events(self, handler):
                return lambda: None
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
                "RA2YR_AGENT_HOME": tmp, "RA2YR_DIAGNOSTIC_LOG": "1"}):
            _seed_actions(tmp)
            server = MCPServer(engine_port=Port())
            reply = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                   "params": {"name": "get_game_info", "arguments": {},
                                              "_meta": {"ra2yr_trace_id": "host-trace", "secret": "private"}}})
            self.assertFalse(reply["result"]["isError"])
            log = next(iter(obs._LOGS.values()))
            log.flush()
            text = log.writer.path.read_text()
            self.assertNotIn("private", text)
            self.assertTrue(all(row["trace_id"] == "host-trace" for row in map(json.loads, text.splitlines())))
            obs.close_logs()

    def test_read_only_tool_calls_are_recorded_by_default(self):
        from ra2yr_agent.mcp.server import MCPServer
        class Port:
            def get_game_info(self):
                return {"frame": 29}
            def set_notice_sink(self, sink):
                pass
            def subscribe_events(self, handler):
                return lambda: None
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
                "RA2YR_AGENT_HOME": tmp, "RA2YR_DIAGNOSTIC_LOG": "0"}):
            _seed_actions(tmp)
            server = MCPServer(engine_port=Port())
            reply = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                   "params": {"name": "get_game_info", "arguments": {}}})
            self.assertFalse(reply["result"]["isError"])
            log = next(iter(obs._LOGS.values()))
            log.flush()
            rows = [json.loads(line) for line in log.writer.path.read_text().splitlines()]
            obs.close_logs()
        phases = [(row["phase"], row["command"]) for row in rows]
        self.assertIn(("rpc.begin", "get_game_info"), phases)
        self.assertIn(("rpc.end", "get_game_info"), phases)
        self.assertTrue(any(row.get("read_only") is True for row in rows
                            if row["phase"] == "rpc.begin"))

    def test_slow_scan_skips_global_quota_instead_of_stalling(self):
        with tempfile.TemporaryDirectory() as tmp:
            writer = obs.JsonlWriter(AgentHome(Path(tmp)), "run", "p1", "proc",
                                     "python", obs.LogLimits(max_bytes=1024, total_bytes=1024))
            with patch.object(obs.time, "monotonic", side_effect=[0.0, 5.0, 5.0, 5.0]):
                with patch.object(obs.Path, "is_symlink", return_value=False):
                    writer.write(b"{}\n")
            self.assertIsNone(writer._cached_total)

    def test_logger_factory_failure_never_escapes_record(self):
        with patch.object(obs, "get_log", side_effect=RuntimeError("secret")):
            obs.record("command.begin")


from test_async_client import PROTO, requires_proto, FakeConnection, ack, poll
from ra2yr_agent.engine.ra2yrcpp.async_client import RA2YRCppAsyncClient
from ra2yr_agent.engine.ra2yrcpp.client import RA2YRCppError


@requires_proto
class CommandTraceTests(unittest.TestCase):
    def setUp(self):
        # Writers opened by earlier tests stay in the module-level cache; this
        # class asserts on the complete set, so start from an empty one.
        obs.close_logs()

    def tearDown(self):
        obs.close_logs()

    def test_ack_is_correlated_without_payload_and_submit_is_once(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"RA2YR_AGENT_HOME": tmp}):
            request = PROTO.commands_game.UnitOrder(submitted=True)
            connection = FakeConnection([ack(), poll([(7, request)])])
            client = RA2YRCppAsyncClient(port=1, connection=connection)
            with obs.trace_context("trace-bridge"):
                client.execute(request)
            logs = list(obs._LOGS.values())
            self.assertEqual(len(logs), 1)
            logs[0].flush()
            events = [json.loads(line) for line in logs[0].writer.path.read_text().splitlines()]
            self.assertTrue(all(row["trace_id"] == "trace-bridge" for row in events))
            queued = next(row for row in events if row["phase"] == "command.ack")
            self.assertEqual((queued["command_id"], queued["queue_id"]), (7, 3))
            self.assertEqual(len(connection.sent), 2)

    def test_lost_ack_is_unknown_and_never_resent_even_if_logging_fails(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"RA2YR_AGENT_HOME": tmp}), \
             patch.object(obs.JsonlWriter, "write", side_effect=PermissionError("secret")), \
             patch("sys.stderr", new_callable=io.StringIO):
            connection = FakeConnection([])
            client = RA2YRCppAsyncClient(port=1, connection=connection)
            with patch.object(connection, "recv", side_effect=ConnectionResetError("lost")):
                with self.assertRaisesRegex(RA2YRCppError, "unknown"):
                    client.execute(PROTO.commands_game.UnitOrder())
            self.assertEqual(len(connection.sent), 1)
            self.assertTrue(client.retired)
            obs.close_logs()


if __name__ == "__main__":
    unittest.main()
