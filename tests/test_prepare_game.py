"""Path and file safety checks without Windows or game resources."""
from contextlib import contextmanager, ExitStack
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from scripts import game_display, prepare_game


class PrepareSafetyTests(unittest.TestCase):
    def test_existing_target_is_preserved(self):
        with tempfile.TemporaryDirectory() as root:
            source, target = Path(root) / "source", Path(root) / "target"
            source.mkdir()
            target.mkdir()
            marker = target / "keep"
            marker.write_text("user data")
            with self.assertRaises(ValueError):
                prepare_game.validate_target(source, target)
            self.assertEqual(marker.read_text(), "user data")

    def test_rejects_nested_target_and_symlink_alias(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            source = base / "source"
            source.mkdir()
            alias = base / "alias"
            alias.symlink_to(source, target_is_directory=True)
            for target in (source / "child", alias / "child", alias, base):
                with self.subTest(target=target), self.assertRaises(ValueError):
                    prepare_game.validate_target(source, target)

    def test_rejects_target_that_contains_protected_input(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            source, protected = base / "source", base / "protected"
            source.mkdir()
            protected.mkdir()
            with self.assertRaises(ValueError):
                prepare_game.validate_target(source, protected / "child", (protected,))

    def test_hardlink_and_copy_have_distinct_semantics(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            source = base / "resource.mix"
            source.write_bytes(b"immutable resource")
            linked, copied = base / "linked.mix", base / "copied.mix"
            prepare_game.transfer(source, linked, link=True)
            prepare_game.transfer(source, copied)
            self.assertTrue(source.samefile(linked))
            self.assertFalse(source.samefile(copied))
            self.assertEqual(source.read_bytes(), copied.read_bytes())

    def test_writes_and_transfers_refuse_overwrite(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            source, target = base / "source", base / "target"
            source.write_bytes(b"new")
            target.write_bytes(b"keep")
            with self.assertRaises(FileExistsError):
                prepare_game.write_exclusive(target, b"changed")
            with self.assertRaises(ValueError):
                prepare_game.transfer(source, target)
            self.assertEqual(target.read_bytes(), b"keep")

    def test_rejects_empty_or_unexpected_config_fields(self):
        with tempfile.TemporaryDirectory() as root:
            config = Path(root) / "config.json"
            for data in ({}, {"source_dir": ""}, []):
                config.write_text(json.dumps(data))
                with self.subTest(data=data), self.assertRaises(ValueError):
                    prepare_game.read_config(config)

    def test_maps_dir_config_accepts_omission_empty_and_absolute_wsl_paths(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            config = base / "config.json"
            required = {
                "source_dir": str(base / "source"),
                "target_dir": str(base / "target"),
                "spawner_archive": str(base / "spawner.zip"),
                "map_file": str(base / "duel.map"),
                "artifacts_dir": str(base / "artifacts"),
                "windows_python": r"C:\Python311\python.exe",
            }
            for optional in ({}, {"maps_dir": ""}, {"maps_dir": str(base / "missing-maps")},
                             {"maps_dir": "/mnt/c/Maps"}):
                data = {**required, **optional}
                config.write_text(json.dumps(data))
                with self.subTest(optional=optional):
                    self.assertEqual(prepare_game.read_config(config), data)

    def test_maps_dir_config_rejects_wrong_types_and_relative_or_windows_paths(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            config = base / "config.json"
            required = {
                "source_dir": str(base / "source"),
                "target_dir": str(base / "target"),
                "spawner_archive": str(base / "spawner.zip"),
                "map_file": str(base / "duel.map"),
                "artifacts_dir": str(base / "artifacts"),
                "windows_python": r"C:\Python311\python.exe",
            }
            for maps_dir in (None, False, 0, [], {}, "maps", "./maps", "../maps", " ",
                             r"C:\Maps", r"\\server\maps"):
                config.write_text(json.dumps({**required, "maps_dir": maps_dir}))
                with self.subTest(maps_dir=maps_dir), self.assertRaisesRegex(ValueError, "maps_dir"):
                    prepare_game.read_config(config)

    def test_rejects_artifacts_without_current_vendor_fingerprint(self):
        for fingerprint in (None, "different-source"):
            with self.subTest(fingerprint=fingerprint), tempfile.TemporaryDirectory() as root:
                base = Path(root)
                source, artifacts, target = base / "source", base / "artifacts", base / "target"
                source.mkdir()
                artifacts.mkdir()
                archive, map_file = base / "spawner.zip", base / "map.ini"
                archive.write_bytes(b"archive")
                map_file.write_bytes(b"[Map]\n[Basic]\n")
                manifest = {"source_revision": "baseline", "files": {}}
                if fingerprint is not None:
                    manifest["source_fingerprint"] = fingerprint
                (artifacts / "manifest.json").write_text(json.dumps(manifest))
                config = {"source_dir": str(source), "target_dir": str(target),
                          "spawner_archive": str(archive), "map_file": str(map_file),
                          "artifacts_dir": str(artifacts), "windows_python": "unused"}
                info = {"source_revision": "baseline", "source_fingerprint": "current"}
                with patch.object(prepare_game, "SPAWNER_ARCHIVE_SHA256", prepare_game.sha256(archive)), \
                        patch.object(prepare_game.vendor_sources, "verify_vendor", return_value=info):
                    with self.assertRaisesRegex(ValueError, "current vendor"):
                        prepare_game.prepare(config)
                self.assertFalse(target.exists())

    def test_repair_regenerates_only_this_scripts_own_files(self):
        record = {"files": [
            {"file": "spawn.ini", "method": "generated", "sha256": "old"},
            {"file": "gm.dll", "method": "copy", "sha256": "kept"},
        ]}
        with tempfile.TemporaryDirectory() as root:
            target = Path(root)
            (target / "spawn.ini").write_text("edited by hand\n")
            (target / "gm.dll").write_text("game file\n")
            record["files"][1]["sha256"] = prepare_game.sha256(target / "gm.dll")
            with self.assertRaisesRegex(ValueError, "Modified since preparation: spawn.ini"):
                prepare_game.verify_existing(target, record)
            # The edited file no longer blocks the update; build_target rewrites it.
            missing, extras = prepare_game.verify_existing(target, record, repair_generated=True)
            self.assertEqual((missing, extras), ([], []))
            (target / "gm.dll").write_text("tampered\n")
            with self.assertRaisesRegex(ValueError, "Modified since preparation: gm.dll"):
                prepare_game.verify_existing(target, record, repair_generated=True)

    def test_spawn_defaults_render_every_supported_setting(self):
        text = prepare_game.spawn_config({})
        self.assertTrue(text.startswith("[Settings]\n"))
        for line in ("Name=Agent", "AIPlayers=1", "AIDifficulty=1", "Seed=1",
                     "ShortGame=True", "Bases=True", "MCVRedeploy=True",
                     "Crates=False", "MultiEngineer=True", "Superweapons=True",
                     "HarvesterTruce=False", "BridgeDestroy=True",
                     "AlliesAllowed=False", "FogOfWar=No", "Side=1"):
            with self.subTest(line=line):
                self.assertIn(line + "\n", text)
        # The human takes colour 1 by default, so the AI slot skips it.
        self.assertTrue(text.endswith("[HouseHandicaps]\nMulti2=1\n"
                                      "[HouseCountries]\nMulti2=1\n"
                                      "[HouseColors]\nMulti2=0\n"))
        self.assertIn("PlayerCount=1\n", text)
        for key in ("SidebarHack=Yes", "ReconnectTimeout=1400", "Protocol=0",
                    "FrameSendRate=2", "AINamesByDifficulty=Yes",
                    "Observer.ShowAIOnSidebar=Yes", "SpecialHouseIsAlly=No",
                    "DefeatedBecomesObserver=Yes"):
            with self.subTest(key=key):
                self.assertIn(key + "\n", text)

    def test_spawn_writes_one_handicap_slot_per_ai(self):
        text = prepare_game.spawn_config({"spawn": {"ai_players": 3, "ai_difficulty": 0}})
        self.assertTrue(text.endswith("[HouseHandicaps]\nMulti2=0\nMulti3=0\nMulti4=0\n"
                                      "[HouseCountries]\nMulti2=1\nMulti3=1\nMulti4=1\n"
                                      "[HouseColors]\nMulti2=0\nMulti3=2\nMulti4=3\n"))

        none = prepare_game.spawn_config({"spawn": {"ai_players": 0}})
        self.assertNotIn("[HouseHandicaps]", none)
        self.assertIn("AIPlayers=0\n", none)
        self.assertIn("AlliesAllowed=False\n", none)
        self.assertNotIn("[HouseColors]", none)

    def test_spawn_locations_follow_the_map_starting_points(self):
        map_bytes = (b"[Header]\nNumberStartingPoints=2\n\n[Waypoints]\n"
                     b"0=64110\n1=80034\n20=30084\n")
        text = prepare_game.spawn_config({}, map_bytes)
        # One human plus one AI, in slot order.
        self.assertIn("[SpawnLocations]\nMulti1=0\nMulti2=1\n", text)

        single = prepare_game.spawn_config({}, b"[Header]\nNumberStartingPoints=1\n"
                                               b"\n[Waypoints]\n0=64110\n")
        self.assertIn("[SpawnLocations]\nMulti1=0\n", single)
        self.assertNotIn("Multi2=", single.split("[SpawnLocations]")[1])

        # No map data at all means the game picks the positions itself.
        self.assertNotIn("[SpawnLocations]", prepare_game.spawn_config({}))

    def test_explicit_slots_render_houses_spawns_and_teams(self):
        config = {"spawn": {"players": [
            {"type": "agent", "country": 0, "color": 3, "team": 1, "start": 0},
            {"type": "computer", "country": 8, "color": 4, "team": 1,
             "start": 1, "difficulty": 0},
            {"type": "empty"},
            {"type": "computer", "country": 9, "color": 5, "team": 2,
             "start": 2, "difficulty": 2},
        ]}}
        map_bytes = (b"[Header]\nNumberStartingPoints=3\n\n"
                     b"[Waypoints]\n0=1\n1=2\n2=3\n")
        text = prepare_game.spawn_config(config, map_bytes)
        self.assertIn("PlayerCount=1\n", text)
        self.assertIn("AIPlayers=2\n", text)
        self.assertIn("Side=0\n", text)
        self.assertIn("Color=3\n", text)
        self.assertIn("[HouseHandicaps]\nMulti2=0\nMulti3=2\n", text)
        self.assertIn("[HouseCountries]\nMulti2=8\nMulti3=9\n", text)
        self.assertIn("[HouseColors]\nMulti2=4\nMulti3=5\n", text)
        # The empty slot takes no id, so the second computer is Multi3.
        self.assertIn("[SpawnLocations]\nMulti1=0\nMulti2=1\nMulti3=2\n", text)
        self.assertIn("[Multi1_Alliances]\nHouseAllyOne=1\n", text)
        self.assertIn("[Multi2_Alliances]\nHouseAllyOne=0\n", text)
        self.assertNotIn("[Multi3_Alliances]", text)

    def test_slot_list_is_validated(self):
        def players(*entries):
            return {"spawn": {"players": list(entries)}}

        agent = {"type": "agent"}
        computer = {"type": "computer", "color": 1, "start": 1}
        cases = [
            (players(), "nonempty"),
            (players(computer), "exactly one agent"),
            (players(agent, {"type": "agent", "color": 1, "start": 1}),
             "exactly one agent"),
            (players(agent, dict(computer, color=0)), "duplicate color"),
            (players(agent, dict(computer, start=0)), "duplicate start"),
            (players(agent, {"type": "player"}), "type must be one of"),
            (players(agent, dict(computer, country=10)), "country must be an integer"),
            (players(agent, dict(computer, color=8)), "color must be an integer"),
            (players(agent, dict(computer, team=5)), "team must be an integer"),
            (players(agent, dict(computer, difficulty=3)), "difficulty must be an integer"),
            (players(agent, {"type": "computer", "colour": 1}), "unknown field"),
        ]
        for config, message in cases:
            with self.subTest(message=message), \
                    self.assertRaisesRegex(ValueError, message):
                prepare_game.spawn_players(config)

        too_many = players(agent, *[{"type": "empty"} for _ in range(8)])
        with self.assertRaisesRegex(ValueError, "at most 8"):
            prepare_game.spawn_players(too_many)

    def test_only_rewrites_the_named_files_and_carries_the_rest(self):
        """A settings-only update skips the full rewrite and keeps other entries."""
        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / "target"
            target.mkdir()
            (target / "spawn.ini").write_bytes(b"old")
            (target / "ra2yrcpp.json").write_bytes(b'{"port": 1}')

            previous = {"files": [
                {"file": "spawn.ini", "role": "runtime-config", "method": "generated",
                 "sha256": prepare_game.sha256(target / "spawn.ini")},
                {"file": "ra2yrcpp.json", "role": "runtime-config", "method": "generated",
                 "sha256": prepare_game.sha256(target / "ra2yrcpp.json")},
                {"file": "ddraw.ini", "role": "display", "method": "generated", "sha256": "x"},
            ]}
            written = []

            class RecordingWriter:
                def bytes(self, name, data):
                    written.append(name)
                    (target / name).write_bytes(data)
                    return prepare_game.sha256(target / name)

                def copy(self, name, source):  # pragma: no cover - not reached
                    raise AssertionError(f"unexpected copy of {name}")

                def link(self, name, source):  # pragma: no cover - not reached
                    raise AssertionError(f"unexpected link of {name}")

                def keep(self, name):  # pragma: no cover - not reached
                    raise AssertionError(f"unexpected keep of {name}")

                def generate(self, name, build):  # pragma: no cover - not reached
                    raise AssertionError(f"unexpected generate of {name}")

            ctx = {"source": Path(root), "target": target, "artifacts": Path(root),
                   "mixes": [], "game_inputs": ["only"], "display_plan": [],
                   "archive": None, "build": {"files": []}, "map_data": b"",
                   "config": {}, "map_file": str(target / "spawnmap.ini")}
            entries = prepare_game.build_target(ctx, RecordingWriter(), previous,
                                                only={"spawn.ini"})

            self.assertEqual(written, ["spawn.ini"])
            self.assertEqual((target / "spawn.ini").read_bytes(),
                             prepare_game.spawn_config({}, b"").replace("\n", "\r\n").encode())
            self.assertEqual([entry["file"] for entry in entries],
                             ["ra2yrcpp.json", "ddraw.ini", "spawn.ini"])
            self.assertEqual(entries[0], previous["files"][1])
            self.assertEqual(entries[1], previous["files"][2])

    def test_spawn_overrides_apply_to_bools_text_and_integers(self):
        text = prepare_game.spawn_config({"spawn": {
            "name": "Tester", "color": 3, "seed": 42, "bases": False,
            "crates": True, "superweapons": False, "ai_difficulty": 2}})
        for line in ("Name=Tester", "Color=3", "Seed=42", "Bases=False",
                     "Crates=True", "Superweapons=False", "AIDifficulty=2"):
            with self.subTest(line=line):
                self.assertIn(line + "\n", text)

    def test_spawn_rejects_values_the_spawner_would_misread(self):
        for spawn, message in (
            ({"crates": 1}, "crates must be true or false"),
            ({"crates": "Off"}, "crates must be true or false"),
            ({"name": ""}, "name must be a nonempty string"),
            ({"name": "x" * 40}, "name must be at most 39"),
            ({"name": "a\nb"}, "name must be a single line"),
            ({"color": 9}, "color must be between 0 and 8"),
            ({"ai_difficulty": 3}, "ai_difficulty must be between 0 and 2"),
            ({"seed": -1}, "seed must be between 0 and 2147483647"),
            ({"unknown": True}, "unknown spawn setting"),
        ):
            with self.subTest(spawn=spawn), self.assertRaisesRegex(ValueError, message):
                prepare_game.spawn_config({"spawn": spawn})

    def test_powershell_literal_escapes_single_quotes(self):
        self.assertEqual(prepare_game.quote("a'b"), "'a''b'")

    def test_update_requires_a_regular_existing_directory(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            source = base / "source"
            source.mkdir()
            for target in (base / "missing", base / "file", base / "alias"):
                if target.name == "file":
                    target.write_text("data")
                if target.name == "alias":
                    target.symlink_to(base / "missing", target_is_directory=True)
                with self.subTest(target=target.name), self.assertRaises(ValueError):
                    prepare_game.validate_target(source, target, existing=True)
            existing = base / "target"
            existing.mkdir()
            prepare_game.validate_target(source, existing, existing=True)

    def _prepared_directory(self, base):
        target = base / "target"
        target.mkdir()
        (target / "copied.dll").write_bytes(b"binary")
        resource = base / "resource.mix"
        resource.write_bytes(b"resource")
        os.link(resource, target / "linked.mix")
        record = {"files": [
            {"file": "copied.dll", "method": "copy", "sha256": prepare_game.sha256(target / "copied.dll")},
            {"file": "linked.mix", "method": "hardlink", "source": str(resource), "size_bytes": 8},
        ]}
        return target, record

    def test_verification_rejects_modified_recorded_files(self):
        with tempfile.TemporaryDirectory() as root:
            target, record = self._prepared_directory(Path(root))
            prepare_game.verify_existing(target, record)
            (target / "copied.dll").write_bytes(b"tampered")
            with self.assertRaisesRegex(ValueError, "Modified since preparation"):
                prepare_game.verify_existing(target, record)

    def test_verification_rejects_a_broken_hardlink(self):
        with tempfile.TemporaryDirectory() as root:
            target, record = self._prepared_directory(Path(root))
            linked = target / "linked.mix"
            linked.unlink()
            linked.write_bytes(b"resource")
            with self.assertRaisesRegex(ValueError, "prepared hardlink"):
                prepare_game.verify_existing(target, record)

    def test_verification_reports_missing_and_unrecognized_files(self):
        with tempfile.TemporaryDirectory() as root:
            target, record = self._prepared_directory(Path(root))
            (target / "copied.dll").unlink()
            (target / "ra2yrcpp.log").write_text("written by the game")
            missing, extras = prepare_game.verify_existing(target, record)
            self.assertEqual(missing, ["copied.dll"])
            self.assertEqual(extras, ["ra2yrcpp.log"])

    def test_update_writer_keeps_identical_content_and_leaves_no_temporary(self):
        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / "target"
            target.mkdir()
            writer = prepare_game.TargetWriter(target, replace=True)
            writer.bytes("config.ini", b"same")
            writer.bytes("config.ini", b"same")
            writer.bytes("config.ini", b"changed")
            self.assertEqual(writer.created, ["config.ini"])
            self.assertEqual(writer.unchanged, ["config.ini"])
            self.assertEqual(writer.replaced, ["config.ini"])
            self.assertEqual((target / "config.ini").read_bytes(), b"changed")
            self.assertEqual(sorted(path.name for path in target.iterdir()), ["config.ini"])

    def test_update_writer_preserves_preexisting_temporary_files(self):
        with tempfile.TemporaryDirectory() as root:
            target = Path(root)
            (target / "ddraw.dll").write_bytes(b"old")
            temp = target / "ddraw.dll.updating"
            temp.write_bytes(b"user data")
            writer = prepare_game.TargetWriter(target, replace=True)
            with self.assertRaisesRegex(ValueError, "existing update temporary"):
                writer.bytes("ddraw.dll", b"new")
            self.assertEqual(temp.read_bytes(), b"user data")
            self.assertEqual((target / "ddraw.dll").read_bytes(), b"old")

    def test_create_writer_refuses_to_overwrite(self):
        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / "target"
            target.mkdir()
            (target / "keep.bin").write_bytes(b"user data")
            writer = prepare_game.TargetWriter(target, replace=False)
            with self.assertRaises(FileExistsError):
                writer.bytes("keep.bin", b"new")
            self.assertEqual((target / "keep.bin").read_bytes(), b"user data")
            self.assertEqual(writer.created, [])

    def test_create_writer_generates_and_refuses_to_regenerate(self):
        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / "target"
            target.mkdir()
            writer = prepare_game.TargetWriter(target, replace=False)
            writer.generate("generated.exe", lambda path: path.write_bytes(b"produced"))
            self.assertEqual((target / "generated.exe").read_bytes(), b"produced")
            self.assertEqual(writer.created, ["generated.exe"])
            with self.assertRaises(ValueError):
                writer.generate("generated.exe", lambda path: path.write_bytes(b"again"))
            self.assertEqual((target / "generated.exe").read_bytes(), b"produced")

    def _launcher_directory(self, base):
        target = base / "target"
        (target / "_setup").mkdir(parents=True)
        (target / "gamemd-spawn.exe").write_bytes(b"spawner")
        (target / "addscn.exe").write_bytes(b"addscn")
        (target / "_setup/patch_gamemd.py").write_bytes(b"patch tool")
        (target / "_setup/patches.txt").write_bytes(b"patches")
        (target / "_setup/patch.stdout.txt").write_bytes(b"")
        (target / "_setup/patch.stderr.txt").write_bytes(b"log")
        launcher = target / prepare_game.LAUNCHER
        launcher.write_bytes(b"patched spawner")
        record = {"files": [{"file": prepare_game.LAUNCHER, "method": "generated",
                             "sha256": prepare_game.sha256(launcher),
                             "inputs": [{"file": name, "sha256": prepare_game.sha256(target / name)}
                                        for name in prepare_game.LAUNCHER_INPUTS]}]}
        return target, record

    def test_loader_is_kept_when_recorded_inputs_are_unchanged(self):
        with tempfile.TemporaryDirectory() as root:
            target, record = self._launcher_directory(Path(root))
            writer = prepare_game.TargetWriter(target, replace=True)
            with patch.object(prepare_game, "patch_loader") as patched:
                entry = prepare_game.loader_entry({"target": target}, writer, record)
            patched.assert_not_called()
            self.assertEqual(entry["inputs"], record["files"][0]["inputs"])
            self.assertEqual(entry["sha256"], record["files"][0]["sha256"])
            self.assertIn(prepare_game.LAUNCHER, writer.unchanged)

    def test_loader_is_regenerated_when_an_input_changes(self):
        with tempfile.TemporaryDirectory() as root:
            target, record = self._launcher_directory(Path(root))
            (target / "addscn.exe").write_bytes(b"new addscn")
            writer = prepare_game.TargetWriter(target, replace=True)
            produced = b"re-patched spawner"
            with patch.object(prepare_game, "patch_loader",
                              side_effect=lambda ctx, output: output.write_bytes(produced)) as patched:
                entry = prepare_game.loader_entry({"target": target}, writer, record)
            patched.assert_called_once()
            self.assertEqual((target / prepare_game.LAUNCHER).read_bytes(), produced)
            self.assertEqual(entry["sha256"], prepare_game.sha256(target / prepare_game.LAUNCHER))
            self.assertNotEqual(entry["inputs"], record["files"][0]["inputs"])
            self.assertEqual(writer.replaced, [prepare_game.LAUNCHER])

    def _preparation_inputs(self, base):
        source = base / "source"
        source.mkdir()
        for name in ("gamemd.exe", "BINKW32.DLL", "Blowfish.dll", "ddraw.dll", "DDrawCompat.ini", "RA2MD.INI"):
            (source / name).write_bytes(b"install " + name.encode())
        (source / "ra2.mix").write_bytes(b"mix data")
        artifacts = base / "artifacts"
        artifacts.mkdir()
        files = {}
        for name in ("libra2yrcpp.dll", "ra2yrcppcli.exe", "addscn.exe"):
            (artifacts / name).write_bytes(b"built " + name.encode())
            files[name] = {"sha256": prepare_game.sha256(artifacts / name)}
        (artifacts / "manifest.json").write_text(json.dumps(
            {"source_revision": "baseline", "source_fingerprint": "current", "files": files}))
        archive = base / "spawner.zip"
        with zipfile.ZipFile(archive, "w") as stream:
            stream.writestr("release/cncnet/gamemd-spawn.exe", b"spawner")
            stream.writestr("release/cncnet/cncnet5.dll", b"cncnet")
        map_file = base / "map.ini"
        map_file.write_bytes(b"[Map]\n[Basic]\n")
        config = {"source_dir": str(source), "target_dir": str(base / "target"),
                  "spawner_archive": str(archive), "map_file": str(map_file),
                  "artifacts_dir": str(artifacts), "windows_python": "unused"}
        return config, archive, source

    @staticmethod
    def _fake_loader(ctx, output):
        """Stands in for the patch tool, which also writes its logs into `_setup`."""
        output.write_bytes(b"patched" * 4)
        setup = ctx["target"] / "_setup"
        (setup / "patch.stdout.txt").write_bytes(b"")
        (setup / "patch.stderr.txt").write_bytes(b"mocked stderr")

    def test_prepare_creates_a_directory_that_updating_accepts(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            config, archive, source = self._preparation_inputs(base)
            info = {"source_revision": "baseline", "source_fingerprint": "current"}
            with patch.object(prepare_game, "SPAWNER_ARCHIVE_SHA256", prepare_game.sha256(archive)), \
                    patch.object(prepare_game.vendor_sources, "verify_vendor", return_value=info), \
                    patch.object(prepare_game, "patch_loader", side_effect=self._fake_loader), \
                    patch.object(prepare_game, "ensure_not_running"), \
                    patch.object(prepare_game, "print"):
                prepare_game.prepare(config)
            target = base / "target"
            self.assertTrue((source / "ra2.mix").samefile(target / "ra2.mix"))
            record = prepare_game.read_record(target)
            self.assertEqual(prepare_game.verify_existing(target, record), ([], []))
            entries = {entry["file"]: entry for entry in record["files"]}
            self.assertEqual(entries["ra2.mix"]["method"], "hardlink")
            self.assertEqual(len(entries[prepare_game.LAUNCHER]["inputs"]), 4)
            self.assertIn("_setup/patch.stderr.txt", entries)
            self.assertEqual(record["source_fingerprint"], "current")
            self.assertEqual(record["linked_bytes"], len(b"mix data"))

    @contextmanager
    def _offline_display_inputs(self, base):
        config, archive, source = self._preparation_inputs(base)
        (source / "RA2MD.INI").write_bytes(
            b"; legacy \xff\x80\r\n[Video]\r\nScreenWidth=800\r\nScreenHeight=600\r\n"
            b"VideoBackBuffer=no\r\n[User]\r\nName=original")
        cnc_archive = base / "cnc.zip"
        with zipfile.ZipFile(cnc_archive, "w") as stream:
            stream.writestr("ddraw.dll", b"offline cnc DLL")
        dll_path = base / "fixture.dll"
        dll_path.write_bytes(b"offline cnc DLL")
        license_path = base / "LICENSE"
        license_path.write_bytes(b"offline license fixture\n")
        upstream = base / "vendor"
        (upstream / "scripts").mkdir(parents=True)
        (upstream / "data").mkdir()
        (upstream / "scripts/patch_gamemd.py").write_bytes(b"offline patch tool")
        (upstream / "data/patches.txt").write_bytes(b"offline patches")
        info = {"source_revision": "baseline", "source_fingerprint": "current"}
        with ExitStack() as stack:
            stack.enter_context(patch.object(prepare_game, "SPAWNER_ARCHIVE_SHA256", prepare_game.sha256(archive)))
            stack.enter_context(patch.object(prepare_game.vendor_sources, "verify_vendor", return_value=info))
            stack.enter_context(patch.object(prepare_game, "UPSTREAM", upstream))
            stack.enter_context(patch.object(prepare_game, "patch_loader", side_effect=self._fake_loader))
            guard = stack.enter_context(patch.object(prepare_game, "ensure_not_running"))
            stack.enter_context(patch.object(prepare_game, "print"))
            stack.enter_context(patch.object(game_display, "CNC_ARCHIVE_SHA256", prepare_game.sha256(cnc_archive)))
            stack.enter_context(patch.object(game_display, "CNC_DLL_SHA256", prepare_game.sha256(dll_path)))
            stack.enter_context(patch.object(game_display, "LICENSE_PATH", license_path))
            yield config, source, cnc_archive, guard

    @staticmethod
    def _snapshot(directory):
        return {path.relative_to(directory).as_posix(): path.read_bytes()
                for path in directory.rglob("*") if path.is_file()}

    def test_update_only_spawn_preserves_other_files_and_checks_running_game(self):
        with tempfile.TemporaryDirectory() as root:
            with self._offline_display_inputs(Path(root)) as (config, source, _archive, guard):
                prepare_game.prepare(config)
                target = Path(config["target_dir"])
                before = self._snapshot(target)
                source_before = self._snapshot(source)
                record_before = prepare_game.read_record(target)
                config["spawn"] = {"credits": 12345}
                guard.reset_mock()

                with patch.object(prepare_game, "verify_existing") as verify:
                    prepare_game.update(config, only={"spawn.ini"})

                guard.assert_called_once_with(target)
                verify.assert_not_called()
                after = self._snapshot(target)
                self.assertEqual(before.keys(), after.keys())
                self.assertEqual({name for name in before if before[name] != after[name]},
                                 {"spawn.ini", prepare_game.RECORD_NAME})
                self.assertIn(b"Credits=12345\r\n", after["spawn.ini"])
                record_after = prepare_game.read_record(target)
                unchanged = lambda record: [entry for entry in record["files"]
                                            if entry["file"] != "spawn.ini"]
                self.assertEqual(unchanged(record_before), unchanged(record_after))
                spawn_entry = next(entry for entry in record_after["files"]
                                   if entry["file"] == "spawn.ini")
                self.assertEqual(spawn_entry["sha256"], prepare_game.sha256(target / "spawn.ini"))
                self.assertEqual(self._snapshot(source), source_before)

    def test_source_cnc_source_updates_preserve_user_ini_and_restore_video(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            with self._offline_display_inputs(base) as (config, source, cnc_archive, guard):
                source_before = self._snapshot(source)
                prepare_game.prepare(config)
                target = Path(config["target_dir"])
                self.assertEqual(prepare_game.read_record(target)["display"], {"backend": "source"})
                self.assertEqual((target / "RA2MD.INI").read_bytes(), source_before["RA2MD.INI"])
                prepare_game.update(config)
                config["display"] = {"backend": "cnc-ddraw", "archive": str(cnc_archive)}
                prepare_game.update(config)
                record = prepare_game.read_record(target)
                self.assertEqual(record["display"]["width"], 1280)
                self.assertEqual(record["display"]["height"], 720)
                self.assertNotIn("archive", record["display"])
                self.assertEqual(record["display"]["video_original"], {
                    "screenwidth": "800", "screenheight": "600", "allowhiresmodes": None})
                managed = [entry["file"] for entry in record["files"] if entry["method"] == "managed-ini"]
                self.assertEqual(managed, ["RA2MD.INI"])
                self.assertEqual((target / "ddraw.dll").read_bytes(), b"offline cnc DLL")
                ini = target / "RA2MD.INI"
                user_data = ini.read_bytes().replace(b"VideoBackBuffer=no", b"VideoBackBuffer=yes").replace(
                    b"Name=original", b"Name=\xd6\xd0\xce\xc4\r\nCustom=keep")
                ini.write_bytes(user_data)
                self.assertEqual(prepare_game.verify_existing(target, record), ([], []))
                prepare_game.update(config)
                self.assertEqual(ini.read_bytes(), user_data)
                config["display"] = {"backend": "source"}
                prepare_game.update(config)
                video = game_display.ini_values(ini.read_bytes())["video"]
                self.assertEqual(video, {"screenwidth": "800", "screenheight": "600", "videobackbuffer": "yes"})
                self.assertIn(b"Name=\xd6\xd0\xce\xc4\r\nCustom=keep", ini.read_bytes())
                self.assertEqual((target / "ddraw.dll").read_bytes(), source_before["ddraw.dll"])
                self.assertEqual((target / "DDrawCompat.ini").read_bytes(), source_before["DDrawCompat.ini"])
                source_record = prepare_game.read_record(target)
                self.assertEqual(prepare_game.verify_existing(target, source_record), ([], []))
                self.assertEqual(source_record["display"]["backend"], "source")
                for name in ("ddraw.ini", "cnc-ddraw.LICENSE"):
                    self.assertTrue((target / name).is_file())
                prepare_game.update(config)
                self.assertEqual(self._snapshot(source), source_before)
                self.assertEqual(guard.call_count, 6)

    def test_update_rejects_managed_video_tampering_without_writing(self):
        for key, old_value in ((b"ScreenWidth", b"1280"), (b"ScreenHeight", b"720"), (b"allowhiresmodes", b"yes")):
            with self.subTest(key=key), tempfile.TemporaryDirectory() as root:
                with self._offline_display_inputs(Path(root)) as (config, _, archive, _guard):
                    config["display"] = {"backend": "cnc-ddraw", "archive": str(archive)}
                    prepare_game.prepare(config)
                    target = Path(config["target_dir"])
                    ini = target / "RA2MD.INI"
                    self.assertIn(key + b"=" + old_value, ini.read_bytes())
                    ini.write_bytes(ini.read_bytes().replace(key + b"=" + old_value, key + b"=tampered"))
                    before = self._snapshot(target)
                    with self.assertRaisesRegex(ValueError, "Managed RA2MD.INI"):
                        prepare_game.update(config)
                    self.assertEqual(self._snapshot(target), before)

    def test_running_game_blocks_prepare_and_update_without_writing(self):
        with tempfile.TemporaryDirectory() as root:
            with self._offline_display_inputs(Path(root)) as (config, source, _archive, guard):
                source_before = self._snapshot(source)
                target = Path(config["target_dir"])
                guard.side_effect = ValueError("Game is running")
                with self.assertRaisesRegex(ValueError, "Game is running"):
                    prepare_game.prepare(config)
                self.assertFalse(target.exists())
                guard.side_effect = None
                prepare_game.prepare(config)
                before = self._snapshot(target)
                guard.side_effect = ValueError("Game is running")
                with self.assertRaisesRegex(ValueError, "Game is running"):
                    prepare_game.update(config)
                self.assertEqual(self._snapshot(target), before)
                self.assertEqual(self._snapshot(source), source_before)

    def test_managed_ini_metadata_is_only_allowed_for_ra2md(self):
        with tempfile.TemporaryDirectory() as root:
            target = Path(root)
            (target / "other.ini").write_bytes(b"[Video]\nScreenWidth=1280\n")
            record = {"files": [{"file": "other.ini", "method": "managed-ini", "managed_values": {}}]}
            with self.assertRaisesRegex(ValueError, "Only RA2MD.INI"):
                prepare_game.verify_existing(target, record)

    def test_process_parser_strict_mode_fails_closed_on_invisible_paths(self):
        process = prepare_game.game_process
        executable = r"C:\Game\gamemd-spawn-ra2yrcpp.exe"
        valid = ("12|" + executable + "|created\n"
                 "13|C:\\Other\\gamemd-spawn-ra2yrcpp.exe|other\n\n")
        self.assertEqual(process.parse_processes(valid, executable, require_paths=True), [(12, "created")])
        self.assertEqual(process.parse_processes("\n  \n", executable, require_paths=True), [])
        for output in ("12||created", "12|", "12|   |created", "broken nonempty line", "pid|path",
                       "12|C:\\游\ufffd\\gamemd-spawn-ra2yrcpp.exe|created"):
            with self.subTest(output=output), self.assertRaises(ValueError):
                process.parse_processes(output, executable, require_paths=True)
        # Existing callers retain the permissive default; deployment opts into strict checking.
        self.assertEqual(process.parse_processes("12||created\nbroken nonempty line", executable), [])
        with patch.object(process, "windows_path", return_value=executable), \
                patch.object(process, "powershell") as powershell:
            powershell.return_value.stdout = "12||created"
            with self.assertRaises(ValueError):
                process.instance_processes(Path("/offline/launcher.exe"), require_paths=True)

    def test_display_archive_rejection_happens_before_target_creation(self):
        for constant in ("CNC_ARCHIVE_SHA256", "CNC_DLL_SHA256"):
            with self.subTest(constant=constant), tempfile.TemporaryDirectory() as root:
                with self._offline_display_inputs(Path(root)) as (config, source, archive, _guard):
                    config["display"] = {"backend": "cnc-ddraw", "archive": str(archive)}
                    before = self._snapshot(source)
                    with patch.object(game_display, constant, "0" * 64), self.assertRaisesRegex(ValueError, "fingerprint"):
                        prepare_game.prepare(config)
                    self.assertFalse(Path(config["target_dir"]).exists())
                    self.assertEqual(self._snapshot(source), before)

    def test_display_plan_uses_loaded_context_without_writing(self):
        with tempfile.TemporaryDirectory() as root:
            with self._offline_display_inputs(Path(root)) as (config, source, archive, _guard):
                config["display"] = {"backend": "cnc-ddraw", "archive": str(archive)}
                ctx = prepare_game.load_context(config)
                before = self._snapshot(source)
                entries, state = game_display.plan(ctx)
                self.assertEqual({name for name, _, _ in entries},
                                 {"RA2MD.INI", "ddraw.dll", "ddraw.ini", "cnc-ddraw.LICENSE"})
                self.assertEqual([name for name, _, meta in entries if meta["method"] == "managed-ini"], ["RA2MD.INI"])
                self.assertEqual(state["backend"], "cnc-ddraw")
                self.assertFalse(ctx["target"].exists())
                self.assertEqual(self._snapshot(source), before)

    def test_source_mode_user_video_changes_become_next_cnc_restore_baseline(self):
        with tempfile.TemporaryDirectory() as root:
            with self._offline_display_inputs(Path(root)) as (config, _source, archive, _guard):
                config["display"] = {"backend": "cnc-ddraw", "archive": str(archive)}
                prepare_game.prepare(config)
                config["display"] = {"backend": "source"}
                prepare_game.update(config)
                target = Path(config["target_dir"])
                ini = target / "RA2MD.INI"
                changed = ini.read_bytes().replace(b"ScreenWidth=800", b"ScreenWidth=1024").replace(
                    b"ScreenHeight=600", b"ScreenHeight=768")
                ini.write_bytes(changed)
                prepare_game.update(config)
                self.assertEqual(ini.read_bytes(), changed)
                config["display"] = {"backend": "cnc-ddraw", "archive": str(archive)}
                prepare_game.update(config)
                self.assertEqual(prepare_game.read_record(target)["display"]["video_original"], {
                    "screenwidth": "1024", "screenheight": "768", "allowhiresmodes": None})
                config["display"] = {"backend": "source"}
                prepare_game.update(config)
                self.assertEqual(ini.read_bytes(), changed)

    def test_ensure_not_running_checks_exact_managed_launcher(self):
        target = Path("/offline/target")
        with patch.object(Path, "is_file", return_value=True), \
                patch.object(prepare_game.game_process, "instance_processes", return_value=[]) as processes:
            prepare_game.ensure_not_running(target)
            processes.assert_called_once_with(target / prepare_game.LAUNCHER, require_paths=True)
            processes.return_value = [{"pid": 123}]
            with self.assertRaisesRegex(ValueError, "Game is running"):
                prepare_game.ensure_not_running(target)
            processes.side_effect = RuntimeError("process inspection failed")
            with self.assertRaisesRegex(RuntimeError, "process inspection failed"):
                prepare_game.ensure_not_running(target)
        with patch.object(Path, "is_file", return_value=False), \
                patch.object(prepare_game.game_process, "instance_processes") as processes:
            with self.assertRaisesRegex(ValueError, "process inspection is required"):
                prepare_game.ensure_not_running(target)
            processes.assert_not_called()


if __name__ == "__main__":
    unittest.main()


class SpawnSettingsTests(unittest.TestCase):
    def test_defaults_and_overrides(self):
        self.assertEqual(prepare_game.spawn_settings({})["ai_players"], 1)
        settings = prepare_game.spawn_settings({"spawn": {"ai_players": 0, "credits": 20000}})
        self.assertEqual(settings["ai_players"], 0)
        self.assertEqual(settings["credits"], 20000)
        self.assertEqual(settings["game_speed"], 1)

    def test_invalid_settings_are_rejected(self):
        for block in ({"ai_players": 9}, {"credits": -1}, {"game_speed": -1},
                      {"ai_players": True}, {"ai_players": "0"}, {"extra": 1}):
            with self.subTest(block=block), self.assertRaises(ValueError):
                prepare_game.spawn_settings({"spawn": block})
        with self.assertRaises(ValueError):
            prepare_game.spawn_settings({"spawn": []})

    def test_rendered_ini_reflects_the_settings(self):
        ini = prepare_game.spawn_config({"spawn": {"ai_players": 0, "game_speed": 2}})
        self.assertIn("AIPlayers=0", ini)
        self.assertIn("GameSpeed=2", ini)
