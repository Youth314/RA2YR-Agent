"""Evidence collection is bounded, opt-in and never modifies its sources."""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))
from ra2yr_agent.evidence import collect, diagnose, read_limited, sanitize_events
from ra2yr_agent.paths import AgentHome
from scripts import diagnose_game


class EvidenceTests(unittest.TestCase):
    def test_default_diagnose_does_not_connect_or_create_storage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "home"
            with patch("socket.create_connection", side_effect=AssertionError("unexpected connection")):
                report = diagnose(AgentHome(root))
            self.assertEqual(report["current_process_state"], "unknown")
            self.assertFalse(root.exists())

    def test_collection_sanitizes_logs_preserves_sources_and_never_overwrites(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = AgentHome(Path(tmp) / "home")
            log = home.directory("logs", create=True) / "python.jsonl"
            data = json.dumps({"schema_version": 1, "trace_id": "trace", "phase": "command.begin",
                               "arguments": {"key": "secret"}, "error_code": "password secret"}).encode()+b"\n"
            log.write_bytes(data)
            first, second = collect(home), collect(home)
            self.assertNotEqual(first["directory"], second["directory"])
            self.assertEqual(log.read_bytes(), data)
            manifest = json.loads((Path(first["directory"]) / "manifest.json").read_text())
            copied = Path(first["directory"]) / manifest["files"][0]["path"]
            self.assertNotIn("secret", copied.read_text())
            self.assertNotIn("secret", json.dumps(manifest))
            self.assertTrue(first["complete"])

    def test_raw_game_reports_are_opt_in_and_absence_is_not_live_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            target = base / "game"
            target.mkdir()
            report = target / "EXCEPT_CNCNET.TXT"
            report.write_text("raw private report", encoding="utf-8")
            (target / "ra2yrcpp.log").write_text("game log", encoding="utf-8")
            home = AgentHome(base / "home")
            default = collect(home, [target])
            self.assertFalse((Path(default["directory"]) / "seat-0/EXCEPT_CNCNET.TXT").exists())
            raw = collect(home, [target], include_raw=True)
            self.assertEqual((Path(raw["directory"]) / "seat-0/EXCEPT_CNCNET.TXT").read_text(),
                             "raw private report")
            self.assertEqual(report.read_text(), "raw private report")
            self.assertEqual(diagnose(home, [target])["seats"][0]["state"], "historical_or_unknown")

    def test_symlink_and_large_files_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            source = base / "source"
            source.write_bytes(b"12345")
            with self.assertRaises(ValueError):
                read_limited(source, 4)
            link = base / "link"
            link.symlink_to(source)
            with self.assertRaises(ValueError):
                read_limited(link)
            if hasattr(os, "mkfifo"):
                fifo = base / "fifo"
                os.mkfifo(fifo)
                with self.assertRaises(ValueError):
                    read_limited(fifo)

    def test_unparsed_and_oversize_records_are_counted(self):
        cleaned, dropped = sanitize_events(b"bad\n" + b"x"*5000 + b"\n[]\n")
        self.assertEqual(cleaned, b"")
        self.assertEqual(dropped, 3)

    def test_cli_without_home_is_read_only_and_collect_requires_home(self):
        with patch.dict(os.environ, {}, clear=True), \
             patch.object(diagnose_game, "default_config_path", return_value=ROOT / "missing-config"), \
             contextlib.redirect_stdout(io.StringIO()) as output, \
             contextlib.redirect_stderr(io.StringIO()) as error:
            self.assertEqual(diagnose_game.main([]), 0)
            self.assertEqual(json.loads(output.getvalue())["home_configured"], False)
            self.assertEqual(diagnose_game.main(["--collect"]), 1)
            self.assertIn("RA2YR_AGENT_HOME", error.getvalue())

    def test_cli_probe_requires_config_and_is_never_implicit(self):
        with patch.dict(os.environ, {}, clear=True), \
             patch.object(diagnose_game, "default_config_path", return_value=ROOT / "missing-config"), \
             contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(diagnose_game.main(["--probe"]), 1)


if __name__ == "__main__":
    unittest.main()
