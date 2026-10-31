"""Log merging and explicit pruning stay bounded, ordered and read-only by default."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))
from ra2yr_agent import log_merge
from ra2yr_agent.evidence import prune, prune_plan
from ra2yr_agent.paths import AgentHome
from scripts import merge_logs, prune_logs


def event(component, wall, trace, phase="command.receipt"):
    return json.dumps({"schema_version": 1, "wall_time": wall, "mono_ns": 1,
                       "run_id": "run", "seat": "p1", "component": component,
                       "trace_id": trace, "phase": phase, "result": "ok"})


class MergeTests(unittest.TestCase):
    def test_records_sort_by_wall_clock_and_group_by_trace(self):
        with tempfile.TemporaryDirectory() as tmp:
            logs = AgentHome(Path(tmp)).directory("logs", create=True)
            engine = logs / "run/p1/e1"
            python = logs / "run/p1/p1"
            engine.mkdir(parents=True)
            python.mkdir(parents=True)
            (engine / "engine.jsonl").write_text(
                event("engine", "2026-10-31T08:00:01.000Z", "t1") + "\n", encoding="utf-8")
            (python / "python.jsonl").write_text(
                event("python", "2026-10-31T08:00:00.000Z", "t1") + "\n"
                + event("python", "2026-10-31T08:00:02.000Z", "t2") + "\n", encoding="utf-8")
            merged = log_merge.merge(logs)
            order = [(e["component"], e["wall_time"]) for e in merged["records"]]
            self.assertEqual(order[0][0], "python")
            self.assertEqual(order[1][0], "engine")
            self.assertEqual(merged["traces"], {"t1": 2, "t2": 1})
            self.assertEqual(merged["components"], {"python": 2, "engine": 1})
            self.assertEqual(merged["first_wall_time"], "2026-10-31T08:00:00.000Z")

    def test_component_and_trace_filters(self):
        with tempfile.TemporaryDirectory() as tmp:
            logs = AgentHome(Path(tmp)).directory("logs", create=True)
            path = logs / "run/p1/p1"
            path.mkdir(parents=True)
            (path / "python.jsonl").write_text(
                event("python", "2026-10-31T08:00:00.000Z", "t1") + "\n"
                + event("python", "2026-10-31T08:00:01.000Z", "t2") + "\n", encoding="utf-8")
            only = log_merge.merge(logs, trace_id="t2")
            self.assertEqual(len(only["records"]), 1)
            self.assertEqual(log_merge.merge(logs, component="engine")["records"], [])

    def test_symlinked_and_foreign_files_are_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            logs = AgentHome(base / "home").directory("logs", create=True)
            (logs / "run/p1/p1").mkdir(parents=True)
            outside = base / "outside.jsonl"
            outside.write_text(event("python", "2026-10-31T08:00:00.000Z", "t") + "\n")
            (logs / "run/p1/p1/python.jsonl").symlink_to(outside)
            (logs / "run/p1/p1/other.jsonl").write_text("{}\n")
            self.assertEqual(log_merge.merge(logs)["records"], [])

    def test_cli_summary_and_missing_home(self):
        with tempfile.TemporaryDirectory() as tmp, \
             patch_env({"RA2YR_AGENT_HOME": tmp}):
            logs = AgentHome(Path(tmp)).directory("logs", create=True)
            (logs / "run/p1/p1").mkdir(parents=True)
            (logs / "run/p1/p1/python.jsonl").write_text(
                event("python", "2026-10-31T08:00:00.000Z", "t1") + "\n", encoding="utf-8")
            self.assertEqual(merge_logs.main(["--summary"]), 0)
        with patch_env({}):
            self.assertEqual(merge_logs.main(["--summary"]), 1)


class PruneTests(unittest.TestCase):
    def _logs(self, base):
        logs = AgentHome(base / "home").directory("logs", create=True)
        for run, age in (("old", 40), ("fresh", 0)):
            directory = logs / run / "p1" / "proc"
            directory.mkdir(parents=True)
            (directory / "python.jsonl").write_text("{}\n", encoding="utf-8")
            stamp = time.time() - age * 86400
            os.utime(directory / "python.jsonl", (stamp, stamp))
            os.utime(directory, (stamp, stamp))
        (logs / "notes.txt").write_text("keep", encoding="utf-8")
        return logs

    def test_dry_run_lists_only_old_runs_and_deletes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            logs = self._logs(base)
            plan = prune_plan(AgentHome(base / "home"), 30)
            self.assertEqual([row["run"] for row in plan["candidates"]], ["old"])
            self.assertTrue((logs / "old/p1/proc/python.jsonl").is_file())

    def test_confirm_removes_only_planned_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            logs = self._logs(base)
            result = prune(AgentHome(base / "home"), 30)
            self.assertEqual(result["removed"], ["old"])
            self.assertFalse((logs / "old").exists())
            self.assertTrue((logs / "fresh/p1/proc/python.jsonl").is_file())
            self.assertEqual((logs / "notes.txt").read_text(encoding="utf-8"), "keep")

    def test_symlinked_run_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            logs = AgentHome(base / "home").directory("logs", create=True)
            target = base / "outside"
            target.mkdir()
            (logs / "run").symlink_to(target, target_is_directory=True)
            with self.assertRaises(ValueError):
                prune_plan(AgentHome(base / "home"), 1)

    def test_cli_requires_home(self):
        with patch_env({}):
            self.assertEqual(prune_logs.main(["--older-than-days", "7"]), 1)


class _patch_env:
    """Tiny context manager; unittest.mock.patch.dict needs an import here."""
    def __init__(self, values):
        self.values = values
        self.saved = None

    def __enter__(self):
        self.saved = dict(os.environ)
        for key in ("RA2YR_AGENT_HOME",):
            os.environ.pop(key, None)
        os.environ.update(self.values)

    def __exit__(self, *exc):
        os.environ.clear()
        os.environ.update(self.saved)
        return False


def patch_env(values):
    return _patch_env(values)


if __name__ == "__main__":
    unittest.main()
