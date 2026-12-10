"""The canonical build freshness check must fail closed on stale manifests."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import check_build_current, release

CURRENT = {"source_revision": "ee215f5a", "source_fingerprint": "1bfa08b5"}


class BuildCurrentTests(unittest.TestCase):
    def manifest(self, root, **values):
        directory = Path(root) / "artifacts"
        directory.mkdir(parents=True)
        (directory / "manifest.json").write_text(json.dumps(values), encoding="utf-8")
        return Path(root)

    def check(self, root, current=CURRENT):
        with patch.object(check_build_current.vendor_sources, "verify_vendor",
                          return_value=current):
            return check_build_current.check(root)

    def test_missing_build_is_skipped(self):
        with tempfile.TemporaryDirectory() as root:
            ok, message = self.check(Path(root))
        self.assertTrue(ok)
        self.assertIn("skipped", message)

    def test_matching_manifest_passes(self):
        with tempfile.TemporaryDirectory() as root:
            ok, message = self.check(self.manifest(root, **CURRENT))
        self.assertTrue(ok)
        self.assertIn("matches vendor", message)

    def test_stale_revision_reports_the_rebuild_command(self):
        with tempfile.TemporaryDirectory() as root:
            ok, message = self.check(self.manifest(
                root, source_revision="old", source_fingerprint=CURRENT["source_fingerprint"]))
        self.assertFalse(ok)
        self.assertIn("--reuse", message)

    def test_fingerprint_mismatch_fails(self):
        with tempfile.TemporaryDirectory() as root:
            ok, message = self.check(self.manifest(
                root, source_revision=CURRENT["source_revision"], source_fingerprint="old"))
        self.assertFalse(ok)
        self.assertIn("vendor sources", message)

    def test_malformed_manifest_fails(self):
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root) / "artifacts"
            directory.mkdir()
            (directory / "manifest.json").write_text("not json", encoding="utf-8")
            ok, message = self.check(Path(root))
        self.assertFalse(ok)
        self.assertIn("cannot read", message)

    def ddraw_manifest(self, root, dll=b"built ddraw", fingerprint=CURRENT["source_fingerprint"]):
        directory = Path(root) / "artifacts"
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "ddraw.dll").write_bytes(dll)
        (directory / "ddraw-manifest.json").write_text(json.dumps({
            "source_revision": CURRENT["source_revision"],
            "source_fingerprint": fingerprint,
            "files": {"ddraw.dll": {"sha256": hashlib.sha256(dll).hexdigest()}},
        }), encoding="utf-8")
        return Path(root)

    def test_ddraw_build_must_match_vendor_and_its_manifest(self):
        with tempfile.TemporaryDirectory() as root:
            build = self.manifest(root, **CURRENT)
            self.ddraw_manifest(build)
            ok, message = self.check(build)
            self.assertTrue(ok)
            self.assertIn("ddraw build matches vendor", message)
        with tempfile.TemporaryDirectory() as root:
            build = self.manifest(root, **CURRENT)
            self.ddraw_manifest(build, fingerprint="old")
            ok, message = self.check(build)
            self.assertFalse(ok)
            self.assertIn("ddraw build", message)
        with tempfile.TemporaryDirectory() as root:
            build = self.manifest(root, **CURRENT)
            self.ddraw_manifest(build)
            (Path(root) / "artifacts" / "ddraw.dll").write_bytes(b"tampered")
            ok, message = self.check(build)
            self.assertFalse(ok)
            self.assertIn("does not match its manifest", message)

    def test_release_artifacts_must_match_vendor_and_their_manifest(self):
        import tempfile
        with tempfile.TemporaryDirectory() as root:
            artifacts = Path(root) / "built"
            artifacts.mkdir()
            entries = {}
            for name in release.ENGINE_FILES:
                data = b"MZ" + name.encode()
                (artifacts / name).write_bytes(data)
                entries[name] = {"sha256": hashlib.sha256(data).hexdigest()}
            (artifacts / "manifest.json").write_text(json.dumps({
                "source_revision": CURRENT["source_revision"],
                "source_fingerprint": CURRENT["source_fingerprint"],
                "files": entries}), encoding="utf-8")
            archive = Path(root) / "release.zip"
            release.package(artifacts, archive, "0.1.0", without_ddraw=True)
            destination = Path(root) / "installed"
            release.install(archive, destination)
            with patch.object(check_build_current.vendor_sources, "verify_vendor",
                              return_value=CURRENT):
                ok, message = check_build_current.check_release(destination)
            self.assertTrue(ok)
            self.assertIn("matches vendor", message)
            (destination / "libra2yrcpp.dll").write_bytes(b"tampered")
            ok, message = check_build_current.check_release(destination)
            self.assertFalse(ok)
            self.assertIn("invalid", message)

    def test_main_returns_nonzero_for_a_stale_build(self):
        with tempfile.TemporaryDirectory() as root, \
                patch.object(check_build_current.vendor_sources, "verify_vendor",
                             return_value=CURRENT), \
                patch.object(check_build_current, "print"):
            build = self.manifest(root, source_revision="old",
                                  source_fingerprint=CURRENT["source_fingerprint"])
            code = check_build_current.main(["--build-dir", str(build)])
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
