"""Path and file safety checks without Windows or game resources."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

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

    def test_update_requires_a_regular_existing_directory(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            source = base / "source"
            source.mkdir()
            for target in (base / "missing", base / "file", base / "alias"):
                if target.name == "file":
                    target.write_text("data")
                if target.name == "alias":
                    target.symlink_to(base / "missing", target_is_directory=True)
                with self.subTest(target=target.name), self.assertRaises(ValueError):
                    prepare_game.validate_target(source, target, existing=True)
            existing = base / "target"
            existing.mkdir()
            prepare_game.validate_target(source, existing, existing=True)

    def _prepared_directory(self, base):
        target = base / "target"
        target.mkdir()
        (target / "copied.dll").write_bytes(b"binary")
        resource = base / "resource.mix"
        resource.write_bytes(b"resource")
        os.link(resource, target / "linked.mix")
        record = {"files": [
            {"file": "copied.dll", "method": "copy", "sha256": prepare_game.sha256(target / "copied.dll")},
            {"file": "linked.mix", "method": "hardlink", "source": str(resource), "size_bytes": 8},
        ]}
        return target, record

    def test_verification_rejects_modified_recorded_files(self):
        with tempfile.TemporaryDirectory() as root:
            target, record = self._prepared_directory(Path(root))
            prepare_game.verify_existing(target, record)
            (target / "copied.dll").write_bytes(b"tampered")
            with self.assertRaisesRegex(ValueError, "Modified since preparation"):
                prepare_game.verify_existing(target, record)

    def test_verification_rejects_a_broken_hardlink(self):
        with tempfile.TemporaryDirectory() as root:
            target, record = self._prepared_directory(Path(root))
            linked = target / "linked.mix"
            linked.unlink()
            linked.write_bytes(b"resource")
            with self.assertRaisesRegex(ValueError, "prepared hardlink"):
                prepare_game.verify_existing(target, record)

    def test_verification_reports_missing_and_unrecognized_files(self):
        with tempfile.TemporaryDirectory() as root:
            target, record = self._prepared_directory(Path(root))
            (target / "copied.dll").unlink()
            (target / "ra2yrcpp.log").write_text("written by the game")
            missing, extras = prepare_game.verify_existing(target, record)
            self.assertEqual(missing, ["copied.dll"])
            self.assertEqual(extras, ["ra2yrcpp.log"])

    def test_update_writer_keeps_identical_content_and_leaves_no_temporary(self):
        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / "target"
            target.mkdir()
            writer = prepare_game.TargetWriter(target, replace=True)
            writer.bytes("config.ini", b"same")
            writer.bytes("config.ini", b"same")
            writer.bytes("config.ini", b"changed")
            self.assertEqual(writer.created, ["config.ini"])
            self.assertEqual(writer.unchanged, ["config.ini"])
            self.assertEqual(writer.replaced, ["config.ini"])
            self.assertEqual((target / "config.ini").read_bytes(), b"changed")
            self.assertEqual(sorted(path.name for path in target.iterdir()), ["config.ini"])

    def test_create_writer_refuses_to_overwrite(self):
        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / "target"
            target.mkdir()
            (target / "keep.bin").write_bytes(b"user data")
            writer = prepare_game.TargetWriter(target, replace=False)
            with self.assertRaises(FileExistsError):
                writer.bytes("keep.bin", b"new")
            self.assertEqual((target / "keep.bin").read_bytes(), b"user data")
            self.assertEqual(writer.created, [])

    def test_create_writer_generates_and_refuses_to_regenerate(self):
        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / "target"
            target.mkdir()
            writer = prepare_game.TargetWriter(target, replace=False)
            writer.generate("generated.exe", lambda path: path.write_bytes(b"produced"))
            self.assertEqual((target / "generated.exe").read_bytes(), b"produced")
            self.assertEqual(writer.created, ["generated.exe"])
            with self.assertRaises(ValueError):
                writer.generate("generated.exe", lambda path: path.write_bytes(b"again"))
            self.assertEqual((target / "generated.exe").read_bytes(), b"produced")

    def _launcher_directory(self, base):
        target = base / "target"
        (target / "_setup").mkdir(parents=True)
        (target / "gamemd-spawn.exe").write_bytes(b"spawner")
        (target / "addscn.exe").write_bytes(b"addscn")
        (target / "_setup/patch_gamemd.py").write_bytes(b"patch tool")
        (target / "_setup/patches.txt").write_bytes(b"patches")
        (target / "_setup/patch.stdout.txt").write_bytes(b"")
        (target / "_setup/patch.stderr.txt").write_bytes(b"log")
        launcher = target / prepare_game.LAUNCHER
        launcher.write_bytes(b"patched spawner")
        record = {"files": [{"file": prepare_game.LAUNCHER, "method": "generated",
                             "sha256": prepare_game.sha256(launcher),
                             "inputs": [{"file": name, "sha256": prepare_game.sha256(target / name)}
                                        for name in prepare_game.LAUNCHER_INPUTS]}]}
        return target, record

    def test_loader_is_kept_when_recorded_inputs_are_unchanged(self):
        with tempfile.TemporaryDirectory() as root:
            target, record = self._launcher_directory(Path(root))
            writer = prepare_game.TargetWriter(target, replace=True)
            with patch.object(prepare_game, "patch_loader") as patched:
                entry = prepare_game.loader_entry({"target": target}, writer, record)
            patched.assert_not_called()
            self.assertEqual(entry["inputs"], record["files"][0]["inputs"])
            self.assertEqual(entry["sha256"], record["files"][0]["sha256"])
            self.assertIn(prepare_game.LAUNCHER, writer.unchanged)

    def test_loader_is_regenerated_when_an_input_changes(self):
        with tempfile.TemporaryDirectory() as root:
            target, record = self._launcher_directory(Path(root))
            (target / "addscn.exe").write_bytes(b"new addscn")
            writer = prepare_game.TargetWriter(target, replace=True)
            produced = b"re-patched spawner"
            with patch.object(prepare_game, "patch_loader",
                              side_effect=lambda ctx, output: output.write_bytes(produced)) as patched:
                entry = prepare_game.loader_entry({"target": target}, writer, record)
            patched.assert_called_once()
            self.assertEqual((target / prepare_game.LAUNCHER).read_bytes(), produced)
            self.assertEqual(entry["sha256"], prepare_game.sha256(target / prepare_game.LAUNCHER))
            self.assertNotEqual(entry["inputs"], record["files"][0]["inputs"])
            self.assertEqual(writer.replaced, [prepare_game.LAUNCHER])

    def _preparation_inputs(self, base):
        source = base / "source"
        source.mkdir()
        for name in ("gamemd.exe", "BINKW32.DLL", "Blowfish.dll", "ddraw.dll", "DDrawCompat.ini", "RA2MD.INI"):
            (source / name).write_bytes(b"install " + name.encode())
        (source / "ra2.mix").write_bytes(b"mix data")
        artifacts = base / "artifacts"
        artifacts.mkdir()
        files = {}
        for name in ("libra2yrcpp.dll", "ra2yrcppcli.exe", "addscn.exe"):
            (artifacts / name).write_bytes(b"built " + name.encode())
            files[name] = {"sha256": prepare_game.sha256(artifacts / name)}
        (artifacts / "manifest.json").write_text(json.dumps(
            {"source_revision": "baseline", "source_fingerprint": "current", "files": files}))
        archive = base / "spawner.zip"
        with zipfile.ZipFile(archive, "w") as stream:
            stream.writestr("release/cncnet/gamemd-spawn.exe", b"spawner")
            stream.writestr("release/cncnet/cncnet5.dll", b"cncnet")
        map_file = base / "map.ini"
        map_file.write_bytes(b"[Map]\n[Basic]\n")
        config = {"source_dir": str(source), "target_dir": str(base / "target"),
                  "spawner_archive": str(archive), "map_file": str(map_file),
                  "artifacts_dir": str(artifacts), "windows_python": "unused"}
        return config, archive, source

    @staticmethod
    def _fake_loader(ctx, output):
        """Stands in for the patch tool, which also writes its logs into `_setup`."""
        output.write_bytes(b"patched" * 4)
        setup = ctx["target"] / "_setup"
        (setup / "patch.stdout.txt").write_bytes(b"")
        (setup / "patch.stderr.txt").write_bytes(b"mocked stderr")

    def test_prepare_creates_a_directory_that_updating_accepts(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            config, archive, source = self._preparation_inputs(base)
            info = {"source_revision": "baseline", "source_fingerprint": "current"}
            with patch.object(prepare_game, "SPAWNER_ARCHIVE_SHA256", prepare_game.sha256(archive)), \
                    patch.object(prepare_game.vendor_sources, "verify_vendor", return_value=info), \
                    patch.object(prepare_game, "patch_loader", side_effect=self._fake_loader), \
                    patch.object(prepare_game, "print"):
                prepare_game.prepare(config)
            target = base / "target"
            self.assertTrue((source / "ra2.mix").samefile(target / "ra2.mix"))
            record = prepare_game.read_record(target)
            self.assertEqual(prepare_game.verify_existing(target, record), ([], []))
            entries = {entry["file"]: entry for entry in record["files"]}
            self.assertEqual(entries["ra2.mix"]["method"], "hardlink")
            self.assertEqual(len(entries[prepare_game.LAUNCHER]["inputs"]), 4)
            self.assertIn("_setup/patch.stderr.txt", entries)
            self.assertEqual(record["source_fingerprint"], "current")
            self.assertEqual(record["linked_bytes"], len(b"mix data"))


if __name__ == "__main__":
    unittest.main()
