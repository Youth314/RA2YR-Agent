"""EnginePort concurrency: state serialization, wait_frames and command channel."""

from __future__ import annotations

import threading
import time
import unittest

from ra2yr_agent.engine_port import EnginePort
from ra2yr_agent.engine_port.api import _SerializedCommands

from tests.test_current_state import Reader
from tests.test_frame_clock import FrameReader


class LockedReader(Reader):
    """Detect two reads overlapping on the shared observation connection."""

    def __init__(self):
        super().__init__()
        self._guard = threading.Lock()
        self._active = 0
        self._overlapped = False

    @property
    def overlapped(self):
        with self._guard:
            return self._overlapped

    def read_value(self, field):
        with self._guard:
            self._active += 1
            if self._active > 1:
                self._overlapped = True
        try:
            time.sleep(0.001)
            with self._guard:
                return super().read_value(field)
        finally:
            with self._guard:
                self._active -= 1


class EnginePortConcurrencyTests(unittest.TestCase):
    def test_concurrent_queries_do_not_overlap_their_reads(self):
        reader = LockedReader()
        engine = EnginePort(reader)
        errors = []

        def work():
            try:
                for _ in range(10):
                    result = engine.query_units(fields=["*"])
                    self.assertEqual(result["returned"], 1)
            except Exception as error:  # noqa: BLE001 - surfaced below
                errors.append(error)

        threads = [threading.Thread(target=work) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        self.assertEqual(errors, [])
        self.assertFalse(reader.overlapped)

    def test_wait_frames_does_not_need_the_state_lock(self):
        engine = EnginePort(reader=FrameReader())
        engine.frame_poll_interval = 0.01
        result = {}

        def wait():
            try:
                result["frame"] = engine.wait_frames(2, timeout=2)
            except Exception as error:  # noqa: BLE001 - surfaced below
                result["error"] = error

        with engine._state_lock:
            thread = threading.Thread(target=wait)
            thread.start()
            thread.join(timeout=1.5)
            self.assertFalse(thread.is_alive(),
                             "wait_frames blocked on the projection lock")
        self.assertNotIn("error", result)
        self.assertGreaterEqual(result["frame"], 2)

    def test_serialized_commands_never_overlap(self):
        class Commands:
            def __init__(self):
                self.lock = threading.Lock()
                self.active = 0
                self.overlapped = False

            def send(self, value):
                with self.lock:
                    self.active += 1
                    if self.active > 1:
                        self.overlapped = True
                time.sleep(0.002)
                with self.lock:
                    self.active -= 1
                return value

        inner = Commands()
        proxy = _SerializedCommands(inner, threading.Lock())
        errors = []

        def work(index):
            try:
                for value in range(10):
                    self.assertEqual(proxy.send((index, value)), (index, value))
            except Exception as error:  # noqa: BLE001 - surfaced below
                errors.append(error)

        threads = [threading.Thread(target=work, args=(index,))
                   for index in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        self.assertEqual(errors, [])
        self.assertFalse(inner.overlapped)


if __name__ == "__main__":
    unittest.main()
