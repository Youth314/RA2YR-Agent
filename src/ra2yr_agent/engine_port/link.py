"""Bind the asynchronous command channel to one game instance.

The MCP server outlives the game: a match can be restarted, the executable can
be killed between two tool calls, and a socket that carried an unconfirmed
command must never be reused. This module keeps those concerns apart:

* a retired socket is replaced, not remembered as a permanent failure;
* the instance identity reported by the running service decides when cached
  observations belong to a different game;
* attaching is lazy, so ordinary tool calls never require a separate handshake.
"""

from __future__ import annotations

from typing import Any, Callable

from ..engine.ra2yrcpp.async_client import RA2YRCppAsyncClient
from ..engine.ra2yrcpp.client import RA2YRCppClient, RA2YRCppError

#: Game-loop commands wait longer than a plain read: the loop only runs while
#: the game window keeps processing frames.
COMMAND_TIMEOUT = 30.0


class GameLink:
    """Own the command channel of whichever game instance is current."""

    def __init__(self, client: RA2YRCppClient,
                 channel_factory: Callable[[], Any] | None = None) -> None:
        self._client = client
        self._channel_factory = channel_factory
        self._channel: Any = None
        self.instance_id: str | None = None

    def _build_channel(self) -> Any:
        if self._channel_factory is not None:
            return self._channel_factory()
        return RA2YRCppAsyncClient(
            host=self._client.host, port=self._client.port,
            timeout=max(self._client._timeout, COMMAND_TIMEOUT))

    @property
    def attached(self) -> bool:
        return self._channel is not None and not getattr(self._channel, "retired", True)

    def probe_instance(self) -> str:
        """Read the running service identity; fails when no game listens."""
        proto = self._client._proto
        response = self._client.execute(proto.commands_builtin.GetSystemState())
        instance = str(getattr(response.state, "instance_id", "") or "")
        if not instance:
            raise RA2YRCppError(
                "the game service did not report an instance id; rebuild the engine "
                "and restart the game")
        return instance

    def attach(self) -> dict[str, Any]:
        """Drop any previous channel and bind to the instance running now."""
        return self._rebind(self.probe_instance())

    def _rebind(self, instance: str) -> dict[str, Any]:
        previous, previous_id = self._channel, self.instance_id
        if previous is not None:
            previous.retire()
        self._channel = self._build_channel()
        self.instance_id = instance
        return {"instance_id": instance,
                "previous_instance_id": previous_id,
                "restarted": previous_id is not None and previous_id != instance}

    def channel(self) -> Any:
        """Return a channel safe to submit on, rebinding when the game changed.

        Checking the instance before reuse costs one small read, and it turns
        "the game was replaced" into a clean rebind instead of a write to a dead
        socket whose outcome would be unknowable.
        """
        if self._channel is not None and not getattr(self._channel, "retired", True):
            current = self.probe_instance()
            if current == self.instance_id:
                return self._channel
            self._rebind(current)
            return self._channel
        self._rebind(self.probe_instance())
        return self._channel

    def close(self) -> None:
        channel, self._channel = self._channel, None
        if channel is not None:
            channel.retire()


def async_provider(link: GameLink) -> Callable[[], Any]:
    """Adapter for callers that only accept a zero-argument channel getter."""
    return link.channel
