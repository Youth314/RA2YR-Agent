"""Offline checks for the per-seat CPU affinity rules; no Windows is involved."""
from __future__ import annotations

import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ra2yr_agent.runtime import affinity  # noqa: E402


class SettingsTests(unittest.TestCase):
    def test_affinity_is_enabled_by_default(self):
        for config in ({}, {"cpu_affinity": None}, {"cpu_affinity": {}}):
            with self.subTest(config=config):
                self.assertEqual(affinity.settings(config), {"enabled": True, "cores": None})

    def test_the_switch_and_the_core_list_are_read(self):
        self.assertEqual(affinity.settings({"cpu_affinity": {"enabled": False}}),
                         {"enabled": False, "cores": None})
        self.assertEqual(affinity.settings({"cpu_affinity": {"cores": [6, 8]}}),
                         {"enabled": True, "cores": [6, 8]})

    def test_invalid_overrides_are_refused(self):
        invalid = [False, [], "on", 1, {"enabled": "no"}, {"cores": []}, {"cores": [1, 1]},
                   {"cores": [True]}, {"cores": [-1]}, {"cores": [63]}, {"cores": [1.5]},
                   {"cores": 4}, {"enabled": True, "extra": 1}]
        for value in invalid:
            with self.subTest(value=value), self.assertRaises(ValueError):
                affinity.settings({"cpu_affinity": value})

    def test_a_bad_config_object_is_refused(self):
        for value in (None, [], "config"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                affinity.settings(value)


class OrderTests(unittest.TestCase):
    def test_one_logical_cpu_per_core_with_p_cores_first(self):
        topology = [(0, [16]), (1, [0, 1]), (1, [2, 3]), (0, [17])]
        self.assertEqual(affinity.order_cores(topology), [0, 2, 16, 17])
        self.assertEqual(affinity.order_cores([(1, [])]), [])


class AllocationTests(unittest.TestCase):
    def test_the_topology_spreads_seats_over_distinct_physical_cores(self):
        topology = [(1, [0, 1]), (1, [2, 3])]
        settings = {"enabled": True, "cores": None}
        self.assertEqual(affinity.allocation(0, settings, topology=topology), (0, 1, ""))
        self.assertEqual(affinity.allocation(1, settings, topology=topology), (2, 4, ""))
        cpu, mask, note = affinity.allocation(2, settings, topology=topology)
        self.assertEqual((cpu, mask), (0, 1))
        self.assertIn("wraps", note)

    def test_even_numbers_when_the_topology_is_unavailable(self):
        settings = {"enabled": True, "cores": None}
        self.assertEqual(affinity.allocation(3, settings, logical=8), (6, 1 << 6, ""))
        cpu, mask, note = affinity.allocation(4, settings, logical=8)
        self.assertEqual((cpu, mask), (0, 1))
        self.assertIn("wraps", note)

    def test_an_explicit_core_list_wins_and_wraps(self):
        settings = {"enabled": True, "cores": [6, 8]}
        self.assertEqual(affinity.allocation(0, settings), (6, 1 << 6, ""))
        self.assertEqual(affinity.allocation(1, settings), (8, 1 << 8, ""))
        cpu, mask, note = affinity.allocation(2, settings)
        self.assertEqual((cpu, mask), (6, 1 << 6))
        self.assertIn("cores list", note)

    def test_a_negative_seat_is_refused(self):
        for seat in (-1, True, "0", 1.5):
            with self.subTest(seat=seat), self.assertRaises(ValueError):
                affinity.allocation(seat, {"enabled": True, "cores": None})

    def test_one_core_means_a_single_bit_mask(self):
        for seat in range(4):
            _cpu, mask, _note = affinity.allocation(
                seat, {"enabled": True, "cores": None},
                topology=[(1, [0, 1]), (1, [2, 3]), (1, [4, 5]), (1, [6, 7])])
            self.assertEqual(mask & (mask - 1), 0,
                             "a seat must be pinned to exactly one logical CPU")


if __name__ == "__main__":
    unittest.main()
