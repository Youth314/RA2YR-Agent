"""Link lifetime: the game may restart while the MCP server keeps running."""

from types import SimpleNamespace
import unittest

from ra2yr_agent.engine.ra2yrcpp.client import RA2YRCppError
from ra2yr_agent.engine_port import EnginePort
from ra2yr_agent.engine_port.link import GameLink
from ra2yr_agent.mcp.server import MCPServer


class Proto:
    commands_builtin = SimpleNamespace(GetSystemState=lambda: object())


class Client:
    """Only what GameLink reads: the proto entry point and the HTTP call."""

    def __init__(self, instance_id="instance-a"):
        self._proto = Proto()
        self.instance_id = instance_id
        self.host, self.port, self._timeout = "127.0.0.1", 14521, 5.0
        self.calls = 0

    def execute(self, _command):
        self.calls += 1
        return SimpleNamespace(state=SimpleNamespace(instance_id=self.instance_id))


class Channel:
    def __init__(self):
        self.retired = False
        self.retire_calls = 0

    def retire(self):
        self.retired = True
        self.retire_calls += 1


class GameLinkTests(unittest.TestCase):
    def build(self):
        created = []

        def factory():
            channel = Channel()
            created.append(channel)
            return channel

        return GameLink(Client(), channel_factory=factory), created

    def test_attach_reports_the_running_instance(self):
        link, created = self.build()
        result = link.attach()
        self.assertEqual(result["instance_id"], "instance-a")
        self.assertFalse(result["restarted"])
        self.assertIsNone(result["previous_instance_id"])
        self.assertEqual(len(created), 1)
        self.assertTrue(link.attached)

    def test_attaching_again_replaces_the_channel_without_a_restart(self):
        link, created = self.build()
        link.attach()
        again = link.attach()
        self.assertFalse(again["restarted"])
        self.assertTrue(created[0].retired)
        self.assertIs(link.channel(), created[1])

    def test_a_new_instance_is_a_restart_and_retires_the_old_channel(self):
        link, created = self.build()
        link.attach()
        link._client.instance_id = "instance-b"
        result = link.attach()
        self.assertTrue(result["restarted"])
        self.assertEqual(result["previous_instance_id"], "instance-a")
        self.assertTrue(created[0].retired)
        self.assertIs(link.channel(), created[1])

    def test_channel_attaches_lazily_and_is_replaced_after_retirement(self):
        link, created = self.build()
        first = link.channel()
        self.assertEqual(len(created), 1)
        self.assertIs(link.channel(), first)
        first.retire()
        second = link.channel()
        self.assertIsNot(second, first)
        self.assertEqual(len(created), 2)
        self.assertTrue(link.attached)

    def test_a_service_without_an_instance_id_is_rejected(self):
        link = GameLink(Client(instance_id=""))
        with self.assertRaisesRegex(RA2YRCppError, "instance id"):
            link.attach()

    def test_close_retires_the_current_channel(self):
        link, created = self.build()
        link.attach()
        link.close()
        self.assertTrue(created[0].retired)
        self.assertFalse(link.attached)


class AttachedPortTests(unittest.TestCase):
    def build(self, instance_id="instance-a"):
        # Only the observation reset is under test, so a channel factory keeps
        # this case independent of the generated protocol bindings.
        client = Client(instance_id)
        port = EnginePort(reader=SimpleNamespace(client=client))
        port._link = GameLink(client, channel_factory=Channel)
        return port

    def test_attaching_drops_observations_when_the_game_changed(self):
        port = self.build()
        port._cache_key = ("stale",)
        port._pool_ready = True
        port._player_state = {"player": {"house_id": 0}}
        first = port.attach_game()
        self.assertFalse(first["restarted"])
        self.assertEqual(port._cache_key, ("stale",))
        port._link._client.instance_id = "instance-b"
        second = port.attach_game()
        self.assertTrue(second["restarted"])
        self.assertIsNone(port._cache_key)
        self.assertFalse(port._pool_ready)
        self.assertEqual(port._player_state, {})


if __name__ == "__main__":
    unittest.main()
