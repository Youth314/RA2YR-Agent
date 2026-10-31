"""Compile-time regression coverage for repair toggle queue parity."""

from __future__ import annotations

from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class RepairToggleLogicTests(unittest.TestCase):
    def test_pending_toggles_project_requested_state(self):
        with tempfile.TemporaryDirectory() as temporary:
            binary = Path(temporary) / "repair-toggle-logic"
            subprocess.run(
                [
                    "c++",
                    "-std=c++17",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-I",
                    str(ROOT / "vendor/ra2yrcpp/src"),
                    str(ROOT / "tests/repair_toggle_logic.cpp"),
                    "-o",
                    str(binary),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            subprocess.run([str(binary)], check=True, capture_output=True, text=True)


if __name__ == "__main__":
    unittest.main()
