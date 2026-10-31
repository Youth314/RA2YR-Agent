"""Offline parsers for SYNC dumps and DSH game-command timelines."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ra2yr_agent.desync_diagnostics import (  # noqa: E402
    compare_sync_dumps,
    extract_session_timeline,
    parse_sync_dump,
)
from ra2yr_agent.engine.ra2yrcpp.client import (  # noqa: E402
    _frame_in_response,
    connection_failure_kind,
)
from urllib.error import URLError  # noqa: E402


def sync_dump(*, p1: bool) -> bytes:
    remote_crc = b"a7c6f1d4" if p1 else b"b7e8e3da"
    offending_crc = b"b7e8e3da" if p1 else b"a7c6f1d4"
    anim = b"GAWEAP_B" if p1 else b"GAWEAP_BD"
    return b"".join((
        b"Frames: 32400\r\r\n",
        b"My Frame: 32400\r\n",
        b"Average FPS: 43\r\n",
        b"Max MaxAhead: 16\r\n",
        b"CRC[128]=", remote_crc, b"\r\n",
        b"Player Details\r\n",
        b"Player2: IsHuman:1\r\n",
        b"Name: s\x11\xbb\x89\x98\r\n",
        b">>>> MAP LAYER 2 <<<<\r\n",
        b"Object 207: 5d90940 Building (Type:7(GAWEAP)) Owner: French(1)\r\n",
        b"Object 209: 5cc0933 Anim\t(Type:38(", anim, b")) Owner: NONE\r\n",
        b"Object 210: 5cc0934 Owner: NONE\r\n",
        b">>>> MAP LAYER 3 <<<<\r\n",
        b"Object 7: 1234 Anim (Type:9(FIRE01)) Owner: NONE\r\n",
        b"Offending event:\r\n",
        b"Type:         28\r\n",
        b"Frame:        32400\r\n",
        b"ID:           0\r\n" if p1 else b"ID:           1\r\n",
        b"CRC:          ", offending_crc, b"\r\n",
        b"CommandCount: 1438\r\n" if p1 else b"CommandCount: 1357\r\n",
        b"Delay:        16\r\n\r\n",
        b"*************** Anim CRCs**************\r\n",
        b"Index     CRC\r\n",
        b"0         abcdef\r\n",
        b"0         999999\r\n",
        b"1         00123456\r\n",
        b"*************** Empty CRCs**************\r\n",
        b"Index     CRC\r\n",
        b"*************** Future CRCs**************\r\n",
        b"Index     CRC\r\n",
        b"2         00ff\r\n",
    ))


class SyncDumpTests(unittest.TestCase):
    def test_bytes_first_parse_preserves_encoding_and_layer_context(self):
        parsed = parse_sync_dump(sync_dump(p1=True), source="P1")
        self.assertEqual(parsed["frames"], 32400)
        self.assertEqual(parsed["my_frame"], 32400)
        self.assertEqual(parsed["header_crc"][128], {"raw": "a7c6f1d4", "value": 0xA7C6F1D4})
        self.assertEqual(parsed["offending_event"]["CRC"]["value"], 0xB7E8E3DA)
        self.assertEqual(parsed["offending_event"]["CommandCount"], 1438)
        self.assertEqual(parsed["map_layers"][2][0]["ordinal"], 207)
        self.assertEqual(parsed["map_layers"][2][1]["type_name"], "GAWEAP_B")
        self.assertIsNone(parsed["map_layers"][2][2]["kind"])
        self.assertEqual(parsed["map_layers"][3][0]["type_name"], "FIRE01")
        self.assertEqual(parsed["crc_sections"][1]["entries"], {})
        self.assertEqual(parsed["crc_sections"][0]["entries"][0]["raw"], "abcdef")
        self.assertEqual(parsed["crc_sections"][0]["duplicates"][0]["value"]["raw"], "999999")
        self.assertEqual(parsed["crc_sections"][2]["entries"][2]["raw"], "00ff")
        codes = {item["code"] for item in parsed["diagnostics"]}
        self.assertIn("extra_carriage_return", codes)
        self.assertIn("invalid_utf8", codes)
        self.assertIn("control_bytes", codes)

    def test_pair_comparison_reports_crc_and_per_layer_differences_without_cause(self):
        left = sync_dump(p1=True).replace(b"CRC[128]=a7c6f1d4", b"CRC[128]=a7c6f1d4\r\nCRC[129]=1111")
        right = sync_dump(p1=False).replace(b"CRC[128]=b7e8e3da", b"CRC[128]=b7e8e3da\r\nCRC[129]=2222")
        result = compare_sync_dumps(left, right, left_name="P1", right_name="P2")
        self.assertTrue(result["same_frame"])
        self.assertEqual(result["offending_crc_matches"]["P1_offending_crc_in_P2_header"], [128])
        self.assertEqual(result["offending_crc_matches"]["P2_offending_crc_in_P1_header"], [128])
        self.assertIn(129, [row["index"] for row in result["header_crc_differences"]])
        self.assertEqual(result["map_layer_object_differences"][0]["layer"], 2)
        self.assertEqual(result["interpretation"],
                         "Reported differences are evidence only; this tool does not infer a root cause.")

    def test_malformed_and_truncated_fields_produce_diagnostics(self):
        data = (
            b"Frames: nope\nCRC[4]=xyz\ngarbage:\xff\n"
            b"Offending event:\nType: x\nFrame: 7\nID: 1\nCRC: zzz\n"
            b"********** Building CRCs**********\nIndex CRC\n3 xyz\n"
        )
        parsed = parse_sync_dump(data)
        codes = {item["code"] for item in parsed["diagnostics"]}
        self.assertIn("invalid_utf8", codes)
        self.assertIn("malformed_header_crc", codes)
        self.assertIn("incomplete_offending_event", codes)
        self.assertIn("malformed_crc_row", codes)
        self.assertEqual(parsed["frames"], None)


class SessionTimelineTests(unittest.TestCase):
    def test_extracts_only_game_call_and_receipt_fields(self):
        rows = [
            {"type": "user/message", "time": 1793355535000,
             "data": {"content": "private-chat-secret"}},
            {"type": "tool/call", "seq": 2, "time": 1793355536032,
             "data": {"callId": "c1", "name": "mcp__ra2yr__set_building_repair",
                      "arguments": json.dumps({"building_ids": [62], "on": True,
                                                "session_token": "private-token"})}},
            {"type": "tool/result", "seq": 3, "time": 1793355537132,
             "data": {"message": {"toolCallId": "c1", "isError": False,
                       "content": [{"type": "text", "text":
                                   '{"on":true,"building_ids":[62],"submitted":true,"hidden":"x"}'}]}}},
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "timeline-fixture.jsonl"
            path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
            result = extract_session_timeline([("P1", path)])
        self.assertEqual(len(result["events"]), 1)
        event = result["events"][0]
        self.assertEqual(event["tool"], "set_building_repair")
        self.assertEqual(event["arguments"], {"building_ids": [62], "on": True})
        self.assertEqual(event["receipt"], {"building_ids": [62], "on": True, "submitted": True})
        encoded = json.dumps(result)
        self.assertNotIn("private-chat-secret", encoded)
        self.assertNotIn("private-token", encoded)
        self.assertNotIn("hidden", encoded)

    def test_tool_error_receipt_is_preserved_for_command(self):
        rows = [
            {"type": "tool/call", "seq": 2, "time": 1793355536032,
             "data": {"callId": "c2", "name": "mcp__ra2yr__set_building_repair",
                      "arguments": {"building_ids": [149], "on": True}}},
            {"type": "tool/result", "seq": 3, "time": 1793355537132,
             "data": {"message": {"toolCallId": "c2", "isError": True,
                       "content": [{"type": "text", "text": "Error: object 149 is not a buildings object"}]}}},
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "timeline-fixture.jsonl"
            path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
            result = extract_session_timeline([("P1", path)])
        self.assertEqual(result["events"][0]["receipt"]["error"],
                         "Error: object 149 is not a buildings object")


class ConnectionFailureTests(unittest.TestCase):
    def test_socket_refusal_and_timeout_are_distinguished(self):
        self.assertEqual(connection_failure_kind(URLError(ConnectionRefusedError(111, "refused"))),
                         "refused")
        self.assertEqual(connection_failure_kind(URLError(TimeoutError("timed out"))),
                         "timeout")

    def test_client_extracts_last_frame_from_blocking_response_shapes(self):
        value_response = SimpleNamespace(
            data=SimpleNamespace(game_state=SimpleNamespace(current_frame=32400)))
        game_state_response = SimpleNamespace(
            state=SimpleNamespace(current_frame=32401))
        self.assertEqual(_frame_in_response(value_response), 32400)
        self.assertEqual(_frame_in_response(game_state_response), 32401)

    def test_timeline_reports_last_successful_frame_on_connection_error(self):
        rows = [
            {"type": "tool/call", "seq": 1, "time": 1793355536032,
             "data": {"callId": "q1", "name": "mcp__ra2yr__query_buildings", "arguments": {}}},
            {"type": "tool/result", "seq": 2, "time": 1793355537132,
             "data": {"message": {"toolCallId": "q1", "isError": False,
                       "content": [{"type": "text", "text": '{"frame":31047}'}]}}},
            {"type": "tool/call", "seq": 3, "time": 1793355538132,
             "data": {"callId": "q2", "name": "mcp__ra2yr__get_game_info", "arguments": {}}},
            {"type": "tool/result", "seq": 4, "time": 1793355539132,
             "data": {"message": {"toolCallId": "q2", "isError": True,
                       "content": [{"type": "text", "text":
                                   "RA2YRCpp connection refused before command submission"}]}}},
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "timeline-fixture.jsonl"
            path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
            result = extract_session_timeline([("P1", path)])
        error_event = result["events"][-1]
        self.assertEqual(error_event["receipt"]["connection_error"], "refused")
        self.assertEqual(error_event["last_successful_frame"], 31047)


if __name__ == "__main__":
    unittest.main()
