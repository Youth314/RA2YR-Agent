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

    def test_ledger_records_events_for_polling(self):
        self.hub.handle("a", {"event": "unit_seen", "frame": 5,
                              "data": {"owner": 2}})
        page = self.hub.poll("a")
        self.assertEqual(page["latest_id"], 1)
        self.assertEqual(page["next_after_id"], 1)
        self.assertFalse(page["gap"])
        self.assertEqual(page["events"][0]["event"], "unit_seen")
        self.assertEqual(page["events"][0]["data"], {"owner": 2})
        self.assertEqual(self.sent, [])

    def test_poll_cursor_is_per_session_and_supports_filters(self):
        self.hub.handle("a", {"event": "unit_seen", "frame": 1,
                              "data": {"owner": 1}})
        self.hub.handle("a", {"event": "unit_lost", "frame": 2,
                              "data": {"owner": 1}})
        self.hub.handle("b", {"event": "unit_seen", "frame": 1,
                              "data": {"owner": 1}})
        page = self.hub.poll("a", after_id=1)
        self.assertEqual([item["event"] for item in page["events"]], ["unit_lost"])
        self.assertEqual(page["latest_id"], 2)
        self.assertEqual(self.hub.poll("b")["latest_id"], 1)
        page = self.hub.poll("a", after_id=0, types=["unit_seen"])
        self.assertEqual([item["id"] for item in page["events"]], [1])
        page = self.hub.poll("a", after_id=0, where={"owner": 1})
        self.assertEqual(len(page["events"]), 2)

    def test_perception_is_attached_to_records_and_notifications(self):
        from ra2yr_agent.mcp.event_catalog import event_perception
        hub = EventHub(lambda client, envelope: self.sent.append((client, envelope)),
                       perception=event_perception)
        hub.subscribe("a", name="push", types=["superweapon_launched"])
        hub.handle("a", {"event": "superweapon_launched", "frame": 5,
                         "data": {"type": 4}})
        record = hub.poll("a")["events"][0]
        self.assertEqual(record["perception"][0]["key"], "EVA_ChronosphereActivated")
        self.assertEqual(self.sent[0][1]["perception"][0]["key"],
                         "EVA_ChronosphereActivated")
        hub.handle("a", {"event": "superweapon_launched", "frame": 6,
                         "data": {"type": 3}})
        self.assertNotIn("perception", hub.poll("a")["events"][1])

    def test_mute_suppresses_notifications_but_keeps_the_ledger(self):
        self.hub.subscribe("a", name="push", types=["unit_seen"])
        self.hub.mute("a", "unit_seen")
        self.assertEqual(self.hub.list_mutes("a"), ["unit_seen"])
        self.hub.handle("a", {"event": "unit_seen", "frame": 8,
                              "data": {"owner": 1}})
        self.assertEqual(self.sent, [])
        self.assertEqual(self.hub.poll("a")["events"][0]["event"], "unit_seen")
        self.hub.mute("a", "unit_seen", on=False)
        self.hub.handle("a", {"event": "unit_seen", "frame": 9,
                              "data": {"owner": 1}})
        self.assertEqual(len(self.sent), 1)

    def test_wake_false_still_records_but_does_not_notify(self):
        self.hub.subscribe("a", name="silent", types=["unit_seen"], wake=False)
        self.hub.handle("a", {"event": "unit_seen", "frame": 8,
                              "data": {"owner": 1}})
        self.assertEqual(self.sent, [])
        self.assertEqual(self.hub.poll("a")["events"][0]["event"], "unit_seen")

    def test_ledger_is_bounded_and_reports_a_cursor_gap(self):
        hub = EventHub(lambda client, envelope: None, ledger_size=2)
        for frame in range(1, 4):
            hub.handle("a", {"event": "unit_seen", "frame": frame})
        page = hub.poll("a")
        self.assertEqual([item["id"] for item in page["events"]], [2, 3])
        self.assertEqual(page["dropped"], 1)
        self.assertTrue(hub.poll("a", after_id=0)["gap"])
        self.assertFalse(hub.poll("a", after_id=1)["gap"])

    def test_clear_ledger_keeps_subscriptions_and_mutes(self):
        self.hub.subscribe("a", name="push", types=["unit_seen"])
        self.hub.mute("a", "unit_seen")
        self.hub.handle("a", {"event": "unit_seen", "frame": 5})
        self.assertEqual(len(self.sent), 0)
        self.hub.clear_ledger("a")
        self.assertEqual(self.hub.poll("a")["events"], [])
        self.assertEqual([spec["name"] for spec in self.hub.list("a")], ["push"])
        self.assertEqual(self.hub.list_mutes("a"), ["unit_seen"])
        self.hub.mute("a", "unit_seen", on=False)
        self.hub.handle("a", {"event": "unit_seen", "frame": 6})
        self.assertEqual(len(self.sent), 1)

    def test_clear_drops_ledger_and_resets_ids(self):
        self.hub.handle("a", {"event": "unit_seen"})
        self.hub.clear("a")
        self.assertIsNone(self.hub.poll("a")["first_id"])
        self.hub.handle("a", {"event": "unit_seen"})
        self.assertEqual(self.hub.poll("a")["latest_id"], 1)

    def test_server_mutes_default_action_notices(self):
        import io
        from types import SimpleNamespace
        from ra2yr_agent.mcp.server import MCPServer

        server = MCPServer()
        server._registry = None
        server._output = io.StringIO()
        seat = SimpleNamespace(binding=SimpleNamespace(holder="s1"))
        server._events.mute("s1", "unit_lost")
        server._notify_seat(seat, {"notice": "unit_lost", "data": {}})
        self.assertEqual(server._output.getvalue(), "")
        server._events.mute("s1", "unit_lost", on=False)
        server._notify_seat(seat, {"notice": "unit_lost", "data": {}})
        self.assertIn('"target":"s1"', server._output.getvalue())

    def test_notify(self):
        self.hub.notify("a", "hello", {"x": 1})
        self.assertEqual(self.sent[0][1]["notice"], "model_notify")
        self.assertEqual(self.sent[0][1]["message"], "hello")
        self.assertIs(self.sent[0][1]["urgent"], False)
        self.hub.notify("a", "now", {"x": 2}, urgent=True)
        self.assertIs(self.sent[1][1]["urgent"], True)
        self.assertEqual(self.sent[1][1]["message"], "now")
        with self.assertRaisesRegex(ValueError, "urgent must be a boolean"):
            self.hub.notify("a", "bad", urgent="yes")


if __name__ == "__main__":
    unittest.main()
