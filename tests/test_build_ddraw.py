"""Offline checks for the patched cnc-ddraw build wiring; no compiler is invoked."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import build_ddraw

INFO = {"source_revision": "541b5de2", "source_fingerprint": "fp"}


def fake_copy(source, target, **kwargs):
    Path(target).mkdir(parents=True, exist_ok=True)
    return Path(target)


def fake_run(command, **kwargs):
    (Path(command[2]) / "ddraw.dll").write_bytes(b"patched dll")


class DdrawBuildTests(unittest.TestCase):
    def build(self, root, *, infos=None, verify=None):
        build_dir = Path(root) / "build"
        artifacts = Path(root) / "artifacts"
        verify = verify or {"return_value": INFO}
        with patch.object(build_ddraw, "validate_application_write",
                          side_effect=lambda path, **kwargs: Path(path)), \
                patch.object(build_ddraw.vendor_sources, "verify_vendor", **verify), \
                patch.object(build_ddraw.shutil, "copytree", side_effect=fake_copy), \
                patch.object(build_ddraw.shutil, "which", return_value="/usr/bin/tool"), \
                patch.object(build_ddraw.subprocess, "run", side_effect=fake_run), \
                patch.object(build_ddraw.build_engine, "pe_details", return_value={
                    "sha256": hashlib.sha256(b"patched dll").hexdigest(), "imports": []}), \
                patch.object(build_ddraw, "output", return_value="tool 1.0"), \
                patch.object(build_ddraw, "local_changes", return_value={"src/dd.c": "reason"}):
            build_ddraw.build(build_dir, 2, artifacts)
        return artifacts, build_dir

    def test_build_records_the_source_patch_and_the_artifact_hash(self):
        with tempfile.TemporaryDirectory() as root:
            artifacts, build_dir = self.build(root)
            manifest = json.loads((artifacts / "ddraw-manifest.json").read_text())
            self.assertEqual(manifest["source_fingerprint"], "fp")
            self.assertEqual(manifest["local_changes"], {"src/dd.c": "reason"})
            self.assertEqual(manifest["upstream"]["tag"], "v7.1.0.0")
            dll = (artifacts / "ddraw.dll").read_bytes()
            self.assertEqual(manifest["files"]["ddraw.dll"]["sha256"],
                             hashlib.sha256(dll).hexdigest())
            self.assertTrue((build_dir / "logs" / "build.log").is_file())

    def test_an_existing_build_directory_is_preserved(self):
        with tempfile.TemporaryDirectory() as root:
            build_dir = Path(root) / "build"
            build_dir.mkdir()
            (build_dir / "keep").write_bytes(b"x")
            with patch.object(build_ddraw, "validate_application_write",
                              side_effect=lambda path, **kwargs: Path(path)), \
                    patch.object(build_ddraw.vendor_sources, "verify_vendor",
                                 return_value=INFO), \
                    patch.object(build_ddraw.shutil, "which", return_value="/usr/bin/tool"), \
                    self.assertRaisesRegex(ValueError, "new build directory"):
                build_ddraw.build(build_dir, 2, Path(root) / "artifacts")
            self.assertEqual((build_dir / "keep").read_bytes(), b"x")

    def test_a_vendor_change_during_the_build_is_refused(self):
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaisesRegex(ValueError, "changed during the build"):
                self.build(root, verify={"side_effect": [
                    {"source_fingerprint": "fp"}, {"source_fingerprint": "changed"}]})


if __name__ == "__main__":
    unittest.main()
