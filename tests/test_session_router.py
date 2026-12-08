import time
import unittest

from ra2yr_agent.mcp.router import SessionRouter


def _sleep(delay, tag, out):
    time.sleep(delay)
    out.append(tag)


class SessionRouterTests(unittest.TestCase):
    def test_same_session_serial(self):
        router = SessionRouter()
        out = []
        start = time.monotonic()
        f1 = router.submit("a", _sleep, 0.2, "one", out)
        f2 = router.submit("a", _sleep, 0.2, "two", out)
        f1.result(2); f2.result(2)
        self.assertGreaterEqual(time.monotonic() - start, 0.35)
        self.assertEqual(out, ["one", "two"])
        router.close()

    def test_different_sessions_parallel(self):
        router = SessionRouter()
        out = []
        start = time.monotonic()
        f1 = router.submit("a", _sleep, 0.2, "one", out)
        f2 = router.submit("b", _sleep, 0.2, "two", out)
        f1.result(2); f2.result(2)
        self.assertLess(time.monotonic() - start, 0.35)
        self.assertEqual(sorted(out), ["one", "two"])
        router.close()

    def test_global_lane_serial(self):
        router = SessionRouter()
        out = []
        start = time.monotonic()
        f1 = router.submit_global(_sleep, 0.2, "one", out)
        f2 = router.submit_global(_sleep, 0.2, "two", out)
        f1.result(2); f2.result(2)
        self.assertGreaterEqual(time.monotonic() - start, 0.35)
        self.assertEqual(out, ["one", "two"])
        router.close()

    def test_closed_router_rejects(self):
        router = SessionRouter()
        router.close()
        with self.assertRaises(RuntimeError):
            router.submit("a", lambda: None)


if __name__ == "__main__":
    unittest.main()
