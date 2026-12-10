"""Platform selection for WSL interop and native Windows."""
from __future__ import annotations

import subprocess
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ra2yr_agent.runtime import platform as runtime_platform  # noqa: E402
from scripts import prepare_game  # noqa: E402


class WindowsModeTests(unittest.TestCase):
    def test_windows_path_is_identity_on_native_windows(self):
        with patch.object(runtime_platform, "is_windows", return_value=True):
            self.assertEqual(runtime_platform.windows_path(r"C:\Games\RA2YR"), r"C:\Games\RA2YR")
            self.assertTrue(runtime_platform.is_absolute_path(r"D:\Games"))
            self.assertTrue(runtime_platform.is_absolute_path(r"\\server\share\game"))
            self.assertFalse(runtime_platform.is_absolute_path(r"relative\game"))

    def test_windows_path_uses_wslpath_in_wsl(self):
        with patch.object(runtime_platform, "is_windows", return_value=False), \
                patch.object(runtime_platform.subprocess, "check_output",
                             return_value="D:\\Games\\RA2YR\n") as output:
            self.assertEqual(runtime_platform.windows_path("/mnt/d/Games/RA2YR"),
                             r"D:\Games\RA2YR")
        self.assertEqual(output.call_args.args[0], ["wslpath", "-w", "/mnt/d/Games/RA2YR"])
        self.assertIs(output.call_args.kwargs["stdin"], subprocess.DEVNULL)

    def test_native_windows_resolves_system_tools_from_path(self):
        with patch.object(runtime_platform, "is_windows", return_value=True), \
                patch.object(runtime_platform.shutil, "which",
                             return_value=r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"), \
                patch.object(runtime_platform.Path, "is_file", return_value=True):
            self.assertTrue(runtime_platform.powershell_executable().endswith("powershell.exe"))
            self.assertTrue(runtime_platform.powershell_available())
        with patch.object(runtime_platform, "is_windows", return_value=True), \
                patch.object(runtime_platform.shutil, "which", return_value=None):
            self.assertEqual(runtime_platform.taskkill_executable(), "taskkill.exe")

    def test_read_config_accepts_native_windows_absolute_paths(self):
        with tempfile.TemporaryDirectory() as root:
            config = Path(root) / "game.json"
            config.write_text(
                '{"source_dir":"D:\\\\Steam\\\\RA2YR","target_dir":"D:\\\\Games\\\\instance",'
                '"spawner_archive":"D:\\\\Downloads\\\\yr-patches.zip",'
                '"map_file":"D:\\\\Downloads\\\\duel.map",'
                '"artifacts_dir":"C:\\\\ra2yr-agent\\\\artifacts",'
                '"windows_python":"python.exe"}', encoding="utf-8")
            with patch.object(runtime_platform, "is_windows", return_value=True):
                document = prepare_game.read_config(config)
            self.assertEqual(document["source_dir"], r"D:\Steam\RA2YR")


if __name__ == "__main__":
    unittest.main()
