"""Path and file safety checks without Windows or game resources."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import prepare_game


class PrepareSafetyTests(unittest.TestCase):
    def test_existing_target_is_preserved(self):
        with tempfile.TemporaryDirectory() as root:
            source, target = Path(root) / "source", Path(root) / "target"
            source.mkdir()
            target.mkdir()
            marker = target / "keep"
            marker.write_text("user data")
            with self.assertRaises(ValueError):
                prepare_game.validate_target(source, target)
            self.assertEqual(marker.read_text(), "user data")

    def test_rejects_nested_target_and_symlink_alias(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            source = base / "source"
            source.mkdir()
            alias = base / "alias"
            alias.symlink_to(source, target_is_directory=True)
            for target in (source / "child", alias / "child", alias, base):
                with self.subTest(target=target), self.assertRaises(ValueError):
                    prepare_game.validate_target(source, target)

    def test_rejects_target_that_contains_protected_input(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            source, protected = base / "source", base / "protected"
            source.mkdir()
            protected.mkdir()
            with self.assertRaises(ValueError):
                prepare_game.validate_target(source, protected / "child", (protected,))

    def test_hardlink_and_copy_have_distinct_semantics(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            source = base / "resource.mix"
            source.write_bytes(b"immutable resource")
            linked, copied = base / "linked.mix", base / "copied.mix"
            prepare_game.transfer(source, linked, link=True)
            prepare_game.transfer(source, copied)
            self.assertTrue(source.samefile(linked))
            self.assertFalse(source.samefile(copied))
            self.assertEqual(source.read_bytes(), copied.read_bytes())

    def test_writes_and_transfers_refuse_overwrite(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            source, target = base / "source", base / "target"
            source.write_bytes(b"new")
            target.write_bytes(b"keep")
            with self.assertRaises(FileExistsError):
                prepare_game.write_exclusive(target, b"changed")
            with self.assertRaises(ValueError):
                prepare_game.transfer(source, target)
            self.assertEqual(target.read_bytes(), b"keep")

    def test_rejects_empty_or_unexpected_config_fields(self):
        with tempfile.TemporaryDirectory() as root:
            config = Path(root) / "config.json"
            for data in ({}, {"source_dir": ""}, []):
                config.write_text(json.dumps(data))
                with self.subTest(data=data), self.assertRaises(ValueError):
                    prepare_game.read_config(config)

    def test_rejects_artifacts_without_current_vendor_fingerprint(self):
        for fingerprint in (None, "different-source"):
            with self.subTest(fingerprint=fingerprint), tempfile.TemporaryDirectory() as root:
                base = Path(root)
                source, artifacts, target = base / "source", base / "artifacts", base / "target"
                source.mkdir()
                artifacts.mkdir()
                archive, map_file = base / "spawner.zip", base / "map.ini"
                archive.write_bytes(b"archive")
                map_file.write_bytes(b"[Map]\n[Basic]\n")
                manifest = {"source_revision": "baseline", "files": {}}
                if fingerprint is not None:
                    manifest["source_fingerprint"] = fingerprint
                (artifacts / "manifest.json").write_text(json.dumps(manifest))
                config = {"source_dir": str(source), "target_dir": str(target),
                          "spawner_archive": str(archive), "map_file": str(map_file),
                          "artifacts_dir": str(artifacts), "windows_python": "unused"}
                info = {"source_revision": "baseline", "source_fingerprint": "current"}
                with patch.object(prepare_game, "SPAWNER_ARCHIVE_SHA256", prepare_game.sha256(archive)), \
                        patch.object(prepare_game.vendor_sources, "verify_vendor", return_value=info):
                    with self.assertRaisesRegex(ValueError, "current vendor"):
                        prepare_game.prepare(config)
                self.assertFalse(target.exists())

    def test_powershell_literal_escapes_single_quotes(self):
        self.assertEqual(prepare_game.quote("a'b"), "'a''b'")


if __name__ == "__main__":
    unittest.main()
