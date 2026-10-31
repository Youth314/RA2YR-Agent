"""The canonical build freshness check must fail closed on stale manifests."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import check_build_current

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
