"""Offline checks for the build wrapper; no compiler or game is invoked."""
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts import build_engine


class BuildSafetyTests(unittest.TestCase):
    def test_rejects_existing_output_without_changing_it(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            output = base / "output"
            output.mkdir()
            marker = output / "keep"
            marker.write_text("owned by user")
            with self.assertRaises(ValueError):
                build_engine.prepare_build_directory(output, base / "source")
            self.assertEqual(marker.read_text(), "owned by user")

    def test_rejects_output_in_source_or_its_parent(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            source = base / "source"
            source.mkdir()
            for output in (source, source / "out", base):
                with self.subTest(output=output), self.assertRaises(ValueError):
                    build_engine.prepare_build_directory(output, source)

    def test_rejects_existing_symlink(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            alias = base / "alias"
            alias.symlink_to(base / "missing", target_is_directory=True)
            with self.assertRaises(ValueError):
                build_engine.prepare_build_directory(alias, base / "source")
            self.assertTrue(alias.is_symlink())

    def test_creates_new_output(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            output = base / "build/new"
            build_engine.prepare_build_directory(output, base / "source")
            self.assertTrue(output.is_dir())

    def test_reuse_requires_existing_engine_configuration(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            empty = base / "build"
            empty.mkdir()
            for output in (base / "missing", empty):
                with self.subTest(output=output.name), self.assertRaises(ValueError):
                    build_engine.prepare_build_directory(output, base / "source", reuse=True)

    def test_reuse_keeps_existing_outputs(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            output = base / "build"
            (output / "engine").mkdir(parents=True)
            (output / "engine/CMakeCache.txt").write_text("cache")
            marker = output / "artifacts/keep"
            marker.parent.mkdir()
            marker.write_text("previous artifacts")
            build_engine.prepare_build_directory(output, base / "source", reuse=True)
            self.assertEqual(marker.read_text(), "previous artifacts")

    def test_reuse_rejects_output_in_source_or_its_parent(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            source = base / "source"
            (source / "engine").mkdir(parents=True)
            (source / "engine/CMakeCache.txt").write_text("cache")
            for output in (source, source / "engine", base):
                with self.subTest(output=output), self.assertRaises(ValueError):
                    build_engine.prepare_build_directory(output, source, reuse=True)

    def test_rejects_invalid_pe_headers(self):
        with tempfile.TemporaryDirectory() as root:
            binary = Path(root) / "invalid.exe"
            for data in (b"", b"MZ", b"MZ" + b"\0" * 62):
                binary.write_bytes(data)
                with self.subTest(data=data), self.assertRaises(ValueError):
                    build_engine.pe_details(binary, False)

    def test_validates_pe_architecture_and_hash_of_delivered_file(self):
        with tempfile.TemporaryDirectory() as root:
            binary = Path(root) / "test.dll"
            data = bytearray(128)
            data[:2] = b"MZ"
            struct.pack_into("<I", data, 0x3C, 64)
            data[64:68] = b"PE\0\0"
            struct.pack_into("<H", data, 68, 0x14C)
            struct.pack_into("<H", data, 86, 0x2000)
            struct.pack_into("<H", data, 88, 0x10B)
            binary.write_bytes(data)
            with patch.object(build_engine, "output", return_value="DLL Name: KERNEL32.dll"):
                result = build_engine.pe_details(binary, True)
            self.assertEqual(result["sha256"], build_engine.fingerprint(binary))
            self.assertEqual(result["imports"], ["KERNEL32.dll"])
            with self.assertRaises(ValueError):
                build_engine.pe_details(binary, False)


class BuildStorageTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.home = self.root / "home"
        for item in (patch.object(build_engine, "ROOT", self.repo),
                     patch.dict(os.environ, {"RA2YR_AGENT_HOME": str(self.home)})):
            item.start()
            self.addCleanup(item.stop)

    def test_external_output_is_rejected_before_tools_or_writes(self):
        for configured in (False, True):
            with self.subTest(configured=configured), patch.dict(os.environ), \
                    patch.object(build_engine.shutil, "which") as which:
                if not configured:
                    os.environ.pop("RA2YR_AGENT_HOME", None)
                target = self.root / "unmanaged/output"
                with self.assertRaises(ValueError):
                    build_engine.build(target, 1)
                which.assert_not_called()
                self.assertFalse(target.parent.exists())

    def test_build_accepts_home_or_repository_without_polluting_new_output(self):
        from ra2yr_agent import paths

        for target in (self.repo / "build/game-runtime", self.home / "build/game-runtime"):
            with self.subTest(target=target), \
                    patch.object(build_engine.shutil, "which", return_value="tool"), \
                    patch.object(paths, "REPO_ROOT", self.repo), \
                    patch.dict(os.environ), \
                    patch.object(build_engine, "run_step", side_effect=RuntimeError("stop before build")), \
                    patch.object(build_engine, "output", return_value="libprotoc 3.21.12"):
                if target.is_relative_to(self.repo):
                    os.environ.pop("RA2YR_AGENT_HOME", None)

                def verify(source):
                    build_engine.vendor_sources._whitespace(b"old\n", b"new\n", "fixture")
                    self.assertFalse(target.exists())
                    return {}

                with patch.object(build_engine, "validate_source", side_effect=verify), \
                        patch.object(build_engine.shutil, "copyfile"), \
                        patch.object(build_engine.subprocess, "run", return_value=
                                     subprocess.CompletedProcess([], 0, b"", b"")) as run:
                    with self.assertRaisesRegex(RuntimeError, "stop before build"):
                        build_engine.build(target, 1)
                self.assertTrue((target / "logs").is_dir())
                env = run.call_args.kwargs["env"]
                expected = self.repo / "build/tmp" if target.is_relative_to(self.repo) else self.home / "tmp"
                self.assertEqual(env["TMPDIR"], str(expected))

    def test_output_and_run_step_pin_child_temporary_environment(self):
        with patch.object(build_engine.subprocess, "check_output", return_value="ok\n") as output:
            self.assertEqual(build_engine.output("tool", "arg"), "ok")
        logs = self.home / "build/logs"
        logs.mkdir(parents=True)
        with patch.object(build_engine.subprocess, "run") as run:
            build_engine.run_step(logs.parent, "fixture", ["tool", "arg"])
        for call in (output.call_args, run.call_args):
            for key in ("TMPDIR", "TMP", "TEMP"):
                self.assertEqual(call.kwargs["env"][key], str(self.home / "tmp"))

    def test_build_rejects_symlink_before_resolving_it(self):
        alias = self.repo / "alias"
        alias.symlink_to(self.home, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "symbolic link"):
            build_engine.build(alias / "output", 1)


if __name__ == "__main__":
    unittest.main()
