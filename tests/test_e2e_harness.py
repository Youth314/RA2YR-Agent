"""The E2E harness client against a stub server, without a game."""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HARNESS = ROOT / "scripts" / "e2e_match.py"

FAKE_SERVER = textwrap.dedent('''
    import json
    import sys
    import time

    for line in sys.stdin:
        message = json.loads(line)
        method = message.get("method")
        if method == "ping":
            print(json.dumps({"jsonrpc": "2.0", "method": "notifications/message",
                              "params": {"level": "info"}}), flush=True)
            print(json.dumps({"jsonrpc": "2.0", "id": message["id"],
                              "result": {"pong": True}}), flush=True)
            continue
        if method == "slow":
            time.sleep(0.5)
            print(json.dumps({"jsonrpc": "2.0", "id": message["id"],
                              "result": {"slow": True}}), flush=True)
            continue
        if method == "tools/call":
            name = message["params"]["name"]
            if name == "fails":
                result = {"content": [{"type": "text", "text": "boom"}],
                          "isError": True}
            else:
                result = {"content": [{"type": "text", "text": "{}"}],
                          "structuredContent": {"echo": message["params"].get("arguments")}}
        else:
            result = {"echo": message.get("params")}
        print(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}),
              flush=True)
''')


def _load_harness():
    spec = importlib.util.spec_from_file_location("ra2yr_e2e_match", HARNESS)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class StdioClientTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.harness = _load_harness()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        script = Path(self._tmp.name) / "fake_server.py"
        script.write_text(FAKE_SERVER)
        self.client = self.harness.StdioClient(
            command=[sys.executable, "-u", str(script)], timeout=5.0)

    def tearDown(self):
        self.client.close()
        self._tmp.cleanup()

    def test_request_round_trip(self):
        result = self.client.request("initialize", {"protocolVersion": "2024-11-05"})
        self.assertEqual(result, {"echo": {"protocolVersion": "2024-11-05"}})

    def test_client_identity_travels_in_meta(self):
        result = self.client.request("whoami", {}, client="seat-1")
        self.assertEqual(result["echo"]["_meta"], {"ra2yr/client": "seat-1"})

    def test_call_returns_structured_content(self):
        result = self.client.call("ok", {"unit": 3})
        self.assertEqual(result, {"echo": {"unit": 3}})

    def test_tool_error_raises(self):
        with self.assertRaises(self.harness.ToolFailure) as caught:
            self.client.call("fails")
        self.assertIn("boom", str(caught.exception))

    def test_notification_does_not_answer_request(self):
        self.assertEqual(self.client.request("ping", {}), {"pong": True})

    def test_timeout_raises(self):
        with self.assertRaises(self.harness.HarnessError) as caught:
            self.client.request("slow", {}, timeout=0.2)
        self.assertIn("timed out", str(caught.exception))


class ParseArgsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.harness = _load_harness()

    def test_dry_run_defaults(self):
        args = self.harness.parse_args(["--dry-run"])
        self.assertTrue(args.dry_run)
        self.assertEqual(args.seat, 0)
        self.assertEqual(args.scenario, self.harness.DEFAULT_SCENARIO)

    def test_scenario_override(self):
        args = self.harness.parse_args(["--scenario", "custom.py", "--seat", "1"])
        self.assertEqual(args.scenario, Path("custom.py"))
        self.assertEqual(args.seat, 1)


if __name__ == "__main__":
    unittest.main()
