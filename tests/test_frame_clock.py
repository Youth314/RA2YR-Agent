"""Frame waits share one on-demand pump and stay silent while idle."""

from __future__ import annotations

import sys
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ra2yr_agent.engine_port.api import (EnginePort, FrameClockReset,
                                         FrameWaitCancelled,
                                         FrameWaitInterrupted)


class FrameReader:
    """Every probe advances the frame; no game state is needed for the pump."""

    def __init__(self, step: int = 1):
        self.frame = 0
        self.reads = 0
        self.step = step
        self.lock = threading.Lock()

    def read_value(self, name):
        with self.lock:
            self.reads += 1
            self.frame += self.step
            return NS(data=NS(game_state=NS(current_frame=self.frame)))


def port(reader):
    made = EnginePort(reader=reader)
    made.frame_poll_interval = 0.01
    return made


class FrameClockTest(unittest.TestCase):
    def test_idle_port_starts_no_pump(self):
        reader = FrameReader()
        engine = port(reader)
        time.sleep(0.1)
        self.assertEqual(engine._frame_pumps, 0)
        self.assertEqual(reader.reads, 0)

    def test_wait_returns_when_the_target_frame_arrives(self):
        reader = FrameReader()
        engine = port(reader)
        reached = engine.wait_frames(3, timeout=2)
        self.assertGreaterEqual(reached, 3)
        self.assertEqual(engine._frame_pumps, 1)

    def test_two_waiters_share_one_pump(self):
        reader = FrameReader()
        engine = port(reader)
        results = []
        errors = []

        def wait():
            try:
                results.append(engine.wait_frames(5, timeout=2))
            except Exception as error:  # noqa: BLE001 - surfaced below
                errors.append(error)

        threads = [threading.Thread(target=wait) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=3)
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 2)
        self.assertTrue(all(frame >= 5 for frame in results))
        self.assertEqual(engine._frame_pumps, 1)

    def test_cancel_stops_the_wait_and_the_pump_becomes_idle(self):
        reader = FrameReader()
        engine = port(reader)
        cancel = threading.Event()
        timer = threading.Timer(0.05, cancel.set)
        timer.start()
        self.addCleanup(timer.cancel)
        with self.assertRaises(FrameWaitCancelled) as caught:
            engine.wait_frames(10_000, cancel=cancel)
        self.assertEqual(caught.exception.code, "wait_cancelled")
        deadline = time.monotonic() + 1
        while engine._frame_pump is not None and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertIsNone(engine._frame_pump)

    def test_timeout_reports_the_last_frame(self):
        reader = FrameReader()
        engine = port(reader)
        with self.assertRaises(TimeoutError):
            engine.wait_frames(10, timeout=0.05)
        self.assertEqual(engine._frame_pumps, 1)

    def test_frames_yields_advances(self):
        reader = FrameReader()
        engine = port(reader)
        seen = []
        for frame in engine.frames(timeout=2):
            seen.append(frame)
            if len(seen) == 2:
                break
        self.assertEqual(len(seen), 2)
        self.assertLess(seen[0], seen[1])

    def test_a_same_generation_frame_regression_does_not_claim_a_new_match(self):
        class Regressing:
            def __init__(self):
                self.values = [1, 2, 1, 2, 3]
                self.lock = threading.Lock()

            def read_value(self, name):
                with self.lock:
                    value = self.values.pop(0) if self.values else 3
                return NS(data=NS(game_state=NS(current_frame=value)))

        engine = port(Regressing())
        engine._frame = 10
        with self.assertRaises(TimeoutError):
            engine.wait_frames(1, timeout=0.15)
        self.assertEqual(engine.frame, 10)
        self.assertEqual(engine._frame_generation, 0)

    def test_an_explicit_match_reset_cancels_the_waiter(self):
        engine = port(FrameReader(step=0))
        engine._frame = 10
        errors = []

        def wait():
            try:
                engine.wait_frames(1, timeout=2)
            except Exception as error:  # noqa: BLE001 - surfaced below
                errors.append(error)

        thread = threading.Thread(target=wait)
        thread.start()
        time.sleep(0.05)
        engine._reset_frame_clock("new match")
        thread.join(timeout=3)
        self.assertFalse(thread.is_alive())
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], FrameClockReset)
        self.assertEqual(errors[0].code, "frame_clock_reset")
        self.assertEqual(errors[0].reason, "new match")
        self.assertEqual(engine.frame, 0)

    def test_match_started_event_resets_the_frame_clock(self):
        engine = port(FrameReader(step=0))
        engine._frame = 10
        errors = []

        def wait():
            try:
                engine.wait_frames(1, timeout=2)
            except Exception as error:  # noqa: BLE001 - surfaced below
                errors.append(error)

        thread = threading.Thread(target=wait)
        thread.start()
        time.sleep(0.05)
        engine._deliver_event({"event": "match_started", "frame": 0,
                               "data": {}, "interrupt": False})
        thread.join(timeout=3)
        self.assertFalse(thread.is_alive())
        self.assertIsInstance(errors[0], FrameClockReset)
        self.assertEqual(errors[0].reason, "new match started")

    def test_leaving_in_game_stage_resets_the_waiter(self):
        from tests.test_current_state import Reader

        reader = Reader()
        engine = port(reader)
        engine.refresh_state()
        engine._frame = 100
        errors = []

        def wait():
            try:
                engine.wait_frames(1, timeout=2)
            except Exception as error:  # noqa: BLE001 - surfaced below
                errors.append(error)

        thread = threading.Thread(target=wait)
        thread.start()
        time.sleep(0.05)
        reader.state.stage = 3
        engine.refresh_state(force=True)
        thread.join(timeout=3)
        self.assertFalse(thread.is_alive())
        self.assertIsInstance(errors[0], FrameClockReset)
        self.assertEqual(errors[0].reason, "match boundary")

    def test_closing_the_port_interrupts_the_waiter(self):
        engine = port(FrameReader(step=0))
        engine._frame = 10
        errors = []

        def wait():
            try:
                engine.wait_frames(1, timeout=2)
            except Exception as error:  # noqa: BLE001 - surfaced below
                errors.append(error)

        thread = threading.Thread(target=wait)
        thread.start()
        time.sleep(0.05)
        engine.close()
        thread.join(timeout=3)
        self.assertFalse(thread.is_alive())
        self.assertIsInstance(errors[0], FrameWaitInterrupted)
        self.assertEqual(errors[0].code, "wait_interrupted")

    def test_older_probe_cannot_publish_after_a_newer_frame(self):
        class Reader:
            def __init__(self):
                self.call = 0
                self.lock = threading.Lock()

            def read_value(self, name):
                with self.lock:
                    self.call += 1
                    frame = 5 if self.call == 1 else 10
                return NS(data=NS(game_state=NS(current_frame=frame)))

        engine = port(Reader())
        original_set_frame = engine._set_frame
        paused = threading.Event()
        release = threading.Event()
        paused_once = False

        def controlled_set_frame(frame, **kwargs):
            nonlocal paused_once
            if frame == 5 and not paused_once:
                paused_once = True
                paused.set()
                release.wait(2)
            original_set_frame(frame, **kwargs)

        engine._set_frame = controlled_set_frame
        self.addCleanup(release.set)
        first = threading.Thread(target=engine._probe_frame)
        first.start()
        self.assertTrue(paused.wait(2))
        second = threading.Thread(target=engine._probe_frame)
        second.start()
        # Without ordering a stale probe can publish frame 5 after the newer
        # frame 10 has already been observed.
        time.sleep(0.1)
        release.set()
        first.join(timeout=3)
        second.join(timeout=3)
        self.assertFalse(first.is_alive())
        self.assertFalse(second.is_alive())
        self.assertEqual(engine.frame, 10)
        self.assertEqual(engine._frame_generation, 0)

    def test_rejects_invalid_arguments(self):
        engine = port(FrameReader())
        with self.assertRaises(ValueError):
            engine.wait_frames(0)
        with self.assertRaises(ValueError):
            engine.wait_frames(True)
        with self.assertRaises(ValueError):
            engine.wait_frames(1, timeout=0)
        with self.assertRaises(ValueError):
            engine.wait_frames(1, cancel=object())


if __name__ == "__main__":
    unittest.main()
