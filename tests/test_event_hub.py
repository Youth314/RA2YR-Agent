import unittest

from ra2yr_agent.mcp.events import EventHub


class EventHubTests(unittest.TestCase):
    def setUp(self):
        self.sent = []
        self.hub = EventHub(lambda client, envelope: self.sent.append((client, envelope)))

    def test_matching_event_is_routed_to_session(self):
        self.hub.subscribe("a", name="push", types=["unit_seen"],
                           where={"owner": 2})
        self.hub.handle("a", {"event": "unit_seen", "frame": 5,
                              "data": {"owner": 2}})
        self.hub.handle("b", {"event": "unit_seen", "frame": 5,
                              "data": {"owner": 2}})
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.sent[0][0], "a")
        self.assertEqual(self.sent[0][1]["subscription"], "push")

    def test_unsubscribe(self):
        self.hub.subscribe("a", name="push")
        self.assertTrue(self.hub.unsubscribe("a", "push")["removed"])
        self.hub.handle("a", {"event": "unit_seen"})
        self.assertEqual(self.sent, [])

    def test_cooldown_frames(self):
        self.hub.subscribe("a", name="push", cooldown_frames=10)
        self.hub.handle("a", {"event": "unit_seen", "frame": 100})
        self.hub.handle("a", {"event": "unit_seen", "frame": 105})
        self.hub.handle("a", {"event": "unit_seen", "frame": 111})
        self.assertEqual(len(self.sent), 2)

    def test_server_notification_carries_target(self):
        import io
        import json
        from ra2yr_agent.mcp.server import MCPServer
        server = MCPServer()
        sink = io.StringIO()
        server._output = sink
        server._events.subscribe("session-a", name="push", types=["unit_seen"])
        server._events.handle("session-a", {"event": "unit_seen", "frame": 1})
        payload = json.loads(sink.getvalue().splitlines()[0])
        self.assertEqual(payload["method"], "notifications/message")
        self.assertEqual(payload["params"]["data"]["target"], "session-a")

    def test_notify(self):
        self.hub.notify("a", "hello", {"x": 1})
        self.assertEqual(self.sent[0][1]["notice"], "model_notify")
        self.assertEqual(self.sent[0][1]["message"], "hello")


if __name__ == "__main__":
    unittest.main()
