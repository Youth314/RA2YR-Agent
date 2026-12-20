"""Per-binding event timeline files and their MCP lifecycle."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from ra2yr_agent.mcp.event_timeline import EventTimelineManager, EVENTS_DIRECTORY
from ra2yr_agent.mcp.matches import MatchRegistry
from ra2yr_agent.mcp.server import MCPServer
from test_mcp_server import _write_seat


def _seat(index=0, name="a", seat_id="seat-a"):
    return SimpleNamespace(index=index, name=name,
                           manager=SimpleNamespace(seat_id=seat_id))


def _events(path: Path) -> list[dict]:
    return [json.loads(line) for line in
            path.read_text(encoding="utf-8").splitlines() if line]


def _capture_files(workspace: Path) -> list[Path]:
    return sorted((workspace / EVENTS_DIRECTORY).glob("*.jsonl"))


class TimelineManagerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.workspace = Path(self.temp.name) / "workspace"
        self.workspace.mkdir()
        self.manager = EventTimelineManager()
        self.addCleanup(self.manager.close)

    def _capture(self, *, seat=None, client="s1", match_id="match-1"):
        seat = seat or _seat()
        capture_id = self.manager.start_capture(
            workspace=self.workspace, seat=seat, client=client, match_id=match_id)
        self.assertIsNotNone(capture_id)
        path = self.workspace / EVENTS_DIRECTORY / f"{capture_id}.jsonl"
        return seat, path

    def test_capture_records_raw_events_with_header_and_footer(self):
        seat, path = self._capture()
        events = [
            {"event": "unit_ready", "frame": 5,
             "data": {"type_name": "GAPOWR", "line": "structures"},
             "interrupt": False},
            {"event": "unit_lost", "frame": 9,
             "data": {"type_name": "E1", "note": "x" * 5000},
             "interrupt": False},
        ]
        for event in events:
            self.assertTrue(self.manager.record(seat, event))
        self.manager.end_client("s1", "test_end")
        self.assertTrue(self.manager.flush(2))

        rows = _events(path)
        self.assertEqual(rows[0]["kind"], "capture")
        self.assertEqual(rows[0]["schema_version"], 1)
        self.assertEqual(rows[0]["capture_id"], path.stem)
        self.assertEqual(rows[0]["seat_index"], 0)
        self.assertEqual(rows[0]["seat_id"], "seat-a")
        self.assertEqual(rows[0]["session_id"], "s1")
        self.assertEqual(rows[0]["host_match_id"], "match-1")
        recorded = [row for row in rows if row["kind"] == "event"]
        self.assertEqual([row["seq"] for row in recorded], [1, 2])
        self.assertEqual([row["payload"] for row in recorded], events)
        self.assertTrue(all(row["wall_time"] for row in recorded))
        footer = rows[-1]
        self.assertEqual(footer["kind"], "capture_end")
        self.assertEqual(footer["seq"], 3)
        self.assertEqual(footer["reason"], "test_end")
        self.assertTrue(footer["complete"])
        self.assertEqual(footer["events"], 2)
        self.assertEqual(footer["dropped"], 0)
        self.assertFalse(footer["truncated"])

    def test_a_new_binding_starts_a_new_capture(self):
        seat, first_path = self._capture()
        self.manager.record(seat, {"event": "match_loading", "frame": 0,
                                   "data": {"match_id": 1}, "interrupt": False})
        second_id = self.manager.start_capture(
            workspace=self.workspace, seat=seat, client="s1",
            match_id="match-1")
        self.assertIsNotNone(second_id)
        self.assertNotEqual(first_path.stem, second_id)
        self.manager.record(seat, {"event": "match_started", "frame": 1,
                                   "data": {"match_id": 1}, "interrupt": False})
        self.manager.end_client("s1", "test_end")
        self.assertTrue(self.manager.flush(2))

        first = _events(first_path)
        second = _events(self.workspace / EVENTS_DIRECTORY /
                         f"{second_id}.jsonl")
        self.assertEqual(first[-1]["reason"], "rebound")
        self.assertTrue(first[-1]["complete"])
        self.assertEqual([row["payload"]["event"] for row in
                          (item for item in second if item["kind"] == "event")],
                         ["match_started"])

    def test_ended_captures_are_attached_to_their_match(self):
        seat_a, path_a = self._capture(seat=_seat(0, "a"),
                                       client="s1", match_id="match-a")
        seat_b, path_b = self._capture(seat=_seat(1, "b"),
                                       client="s2", match_id="match-b")
        self.manager.record(seat_a, {"event": "unit_ready", "frame": 1,
                                     "data": {}, "interrupt": False})
        self.manager.record(seat_b, {"event": "unit_ready", "frame": 1,
                                     "data": {}, "interrupt": False})
        self.assertEqual(self.manager.end_match("match-a", "retired"), 1)
        self.assertTrue(self.manager.flush(2))
        self.assertEqual(_events(path_a)[-1]["reason"], "retired")
        self.assertNotIn("capture_end",
                         [row["kind"] for row in _events(path_b)])
        self.manager.close()
        self.assertTrue(self.manager.flush(2))
        self.assertEqual(_events(path_b)[-1]["kind"], "capture_end")

    def test_the_file_cap_marks_the_capture_truncated(self):
        manager = EventTimelineManager(max_bytes=400)
        self.addCleanup(manager.close)
        seat = _seat()
        capture_id = manager.start_capture(
            workspace=self.workspace, seat=seat, client="s1", match_id="m")
        self.assertIsNotNone(capture_id)
        path = self.workspace / EVENTS_DIRECTORY / f"{capture_id}.jsonl"
        self.assertTrue(manager.record(seat, {
            "event": "unit_lost", "frame": 1,
            "data": {"note": "x" * 2000}, "interrupt": False}))
        self.assertTrue(manager.flush(2))
        self.assertFalse(manager.record(seat, {
            "event": "unit_lost", "frame": 2, "data": {}, "interrupt": False}))
        manager.end_client("s1", "test_end")
        self.assertTrue(manager.flush(2))

        rows = _events(path)
        self.assertIn("timeline_truncated",
                      [row.get("control") for row in rows if row["kind"] == "control"])
        footer = rows[-1]
        self.assertEqual(footer["kind"], "capture_end")
        self.assertFalse(footer["complete"])
        self.assertTrue(footer["truncated"])
        self.assertGreaterEqual(footer["dropped"], 1)
        self.assertEqual(footer["events"], 0)

    def test_a_non_directory_events_path_disables_only_the_timeline(self):
        broken = Path(self.temp.name) / "broken"
        broken.mkdir()
        (broken / EVENTS_DIRECTORY).write_text("not a directory", encoding="utf-8")
        manager = EventTimelineManager()
        self.addCleanup(manager.close)
        self.assertIsNone(manager.start_capture(
            workspace=broken, seat=_seat(), client="s1", match_id="m"))
        self.assertIsNone(manager.start_capture(
            workspace=None, seat=_seat(), client="s1", match_id="m"))

    def test_recording_after_the_capture_closed_is_ignored(self):
        seat, path = self._capture()
        self.manager.end_client("s1", "test_end")
        self.assertFalse(self.manager.record(
            seat, {"event": "late", "frame": 1, "data": {}, "interrupt": False}))
        self.assertTrue(self.manager.flush(2))
        self.assertEqual([row["kind"] for row in _events(path)],
                         ["capture", "capture_end"])

    def test_the_timeline_document_is_registered_for_game_python(self):
        from ra2yr_agent.mcp.game_python import DOCS

        title, path = DOCS["event-timeline"]
        self.assertEqual(title, "事件时间线")
        self.assertIn("events/<capture_id>.jsonl", path.read_text(encoding="utf-8"))


class _Manager:
    def __init__(self, target: Path):
        self.target = target
        self.state = "running"
        self.seat_id = "seat-a"
        self.match_id = None
        self.seat_index = 0

    def status(self):
        if self.state == "running":
            game = {"game_id": "fake", "engine_ready": True}
        else:
            game = None
        return {"state": self.state, "game": game,
                "directory": str(self.target), "port": 14521}

    def start(self):
        self.state = "running"
        return {"state": "running"}

    def stop(self, game_id, force=False):
        self.state = "stopped"
        return {"state": "stopped"}


class _Engine:
    def __init__(self, seat):
        self.seat = seat
        self.handlers = []
        self.started = 0
        self.closed = False
        self.sink = None

    def set_notice_sink(self, sink):
        self.sink = sink

    def subscribe_events(self, handler):
        self.handlers.append(handler)

        def unsubscribe():
            try:
                self.handlers.remove(handler)
            except ValueError:
                pass

        return unsubscribe

    def start_events(self):
        self.started += 1

    def get_player_state(self):
        return {"player": {"house_id": 0, "country": "America"}}

    def emit(self, event):
        for handler in list(self.handlers):
            handler(deepcopy(event))

    def close(self):
        self.closed = True


class TimelineServerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        _write_seat(self.root / "a", index=0, name="a", names=("a",),
                    port=14521, udp=1234)
        self.engines = []
        self.managers = []

        def manager(target):
            made = _Manager(target)
            self.managers.append(made)
            return made

        def engine(seat):
            made = _Engine(seat)
            self.engines.append(made)
            return made

        self.registry = MatchRegistry(manager_factory=manager,
                                      engine_factory=engine)
        self.match = self.registry.create([self.root / "a"])
        self.server = MCPServer(registry=self.registry)
        self.addCleanup(self.server.close)

    def _workspace(self, name):
        workspace = self.root / name
        workspace.mkdir()
        return workspace

    def _call(self, name, arguments, client=None, workspace=None):
        params = {"name": name, "arguments": arguments}
        meta = {}
        if client is not None:
            meta["ra2yr/client"] = client
        if workspace is not None:
            meta["ra2yr/workspace"] = str(workspace)
        if meta:
            params["_meta"] = meta
        return self.server.handle({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params,
        })["result"]

    def test_connect_captures_events_before_any_game_tool_call(self):
        workspace = self._workspace("workspace")
        self.assertFalse(self._call(
            "connect_seat", {"key": self.match.keys[0]}, "s1", workspace
        ).get("isError"))
        self.assertEqual(len(self.engines[0].handlers), 1)
        self.engines[0].emit({"event": "unit_ready", "frame": 5,
                              "data": {"type_name": "GAPOWR"},
                              "interrupt": False})
        self.engines[0].emit({"event": "event_stream_gap", "frame": 0,
                              "data": {"dropped": 2}, "interrupt": False})
        self.assertTrue(self.server._timelines.flush(2))
        self.assertEqual(self.server._events.poll("s1")["events"], [])
        files = _capture_files(workspace)
        self.assertEqual(len(files), 1)
        rows = _events(files[0])
        self.assertEqual(rows[0]["kind"], "capture")
        self.assertEqual([row["payload"]["event"] for row in rows
                          if row["kind"] == "event"],
                         ["unit_ready", "event_stream_gap"])

    def test_reconnect_replaces_the_capture_in_the_new_workspace(self):
        first_workspace = self._workspace("first")
        second_workspace = self._workspace("second")
        self._call("connect_seat", {"key": self.match.keys[0]}, "s1",
                   first_workspace)
        self.engines[0].emit({"event": "match_started", "frame": 1,
                              "data": {}, "interrupt": False})
        self.assertTrue(self.server._timelines.flush(2))
        self._call("connect_seat", {"key": self.match.keys[0]}, "s1",
                   second_workspace)
        self.engines[0].emit({"event": "unit_ready", "frame": 2,
                              "data": {}, "interrupt": False})
        self.assertTrue(self.server._timelines.flush(2))

        old_file = _capture_files(first_workspace)[0]
        new_file = _capture_files(second_workspace)[0]
        self.assertNotEqual(old_file.stem, new_file.stem)
        self.assertEqual(_events(old_file)[-1]["kind"], "capture_end")
        self.assertEqual(_events(old_file)[-1]["reason"], "rebound")
        self.assertEqual([row["payload"]["event"] for row in _events(new_file)
                          if row["kind"] == "event"], ["unit_ready"])

    def test_takeover_ends_the_previous_holder_capture(self):
        first_workspace = self._workspace("first")
        second_workspace = self._workspace("second")
        self._call("connect_seat", {"key": self.match.keys[0]}, "s1",
                   first_workspace)
        self.engines[0].emit({"event": "unit_ready", "frame": 1,
                              "data": {}, "interrupt": False})
        self.assertTrue(self.server._timelines.flush(2))
        self._call("connect_seat", {"key": self.match.keys[0]}, "s2",
                   second_workspace)
        self.engines[0].emit({"event": "match_started", "frame": 2,
                              "data": {}, "interrupt": False})
        self.assertTrue(self.server._timelines.flush(2))

        old_file = _capture_files(first_workspace)[0]
        new_file = _capture_files(second_workspace)[0]
        old_footer = _events(old_file)[-1]
        self.assertEqual(old_footer["reason"], "seat_taken_over")
        self.assertTrue(old_footer["complete"])
        self.assertNotIn("capture_end",
                         [row["kind"] for row in _events(new_file)])
        self.assertEqual([row["payload"]["event"] for row in _events(new_file)
                          if row["kind"] == "event"], ["match_started"])

    def test_match_end_retirement_ends_the_capture(self):
        workspace = self._workspace("workspace")
        self._call("connect_seat", {"key": self.match.keys[0]}, "s1", workspace)
        self.managers[0].state = "stopped"
        self.server._notify_seat(self.match.seats[0], {
            "notice": "match_ended", "urgent": True, "data": {"result": "won"}})
        self.assertTrue(self.server._timelines.flush(2))
        self.assertEqual(self.registry.matches(), [])
        footer = _events(_capture_files(workspace)[0])[-1]
        self.assertEqual(footer["kind"], "capture_end")
        self.assertEqual(footer["reason"], "match_ended")
        self.assertTrue(footer["complete"])

    def test_stop_match_retirement_ends_the_capture(self):
        workspace = self._workspace("workspace")
        self._call("connect_seat", {"key": self.match.keys[0]}, "s1", workspace)
        result = self._call("stop_match", {"match": self.match.id}, "host")
        self.assertFalse(result.get("isError"), result)
        self.assertTrue(self.server._timelines.flush(2))
        footer = _events(_capture_files(workspace)[0])[-1]
        self.assertEqual(footer["kind"], "capture_end")
        self.assertEqual(footer["reason"], "match_stopped")

    def test_server_close_ends_an_active_capture(self):
        workspace = self._workspace("workspace")
        self._call("connect_seat", {"key": self.match.keys[0]}, "s1", workspace)
        self.engines[0].emit({"event": "unit_ready", "frame": 1,
                              "data": {}, "interrupt": False})
        self.server.close()
        footer = _events(_capture_files(workspace)[0])[-1]
        self.assertEqual(footer["kind"], "capture_end")
        self.assertEqual(footer["reason"], "server_closed")


if __name__ == "__main__":
    unittest.main()
