"""Offline display validation; ZIP fingerprints refer only to local fixtures."""
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import warnings
import zipfile

from scripts import game_display


class DisplaySettingsTests(unittest.TestCase):
    def test_legacy_config_and_explicit_source(self):
        for config in ({}, {"display": {}}, {"display": {"backend": "source"}}):
            with self.subTest(config=config):
                self.assertEqual(game_display.settings(config), {"backend": "source"})

    def test_cnc_defaults_and_resolution_bounds(self):
        display = {"backend": "cnc-ddraw", "archive": "/tmp/local-cnc.zip"}
        defaults = {**display, "width": 1280, "height": 720, "window_width": 1280,
                    "window_height": 720, "windowed": True, "border": True,
                    "resizable": True}
        self.assertEqual(game_display.settings({"display": display}), defaults)
        for width, height in ((640, 480), (8192, 8192), (1920, 1080)):
            with self.subTest(width=width, height=height):
                self.assertEqual(game_display.settings({"display": {**display, "width": width, "height": height}}),
                                 {**defaults, "width": width, "height": height,
                                  "window_width": width, "window_height": height})

    def test_schema_rejects_unknown_fields_types_and_ranges(self):
        cnc = {"backend": "cnc-ddraw", "archive": "/tmp/local-cnc.zip"}
        invalid = [None, [], "source", False, {"backend": "unknown"},
                   {"backend": None}, {"backend": []}, {"backend": "source", "width": 1280},
                   {"backend": "source", "archive": "/tmp/a.zip"},
                   {"backend": "source", "windowed": True}, {**cnc, "fullscreen": False},
                   {"backend": "cnc-ddraw"}]
        invalid.extend({**cnc, "archive": value} for value in (None, 5, "", "relative.zip", "C:\\cnc.zip"))
        for key, minimum in (("width", 640), ("height", 480), ("window_width", 320),
                             ("window_height", 320)):
            invalid.extend({**cnc, key: value} for value in (True, False, None, "1280", 1280.0, minimum - 1, 8193))
        invalid.extend({**cnc, key: value} for key in ("windowed", "border", "resizable")
                       for value in ("true", 1, 0, None))
        for value in invalid:
            with self.subTest(display=value), self.assertRaises(ValueError):
                game_display.settings({"display": value})


class DisplayArchiveTests(unittest.TestCase):
    def test_both_pinned_fingerprints_are_verified(self):
        with tempfile.TemporaryDirectory() as root:
            archive = Path(root) / "cnc.zip"
            dll = b"offline test DLL"
            with zipfile.ZipFile(archive, "w") as stream:
                stream.writestr("ddraw.dll", dll)
                stream.writestr("ddraw.ini", b"unused upstream defaults")
            archive_hash = hashlib.sha256(archive.read_bytes()).hexdigest()
            dll_hash = hashlib.sha256(dll).hexdigest()
            with patch.object(game_display, "CNC_ARCHIVE_SHA256", archive_hash), \
                    patch.object(game_display, "CNC_DLL_SHA256", dll_hash):
                self.assertEqual(game_display.archive_dll(archive), dll)
                with patch.object(game_display, "CNC_ARCHIVE_SHA256", "0" * 64), \
                        self.assertRaisesRegex(ValueError, "archive.*fingerprint"):
                    game_display.archive_dll(archive)
                with patch.object(game_display, "CNC_DLL_SHA256", "0" * 64), \
                        self.assertRaisesRegex(ValueError, "DLL.*fingerprint"):
                    game_display.archive_dll(archive)

    def test_archive_requires_one_exact_root_dll_member(self):
        for names in ([], ["other/ddraw.dll"], ["DDRAW.DLL"], ["ddraw.dll", "ddraw.dll"]):
            with self.subTest(names=names), tempfile.TemporaryDirectory() as root:
                archive = Path(root) / "cnc.zip"
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", UserWarning)
                    with zipfile.ZipFile(archive, "w") as stream:
                        for name in names:
                            stream.writestr(name, b"fixture DLL")
                with patch.object(game_display, "CNC_ARCHIVE_SHA256", hashlib.sha256(archive.read_bytes()).hexdigest()), \
                        self.assertRaisesRegex(ValueError, "exactly one ddraw.dll"):
                    game_display.archive_dll(archive)


class DisplayIniTests(unittest.TestCase):
    changes = {"screenwidth": "1280", "screenheight": "720", "allowhiresmodes": "yes"}

    def test_patch_preserves_legacy_bytes_unknown_settings_and_crlf(self):
        original = (b"; legacy \xff\x80\r\n[Video]\r\nScreenWidth=800\r\nScreenHeight=600\r\n"
                    b"AllowHiResModes=no\r\nVideoBackBuffer=no\r\nUserOption = keep ; text\r\n"
                    b"[User]\r\nScreenWidth=42\r\nName=\xd6\xd0\xce\xc4\r\n")
        expected = original.replace(b"ScreenWidth=800", b"ScreenWidth=1280").replace(
            b"ScreenHeight=600", b"ScreenHeight=720").replace(b"AllowHiResModes=no", b"AllowHiResModes=yes")
        actual = game_display.patch_video(original, self.changes)
        self.assertEqual(actual, expected)
        self.assertEqual(game_display.ini_values(actual)["user"]["screenwidth"], "42")
        self.assertNotIn(b"\n", actual.replace(b"\r\n", b""))

    def test_patch_preserves_unrelated_unterminated_final_line(self):
        original = (b"[Video]\r\nScreenWidth=800\r\nScreenHeight=600\r\nAllowHiResModes=no\r\n"
                    b"[User]\r\nName=\xff\x80")
        expected = original.replace(b"ScreenWidth=800", b"ScreenWidth=1280").replace(
            b"ScreenHeight=600", b"ScreenHeight=720").replace(b"AllowHiResModes=no", b"AllowHiResModes=yes")
        self.assertEqual(game_display.patch_video(original, self.changes), expected)

    def test_empty_patch_is_byte_preserving(self):
        for original in (b"[User]\nName=\xff", b"[Video]\r\nScreenWidth=800", b""):
            with self.subTest(original=original):
                self.assertEqual(game_display.patch_video(original, {}), original)

    def test_inserts_missing_video_keys_and_removes_originally_absent_key(self):
        original = b"[User]\r\nName=\xff"
        actual = game_display.patch_video(original, self.changes)
        self.assertTrue(actual.startswith(original + b"\r\n[Video]\r\n"))
        self.assertEqual(game_display.ini_values(actual)["video"], self.changes)
        restored = game_display.patch_video(actual, {key: None for key in self.changes})
        self.assertEqual(game_display.ini_values(restored).get("video"), {})
        self.assertIn(original, restored)

    def test_parser_rejects_ambiguous_or_invalid_ini(self):
        invalid = (b"not an INI", b"[Video]\na=1\na=2\n", b"[Video]\n[video]\n",
                   b"[DEFAULT]\na=1\n[Video]\n", b"[Video]\nScreenWidth=1\nscreenwidth=2\n",
                   b"[Video]\nScreenWidth:800\nScreenHeight=600\n")
        for data in invalid:
            with self.subTest(data=data), self.assertRaises(ValueError):
                game_display.ini_values(data)
            with self.subTest(patch=data), self.assertRaises(ValueError):
                game_display.patch_video(data, self.changes)

    def test_managed_verification_ignores_other_settings_but_rejects_tampering(self):
        data = b"[Video]\nScreenWidth=1280\nScreenHeight=720\nAllowHiResModes=YES\nOther=custom\n[User]\nName=\xff"
        entry = {"managed_values": self.changes}
        game_display.verify_managed_ini(data, entry)
        game_display.verify_managed_ini(data.replace(b"custom", b"changed"), entry)
        for key, value in ((b"ScreenWidth", b"1280"), (b"ScreenHeight", b"720"), (b"AllowHiResModes", b"YES")):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "Managed RA2MD.INI"):
                game_display.verify_managed_ini(data.replace(key + b"=" + value, key + b"=tampered"), entry)
        for expected in (None, [], {"other": "x"}, {"screenwidth": 1280}):
            with self.subTest(expected=expected), self.assertRaises(ValueError):
                game_display.verify_managed_ini(data, {"managed_values": expected})

    def test_window_size_and_fullscreen_are_configurable(self):
        display = {"backend": "cnc-ddraw", "archive": "/tmp/local-cnc.zip",
                   "width": 1600, "height": 900, "window_width": 960,
                   "window_height": 540, "windowed": False, "border": False,
                   "resizable": False}
        resolved = game_display.settings({"display": display})
        sections = game_display.ini_values(game_display.wrapper_ini(resolved))
        self.assertEqual(sections["ddraw"]["windowed"], "false")
        self.assertEqual(sections["ddraw"]["fullscreen"], "true")
        self.assertEqual(sections["ddraw"]["border"], "false")
        self.assertEqual((sections["ddraw"]["width"], sections["ddraw"]["height"]), ("960", "540"))
        self.assertEqual(sections["ddraw"]["resizable"], "false")

    def test_wrapper_exact_executable_profile_and_compatibility(self):
        raw = game_display.wrapper_ini({"width": 1280, "height": 720})
        self.assertNotIn(b"\n", raw.replace(b"\r\n", b""))
        sections = game_display.ini_values(raw)
        self.assertEqual(set(sections), {"ddraw", "gamemd-spawn-ra2yrcpp"})
        self.assertEqual(sections["ddraw"], {
            "windowed": "true", "fullscreen": "false", "border": "true", "width": "1280", "height": "720",
            "renderer": "auto", "noactivateapp": "true", "savesettings": "0",
            "resizable": "true"})
        self.assertEqual(sections["gamemd-spawn-ra2yrcpp"], {
            "checkfile": ".\\blowfish.dll", "nonexclusive": "false", "tshack": "true", "noactivateapp": "true",
            "adjmouse": "true", "maxfps": "60", "minfps": "-1", "maintas": "false", "boxing": "false",
            "singlecpu": "false", "savesettings": "0"})
        # The runtime pins each seat to its own core; the wrapper must not force CPU 0.
        self.assertEqual(sections["gamemd-spawn-ra2yrcpp"]["singlecpu"], "false")
        self.assertNotIn("singlecpu", sections["ddraw"])


if __name__ == "__main__":
    unittest.main()
