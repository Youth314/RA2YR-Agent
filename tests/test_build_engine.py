"""Offline checks for the build wrapper; no compiler or game is invoked."""
from pathlib import Path
import struct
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


if __name__ == "__main__":
    unittest.main()
