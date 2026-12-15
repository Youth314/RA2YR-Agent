import threading
import time
import unittest

from ra2yr_agent.seat_lease import SeatBusyError, SeatClosedError, SeatWriteGate


class SeatWriteGateTests(unittest.TestCase):
    def test_reentrant_and_nested(self):
        gate = SeatWriteGate()
        gate.acquire("run:1")
        gate.acquire("run:1")
        self.assertEqual(gate.snapshot()["depth"], 2)
        gate.release("run:1")
        self.assertEqual(gate.snapshot()["owner"], "run:1")
        gate.release("run:1")
        self.assertIsNone(gate.snapshot()["owner"])

    def test_other_owner_times_out_with_holder(self):
        gate = SeatWriteGate()
        gate.acquire("run:1")
        with self.assertRaises(SeatBusyError) as caught:
            gate.acquire("handler:a", timeout=0.05)
        self.assertEqual(caught.exception.holder, "run:1")
        self.assertGreater(caught.exception.since, 0.0)
        self.assertEqual(gate.snapshot()["waiting"], 0)

    def test_zero_timeout_fails_immediately(self):
        gate = SeatWriteGate()
        gate.acquire("run:1")
        started = time.monotonic()
        with self.assertRaises(SeatBusyError):
            gate.acquire("run:2", timeout=0)
        self.assertLess(time.monotonic() - started, 0.2)

    def test_waiter_acquires_after_release(self):
        gate = SeatWriteGate()
        gate.acquire("run:1")
        order = []

        def waiter():
            gate.acquire("run:2", timeout=2)
            order.append("acquired")
            gate.release("run:2")

        thread = threading.Thread(target=waiter)
        thread.start()
        time.sleep(0.05)
        self.assertEqual(order, [])
        gate.release("run:1")
        thread.join(2)
        self.assertEqual(order, ["acquired"])

    def test_release_all_drops_every_level(self):
        gate = SeatWriteGate()
        gate.acquire("run:1")
        gate.acquire("run:1")
        gate.release_all("run:1")
        self.assertIsNone(gate.snapshot()["owner"])
        gate.acquire("other")
        gate.release("other")

    def test_close_refuses_new_owners_but_keeps_the_holder(self):
        gate = SeatWriteGate()
        gate.acquire("run:1")
        gate.close()
        with self.assertRaises(SeatClosedError):
            gate.acquire("run:2")
        gate.release("run:1")
        self.assertIsNone(gate.snapshot()["owner"])
        with self.assertRaises(SeatClosedError):
            gate.acquire("run:1")

    def test_close_wakes_a_waiter_with_closed(self):
        gate = SeatWriteGate()
        gate.acquire("run:1")
        errors = []

        def waiter():
            try:
                gate.acquire("run:2", timeout=5)
            except SeatClosedError as error:
                errors.append(error)

        thread = threading.Thread(target=waiter)
        thread.start()
        time.sleep(0.05)
        gate.close()
        thread.join(2)
        self.assertEqual(len(errors), 1)
        self.assertEqual(gate.snapshot()["waiting"], 0)

    def test_poison_marks_the_reason_and_keeps_the_holder(self):
        gate = SeatWriteGate()
        gate.acquire("run:1")
        gate.poison("in-flight write")
        snap = gate.snapshot()
        self.assertTrue(snap["closed"])
        self.assertEqual(snap["reason"], "in-flight write")
        self.assertEqual(snap["owner"], "run:1")
        with self.assertRaises(SeatClosedError) as caught:
            gate.acquire("run:2")
        self.assertEqual(caught.exception.reason, "in-flight write")

    def test_flow_releases_on_exception(self):
        gate = SeatWriteGate()
        with self.assertRaises(RuntimeError):
            with gate.flow("handler:a"):
                raise RuntimeError("boom")
        self.assertIsNone(gate.snapshot()["owner"])
        gate.acquire("run:1")
        gate.release("run:1")

    def test_invalid_owner_is_rejected(self):
        gate = SeatWriteGate()
        with self.assertRaises(ValueError):
            gate.acquire("")
        with self.assertRaises(ValueError):
            gate.release("nobody")

    def test_handler_and_run_owners_are_mutually_exclusive(self):
        gate = SeatWriteGate()

        def holder():
            with gate.flow("handler:e"):
                time.sleep(0.2)

        thread = threading.Thread(target=holder)
        thread.start()
        time.sleep(0.05)
        with self.assertRaises(SeatBusyError):
            gate.acquire("run:1", timeout=0.05)
        thread.join(2)
        gate.acquire("run:1", timeout=0.05)
        gate.release("run:1")


if __name__ == "__main__":
    unittest.main()
