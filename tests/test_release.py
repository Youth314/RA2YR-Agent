"""Release packaging, verification and installation without a Windows build."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
import zipfile
from unittest.mock import patch

from scripts import release


def _blob(name: str) -> bytes:
    return b"MZ" + name.encode("ascii") + b"\0" * 16


def _write_artifacts(base: Path, *, ddraw: bool = True) -> Path:
    base.mkdir()
    entries = {}
    for name in release.ENGINE_FILES:
        data = _blob(name)
        (base / name).write_bytes(data)
        entries[name] = {"sha256": hashlib.sha256(data).hexdigest(),
                         "size_bytes": len(data), "architecture": "PE32 i386",
                         "imports": ["KERNEL32.dll"]}
    (base / release.ENGINE_MANIFEST).write_text(json.dumps({
        "source_revision": "revision-1", "source_fingerprint": "fingerprint-1",
        "toolchain": {"gcc": "13"}, "files": entries,
    }))
    if ddraw:
        data = _blob("ddraw.dll")
        (base / release.DDRAW_FILES[0]).write_bytes(data)
        (base / release.DDRAW_MANIFEST).write_text(json.dumps({
            "source_fingerprint": "display-fingerprint",
            "files": {release.DDRAW_FILES[0]: {"sha256": hashlib.sha256(data).hexdigest()}},
        }))
    return base


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.artifacts = _write_artifacts(self.root / "artifacts")
        self.archive = self.root / "release.zip"
        self.environment = patch.dict(os.environ, {"SOURCE_DATE_EPOCH": "0"})
        self.environment.start()

    def tearDown(self):
        self.environment.stop()
        self.temporary.cleanup()

    def test_package_verify_install_round_trip(self):
        result = release.package(self.artifacts, self.archive, "0.1.0")
        self.assertTrue(result["ok"])
        self.assertGreater(result["files"], len(release.ENGINE_FILES))
        with zipfile.ZipFile(self.archive) as bundle:
            names = set(bundle.namelist())
        self.assertIn(release.MANIFEST, names)
        self.assertIn(release.SUMS, names)
        self.assertIn("THIRD-PARTY-NOTICES.md", names)
        self.assertIn("licenses/ra2yrcpp/LICENSE.md", names)
        self.assertNotIn("gamemd.exe", names)

        verified = release.verify_archive(self.archive)
        self.assertTrue(verified["ok"])
        self.assertEqual(verified["version"], "0.1.0")
        self.assertTrue(verified["display"])

        destination = self.root / "installed"
        installed = release.install(self.archive, destination)
        self.assertTrue(installed["changed"])
        self.assertTrue(installed["ok"])
        self.assertTrue((destination / "libra2yrcpp.dll").is_file())
        self.assertTrue((destination / "licenses/ra2yrcpp/LICENSE.md").is_file())
        self.assertTrue(release.verify(destination)["ok"])

        again = release.install(self.archive, destination)
        self.assertFalse(again["changed"])

    def test_package_is_deterministic_for_the_same_inputs(self):
        first = self.root / "first.zip"
        second = self.root / "second.zip"
        release.package(self.artifacts, first, "0.1.0")
        release.package(self.artifacts, second, "0.1.0")
        self.assertEqual(first.read_bytes(), second.read_bytes())

    def test_package_rejects_missing_modified_or_unsafe_artifacts(self):
        missing = self.root / "missing"
        _write_artifacts(missing)
        (missing / "ra2yrcppcli.exe").unlink()
        with self.assertRaises(release.ReleaseError):
            release.package(missing, self.root / "a.zip", "0.1.0")

        modified = self.root / "modified"
        _write_artifacts(modified)
        (modified / "libra2yrcpp.dll").write_bytes(b"changed")
        with self.assertRaises(release.ReleaseError):
            release.package(modified, self.root / "b.zip", "0.1.0")

        with self.assertRaises(release.ReleaseError):
            release.package(self.artifacts, self.root / "c.zip", "bad version")

    def test_package_without_display_artifacts_is_explicit(self):
        plain = _write_artifacts(self.root / "plain", ddraw=False)
        with self.assertRaises(release.ReleaseError):
            release.package(plain, self.root / "plain.zip", "0.1.0")
        result = release.package(plain, self.root / "plain.zip", "0.1.0", without_ddraw=True)
        self.assertTrue(result["ok"])
        verified = release.verify_archive(self.root / "plain.zip")
        self.assertFalse(verified["display"])

    def test_package_refuses_to_overwrite_by_default(self):
        release.package(self.artifacts, self.archive, "0.1.0")
        with self.assertRaises(release.ReleaseError):
            release.package(self.artifacts, self.archive, "0.1.0")
        self.assertTrue(release.package(self.artifacts, self.archive, "0.1.0",
                                        force=True)["ok"])

    def test_verify_detects_tampering_and_missing_sums(self):
        release.package(self.artifacts, self.archive, "0.1.0")
        destination = self.root / "installed"
        release.install(self.archive, destination)
        (destination / "libra2yrcpp.dll").write_bytes(b"tampered")
        with self.assertRaises(release.ReleaseError):
            release.verify(destination)

        destination2 = self.root / "installed2"
        release.install(self.archive, destination2)
        (destination2 / release.SUMS).unlink()
        with self.assertRaises(release.ReleaseError):
            release.verify(destination2)

    def test_install_refuses_different_existing_files(self):
        release.package(self.artifacts, self.archive, "0.1.0")
        destination = self.root / "installed"
        release.install(self.archive, destination)
        (destination / "libra2yrcpp.dll").write_bytes(b"local change")
        with self.assertRaisesRegex(release.ReleaseError, "different files"):
            release.install(self.archive, destination)

    def test_install_updates_an_explicit_config(self):
        release.package(self.artifacts, self.archive, "0.1.0")
        config = self.root / "game.json"
        config.write_text(json.dumps({"artifacts_dir": "/old/artifacts"}))
        destination = self.root / "installed"
        result = release.install(self.archive, destination, config=config)
        self.assertTrue(result["config_changed"])
        self.assertEqual(json.loads(config.read_text())["artifacts_dir"],
                         str(destination.resolve()))

    def test_install_rejects_traversal_and_symlink_members(self):
        for name, attributes in (("../escape.txt", 0), ("link", 0o120777)):
            with self.subTest(name=name), self.assertRaises(release.ReleaseError):
                archive = self.root / f"bad-{name.replace('/', '-')}.zip"
                with zipfile.ZipFile(archive, "w") as bundle:
                    info = zipfile.ZipInfo(name)
                    info.external_attr = attributes << 16
                    bundle.writestr(info, b"payload")
                release.install(archive, self.root / f"dest-{name.replace('/', '-')}")

    def test_cli_reports_json_errors(self):
        import contextlib
        import io
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
            code = release.main(["verify", "--dir", str(self.root / "missing"), "--json"])
        self.assertEqual(code, 1)
        self.assertFalse(json.loads(output.getvalue())["ok"])


if __name__ == "__main__":
    unittest.main()
