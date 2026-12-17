"""Path and file safety checks without Windows or game resources."""
from contextlib import contextmanager, ExitStack, redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from scripts import game_display, prepare_game


def _pe_blob(mutex_bytes=None):
    """A minimal PE whose section table maps the mutex address to a real offset."""
    if mutex_bytes is None:
        mutex_bytes = prepare_game.MUTEX_ORIGINAL
    raw_pointer, virtual_address, size = 0x400, 0x1000, 0x300000
    blob = bytearray(raw_pointer + size)
    blob[0:2] = b"MZ"
    header = 0x80
    blob[0x3C:0x40] = header.to_bytes(4, "little")
    blob[header:header + 4] = b"PE\0\0"
    blob[header + 6:header + 8] = (1).to_bytes(2, "little")
    blob[header + 20:header + 22] = (0xE0).to_bytes(2, "little")
    table = header + 24 + 0xE0
    blob[table + 8:table + 12] = size.to_bytes(4, "little")
    blob[table + 12:table + 16] = virtual_address.to_bytes(4, "little")
    blob[table + 16:table + 20] = size.to_bytes(4, "little")
    blob[table + 20:table + 24] = raw_pointer.to_bytes(4, "little")
    offset = raw_pointer + (prepare_game.MUTEX_JUMP_RVA - virtual_address)
    blob[offset:offset + len(mutex_bytes)] = mutex_bytes
    return bytes(blob)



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

    def test_cpu_affinity_is_optional_validated_and_kept(self):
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
            for optional in ({}, {"cpu_affinity": {"enabled": False}},
                             {"cpu_affinity": {"cores": [0, 2]}}):
                data = {**required, **optional}
                config.write_text(json.dumps(data))
                with self.subTest(optional=optional):
                    self.assertEqual(prepare_game.read_config(config), data)
            for value in (False, [], {"enabled": "no"}, {"cores": []}, {"cores": [1, 1]},
                          {"cores": [70]}, {"enabled": True, "extra": 1}):
                config.write_text(json.dumps({**required, "cpu_affinity": value}))
                with self.subTest(value=value), self.assertRaisesRegex(ValueError, "cpu_affinity"):
                    prepare_game.read_config(config)

    def test_missing_inputs_report_the_named_path(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            source, artifacts, target = base / "source", base / "artifacts", base / "target"
            source.mkdir()
            artifacts.mkdir()
            archive, map_file = base / "spawner.zip", base / "map.ini"
            archive.write_bytes(b"archive")
            map_file.write_bytes(b"[Map]\n[Basic]\n")
            config = {"source_dir": str(source), "target_dir": str(target),
                      "spawner_archive": str(archive), "map_file": str(map_file),
                      "artifacts_dir": str(artifacts), "windows_python": "unused"}
            cases = [
                ("game source directory", "source_dir", source),
                ("artifacts directory", "artifacts_dir", artifacts),
                ("spawner archive", "spawner_archive", archive),
                ("map file", "map_file", map_file),
            ]
            for label, key, path in cases:
                with self.subTest(label=label):
                    if path.is_dir():
                        path.rmdir()
                    else:
                        path.unlink()
                    with self.assertRaisesRegex(ValueError, label):
                        prepare_game.load_context(config)
                    if label == "game source directory":
                        source.mkdir()
                    elif label == "artifacts directory":
                        artifacts.mkdir()
                    else:
                        path.write_bytes(b"[Map]\n[Basic]\n" if key == "map_file" else b"archive")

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

    def test_agent_seats_render_symmetric_multiplayer_ini(self):
        players = [
            {"type": "agent", "name": "Alpha", "country": 0, "color": 0, "start": 0},
            {"type": "agent", "name": "Beta", "country": 1, "color": 1, "start": 1},
        ]
        first = prepare_game.spawn_config({"seat": 0, "spawn": {"players": players}})
        second = prepare_game.spawn_config({"seat": 1, "spawn": {"players": players}})

        self.assertIn("Name=Alpha\n", first)
        self.assertIn("Side=0\n", first)
        self.assertIn("Color=0\n", first)
        self.assertIn("Port=1234\n", first)
        self.assertIn("[Other1]\nName=Beta\nSide=1\nColor=1\nIsSpectator=No\n"
                      "Ip=127.0.0.1\nPort=1235\n", first)
        self.assertIn("PlayerCount=2\n", first)
        self.assertNotIn("Name=Agent\n", first)

        self.assertIn("Name=Beta\n", second)
        self.assertIn("Port=1235\n", second)
        self.assertIn("[Other1]\nName=Alpha\nSide=0\nColor=0\nIsSpectator=No\n"
                      "Ip=127.0.0.1\nPort=1234\n", second)

    def test_explicit_udp_ports_and_seat_bounds_are_enforced(self):
        players = [
            {"type": "agent", "name": "Alpha", "color": 0, "start": 0, "udp_port": 5000},
            {"type": "agent", "name": "Beta", "color": 1, "start": 1, "udp_port": 5001},
        ]
        text = prepare_game.spawn_config({"seat": 0, "spawn": {"players": players}})
        self.assertIn("Port=5000\n", text)
        self.assertIn("Port=5001\n", text)
        with self.assertRaisesRegex(ValueError, "out of range"):
            prepare_game.spawn_config({"seat": 2, "spawn": {"players": players}})
        with self.assertRaisesRegex(ValueError, "udp_port must be an integer"):
            prepare_game.spawn_players({"spawn": {"players": [
                {"type": "agent", "udp_port": 0}]}})

    def test_config_accepts_service_port_and_seat(self):
        config = {"source_dir": "/tmp/source", "target_dir": "/tmp/target",
                  "spawner_archive": "/tmp/spawner.zip", "map_file": "/tmp/map.ini",
                  "artifacts_dir": "/tmp/artifacts", "windows_python": "unused"}
        config["port"] = 14522
        config["seat"] = 1
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as handle:
            json.dump(config, handle)
            path = Path(handle.name)
        self.addCleanup(path.unlink)
        loaded = prepare_game.read_config(path)
        self.assertEqual(loaded["port"], 14522)
        self.assertEqual(loaded["seat"], 1)
        for bad in ({"port": 0}, {"port": True}, {"seat": -1}, {"seat": 8}):
            with self.subTest(bad=bad):
                broken = dict(config, **bad)
                with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as handle:
                    json.dump(broken, handle)
                    bad_path = Path(handle.name)
                self.addCleanup(bad_path.unlink)
                with self.assertRaises(ValueError):
                    prepare_game.read_config(bad_path)

    def test_probe_config_carries_the_requested_port(self):
        self.assertIn('"port": 14521', prepare_game.probe_config())
        self.assertIn('"port": 14522', prepare_game.probe_config(14522))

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

        single = prepare_game.spawn_config({"spawn": {"ai_players": 0}},
                                           b"[Header]\nNumberStartingPoints=1\n"
                                           b"\n[Waypoints]\n0=64110\n")
        self.assertIn("[SpawnLocations]\nMulti1=0\n", single)
        self.assertNotIn("Multi2=", single.split("[SpawnLocations]")[1])

        # A slot the map cannot seat is refused instead of silently moved to
        # a position the game picks on its own.
        with self.assertRaisesRegex(ValueError, "does not define"):
            prepare_game.spawn_config({}, b"[Header]\nNumberStartingPoints=1\n"
                                           b"\n[Waypoints]\n0=64110\n")

        # No map data at all means the game picks the positions itself.
        self.assertNotIn("[SpawnLocations]", prepare_game.spawn_config({}))

    def test_starting_points_are_capped_at_the_supported_slot_count(self):
        huge = (b"[Header]\nNumberStartingPoints=999999999\n\n"
                b"[Waypoints]\n0=1\n1=2\n200000000=3\n")
        self.assertEqual(prepare_game.starting_waypoints(huge), [0, 1])
        fallback = b"[Waypoints]\n0=1\n999999999=2\n"
        self.assertEqual(prepare_game.starting_waypoints(fallback), [0])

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
            (players(computer), "at least one agent"),
            (players(agent, {"type": "agent", "color": 1, "start": 1,
                             "udp_port": 1234}, {"type": "agent", "color": 2,
                                                 "start": 2, "udp_port": 1234}),
             "duplicate udp_port"),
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

    def test_mix_discovery_filters_before_querying_type_and_preserves_results(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            for name in ("b.MIX", "a.mix", "ignore.dll", ".mix"):
                (base / name).write_bytes(b"resource")
            (base / "folder.mix").mkdir()
            (base / "alias.mix").symlink_to(base / "a.mix")
            expected = sorted(path for path in base.iterdir()
                              if path.is_file() and path.suffix.lower() == ".mix")
            checked = []
            with os.scandir(base) as directory:
                entries = list(directory)

            class Entry:
                def __init__(self, entry):
                    self.entry, self.name, self.path = entry, entry.name, entry.path

                def is_file(self):
                    checked.append(self.name)
                    return self.entry.is_file()

            with patch.object(prepare_game.os, "scandir") as scan:
                scan.return_value.__enter__.return_value = [Entry(entry) for entry in entries]
                self.assertEqual(prepare_game.discover_mixes(base), expected)
            self.assertNotIn("ignore.dll", checked)
            self.assertNotIn(".mix", checked)
            self.assertIn("folder.mix", checked)

    def test_digests_are_reused_only_inside_one_invocation(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "input"
            path.write_bytes(b"same")
            cache = prepare_game.FileDigests()
            with patch.object(prepare_game.hashlib, "file_digest",
                              wraps=prepare_game.hashlib.file_digest) as hashed:
                first = cache.digest(path)
                self.assertEqual(cache.digest(path), first)
                self.assertEqual(hashed.call_count, 1)
                self.assertEqual(prepare_game.FileDigests().digest(path), first)
                self.assertEqual(hashed.call_count, 2)

    def test_digest_invalidates_on_same_size_edit_with_restored_mtime(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "input"
            path.write_bytes(b"old!")
            cache = prepare_game.FileDigests()
            first = cache.digest(path)
            before = path.stat()
            path.write_bytes(b"new!")
            os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
            self.assertNotEqual(cache.digest(path), first)
            self.assertEqual(cache.digest(path), prepare_game.sha256(path))

    def test_digest_invalidates_when_path_is_replaced_with_same_size_and_mtime(self):
        with tempfile.TemporaryDirectory() as root:
            path, replacement = Path(root) / "input", Path(root) / "next"
            path.write_bytes(b"old!")
            cache = prepare_game.FileDigests()
            first = cache.digest(path)
            before = path.stat()
            replacement.write_bytes(b"new!")
            os.utime(replacement, ns=(before.st_atime_ns, before.st_mtime_ns))
            os.replace(replacement, path)
            self.assertNotEqual(cache.digest(path), first)

    def test_digest_refuses_a_file_that_changes_during_hashing(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "input"
            path.write_bytes(b"old!")
            original = prepare_game.hashlib.file_digest

            def mutate(stream, algorithm):
                result = original(stream, algorithm)
                path.write_bytes(b"changed during hash")
                return result

            cache = prepare_game.FileDigests()
            with patch.object(prepare_game.hashlib, "file_digest", side_effect=mutate):
                with self.assertRaisesRegex(ValueError, "changed while hashing"):
                    cache.digest(path)
            self.assertEqual(cache.digest(path), prepare_game.sha256(path))

    def test_verification_and_writer_share_fresh_digest_evidence(self):
        with tempfile.TemporaryDirectory() as root:
            target, record = self._prepared_directory(Path(root))
            source = Path(root) / "source.dll"
            source.write_bytes(b"binary")
            cache = prepare_game.FileDigests()
            with patch.object(prepare_game.hashlib, "file_digest",
                              wraps=prepare_game.hashlib.file_digest) as hashed:
                expected = cache.digest(source)
                prepare_game.verify_existing(target, record, digests=cache)
                writer = prepare_game.TargetWriter(target, replace=True, digests=cache)
                self.assertEqual(writer.copy("copied.dll", source, expected=expected), expected)
                self.assertEqual(hashed.call_count, 2)
                self.assertEqual(writer.unchanged, ["copied.dll"])
            (target / "copied.dll").write_bytes(b"edited")
            with self.assertRaisesRegex(ValueError, "Modified since preparation"):
                prepare_game.verify_existing(target, record, digests=cache)

    def test_cached_digest_does_not_bypass_symlink_or_hardlink_checks(self):
        with tempfile.TemporaryDirectory() as root:
            target, record = self._prepared_directory(Path(root))
            cache = prepare_game.FileDigests()
            prepare_game.verify_existing(target, record, digests=cache)
            outside = Path(root) / "outside"
            outside.write_bytes(b"binary")
            copied = target / "copied.dll"
            copied.unlink()
            copied.symlink_to(outside)
            missing, _extras = prepare_game.verify_existing(target, record, digests=cache)
            self.assertEqual(missing, ["copied.dll"])
            writer = prepare_game.TargetWriter(target, replace=True, digests=cache)
            writer.bytes("copied.dll", b"replacement")
            self.assertFalse(copied.is_symlink())
            self.assertEqual(outside.read_bytes(), b"binary")
            record["files"][0]["sha256"] = prepare_game.sha256(copied)
            linked = target / "linked.mix"
            linked.unlink()
            linked.write_bytes(b"resource")
            with self.assertRaisesRegex(ValueError, "prepared hardlink"):
                prepare_game.verify_existing(target, record, digests=cache)

    def test_writer_invalidates_digest_evidence_for_each_write_kind(self):
        with tempfile.TemporaryDirectory() as root:
            target = Path(root)
            path, source = target / "output", target / "source"
            source.write_bytes(b"new")
            cache = prepare_game.FileDigests()
            writer = prepare_game.TargetWriter(target, replace=True, digests=cache)
            for write in (lambda: writer.bytes("output", b"new"),
                          lambda: writer.copy("output", source),
                          lambda: writer.generate("output", lambda temp: temp.write_bytes(b"new")),
                          lambda: writer.link("output", source)):
                path.write_bytes(b"old")
                cache.digest(path)
                with patch.object(cache, "invalidate", wraps=cache.invalidate) as invalidated:
                    write()
                    invalidated.assert_called_with(path)
                self.assertEqual(cache.digest(path), prepare_game.sha256(path))

    def test_copy_refuses_source_race_before_replacing_target(self):
        with tempfile.TemporaryDirectory() as root:
            target = Path(root)
            source, destination = target / "source", target / "output"
            source.write_bytes(b"approved")
            destination.write_bytes(b"keep")
            expected = prepare_game.sha256(source)
            cache = prepare_game.FileDigests()
            digest = cache.digest

            def mutate(path):
                value = digest(path)
                if path == source:
                    source.write_bytes(b"unexpected source bytes")
                return value

            writer = prepare_game.TargetWriter(target, replace=True, digests=cache)
            with patch.object(cache, "digest", side_effect=mutate):
                with self.assertRaisesRegex(ValueError, "Source changed while copying"):
                    writer.copy("output", source, expected=expected)
            self.assertEqual(destination.read_bytes(), b"keep")
            self.assertFalse((target / "output.updating").exists())

    def test_build_refuses_artifact_changed_after_input_validation(self):
        with tempfile.TemporaryDirectory() as root:
            with self._offline_display_inputs(Path(root)) as (config, _source, _archive, _guard):
                prepare_game.prepare(config)
                ctx = prepare_game.load_context(config, existing=True)
                target = ctx["target"]
                before = self._snapshot(target)
                record = prepare_game.read_record(target)
                ctx["display_plan"], ctx["display_state"] = game_display.plan(ctx, record)
                (ctx["artifacts"] / "libra2yrcpp.dll").write_bytes(b"changed after validation")
                writer = prepare_game.TargetWriter(target, replace=True, digests=ctx["digests"])
                with self.assertRaisesRegex(ValueError, "changed build artifact"):
                    prepare_game.build_target(ctx, writer, record)
                self.assertEqual(self._snapshot(target), before)

    def test_loader_regeneration_invalidates_both_log_digests(self):
        with tempfile.TemporaryDirectory() as root:
            target, record = self._launcher_directory(Path(root))
            cache = prepare_game.FileDigests()
            for name in prepare_game.LOADER_LOGS:
                cache.digest(target / "_setup" / name)
            cache.digest(target / prepare_game.LAUNCHER)
            (target / "addscn.exe").write_bytes(b"new tool")
            writer = prepare_game.TargetWriter(target, replace=True, digests=cache)
            with patch.object(prepare_game, "patch_loader", side_effect=self._fake_loader), \
                    patch.object(cache, "invalidate", wraps=cache.invalidate) as invalidated:
                entry = prepare_game.loader_entry({"target": target}, writer, record)
            for name in prepare_game.LOADER_LOGS:
                invalidated.assert_any_call(target / "_setup" / name)
                self.assertEqual(cache.digest(target / "_setup" / name),
                                 prepare_game.sha256(target / "_setup" / name))
            self.assertEqual(entry["sha256"], prepare_game.sha256(target / prepare_game.LAUNCHER))

    def test_stage_timing_is_reported_even_when_a_stage_fails(self):
        output = io.StringIO()
        with redirect_stdout(output), patch.object(prepare_game.time, "perf_counter", side_effect=[1.0, 1.125]):
            with self.assertRaisesRegex(ValueError, "failed"):
                with prepare_game.timed_stage("verify"):
                    raise ValueError("failed")
        self.assertEqual(output.getvalue(), "Progress: verify=running\nTiming: verify=125 ms\n"
                                          "Progress: verify=failed\n")

    def test_stage_progress_starts_before_work_and_reports_real_completion(self):
        output = io.StringIO()
        with redirect_stdout(output), patch.object(prepare_game.time, "perf_counter", side_effect=[1.0, 1.025]):
            with prepare_game.timed_stage("inputs"):
                self.assertEqual(output.getvalue(), "Progress: inputs=running\n")
        self.assertEqual(output.getvalue(), "Progress: inputs=running\nTiming: inputs=25 ms\n"
                                          "Progress: inputs=succeeded\n")

    def test_nested_progress_preserves_parent_and_substage_order(self):
        output = io.StringIO()
        with redirect_stdout(output):
            with prepare_game.timed_stage("inputs"):
                with prepare_game.timed_stage("vendor"):
                    pass
        events = [line for line in output.getvalue().splitlines() if line.startswith("Progress:")]
        self.assertEqual(events, ["Progress: inputs=running", "Progress: vendor=running",
                                  "Progress: vendor=succeeded", "Progress: inputs=succeeded"])

    def test_cli_dispatches_create_without_update_only_keywords(self):
        with tempfile.TemporaryDirectory() as root:
            prepared = Path(root) / "prepared"
            prepared.mkdir()
            (prepared / prepare_game.RECORD_NAME).write_text("{}")
            for args, target in (([], Path(root) / "fresh"), (["--update"], prepared),
                                 (["--update", "--only", "spawn.ini"], prepared)):
                config = {"target_dir": str(target)}
                with self.subTest(args=args), \
                        patch.object(prepare_game.sys, "argv", ["prepare_game.py", *args]), \
                        patch.object(prepare_game, "read_config", return_value=config), \
                        patch.object(prepare_game, "prepare") as create, \
                        patch.object(prepare_game, "update") as update, \
                        patch.object(prepare_game, "print"):
                    self.assertEqual(prepare_game.main(), 0)
                    if args:
                        create.assert_not_called()
                        update.assert_called_once_with(config, repair_generated=False,
                                                       only={"spawn.ini"} if "--only" in args else None,
                                                       prepare_state=None)
                    else:
                        create.assert_called_once_with(config, prepare_state=None)
                        update.assert_not_called()

    def test_cli_passes_the_settings_page_state_to_the_directories(self):
        with tempfile.TemporaryDirectory() as root:
            prepared = Path(root) / "prepared"
            prepared.mkdir()
            (prepared / prepare_game.RECORD_NAME).write_text("{}")
            config = {"target_dir": str(prepared)}
            state = {"fingerprint": "a" * 64, "sections": {"map": "m"}}
            with patch.object(prepare_game.sys, "argv",
                              ["prepare_game.py", "--update",
                               "--prepare-state", json.dumps(state)]), \
                    patch.object(prepare_game, "read_config", return_value=config), \
                    patch.object(prepare_game, "update") as update, \
                    patch.object(prepare_game, "print"):
                self.assertEqual(prepare_game.main(), 0)
            update.assert_called_once_with(config, repair_generated=False, only=None,
                                           prepare_state=state)

    def test_a_mixed_pool_creates_missing_directories_and_updates_prepared_ones(self):
        with tempfile.TemporaryDirectory() as root:
            prepared = Path(root) / "inst-1"
            prepared.mkdir()
            (prepared / prepare_game.RECORD_NAME).write_text("{}")
            missing = Path(root) / "inst-2"
            blocked = Path(root) / "inst-3"
            blocked.mkdir()
            configs = [{"target_dir": str(prepared)}, {"target_dir": str(missing)}]
            with patch.object(prepare_game, "prepare") as create, \
                    patch.object(prepare_game, "update") as update, patch.object(prepare_game, "print"):
                prepare_game.run_instances(configs, update_mode=True)
            create.assert_called_once_with(configs[1], prepare_state=None)
            update.assert_called_once_with(configs[0], repair_generated=False, only=None,
                                           prepare_state=None)

            with patch.object(prepare_game, "prepare"), patch.object(prepare_game, "update"), \
                    redirect_stderr(io.StringIO()), patch.object(prepare_game, "print"):
                with self.assertRaisesRegex(ValueError, "不是已准备"):
                    prepare_game.run_instances([{"target_dir": str(blocked)}], update_mode=True)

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
            produced = _pe_blob()
            with patch.object(prepare_game, "patch_loader",
                              side_effect=lambda ctx, output: output.write_bytes(produced)) as patched:
                entry = prepare_game.loader_entry({"target": target}, writer, record)
            patched.assert_called_once()
            final = (target / prepare_game.LAUNCHER).read_bytes()
            self.assertEqual(len(final), len(produced))
            self.assertNotEqual(final, produced)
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
        output.write_bytes(_pe_blob())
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
        display_dll = b"offline cnc DLL"
        artifacts = Path(config["artifacts_dir"])
        (artifacts / "ddraw.dll").write_bytes(display_dll)
        (artifacts / "ddraw-manifest.json").write_text(json.dumps({
            "source_revision": "baseline", "source_fingerprint": "current",
            "files": {"ddraw.dll": {"sha256": prepare_game.sha256(artifacts / "ddraw.dll")}},
        }))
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
            stack.enter_context(patch.object(game_display, "LICENSE_PATH", license_path))
            yield config, source, display_dll, guard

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
                    prepare_game.update(config, only={"spawn.ini", "instance.json"})

                guard.assert_called_once_with(target)
                verify.assert_not_called()
                after = self._snapshot(target)
                self.assertEqual(before.keys(), after.keys())
                self.assertEqual({name for name in before if before[name] != after[name]},
                                 {"spawn.ini", "instance.json", prepare_game.RECORD_NAME})
                self.assertIn(b"Credits=12345\r\n", after["spawn.ini"])
                record_after = prepare_game.read_record(target)
                unchanged = lambda record: {
                    entry["file"]: entry for entry in record["files"]
                    if entry["file"] != "spawn.ini"
                    and entry["file"] not in {"instance.json", "ra2yrcpp.json"}}
                self.assertEqual(unchanged(record_before), unchanged(record_after))
                spawn_entry = next(entry for entry in record_after["files"]
                                   if entry["file"] == "spawn.ini")
                self.assertEqual(spawn_entry["sha256"], prepare_game.sha256(target / "spawn.ini"))
                self.assertEqual(self._snapshot(source), source_before)

    def test_a_spawn_scope_can_rewrite_the_seat_record_too(self):
        with tempfile.TemporaryDirectory() as root:
            with self._offline_display_inputs(Path(root)) as (config, _source, _archive, _guard):
                config["spawn"] = {"players": [
                    {"type": "agent", "color": 0, "start": 0},
                    {"type": "agent", "color": 1, "start": 1},
                ]}
                prepare_game.prepare(config)
                target = Path(config["target_dir"])
                before = self._snapshot(target)
                # The agent count is part of spawn.ini and of the seat record; a
                # scoped rewrite has to update both or the two disagree.
                config["spawn"]["players"].append({"type": "agent", "color": 2, "start": 2})
                prepare_game.update(config, only={"spawn.ini", "instance.json"})

                after = self._snapshot(target)
                record = json.loads(after["instance.json"])
                self.assertEqual(record["player_count"], 3)
                self.assertEqual(record["seats"], ["Player1", "Player2", "Player3"])
                self.assertIn(b"PlayerCount=3\r\n", after["spawn.ini"])
                self.assertEqual({name for name in before if before[name] != after[name]},
                                 {"spawn.ini", "instance.json", prepare_game.RECORD_NAME})

    def test_only_rejects_files_outside_the_runtime_config_scope(self):
        with tempfile.TemporaryDirectory() as root:
            with self._offline_display_inputs(Path(root)) as (config, _source, _archive, _guard):
                prepare_game.prepare(config)
                target = Path(config["target_dir"])
                before = self._snapshot(target)
                for name in ("spawnmap.ini", prepare_game.LAUNCHER, "gamemd-spawn.exe"):
                    with self.subTest(name=name), self.assertRaisesRegex(ValueError, "full --update"):
                        prepare_game.update(config, only={name})
                self.assertEqual(self._snapshot(target), before)

    def test_scoped_update_keeps_provenance_it_cannot_reestablish(self):
        with tempfile.TemporaryDirectory() as root:
            with self._offline_display_inputs(Path(root)) as (config, _source, _dll, _guard):
                prepare_game.prepare(config)
                target = Path(config["target_dir"])
                before = prepare_game.read_record(target)
                # A scoped update only rewrites the runtime files, so the record
                # must keep describing the sources and display actually on disk.
                config["spawn"] = {"credits": 20000}
                prepare_game.update(config, only={"spawn.ini", "instance.json"})
                after = prepare_game.read_record(target)
                for key in ("display", "source_dir", "source_revision", "source_fingerprint",
                            "spawner_archive_sha256"):
                    self.assertEqual(after[key], before[key], key)
                self.assertIn(b"Credits=20000\r\n", (target / "spawn.ini").read_bytes())

    def test_only_rejects_a_display_change(self):
        with tempfile.TemporaryDirectory() as root:
            with self._offline_display_inputs(Path(root)) as (config, _source, _dll, guard):
                prepare_game.prepare(config)
                target = Path(config["target_dir"])
                before = self._snapshot(target)
                config["display"] = {"backend": "cnc-ddraw"}
                guard.reset_mock()
                with self.assertRaisesRegex(ValueError, "display"):
                    prepare_game.update(config, only={"spawn.ini"})
                self.assertEqual(self._snapshot(target), before)
                guard.assert_not_called()

    def test_only_rejects_a_changed_map(self):
        with tempfile.TemporaryDirectory() as root:
            with self._offline_display_inputs(Path(root)) as (config, _source, _dll, guard):
                prepare_game.prepare(config)
                target = Path(config["target_dir"])
                before = self._snapshot(target)
                # The map renders [SpawnLocations] into spawn.ini, so a scoped
                # rewrite must not run while spawnmap.ini still holds another map.
                Path(config["map_file"]).write_bytes(
                    b"[Map]\n[Basic]\n[Header]\nNumberStartingPoints=2\n\n"
                    b"[Waypoints]\n0=64110\n1=80034\n")
                guard.reset_mock()
                with self.assertRaisesRegex(ValueError, "map_file"):
                    prepare_game.update(config, only={"spawn.ini"})
                self.assertEqual(self._snapshot(target), before)
                guard.assert_not_called()

    def test_only_rejects_a_changed_player_set(self):
        with tempfile.TemporaryDirectory() as root:
            with self._offline_display_inputs(Path(root)) as (config, _source, _dll, _guard):
                config["spawn"] = {"players": [
                    {"type": "agent", "color": 0, "start": 0},
                    {"type": "agent", "color": 1, "start": 1},
                ]}
                prepare_game.prepare(config)
                target = Path(config["target_dir"])
                before = self._snapshot(target)
                # instance.json describes the seat list, so rewriting spawn.ini
                # alone would leave the two disagreeing.
                config["spawn"]["players"].append({"type": "agent", "color": 2, "start": 2})
                with self.assertRaisesRegex(ValueError, "instance.json"):
                    prepare_game.update(config, only={"spawn.ini"})
                self.assertEqual(self._snapshot(target), before)


    def test_prepare_state_round_trips_and_is_dropped_without_a_new_one(self):
        with tempfile.TemporaryDirectory() as root:
            with self._offline_display_inputs(Path(root)) as (config, _source, _dll, _guard):
                state = {"fingerprint": "a" * 64, "sections": {"map": "m", "spawn": "s"}}
                prepare_game.prepare(config, prepare_state=state)
                target = Path(config["target_dir"])
                self.assertEqual(prepare_game.read_record(target)["prepare_state"], state)
                prepare_game.update(config, only={"spawn.ini"}, prepare_state=state)
                self.assertEqual(prepare_game.read_record(target)["prepare_state"], state)
                # A run that was not told the page's state cannot claim the
                # directory still matches the configuration it was prepared from.
                prepare_game.update(config, only={"spawn.ini"})
                self.assertNotIn("prepare_state", prepare_game.read_record(target))

    def test_prepare_state_is_bounded_json(self):
        self.assertIsNone(prepare_game.read_prepare_state(None))
        self.assertEqual(prepare_game.read_prepare_state('{"a": "b"}'), {"a": "b"})
        for text in ("{", "[]", '"x"', "null"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                prepare_game.read_prepare_state(text)
        with self.assertRaisesRegex(ValueError, "too large"):
            prepare_game.read_prepare_state(json.dumps({"k": "x" * 8192}))

    def test_a_game_rewritten_ini_does_not_block_or_reset_source_updates(self):
        with tempfile.TemporaryDirectory() as root:
            with self._offline_display_inputs(Path(root)) as (config, _source, _dll, _guard):
                prepare_game.prepare(config)
                target = Path(config["target_dir"])
                entry = next(entry for entry in prepare_game.read_record(target)["files"]
                             if entry["file"] == "RA2MD.INI")
                self.assertEqual(entry["method"], "game-config")
                # The game writes its own settings back when it exits.
                ini = target / "RA2MD.INI"
                rewritten = ini.read_bytes().replace(b"ScreenWidth=800", b"ScreenWidth=1024")
                ini.write_bytes(rewritten)
                self.assertEqual(prepare_game.verify_existing(
                    target, prepare_game.read_record(target)), ([], []))
                prepare_game.update(config)
                self.assertEqual(ini.read_bytes(), rewritten)

    def test_source_cnc_source_updates_preserve_user_ini_and_restore_video(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            with self._offline_display_inputs(base) as (config, source, display_dll, guard):
                source_before = self._snapshot(source)
                prepare_game.prepare(config)
                target = Path(config["target_dir"])
                self.assertEqual(prepare_game.read_record(target)["display"], {"backend": "source"})
                self.assertEqual((target / "RA2MD.INI").read_bytes(), source_before["RA2MD.INI"])
                prepare_game.update(config)
                config["display"] = {"backend": "cnc-ddraw"}
                prepare_game.update(config)
                record = prepare_game.read_record(target)
                self.assertEqual(record["display"]["width"], 1280)
                self.assertEqual(record["display"]["height"], 720)
                self.assertNotIn("archive", record["display"])
                self.assertEqual(record["display"]["video_original"], {
                    "screenwidth": "800", "screenheight": "600", "allowhiresmodes": None})
                managed = [entry["file"] for entry in record["files"] if entry["method"] == "managed-ini"]
                self.assertEqual(managed, ["RA2MD.INI"])
                self.assertEqual((target / "ddraw.dll").read_bytes(), display_dll)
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
                with self._offline_display_inputs(Path(root)) as (config, _, _dll, _guard):
                    config["display"] = {"backend": "cnc-ddraw"}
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

    def test_stale_display_build_is_refused_before_target_creation(self):
        with tempfile.TemporaryDirectory() as root:
            with self._offline_display_inputs(Path(root)) as (config, source, _dll, _guard):
                config["display"] = {"backend": "cnc-ddraw"}
                before = self._snapshot(source)
                stale = {"source_revision": "baseline", "source_fingerprint": "stale"}
                with patch.object(game_display.vendor_sources, "verify_vendor",
                                  return_value=stale), \
                        self.assertRaisesRegex(ValueError, "does not match"):
                    prepare_game.prepare(config)
                self.assertFalse(Path(config["target_dir"]).exists())
                self.assertEqual(self._snapshot(source), before)

    def test_display_plan_uses_loaded_context_without_writing(self):
        with tempfile.TemporaryDirectory() as root:
            with self._offline_display_inputs(Path(root)) as (config, source, _dll, _guard):
                config["display"] = {"backend": "cnc-ddraw"}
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
            with self._offline_display_inputs(Path(root)) as (config, _source, _dll, _guard):
                config["display"] = {"backend": "cnc-ddraw"}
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
                config["display"] = {"backend": "cnc-ddraw"}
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

    def test_credits_and_unit_count_stay_inside_the_offered_ranges(self):
        for name, value in (("credits", 5000), ("credits", 30000),
                            ("unit_count", 0), ("unit_count", 10)):
            with self.subTest(name=name, value=value):
                self.assertEqual(prepare_game.spawn_settings({"spawn": {name: value}})[name], value)
        for name, value in (("credits", 0), ("credits", 4999), ("credits", 30001),
                            ("credits", 100000), ("unit_count", -1), ("unit_count", 11)):
            with self.subTest(name=name, value=value), self.assertRaises(ValueError):
                prepare_game.spawn_settings({"spawn": {name: value}})

    def test_rendered_ini_reflects_the_settings(self):
        ini = prepare_game.spawn_config({"spawn": {"ai_players": 0, "game_speed": 2}})
        self.assertIn("AIPlayers=0", ini)
        self.assertIn("GameSpeed=2", ini)


class MatchInfoTests(unittest.TestCase):
    MAP = (b"[Basic]\nName=Test Map\nMinPlayer=2\nMaxPlayer=4\n"
           b"[Map]\nTheater=NEWURBAN\n"
           b"[Header]\nNumberStartingPoints=2\n"
           b"[Waypoints]\n0=64110\n1=80034\n"
           b"[Houses]\n0=Americans\n1=Alliance\n2=French\n")

    def test_effective_options_and_all_participants(self):
        config = {"seat": 1, "spawn": {
            "credits": 15000, "game_speed": 1, "short_game": False, "seed": 7,
            "players": [
                {"type": "agent", "name": "Alpha", "country": 0, "color": 0,
                 "team": 1, "start": 0},
                {"type": "empty"},
                {"type": "computer", "country": 2, "color": 3, "team": 2,
                 "start": 1, "difficulty": 2},
                {"type": "agent", "name": "Beta", "country": 1, "color": 2,
                 "team": 0, "start": 2},
            ],
        }}
        info = prepare_game.match_info(config, self.MAP)
        self.assertEqual((info["schema"], info["source"], info["local_seat"]),
                         (1, "prepared", 1))
        self.assertEqual(info["options"]["credits"], 15000)
        self.assertEqual(info["options"]["seed"], 7)
        self.assertEqual((info["options"]["game_speed"],
                          info["options"]["game_speed_raw"]), (5, 1))
        self.assertIs(info["options"]["short_game"], False)
        self.assertNotIn("name", info["options"])
        self.assertNotIn("color", info["options"])
        self.assertNotIn("ai_players", info["options"])

        self.assertEqual(sorted(row["slot"] for row in info["players"]), [0, 2, 3])
        self.assertEqual(
            [(row["slot"], row["multi_id"], row["seat_index"], row["type"],
              row["name"], row["is_local"]) for row in info["players"]],
            [(0, 1, 0, "human", "Alpha", False),
             (2, 2, None, "computer", None, False),
             (3, 3, 1, "human", "Beta", True)])
        self.assertEqual(
            [(row["country"], row["country_id"], row["team"], row["color"],
              row["start_waypoint"], row["difficulty"], row["house_id"])
             for row in info["players"]],
            [(0, "Americans", 1, 0, 0, None, None),
             (2, "French", 2, 3, 1, 2, None),
             (1, "Alliance", 0, 2, 2, None, None)])
        self.assertEqual(info["map"], {
            "name": "Test Map", "theater": "NEWURBAN",
            "min_players": 2, "max_players": 4,
            "starting_waypoints": [0, 1],
            "sha256": hashlib.sha256(self.MAP).hexdigest()})

    def test_game_speed_is_exposed_in_player_order(self):
        for raw, level in ((0, 6), (1, 5), (5, 1), (6, 0)):
            with self.subTest(raw=raw):
                options = prepare_game.match_info(
                    {"spawn": {"game_speed": raw}})["options"]
                self.assertEqual((options["game_speed"],
                                  options["game_speed_raw"]), (level, raw))

    def test_instance_record_carries_the_same_match_info(self):
        config = {"seat": 0, "port": 14521}
        record = prepare_game.instance_config(config, self.MAP)
        self.assertEqual(record["match_info"], prepare_game.match_info(config, self.MAP))
        self.assertEqual(record["match_info"]["players"][0]["multi_id"], 1)
        self.assertEqual(record["player_count"], 1)


class MutexSkipTests(unittest.TestCase):
    """The launcher patch is applied to a PE file, not to a guessed offset."""

    def test_the_jump_replaces_the_mutex_check_in_place(self):
        blob = _pe_blob()
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "launcher.exe"
            path.write_bytes(blob)
            prepare_game.apply_mutex_skip(path)
            patched = path.read_bytes()
        self.assertEqual(len(patched), len(blob))
        offset = 0x400 + (prepare_game.MUTEX_JUMP_RVA - 0x1000)
        self.assertEqual(patched[offset:offset + 5], b"\xe9\x88\x00\x00\x00")
        # The fifth byte was already zero, so only four bytes really change.
        changed = [i for i, (a, b) in enumerate(zip(blob, patched)) if a != b]
        self.assertEqual(changed, list(range(offset, offset + 4)))

    def test_an_unexpected_layout_is_refused(self):
        blob = _pe_blob(b"\x90" * 5)
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "launcher.exe"
            path.write_bytes(blob)
            with self.assertRaisesRegex(ValueError, "expected mutex check"):
                prepare_game.apply_mutex_skip(path)


class InstanceListTest(unittest.TestCase):
    """One match configuration prepares every seat directory."""

    @staticmethod
    def _config(**extra):
        config = {"source_dir": "/a", "spawner_archive": "/b", "map_file": "/c",
                  "artifacts_dir": "/d", "windows_python": "x",
                  "spawn": {"players": [
                      {"type": "agent", "name": "Alpha", "color": 0, "start": 0},
                      {"type": "agent", "name": "Beta", "color": 1, "start": 1},
                  ]}}
        config.update(extra)
        return config

    def _read(self, config):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as handle:
            json.dump(config, handle)
            path = Path(handle.name)
        self.addCleanup(path.unlink)
        return prepare_game.read_config(path)

    def test_instances_replace_target_dir_and_derive_identity(self):
        config = self._read(self._config(instances=[
            {"target_dir": "/mnt/d/Games/inst-a"},
            {"target_dir": "/mnt/d/Games/inst-b", "port": 14600},
        ]))
        seats = prepare_game.instance_configs(config)
        self.assertEqual([(item["seat"], item["port"]) for item in seats],
                         [(0, 14521), (1, 14600)])
        self.assertEqual([item["target_dir"] for item in seats],
                         ["/mnt/d/Games/inst-a", "/mnt/d/Games/inst-b"])
        # Everything else is shared, and the instances list never leaks through.
        self.assertNotIn("instances", seats[0])
        self.assertEqual(seats[0]["spawn"], seats[1]["spawn"])

    def test_a_single_instance_config_still_needs_target_dir(self):
        with self.assertRaisesRegex(ValueError, "target_dir"):
            self._read(self._config())

    def test_instances_and_target_dir_are_mutually_exclusive(self):
        with self.assertRaisesRegex(ValueError, "only one of"):
            self._read(self._config(target_dir="/mnt/d/Games/inst-a",
                                    instances=[{"target_dir": "/mnt/d/Games/inst-b"}]))

    def test_the_instance_count_must_match_the_agent_count(self):
        config = self._read(self._config(instances=[{"target_dir": "/mnt/d/Games/inst-a"}]))
        with self.assertRaisesRegex(ValueError, "agent slot"):
            prepare_game.instance_configs(config)

    def test_a_pool_root_derives_one_directory_per_agent(self):
        config = self._read(self._config(instances_root="/mnt/d/Games/ra2yr-instances"))
        seats = prepare_game.instance_configs(config)
        self.assertEqual([item["target_dir"] for item in seats],
                         ["/mnt/d/Games/ra2yr-instances/inst-1",
                          "/mnt/d/Games/ra2yr-instances/inst-2"])
        self.assertEqual([(item["seat"], item["port"]) for item in seats],
                         [(0, 14521), (1, 14522)])
        self.assertNotIn("instances_root", seats[0])

    def test_the_pool_root_must_be_absolute_and_alone(self):
        with self.assertRaisesRegex(ValueError, "absolute"):
            self._read(self._config(instances_root="relative"))
        with self.assertRaisesRegex(ValueError, "only one of"):
            self._read(self._config(instances_root="/mnt/d/Games",
                                    target_dir="/mnt/d/Games/other"))

    def test_parallel_preparation_runs_every_directory(self):
        seen = []

        def fake_prepare(config, **_kwargs):
            seen.append(config["target_dir"])

        def fake_update(config, **_kwargs):
            seen.append(config["target_dir"])

        configs = [{"target_dir": f"/mnt/d/inst-{index}"} for index in range(3)]
        with patch.object(prepare_game, "prepare", side_effect=fake_prepare), \
                patch.object(prepare_game, "update", side_effect=fake_update):
            prepare_game.run_instances(configs, update_mode=False, jobs=3)
            prepare_game.run_instances(configs, update_mode=True, jobs=3)
        expected = [config["target_dir"] for config in configs] * 2
        self.assertEqual(sorted(seen), sorted(expected))

    def test_one_failed_directory_does_not_hide_the_others(self):
        configs = [{"target_dir": "/mnt/d/ok"}, {"target_dir": "/mnt/d/bad"}]
        started = []

        def fake_prepare(config, **_kwargs):
            started.append(config["target_dir"])
            if config["target_dir"].endswith("bad"):
                raise ValueError("boom")

        with patch.object(prepare_game, "prepare", side_effect=fake_prepare), \
                redirect_stderr(io.StringIO()), patch.object(prepare_game, "print"):
            with self.assertRaisesRegex(ValueError, "boom"):
                prepare_game.run_instances(configs, update_mode=False, jobs=2)
        self.assertEqual(sorted(started), ["/mnt/d/bad", "/mnt/d/ok"])

    def test_duplicate_directories_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "listed twice"):
            self._read(self._config(instances=[
                {"target_dir": "/mnt/d/Games/inst-a"},
                {"target_dir": "/mnt/d/Games/inst-a"},
            ]))


class PoolDirectoriesTest(unittest.TestCase):
    """A pool reports the directories it does not manage, without touching them."""

    def test_unused_pool_directories_are_reported(self):
        with tempfile.TemporaryDirectory() as root:
            for name in ("inst-1", "inst-2", "inst-9", "other", "inst-x"):
                (Path(root) / name).mkdir()
            unused = prepare_game.unused_pool_directories(
                root, [{"target_dir": str(Path(root) / "inst-1")}])
            self.assertEqual(unused, ["inst-2", "inst-9"])

    def test_a_missing_root_reports_nothing(self):
        self.assertEqual(prepare_game.unused_pool_directories("/definitely/not/here", []), [])


class EmptyPoolTest(unittest.TestCase):
    def test_a_pool_without_an_agent_is_refused(self):
        from ra2yr_agent.runtime.instance import GameProcessError, match_instances

        with self.assertRaisesRegex(GameProcessError, "agent"):
            match_instances({"instances_root": "/mnt/d/Games/pool",
                             "spawn": {"players": [{"type": "computer"}]}})


class PortAssignmentTest(unittest.TestCase):
    def test_derived_ports_stay_inside_the_range(self):
        from ra2yr_agent.runtime.instance import GameProcessError, match_instances

        config = {"instances_root": "/mnt/d/Games/pool", "port": 65534,
                  "spawn": {"players": [{"type": "agent"}, {"type": "agent"},
                                        {"type": "agent"}]}}
        with self.assertRaisesRegex(GameProcessError, "65535"):
            match_instances(config)

    def test_two_seats_cannot_share_a_service_port(self):
        from ra2yr_agent.runtime.instance import GameProcessError, match_instances

        config = {"instances": [{"target_dir": "/mnt/d/a", "port": 14521},
                                {"target_dir": "/mnt/d/b", "port": 14521}]}
        with self.assertRaisesRegex(GameProcessError, "same service port|two seats"):
            match_instances(config)


class UdpPortTest(unittest.TestCase):
    def test_an_explicit_port_cannot_collide_with_a_default(self):
        config = {"spawn": {"players": [
            {"type": "agent", "color": 0, "start": 0},
            {"type": "agent", "color": 1, "start": 1, "udp_port": 1234},
        ]}}
        with self.assertRaisesRegex(ValueError, "duplicate udp_port"):
            prepare_game.spawn_players(config)


class ScopedPortPairTest(unittest.TestCase):
    def test_rewriting_one_port_file_rewrites_the_other(self):
        fixture = PrepareSafetyTests()
        with tempfile.TemporaryDirectory() as root:
            with fixture._offline_display_inputs(Path(root)) as (config, _source, _archive, _guard):
                prepare_game.prepare(config)
                target = Path(config["target_dir"])
                config["port"] = 15000
                before = prepare_game.read_record(target)
                prepare_game.update(config, only={"instance.json"})
                self.assertEqual(json.loads((target / "instance.json").read_text())["port"], 15000)
                self.assertEqual(json.loads((target / "ra2yrcpp.json").read_text())["port"], 15000)
                after = prepare_game.read_record(target)
                previous = {entry["file"]: entry.get("sha256") for entry in before["files"]}
                changed = {entry["file"] for entry in after["files"]
                           if previous.get(entry["file"]) != entry.get("sha256")}
                # The record itself also changes; both port files must be in step.
                self.assertTrue({"instance.json", "ra2yrcpp.json"} <= changed, changed)
