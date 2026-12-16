"""Workspace conventions shared by the server and the workspace initializer."""

from __future__ import annotations

from importlib.resources import files

#: A session may author this file; the server runs it after connect_seat.
ON_CONNECT_SEAT_FILE = "on_connect_seat.py"

#: Synchronous run budget for the connect entry, in seconds.
ON_CONNECT_SEAT_TIMEOUT_S = 10.0


def on_connect_seat_template() -> str:
    """The packaged starter example for the connect entry file."""
    return files("ra2yr_agent.prompts").joinpath(
        "workspace/on_connect_seat.py").read_text(encoding="utf-8")
