"""Focused smoke checks for observation clipping and MCP exposure."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ra2yr_agent import observability as obs  # noqa: E402
from ra2yr_agent.engine_port import EnginePort  # noqa: E402
from ra2yr_agent.engine.observations import QueryValidationError  # noqa: E402
from ra2yr_agent.engine.ra2yrcpp.client import RA2YRCppClient, RA2YRCppError  # noqa: E402
from ra2yr_agent.mcp.server import MCPServer  # noqa: E402


class FakeReader:
    def __init__(self) -> None:
        self.state = SimpleNamespace(
            stage=2,
            current_frame=42,
            houses=[
                SimpleNamespace(array_index=0, self=100, current_player=True),
                SimpleNamespace(array_index=1, self=200, current_player=False),
            ],
            object_types=[SimpleNamespace(pointer_self=700, name="GI", strength=125)],
            objects=[
                self._unit(200, 700, 769, 513, 90),
                self._unit(100, 700, 257, 257, 100),
                self._unit(200, 700, 513, 257, 90),
                self._unit(200, 700, 769, 513, 70, object_type=6),
            ],
        )
        for player in self.state.houses:
            player.name = "Player"
            player.faction = "Americans"
            player.money = 5000
            player.power_output = 300
            player.power_drain = 100
            player.defeated = False
        for index, obj in enumerate(self.state.objects):
            obj.pointer_self = 900 + index
        cells = [SimpleNamespace(shrouded=False) for _ in range(16)]
        cells[11].shrouded = True
        self.map_data = SimpleNamespace(width=4, height=4, cells=cells)

    @staticmethod
    def _unit(owner: int, type_class: int, x: int, y: int, health: int, *, object_type: int = 15):
        return SimpleNamespace(
            object_type=object_type,
            on_map=True,
            in_limbo=False,
            pointer_house=owner,
            pointer_technotypeclass=type_class,
            coordinates=SimpleNamespace(x=x, y=y, z=0),
            health=health,
            current_mission=2,
            veterancy=-1,
            occupants=-1,
            max_occupants=-1,
            being_repaired=False,
            is_primary_factory=False,
            passengers=0,
            max_passengers=0,
            in_transport=False,
            HasField=lambda name: name == "coordinates",
        )

    def read_value(self, field: str) -> SimpleNamespace:
        return SimpleNamespace(
            data=SimpleNamespace(**{field: self.state if field == "game_state" else self.map_data})
        )


ROOT = Path(__file__).resolve().parents[1]


def _seed_actions(home):
    target = Path(home) / "learning" / "actions"
    target.mkdir(parents=True, exist_ok=True)
    shutil.copytree(ROOT / "src/ra2yr_agent/actions/default", target / "default")


class ObservationSmokeTest(unittest.TestCase):
    def setUp(self) -> None:
        # Tool discovery must describe the built-in catalog, not whatever the
        # host happens to have installed in its learning workspace.
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        _seed_actions(home.name)
        environment = patch.dict(os.environ, {"RA2YR_AGENT_HOME": home.name})
        environment.start()
        self.addCleanup(environment.stop)
        # Serving a call opens a trace writer under this home; close it before
        # the directory is removed or the writer thread can recreate files
        # while rmtree runs.
        self.addCleanup(obs.close_logs)

    def test_stdio_entrypoint_discovers_tools_without_game_from_another_cwd(self) -> None:
        def exchange(messages):
            # Discovery succeeds even if initialized cannot start the event receiver.
            env = dict(os.environ, PYTHONPATH="", RA2YR_HOST="invalid-game-host",
                       RA2YR_PORT="not-a-port", PYTHONIOENCODING="utf-8")
            with tempfile.TemporaryDirectory() as cwd:
                process = subprocess.run(
                    [sys.executable, str(ROOT / "scripts/run_mcp.py")],
                    input="".join(json.dumps(message) + "\n" for message in messages),
                    text=True, encoding="utf-8", capture_output=True, cwd=cwd, env=env,
                    timeout=10, check=True,
                )
            if any(message.get("method") == "notifications/initialized" for message in messages):
                # No seat is registered here, so no event stream is started at all;
                # what matters is that the entry point stays silent and healthy.
                self.assertNotIn("Traceback", process.stderr)
            else:
                self.assertEqual(process.stderr, "")
            return [json.loads(line) for line in process.stdout.splitlines()]

        # DSH's automatic negotiation probes in a disposable stdio process.
        probe = exchange([{"jsonrpc": "2.0", "id": 1, "method": "server/discover"}])
        self.assertEqual(probe[0]["error"]["code"], -32601)
        responses = exchange([
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                "protocolVersion": "2025-11-25", "capabilities": {},
                "clientInfo": {"name": "stdio-smoke", "version": "1"},
            }},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "ping"},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {
                "name": "query_units", "arguments": {"fields": ["pointer_self"]},
            }},
        ])
        self.assertEqual([response["id"] for response in responses], [1, 2, 3, 4])
        self.assertEqual(responses[0]["result"]["protocolVersion"], "2025-11-25")
        self.assertEqual(responses[0]["result"]["capabilities"],
                         {"tools": {"listChanged": True}, "logging": {}})
        self.assertEqual([tool["name"] for tool in responses[1]["result"]["tools"]],
                         ["list_buildable", "produce", "place_query", "place_building", "control_production",
                          "list_actions", "stop_action", "get_game_info", "get_player_state", "query_units", "query_buildings",
                          "get_map_cells", "get_production_state",
                          "order_units_to_cell", "order_units_to_target", "order_units",
                          "sell_buildings", "redeploy_building", "set_building_repair",
                          "set_primary_factory", "set_rally_point", "unload_building",
                          "launch_superweapon", "launch_chronosphere",
                          "set_group", "query_groups", "clear_group",
                          "place_beacon", "remove_beacon", "set_beacon_text",
                          "remove_all_beacons",
                          "register_match", "get_seat_keys", "list_matches", "start_match",
                          "stop_match", "reload_actions", "sync_actions", "connect_seat",
                          "game_python"])
        self.assertEqual(responses[2]["result"], {})
        self.assertTrue(responses[3]["result"]["isError"])
        self.assertIn("unsupported", responses[3]["result"]["content"][0]["text"])

    def test_transport_rejects_non_observation_commands(self) -> None:
        client = object.__new__(RA2YRCppClient)
        command = SimpleNamespace(
            DESCRIPTOR=SimpleNamespace(full_name="ra2yrproto.commands.UnitCommand")
        )
        with self.assertRaisesRegex(RA2YRCppError, "only GetSystemState"):
            client.execute(command)

    def test_visibility_precedes_owner_and_type_selection(self) -> None:
        engine = EnginePort(reader=FakeReader())
        result = engine.query_units(
            owner=1, type_name="GI", fields=["owner_house_id", "health", "position"],
        )
        self.assertEqual(result["frame"], 42)
        self.assertEqual(result["current_player_house_id"], 0)
        self.assertEqual(result["returned"], 1)
        row = result["units"][0]
        self.assertEqual(set(row), {"id", "visible", "observed_frame", "owner_house_id", "health", "position"})
        self.assertEqual(row["owner_house_id"], 1)
        self.assertEqual(row["health"]["current"], 90)
        self.assertEqual(row["position"]["cell_x"], 2)
        self.assertEqual(row["position"]["cell_y"], 1)
        self.assertTrue(row["visible"])
        self.assertEqual(row["observed_frame"], 42)
        self.assertEqual(engine.query_units(owner="self")["returned"], 1)
        self.assertEqual(engine.query_units(visible=False)["returned"], 0)
        with self.assertRaises(QueryValidationError):
            engine.query_units(fields=["pointer_house"])
        with self.assertRaises(QueryValidationError):
            engine.query_units(fields=["object_index"])

    def test_mcp_tools_list_and_query_dispatch(self) -> None:
        class FakePort:
            def __init__(self):
                self.calls = []

            def refresh_state(self, *, force=False):
                self.calls.append(("refresh_state", force))
                return {}

            def get_game_info(self):
                self.calls.append("get_game_info")
                return {"players": []}

            def get_player_state(self):
                self.calls.append("get_player_state")
                return {"player": None}

            def query_buildings(self, **kwargs):
                self.calls.append(("query_buildings", kwargs))
                return {"frame": 42, "current_player_house_id": 0, "buildings": [], "returned": 0}

            def query_units(self, **kwargs):
                self.calls.append(kwargs)
                return {"frame": 42, "current_player_house_id": 0, "units": [], "returned": 0}

            def set_notice_sink(self, sink):
                self.notice_sink = sink

            def subscribe_events(self, handler):
                self.handler = handler
                return lambda: None

        port = FakePort()
        server = MCPServer(engine_port=port)
        initialized = server.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-06-18"},
            }
        )
        self.assertEqual(initialized["result"]["capabilities"],
                         {"tools": {"listChanged": True}, "logging": {}})
        tools = server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        self.assertEqual([tool["name"] for tool in tools["result"]["tools"]],
                         ["list_buildable", "produce", "place_query", "place_building", "control_production",
                          "list_actions", "stop_action", "get_game_info", "get_player_state", "query_units", "query_buildings",
                          "get_map_cells", "get_production_state",
                          "order_units_to_cell", "order_units_to_target", "order_units",
                          "sell_buildings", "redeploy_building", "set_building_repair",
                          "set_primary_factory", "set_rally_point", "unload_building",
                          "launch_superweapon", "launch_chronosphere",
                          "set_group", "query_groups", "clear_group",
                          "place_beacon", "remove_beacon", "set_beacon_text",
                          "remove_all_beacons",
                          "register_match", "get_seat_keys", "list_matches", "start_match",
                          "stop_match", "reload_actions", "sync_actions", "connect_seat",
                          "game_python"])
        query_tool = next(tool for tool in tools["result"]["tools"]
                          if tool["name"] == "query_units")
        self.assertEqual(set(query_tool["inputSchema"]["properties"]),
                         {"id", "type_name", "owner", "visible", "fields"})
        self.assertFalse(query_tool["inputSchema"]["additionalProperties"])
        called = server.handle(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "query_units", "arguments": {"owner": "self", "fields": []}},
            }
        )
        self.assertFalse(called["result"]["isError"])
        self.assertEqual(json.loads(called["result"]["content"][0]["text"]),
                         {"frame": 42, "current_player_house_id": 0, "units": [], "returned": 0})
        self.assertEqual(port.calls, [{"owner": "self", "fields": []}])

        for name, arguments, expected in (
            ("get_game_info", {}, "get_game_info"),
            ("get_player_state", {}, "get_player_state"),
            ("query_buildings", {"owner": 1}, ("query_buildings", {"owner": 1})),
        ):
            before = len(port.calls)
            response = server.handle({
                "jsonrpc": "2.0", "id": 4, "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            })
            self.assertFalse(response["result"]["isError"])
            self.assertEqual(port.calls[before:], [expected])


if __name__ == "__main__":
    unittest.main()
