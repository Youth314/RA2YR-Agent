"""Same-frame seat comparison only compares frames both seats reported."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.compare_seats import compare, summarize_raw, world_of


def row(frame, health, repaired=False, credits=1000):
    return {"frame": frame, "health": health, "maximum": 1000,
            "being_repaired": repaired, "credits": credits, "type_name": "GACNST"}


class CompareSeatsTests(unittest.TestCase):
    def test_only_shared_frames_are_compared(self):
        result = compare({"a": [row(10, 500), row(11, 500), row(12, 500)],
                          "b": [row(12, 500), row(13, 500)]})
        self.assertEqual(result["shared_frames"], 1)
        self.assertEqual(result["mismatches"], 0)
        self.assertEqual(result["frames"][0]["frame"], 12)

    def test_health_repair_state_and_money_are_all_compared(self):
        for key, left, right in (
            ("health", row(20, 500), row(20, 480)),
            ("repair", row(20, 500, False), row(20, 500, True)),
            ("money", row(20, 500, credits=1000), row(20, 500, credits=900)),
        ):
            with self.subTest(key=key):
                result = compare({"a": [left], "b": [right]})
                self.assertEqual(result["mismatches"], 1)
                self.assertFalse(result["frames"][0]["match"])
                self.assertEqual(result["first_mismatch"]["frame"], 20)

    def test_no_overlap_is_reported_separately_from_mismatch(self):
        result = compare({"a": [row(1, 500)], "b": [row(5, 500)]})
        self.assertEqual(result["shared_frames"], 0)
        self.assertEqual(result["mismatches"], 0)
        self.assertIsNone(result["first_mismatch"])

    def test_continuous_sampling_meets_on_shifted_frames(self):
        # Both seats advance by one frame per round but start one frame apart.
        left = [row(f, 500) for f in range(100, 160)]
        right = [row(f, 500) for f in range(101, 161)]
        result = compare({"a": left, "b": right})
        self.assertGreater(result["shared_frames"], 0)
        self.assertEqual(result["mismatches"], 0)

    def test_sparse_sampling_can_still_miss_every_shared_frame(self):
        left = [row(f, 500) for f in range(100, 140, 3)]
        right = [row(f, 500) for f in range(101, 141, 3)]
        self.assertEqual(compare({"a": left, "b": right})["shared_frames"], 0)

    def test_raw_summary_reads_owner_house_money_and_state(self):
        from types import SimpleNamespace as NS
        state = NS(current_frame=321,
                   objects=[NS(object_type=6, coordinates=NS(x=20096, y=27776),
                               health=468, being_repaired=False, pointer_house=99,
                               HasField=lambda name: name == "coordinates")],
                   houses=[NS(self=99, money=1234)])
        row = summarize_raw(state, (78, 108))
        self.assertEqual(row["frame"], 321)
        self.assertEqual(row["health"], 468)
        self.assertEqual(row["credits"], 1234)
        self.assertEqual(world_of((78, 108)), (20096, 27776))

    def test_raw_summary_requires_exactly_one_match(self):
        from types import SimpleNamespace as NS
        empty = NS(current_frame=1, objects=[], houses=[])
        with self.assertRaises(ValueError):
            summarize_raw(empty, (78, 108))


if __name__ == "__main__":
    unittest.main()
