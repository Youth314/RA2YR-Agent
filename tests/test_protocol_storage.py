"""External protocol inputs stay read-only during bootstrap."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from ra2yr_agent.engine.ra2yrcpp import protocol


class ProtocolStorageTests(unittest.TestCase):
    def test_shipped_bindings_are_used_without_generation(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo, source, home = base / "repo", base / "input", base / "home"
            (source / "ra2yrproto").mkdir(parents=True)
            (source / "ra2yrproto/core_pb2.py").touch()
            shipped = source / "google/protobuf"
            shipped.mkdir(parents=True)
            for name in ("descriptor", "any", "struct"):
                (shipped / f"{name}_pb2.py").touch()
            (repo / "vendor/ra2yrcpp/3rdparty/protobuf/python").mkdir(parents=True)
            (repo / "vendor/ra2yrcpp/3rdparty/protobuf/src").mkdir(parents=True)
            fake_module = SimpleNamespace(__path__=[])
            env = {"RA2YR_AGENT_HOME": str(home), "RA2YR_PROTOCOL_PATH": str(source)}
            with patch.dict(os.environ, env, clear=True), \
                 patch.object(protocol, "_modules", None), \
                 patch.object(protocol, "_repository_root", return_value=repo), \
                 patch.object(protocol, "_add_to_path"), \
                 patch.object(protocol.importlib, "import_module", return_value=fake_module), \
                 patch.object(protocol.subprocess, "run") as run:
                protocol.load_protocol()
            run.assert_not_called()
            self.assertFalse((home / "cache").exists())

    def test_well_known_output_does_not_modify_external_protocol_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo, source, home = base / "repo", base / "input", base / "home"
            (source / "ra2yrproto").mkdir(parents=True)
            (source / "ra2yrproto/core_pb2.py").touch()
            (repo / "vendor/ra2yrcpp/3rdparty/protobuf/python").mkdir(parents=True)
            (repo / "vendor/ra2yrcpp/3rdparty/protobuf/src").mkdir(parents=True)
            fake_module = SimpleNamespace(__path__=[])
            env = {"RA2YR_AGENT_HOME": str(home), "RA2YR_PROTOCOL_PATH": str(source)}
            before = sys.dont_write_bytecode
            with patch.dict(os.environ, env, clear=True), \
                 patch.object(protocol, "_modules", None), \
                 patch.object(protocol, "_repository_root", return_value=repo), \
                 patch.object(protocol, "_add_to_path"), \
                 patch.object(protocol.importlib, "import_module", return_value=fake_module), \
                 patch.object(protocol.shutil, "which", return_value="protoc"), \
                 patch.object(protocol.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "", "")) as run:
                protocol.load_protocol()
                args, kwargs = run.call_args
                self.assertIn(f"--python_out={home / 'cache/protobuf'}", args[0])
                self.assertEqual(kwargs["timeout"], 30)
                self.assertEqual(kwargs["env"]["TMPDIR"], str(home / "tmp"))
            self.assertFalse((source / "google").exists())
            self.assertFalse((source / "__pycache__").exists())
            self.assertEqual(sys.dont_write_bytecode, before)


if __name__ == "__main__":
    unittest.main()
