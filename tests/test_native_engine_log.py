"""Compile and run the native log regression when a C++ toolchain exists."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
COMPILER = next((name for name in ("c++", "g++") if shutil.which(name)), None)


@unittest.skipUnless(COMPILER, "a C++17 compiler is required")
class NativeEngineLogTests(unittest.TestCase):
    def test_native_log_checks_pass_and_emit_parseable_samples(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            binary = base / "native_engine_log_test"
            subprocess.run(
                [
                    COMPILER,
                    "-std=c++17",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-pthread",
                    "-I",
                    str(ROOT / "vendor/ra2yrcpp/src"),
                    str(ROOT / "tests/native_engine_log/native_log_test.cpp"),
                    str(ROOT / "vendor/ra2yrcpp/src/native_log.cpp"),
                    "-o",
                    str(binary),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            # The test creates its own output directory and refuses an existing one.
            output = base / "run"
            completed = subprocess.run(
                [str(binary), str(output)],
                check=True,
                capture_output=True,
                text=True,
                timeout=180,
            )
            self.assertIn("all checks passed", completed.stderr)
            samples = [json.loads(line) for line in completed.stdout.splitlines() if line.strip()]
            self.assertEqual(len(samples), 2)
            for sample in samples:
                self.assertEqual(sample["schema_version"], 1)
                self.assertEqual(sample["component"], "engine")
                self.assertIn("mono_ns", sample)
                self.assertNotIn("arguments", sample)


if __name__ == "__main__":
    unittest.main()
