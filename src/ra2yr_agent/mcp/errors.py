"""Structured tool errors: stable codes the model can act on."""

from __future__ import annotations

from typing import Any


class ToolError(Exception):
    """A failure whose code, retryability and next action are part of the answer."""

    def __init__(self, code: str, message: str, *, retryable: bool = False,
                 action: str = "stop", match_id: str | None = None,
                 seat_id: str | None = None, seat_index: int | None = None,
                 run_id: str | None = None,
                 active_runs: list[str] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable
        self.action = action
        self.match_id = match_id
        self.seat_id = seat_id
        self.seat_index = seat_index
        self.run_id = run_id
        self.active_runs = list(active_runs) if active_runs else []

    def structured(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "code": self.code,
            "retryable": self.retryable,
            "action": self.action,
        }
        if self.match_id:
            data["match_id"] = self.match_id
        if self.seat_id:
            data["seat_id"] = self.seat_id
        if self.seat_index is not None:
            data["seat_index"] = self.seat_index
        if self.run_id:
            data["run_id"] = self.run_id
        if self.active_runs:
            data["active_runs"] = list(self.active_runs)
        return data


def seat_taken_over(message: str, *, match_id: str | None = None,
                    seat_id: str | None = None,
                    seat_index: int | None = None) -> ToolError:
    return ToolError("seat_taken_over", message, retryable=False,
                     action="stop_and_notify_user", match_id=match_id,
                     seat_id=seat_id, seat_index=seat_index)


def seat_not_bound(message: str, *, match_id: str | None = None) -> ToolError:
    return ToolError("seat_not_bound", message, retryable=False,
                     action="connect_seat", match_id=match_id)


def seat_unknown(message: str, *, match_id: str | None = None) -> ToolError:
    return ToolError("seat_unknown", message, retryable=False,
                     action="request_registration", match_id=match_id)


def seat_key_invalid(message: str) -> ToolError:
    return ToolError("seat_key_invalid", message, retryable=False,
                     action="request_new_key")


def match_ended(message: str, *, match_id: str | None = None,
                seat_id: str | None = None,
                seat_index: int | None = None) -> ToolError:
    return ToolError("match_ended", message, retryable=False, action="stop",
                     match_id=match_id, seat_id=seat_id, seat_index=seat_index)


def game_disconnected(message: str, *, match_id: str | None = None,
                      seat_id: str | None = None,
                      seat_index: int | None = None) -> ToolError:
    return ToolError("game_disconnected", message, retryable=True,
                     action="reconnect", match_id=match_id,
                     seat_id=seat_id, seat_index=seat_index)


def run_limit(message: str, *, active_runs: list[str] | None = None) -> ToolError:
    return ToolError("run_limit", message, retryable=True,
                     action="wait_or_cancel", active_runs=active_runs)


def run_unknown(message: str, *, run_id: str | None = None) -> ToolError:
    return ToolError("run_unknown", message, retryable=False, action="stop",
                     run_id=run_id)


def seat_closed(message: str, *, match_id: str | None = None,
                seat_id: str | None = None,
                seat_index: int | None = None) -> ToolError:
    return ToolError("seat_closed", message, retryable=False,
                     action="restart_match", match_id=match_id,
                     seat_id=seat_id, seat_index=seat_index)
