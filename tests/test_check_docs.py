"""Markdown link, anchor and generated-document checks."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import tempfile
import unittest
from pathlib import Path

from scripts import check_docs


class CheckDocsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.docs = self.root / "docs"
        self.docs.mkdir()

    def write(self, name, text):
        path = self.docs / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def errors(self, path):
        return check_docs.check_file(path, self.root)

    def test_valid_relative_link_and_anchor(self):
        self.write("target.md", "# Target\n\n## 配置 开关\n\n## Same\n\n## Same\n")
        source = self.write("source.md", "[target](target.md#配置-开关)\n"
                                          "[second](target.md#same-1)\n"
                                          "[external](https://example.com)\n"
                                          "[image](target.md)\n")
        self.assertEqual(self.errors(source), [])

    def test_missing_target_and_anchor_are_reported_with_line_numbers(self):
        target = self.write("target.md", "# Target\n")
        source = self.write("source.md", "# Source\n\n"
                                          "[missing](missing.md)\n"
                                          "[bad anchor](target.md#nope)\n")
        errors = self.errors(source)
        self.assertEqual({(line, message) for _, line, message in errors},
                         {(3, "missing link target: missing.md"),
                          (4, "missing anchor: target.md#nope")})
        self.assertEqual(errors[0][0], source)
        self.assertTrue(target.is_file())

    def test_fenced_code_and_inline_code_are_ignored(self):
        source = self.write("source.md", "```bash\n[missing](missing.md)\n```\n"
                                         "Use `[missing](missing.md)` as an example.\n"
                                         "[real](missing.md)\n")
        errors = self.errors(source)
        self.assertEqual([(line, message) for _, line, message in errors],
                         [(5, "missing link target: missing.md")])

    def test_explicit_anchor_and_absolute_root_link(self):
        target = self.write("target.md", "# Target\n\n<a id=\"custom\"></a>\n")
        source = self.write("source.md", "[custom](target.md#custom)\n"
                                          "[root](/docs/target.md)\n")
        self.assertEqual(self.errors(source), [])

    def test_non_markdown_anchor_is_not_resolved(self):
        (self.docs / "data.bin").write_bytes(b"x")
        source = self.write("source.md", "[line](data.bin#L10)\n")
        self.assertEqual(self.errors(source), [])

    def test_directory_link_is_allowed(self):
        (self.docs / "sub").mkdir()
        source = self.write("source.md", "[sub](sub)\n")
        self.assertEqual(self.errors(source), [])

    def test_main_reports_json_and_respects_skip_generated(self):
        self.write("source.md", "[missing](missing.md)\n")
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = check_docs.main(["--root", str(self.root), "--skip-generated", "--json"])
        self.assertEqual(code, 1)
        payload = json.loads(stdout.getvalue())
        self.assertFalse(payload["ok"])
        self.assertTrue(payload["generated"])
        self.assertFalse(payload["generated_checked"])
        self.assertEqual(payload["errors"][0]["message"], "missing link target: missing.md")
        self.assertEqual(stderr.getvalue(), "")

    def test_main_passes_when_all_links_resolve(self):
        self.write("source.md", "# Source\n\n[target](target.md)\n")
        self.write("target.md", "# Target\n")
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = check_docs.main(["--root", str(self.root), "--skip-generated"])
        self.assertEqual(code, 0)
        self.assertIn("PASS:", stdout.getvalue())
        self.assertEqual(stderr.getvalue(), "")

    def test_markdown_files_skip_vendor_and_build(self):
        for name in ("docs.md", "vendor/x.md", "build/y.md", "node_modules/z.md"):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("# x\n", encoding="utf-8")
        found = [path.relative_to(self.root).as_posix() for path in check_docs.markdown_files(self.root)]
        self.assertEqual(found, ["docs.md"])

    def test_generated_document_failure_is_included(self):
        script = self.root / "scripts" / "gen_action_docs.py"
        script.parent.mkdir(parents=True)
        script.write_text("import sys\nsys.stderr.write('stale catalog')\nsys.exit(1)\n",
                          encoding="utf-8")
        self.write("source.md", "# Source\n")
        errors = check_docs.check_generated(self.root)
        self.assertEqual(len(errors), 1)
        self.assertIn("stale catalog", errors[0][2])


if __name__ == "__main__":
    unittest.main()
