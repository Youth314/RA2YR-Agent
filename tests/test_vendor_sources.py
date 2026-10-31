"""Small, offline provenance fixtures, with no compiler or game dependency."""

import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts import vendor_sources as vendor


class VendorSourcesTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        home_patch = patch.dict(os.environ, {"RA2YR_AGENT_HOME": str(self.root / "home")})
        home_patch.start()
        self.addCleanup(home_patch.stop)
        self.source = self.root / "vendor/ra2yrcpp"
        self.source.mkdir(parents=True)
        self.git("init", "-q")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.root_patch = patch.object(vendor, "ROOT", self.root)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)
        # _git's cwd default is bound at definition time; route it to this isolated repo.
        original_git = vendor._git
        def fixture_git(*args, **kwargs):
            kwargs.setdefault("cwd", self.root)
            return original_git(*args, **kwargs)
        self.git_patch = patch.object(vendor, "_git", side_effect=fixture_git)
        self.git_patch.start()
        self.addCleanup(self.git_patch.stop)
        self.manifest = {
            "format": 1,
            "baseline_revision": vendor.BASELINE_REVISION,
            "components": [{"path": ".", "url": "https://example.invalid/upstream",
                            "revision": vendor.BASELINE_REVISION,
                            "licenses": ["LICENSE"], "license_status": "found"}],
            "files": {}, "local_changes": {},
        }
        self.add_baseline("LICENSE", b"fixture license\n")
        self.add_baseline("src.cpp", b"upstream line  \nunchanged\n")
        self.save()

    def git(self, *args, input=None):
        result = subprocess.run(["git", *args], cwd=self.root, input=input, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        return result.stdout.decode().strip()

    def add_baseline(self, name, data, mode="100644", component="."):
        path = self.source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        path.chmod(0o755 if mode == "100755" else 0o644)
        self.manifest["files"][name] = {
            "sha256": hashlib.sha256(data).hexdigest(),
            "git_blob": self.git("hash-object", "-w", "--stdin", input=data),
            "mode": mode, "source_path": name, "component": component,
        }

    def save(self):
        (self.source / "SOURCES.json").write_text(json.dumps(self.manifest, indent=2) + "\n")

    def change(self, name, data, reason="maintain fixture", **extra):
        if data is None:
            (self.source / name).unlink()
        else:
            path = self.source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        self.manifest["local_changes"][name] = {
            "sha256": None if data is None else hashlib.sha256(data).hexdigest(),
            "reason": reason, **extra,
        }
        self.save()

    def verify(self, **kwargs):
        return vendor.verify_vendor(self.source, **kwargs)

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-qm", "fixture")
        return self.git("rev-parse", "HEAD")

    def test_whitespace_temporary_directory_uses_managed_scratch_and_cleans_up(self):
        from ra2yr_agent import paths

        for configured in (False, True):
            with self.subTest(configured=configured), patch.dict(os.environ), \
                    patch.object(paths, "REPO_ROOT", self.root):
                if not configured:
                    os.environ.pop("RA2YR_AGENT_HOME", None)
                scratch = self.root / ("home/tmp" if configured else "build/tmp")
                original = vendor._git

                def inspect(*args, **kwargs):
                    directory = Path(kwargs["cwd"])
                    self.assertEqual(directory.parent, scratch)
                    self.assertEqual((directory / "new").read_bytes(), b"new\\n")
                    return original(*args, **kwargs)

                with patch.object(vendor, "_git", side_effect=inspect):
                    vendor._whitespace(b"old\\n", b"new\\n", "fixture")
                self.assertEqual(list(scratch.iterdir()), [])

    def test_git_receives_managed_temporary_environment(self):
        with patch.object(vendor.subprocess, "run") as run:
            run.return_value.returncode = 0
            vendor._git("status")
        env = run.call_args.kwargs["env"]
        for name in ("TMPDIR", "TMP", "TEMP"):
            self.assertEqual(env[name], str(self.root / "home/tmp"))

    def test_original_upstream_whitespace_and_stable_fingerprint(self):
        result = self.verify()
        self.assertEqual(result["source_revision"], vendor.BASELINE_REVISION)
        self.assertEqual(result["source_fingerprint"], self.verify()["source_fingerprint"])
        self.assertEqual(result["components"], self.manifest["components"])
        self.assertTrue(result["project_dirty"])
        self.commit()
        self.assertFalse(self.verify()["project_dirty"])
        self.assertEqual(self.verify()["project_revision"], self.git("rev-parse", "HEAD"))

    def test_missing_source_or_manifest(self):
        with self.assertRaisesRegex(ValueError, "source missing"):
            vendor.verify_vendor(self.root / "absent")
        (self.source / "SOURCES.json").unlink()
        with self.assertRaisesRegex(ValueError, "SOURCES.json missing"):
            self.verify()

    def test_tampered_missing_extra_and_wrong_mode(self):
        path = self.source / "src.cpp"
        original = path.read_bytes()
        path.write_bytes(b"tampered\n")
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            self.verify()
        path.unlink()
        with self.assertRaisesRegex(ValueError, "missing vendor files"):
            self.verify()
        path.write_bytes(original)
        path.chmod(0o755)
        with self.assertRaisesRegex(ValueError, "mode mismatch"):
            self.verify()
        path.chmod(0o644)
        (self.source / "extra").write_text("extra")
        with self.assertRaisesRegex(ValueError, "extra vendor file"):
            self.verify()

    def test_unsafe_paths(self):
        valid = copy.deepcopy(self.manifest)
        for name in ("../escape", "/absolute", "a/../escape", "a//b", "./a", "a\\b", "C:/a"):
            with self.subTest(name=name):
                self.manifest = copy.deepcopy(valid)
                self.manifest["files"][name] = self.manifest["files"].pop("src.cpp")
                self.save()
                with self.assertRaisesRegex(ValueError, "invalid relative path"):
                    self.verify()

    def test_symlinks_and_symlink_parent(self):
        path = self.source / "src.cpp"
        path.unlink()
        path.symlink_to(self.source / "LICENSE")
        with self.assertRaisesRegex(ValueError, "symlink"):
            self.verify()
        alias = self.root / "alias"
        alias.symlink_to(self.source.parent, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "symlink"):
            vendor.verify_vendor(alias / "ra2yrcpp")

    def test_license_paths_and_explicit_yrpp_exception(self):
        self.manifest["components"][0]["licenses"] = ["absent"]
        self.save()
        with self.assertRaisesRegex(ValueError, "license missing"):
            self.verify()
        self.manifest["components"][0]["licenses"] = ["LICENSE"]
        yrpp = {"path": "third_party/YRpp", "url": "https://example.invalid/yrpp",
                "revision": "a" * 40, "licenses": [], "license_status": "not-found"}
        self.manifest["components"].append(yrpp)
        self.add_baseline("third_party/YRpp/header.h", b"header\n", component=yrpp["path"])
        self.save()
        self.verify()
        yrpp["license_status"] = "MIT"
        self.save()
        with self.assertRaisesRegex(ValueError, "missing component license"):
            self.verify()

    def test_declared_modification_addition_deletion_and_fingerprint(self):
        before = self.verify()["source_fingerprint"]
        self.change("src.cpp", b"upstream line  \nmaintained\n")
        self.change("new.txt", b"new source\n")
        self.assertNotEqual(before, self.verify()["source_fingerprint"])
        self.change("src.cpp", None)
        self.verify()
        self.manifest["local_changes"]["new.txt"]["reason"] = " "
        self.save()
        with self.assertRaisesRegex(ValueError, "requires reason"):
            self.verify()

    def test_local_change_mode(self):
        self.change("run.sh", b"#!/bin/sh\n", mode="100755")
        with self.assertRaisesRegex(ValueError, "mode mismatch"):
            self.verify()
        (self.source / "run.sh").chmod(0o755)
        self.verify()

    def test_new_whitespace_errors_rejected_but_unchanged_upstream_allowed(self):
        for data in (b"upstream line  \nnew line  \n", b"upstream line  \nunchanged\n\n",
                     b"upstream line  \n \tbad indent\n"):
            with self.subTest(data=data):
                self.change("src.cpp", data)
                with self.assertRaisesRegex(ValueError, "whitespace errors"):
                    self.verify()
        self.change("src.cpp", b"upstream line  \nclean edit\n")
        self.verify()

    def test_manifest_whitespace_and_duplicate_keys(self):
        path = self.source / "SOURCES.json"
        path.write_bytes(path.read_bytes().replace(b"{\n", b"{  \n", 1))
        with self.assertRaisesRegex(ValueError, "whitespace errors"):
            self.verify()
        path.write_text('{"format": 1, "format": 1}\n')
        with self.assertRaisesRegex(ValueError, "duplicate manifest key"):
            self.verify()

    def test_original_blob_missing_fails_explicitly(self):
        self.manifest["files"]["src.cpp"]["git_blob"] = "0" * 40
        self.change("src.cpp", b"clean edit\n")
        with self.assertRaisesRegex(ValueError, "original Git blob unavailable"):
            self.verify()

    def test_fresh_clone_uses_head_without_unreachable_original_blob(self):
        original_blob = self.manifest["files"]["src.cpp"]["git_blob"]
        self.change("src.cpp", b"upstream line  \nmaintained\n")
        self.commit()
        with tempfile.TemporaryDirectory() as directory:
            cloned = Path(directory) / "clone"
            self.git("clone", "--no-local", str(self.root), str(cloned))
            old_root, old_source = self.root, self.source
            self.root, self.source = cloned, cloned / "vendor/ra2yrcpp"
            try:
                with patch.object(vendor, "ROOT", cloned):
                    self.assertNotEqual(vendor._git("cat-file", "-e", original_blob, check=False).returncode, 0)
                    self.assertFalse(self.verify()["project_dirty"])
                    self.change("src.cpp", b"upstream line  \nnew bad line  \n")
                    with self.assertRaisesRegex(ValueError, "whitespace errors"):
                        self.verify()
                    (self.source / "src.cpp").write_bytes(b"undeclared tampering\n")
                    with self.assertRaisesRegex(ValueError, "hash mismatch"):
                        self.verify()
            finally:
                self.root, self.source = old_root, old_source

    def test_sources_outside_project_root_use_original_blob_fallback(self):
        self.change("src.cpp", b"upstream line  \nmaintained\n")
        with patch.object(vendor, "ROOT", self.root / "other-project"):
            self.verify()
            with self.assertRaisesRegex(ValueError, "diff_base requires vendor sources inside project ROOT"):
                self.verify(diff_base="HEAD")

    def test_without_git_repository_metadata_is_unknown_and_missing_blob_fails(self):
        git = vendor._git
        with tempfile.TemporaryDirectory() as directory:
            def nonrepository_git(*args, **kwargs):
                kwargs.setdefault("cwd", directory)
                return git(*args, **kwargs)
            with patch.object(vendor, "ROOT", Path(directory)), \
                    patch.object(vendor, "_git", side_effect=nonrepository_git):
                result = self.verify()
                self.assertIsNone(result["project_revision"])
                self.assertIsNone(result["project_dirty"])
                self.change("src.cpp", b"maintained\n")
                with self.assertRaisesRegex(ValueError, "original Git blob unavailable"):
                    self.verify()

    def test_base_blob_is_available_without_original_object(self):
        base = self.commit()
        self.manifest["files"]["src.cpp"]["git_blob"] = "0" * 40
        self.change("src.cpp", b"upstream line  \nclean edit\n")
        self.verify(diff_base=base)
        head = self.commit()
        vendor.check_diff(base, head, self.source)

    def test_diff_import_accepts_baseline_and_catches_committed_maintenance(self):
        (self.root / "anchor").write_text("project\n")
        self.git("add", "anchor")
        self.git("commit", "-qm", "base")
        base = self.git("rev-parse", "HEAD")
        (self.root / ".gitattributes").write_text("/vendor/ra2yrcpp/** -text -whitespace\n")
        imported = self.commit()
        vendor.check_diff(base, imported, self.source)
        self.change("src.cpp", b"upstream line  \nmaintenance  \n")
        edited = self.commit()
        with self.assertRaisesRegex(ValueError, "whitespace errors"):
            vendor.check_diff(imported, edited, self.source)

    def test_raw_cached_diff_accepts_upstream_markers_and_space_indented_json(self):
        (self.root / "anchor").write_text("project\n")
        self.git("add", "anchor")
        self.git("commit", "-qm", "base")
        attributes = Path(vendor.__file__).resolve().parents[1] / ".gitattributes"
        (self.root / ".gitattributes").write_bytes(attributes.read_bytes())
        self.add_baseline("README.md", b"Upstream heading\n=======\nupstream trailing space  \n")
        self.save()
        self.assertIn(b'        "LICENSE"', (self.source / "SOURCES.json").read_bytes())
        self.git("add", ".")
        self.git("diff", "--cached", "--check")
        self.verify()
        # The project-owned manifest and files outside vendor keep their normal gates.
        manifest_path = self.source / "SOURCES.json"
        manifest_path.write_bytes(manifest_path.read_bytes().replace(b"{\n", b"{  \n", 1))
        self.git("add", "vendor/ra2yrcpp/SOURCES.json")
        result = vendor._git("diff", "--cached", "--check", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"SOURCES.json", result.stdout)
        self.save()
        self.git("add", "vendor/ra2yrcpp/SOURCES.json")
        for data, diagnostic in ((b"project bad whitespace  \n", b"trailing whitespace"),
                                 (b"<<<<<<< project\n", b"leftover conflict marker")):
            with self.subTest(data=data):
                (self.root / "owned.txt").write_bytes(data)
                self.git("add", "owned.txt")
                result = vendor._git("diff", "--cached", "--check", check=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(diagnostic, result.stdout)
                self.assertIn(b"owned.txt", result.stdout)

    def test_maintenance_diff_keeps_default_conflict_marker_checks(self):
        attributes = Path(vendor.__file__).resolve().parents[1] / ".gitattributes"
        (self.root / ".gitattributes").write_bytes(attributes.read_bytes())
        base = self.commit()
        self.change("src.cpp", b"upstream line  \nunchanged\n<<<<<<< maintenance\n")
        with self.assertRaisesRegex(ValueError, "leftover conflict marker"):
            self.verify()
        head = self.commit()
        with self.assertRaisesRegex(ValueError, "leftover conflict marker"):
            vendor.check_diff(base, head, self.source)

    def test_invalid_manifest_fields_fail_with_value_error(self):
        valid = copy.deepcopy(self.manifest)
        mutations = [
            lambda m: m.update(format=True),
            lambda m: m.update(baseline_revision="0" * 40),
            lambda m: m["files"]["src.cpp"].update(source_path="../escape"),
            lambda m: m["files"]["src.cpp"].update(component=[]),
            lambda m: m["files"]["src.cpp"].update(mode="120000"),
            lambda m: m["components"][0].update(licenses=["../LICENSE"]),
            lambda m: m["components"].append(copy.deepcopy(m["components"][0])),
            lambda m: m["local_changes"].update({"missing": {"sha256": None, "reason": "remove"}}),
        ]
        for mutate in mutations:
            self.manifest = copy.deepcopy(valid)
            mutate(self.manifest)
            self.save()
            with self.subTest(manifest=self.manifest), self.assertRaises(ValueError):
                self.verify()

    def test_diff_fails_without_base_or_original_blob_for_local_edit(self):
        (self.root / "anchor").write_text("project\n")
        self.git("add", "anchor")
        self.git("commit", "-qm", "base")
        base = self.git("rev-parse", "HEAD")
        self.manifest["files"]["src.cpp"]["git_blob"] = "0" * 40
        self.change("src.cpp", b"clean edit\n")
        head = self.commit()
        with self.assertRaisesRegex(ValueError, "original Git blob unavailable"):
            vendor.check_diff(base, head, self.source)

    def test_diff_manifest_whitespace_is_not_exempt(self):
        base = self.commit()
        path = self.source / "SOURCES.json"
        path.write_bytes(path.read_bytes().replace(b"{\n", b"{  \n", 1))
        head = self.commit()
        with self.assertRaisesRegex(ValueError, "whitespace errors"):
            vendor.check_diff(base, head, self.source)

    def test_diff_checks_deletion_and_manifest(self):
        base = self.commit()
        self.change("src.cpp", None)
        head = self.commit()
        vendor.check_diff(base, head, self.source)
        self.manifest["local_changes"] = {}
        self.save()
        head = self.commit()
        with self.assertRaisesRegex(ValueError, "undeclared vendor deletion"):
            vendor.check_diff(base, head, self.source)


if __name__ == "__main__":
    unittest.main()
