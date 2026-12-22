"""Incremental visible-object diff application in EnginePort."""

from __future__ import annotations

from types import SimpleNamespace as NS
import unittest

from test_current_state import Reader, unit
from ra2yr_agent.engine_port import EnginePort


class DiffReader(Reader):
    def __init__(self):
        super().__init__()
        self.state.objects = [unit(unique_id=101)]
        self.diff = NS(frame=42, revision=1, full=False,
                       added=[], updated=[], removed=[])

    def read_value(self, field):
        if field == "object_diff":
            self.calls.append(field)
            return NS(data=NS(object_diff=self.diff))
        return super().read_value(field)


class ObjectDiffTests(unittest.TestCase):
    def make_engine(self):
        reader = DiffReader()
        engine = EnginePort(reader)
        first = engine.query_units()["units"][0]
        self.assertEqual(reader.calls,
                         ["game_state", "map_data", "object_diff"])
        return reader, engine, first

    def test_updated_preserves_public_id_and_updates_frame(self):
        reader, engine, first = self.make_engine()
        changed = unit(unique_id=101, health=40)
        reader.diff = NS(frame=43, revision=2, full=False,
                         added=[], updated=[changed], removed=[])
        row = engine.query_units(fields=["*"])["units"][0]
        self.assertEqual(row["id"], first["id"])
        self.assertEqual(row["health"]["current"], 40)
        self.assertEqual(row["observed_frame"], 43)
        self.assertEqual(engine.frame, 43)
        reader.state.current_frame = 43
        self.assertEqual(engine.get_game_info()["frame"], 43)

    def test_added_and_removed_get_distinct_public_ids(self):
        reader, engine, first = self.make_engine()
        replacement = unit(unique_id=202, health=99)
        reader.diff = NS(frame=43, revision=2, full=False,
                         added=[replacement], updated=[], removed=[101])
        rows = engine.query_units()["units"]
        self.assertEqual(len(rows), 1)
        self.assertNotEqual(rows[0]["id"], first["id"])
        self.assertEqual(rows[0]["health"]["current"], 99)

    def test_same_revision_is_reused_without_full_refresh(self):
        reader, engine, first = self.make_engine()
        calls = len(reader.calls)
        rows = engine.query_units()["units"]
        self.assertEqual(rows[0]["id"], first["id"])
        self.assertEqual(len(reader.calls), calls + 1)
        self.assertEqual(reader.calls[-1], "object_diff")

    def test_own_diff_row_is_kept_when_its_map_cell_is_shrouded(self):
        reader, engine, first = self.make_engine()
        reader.map.cells[1 * 4 + 1] = NS(shrouded=True)
        changed = unit(unique_id=101, health=40, visibility=2)
        reader.diff = NS(frame=43, revision=2, full=False,
                         added=[], updated=[changed], removed=[])
        row = engine.query_units(fields=["*"])["units"][0]
        self.assertEqual(row["id"], first["id"])
        self.assertEqual(row["health"]["current"], 40)
        self.assertTrue(row["visible"])
        self.assertEqual(row["observed_frame"], 43)

    def test_revision_gap_falls_back_to_full_state(self):
        reader, engine, first = self.make_engine()
        reader.diff = NS(frame=43, revision=4, full=False,
                         added=[], updated=[unit(unique_id=101, health=10)],
                         removed=[])
        reader.state.current_frame = 43
        reader.state.objects = [unit(unique_id=101, health=10)]
        rows = engine.query_units()["units"]
        self.assertEqual(rows[0]["id"], first["id"])
        self.assertEqual(rows[0]["health"]["current"], 10)
        self.assertIn("game_state", reader.calls[-3:])

    def test_full_diff_falls_back_to_full_state(self):
        reader, engine, first = self.make_engine()
        reader.diff = NS(frame=43, revision=2, full=True,
                         added=[unit(unique_id=101, health=12)],
                         updated=[], removed=[])
        reader.state.current_frame = 43
        reader.state.objects = [unit(unique_id=101, health=12)]
        rows = engine.query_units()["units"]
        self.assertEqual(rows[0]["id"], first["id"])
        self.assertEqual(rows[0]["health"]["current"], 12)

    def test_missing_diff_falls_back_to_full_state(self):
        reader, engine, _ = self.make_engine()
        original = reader.read_value

        def no_diff(field):
            if field == "object_diff":
                reader.calls.append(field)
                raise RuntimeError("no diff")
            return original(field)

        reader.read_value = no_diff
        reader.state.current_frame = 43
        reader.state.objects = [unit(unique_id=101, health=7)]
        self.assertEqual(engine.query_units()["units"][0]["health"]["current"], 7)


if __name__ == "__main__":
    unittest.main()
