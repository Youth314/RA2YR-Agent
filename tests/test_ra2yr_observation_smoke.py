"""Focused smoke checks for observation clipping and MCP exposure."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ra2yr_agent.engine_port import EnginePort  # noqa: E402
from ra2yr_agent.engine.observations import QueryValidationError  # noqa: E402
from ra2yr_agent.engine.ra2yrcpp.client import RA2YRCppClient, RA2YRCppError  # noqa: E402
from ra2yr_agent.mcp.server import MCPServer  # noqa: E402


class FakeReader:
    def __init__(self) -> None:
        self.state = SimpleNamespace(
            current_frame=42,
            houses=[
                SimpleNamespace(array_index=0, self=100, current_player=True),
                SimpleNamespace(array_index=1, self=200, current_player=False),
            ],
            object_types=[SimpleNamespace(pointer_self=700, name="GI")],
            objects=[
                self._unit(200, 700, 769, 513, 90),
                self._unit(100, 700, 257, 257, 100),
                self._unit(200, 700, 513, 257, 90),
                self._unit(200, 700, 769, 513, 70, object_type=6),
            ],
        )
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
            HasField=lambda name: name == "coordinates",
        )

    def read_value(self, field: str) -> SimpleNamespace:
        return SimpleNamespace(
            data=SimpleNamespace(**{field: self.state if field == "game_state" else self.map_data})
        )


class ObservationSmokeTest(unittest.TestCase):
    def test_transport_rejects_non_observation_commands(self) -> None:
        client = object.__new__(RA2YRCppClient)
        command = SimpleNamespace(
            DESCRIPTOR=SimpleNamespace(full_name="ra2yrproto.commands.UnitCommand")
        )
        with self.assertRaisesRegex(RA2YRCppError, "only GetSystemState"):
            client.execute(command)

    def test_visibility_precedes_owner_and_simple_filters(self) -> None:
        engine = EnginePort(reader=FakeReader())
        result = engine.query_units(
            owner_id=1,
            filters=[{"field": "health", "op": "eq", "value": 90}],
            fields=["owner_id", "health", "cell_x", "cell_y"],
            limit=1,
        )
        self.assertEqual(result["frame"], 42)
        self.assertEqual(result["current_player_house_id"], 0)
        self.assertEqual(result["units"], [{"owner_id": 1, "health": 90, "cell_x": 2, "cell_y": 1}])
        with self.assertRaises(QueryValidationError):
            engine.query_units(filters=[{"field": "pointer_house", "op": "eq", "value": 200}])
        with self.assertRaises(QueryValidationError):
            engine.query_units(fields=["object_index"])

    def test_mcp_tools_list_and_query_dispatch(self) -> None:
        class FakePort:
            def query_units(self, **kwargs):
                return {"units": [], "limit": kwargs.get("limit", 50)}

        server = MCPServer(engine_port=FakePort())
        initialized = server.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-06-18"},
            }
        )
        self.assertEqual(initialized["result"]["capabilities"], {"tools": {"listChanged": False}})
        tools = server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        self.assertEqual([tool["name"] for tool in tools["result"]["tools"]], ["query_units", "get_current_state"])
        called = server.handle(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "query_units", "arguments": {"limit": 5}},
            }
        )
        self.assertFalse(called["result"]["isError"])
        self.assertIn('"limit":5', called["result"]["content"][0]["text"])


if __name__ == "__main__":
    unittest.main()
