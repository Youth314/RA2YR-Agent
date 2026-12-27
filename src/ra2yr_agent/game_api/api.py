"""Thin, synchronous wrapper over the UI operation protos.

The API deliberately does not observe the game. Callers receive submission
receipts only; effects are checked through the observation layer.
"""

from __future__ import annotations

from dataclasses import dataclass
from threading import RLock
from typing import Any, Literal, Protocol, Sequence

Cell = tuple[int, int]
Mode = Literal["repair", "sell", "waypoint", "beacon"]


class GameAPIError(RuntimeError):
    """Base error for UI operation failures."""


class IdentityExpired(GameAPIError):
    """An object id could not be resolved to a live object address."""


class NoUsableMembers(GameAPIError):
    """No requested object survived dispatch; no UI write was sent."""

    def __init__(self, dropped: Sequence[int] = ()) -> None:
        super().__init__("all selected objects are no longer available")
        self.dropped = tuple(dropped)


class StepFailed(GameAPIError):
    """A UI sequence stopped at a specific step."""

    def __init__(self, step: int, message: str) -> None:
        super().__init__(f"UI sequence failed at step {step}: {message}")
        self.step = step
        self.message = message


class SubmittedUnknown(GameAPIError):
    """The command was accepted but its receipt was not observed."""


class IdentityResolver(Protocol):
    def resolve_unique_id(self, object_id: int) -> int: ...


@dataclass(frozen=True)
class Receipt:
    submitted: bool
    as_of_frame: int | None = None
    generation: int | None = None


@dataclass(frozen=True)
class SequenceReceipt:
    submitted: bool
    outcome: str
    failed_step: int
    completed_steps: int
    error: str
    as_of_frame: int | None = None
    generation: int | None = None
    #: Action the decision point chose for the last click; None when no click ran.
    last_action: int | None = None
    #: Object ids removed before dispatch because they were no longer available.
    dropped: tuple[int, ...] = ()
    #: Whether a dispatched sequence changed state; only pre-dispatch refusals
    #: can state it without observing the game.
    changed: bool | None = None
    #: Stable rejection reason when no sequence was dispatched.
    reason: str | None = None
    #: Extra receipt details; the native waypoint check uses ``waypoint_check``.
    details: dict[str, Any] | None = None


@dataclass(frozen=True)
class SetSelection:
    object_ids: tuple[int, ...]


@dataclass(frozen=True)
class SetMode:
    mode: Mode
    on: bool


@dataclass(frozen=True)
class SetModifiers:
    ctrl: bool = False
    alt: bool = False
    shift: bool = False


@dataclass(frozen=True)
class Click:
    cell: Cell
    object_id: int | None = None


@dataclass(frozen=True)
class PathLoop:
    cell: Cell


@dataclass(frozen=True)
class Wait:
    frames: int = 1


Operation = SetSelection | SetMode | SetModifiers | Click | PathLoop | Wait

_MODES = {"repair", "sell", "waypoint", "beacon"}


def _cell(value: Cell) -> tuple[int, int]:
    if (not isinstance(value, tuple) or len(value) != 2 or
            any(isinstance(v, bool) or not isinstance(v, int) or v < 0
                for v in value)):
        raise ValueError("cell must be a nonnegative (x, y) tuple")
    return int(value[0]), int(value[1])


def _object_id(value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError("object_id must be a nonnegative integer")
    return value


class GameAPI:
    """Serialized UI writes over an injected command transport.

    ``commands`` is the existing ``RA2YRCppGameCommands``-shaped object;
    ``identity`` resolves public object ids to engine addresses.
    """

    def __init__(self, commands: Any, identity: IdentityResolver, *,
                 max_wait_frames: int = 10,
                 max_total_wait_frames: int = 60) -> None:
        if max_wait_frames < 1 or max_total_wait_frames < 1:
            raise ValueError("wait limits must be positive")
        self._commands = commands
        self._identity = identity
        self._max_wait_frames = int(max_wait_frames)
        self._max_total_wait_frames = int(max_total_wait_frames)
        self._lock = RLock()

    def _unique_id(self, object_id: int) -> int:
        try:
            return int(self._identity.resolve_unique_id(_object_id(object_id)))
        except GameAPIError:
            raise
        except Exception as error:
            raise IdentityExpired(f"object {object_id} is no longer available") from error

    def _snapshot(self) -> tuple[int | None, int | None]:
        return (getattr(self._identity, "frame", None),
                getattr(self._identity, "generation", None))

    def select(self, *object_ids: int) -> Receipt:
        return self._receipt(self.sequence(SetSelection(tuple(object_ids))))

    def click(self, cell: Cell, object_id: int | None = None) -> Receipt:
        # Compile every public write through UiSequence: only that path is
        # serialized by the C++ scheduler and cannot interleave with a wait.
        return self._receipt(self.sequence(Click(_cell(cell), object_id)))

    def set_mode(self, mode: Mode, on: bool) -> Receipt:
        return self._receipt(self.sequence(SetMode(mode, bool(on))))

    def path_loop(self, cell: Cell) -> Receipt:
        return self._receipt(self.sequence(PathLoop(_cell(cell))))

    def waypoint_state(self) -> dict[str, Any]:
        """Read the local player's planning-path capacity and native add check."""
        with self._lock:
            response = self._commands.ui_waypoint_check()
        if not isinstance(response, dict):
            raise SubmittedUnknown("waypoint check returned no state")
        if "submitted" in response and not response.get("submitted"):
            raise SubmittedUnknown("waypoint check was not evaluated")
        return dict(response)

    def sequence(self, *operations: Operation) -> SequenceReceipt:
        if not operations:
            frame, generation = self._snapshot()
            return SequenceReceipt(True, "ok", -1, 0, "", frame, generation)
        # Resolve identities and send under one lock: no partial submission and
        # no interleaving with another UI write on this instance.
        with self._lock:
            payload: list[dict[str, Any]] = []
            total_wait = 0
            for operation in operations:
                if isinstance(operation, SetSelection):
                    payload.append({
                        "op": "set_selection",
                        "object_unique_ids": [self._unique_id(i)
                                              for i in operation.object_ids],
                    })
                elif isinstance(operation, SetMode):
                    if operation.mode not in _MODES:
                        raise ValueError(f"unsupported mode: {operation.mode}")
                    payload.append({
                        "op": "set_mode", "mode": operation.mode,
                        "on": bool(operation.on),
                    })
                elif isinstance(operation, SetModifiers):
                    payload.append({
                        "op": "set_modifiers", "ctrl": bool(operation.ctrl),
                        "alt": bool(operation.alt), "shift": bool(operation.shift),
                    })
                elif isinstance(operation, Click):
                    item: dict[str, Any] = {
                        "op": "click", "cell": _cell(operation.cell)}
                    if operation.object_id is not None:
                        item["object_unique_id"] = self._unique_id(operation.object_id)
                    payload.append(item)
                elif isinstance(operation, PathLoop):
                    payload.append({"op": "path_loop", "cell": _cell(operation.cell)})
                elif isinstance(operation, Wait):
                    frames = int(operation.frames)
                    if not 1 <= frames <= self._max_wait_frames:
                        raise ValueError(
                            f"wait must be between 1 and {self._max_wait_frames} frames")
                    total_wait += frames
                    if total_wait > self._max_total_wait_frames:
                        raise ValueError(
                            f"total wait exceeds {self._max_total_wait_frames} frames")
                    payload.append({"op": "wait", "frames": frames})
                else:
                    raise TypeError(f"unsupported operation: {operation!r}")
            try:
                response = self._commands.ui_sequence(operations=payload)
            except Exception as error:
                step = getattr(error, "step", -1)
                if isinstance(step, int) and step >= 0:
                    raise StepFailed(step, str(getattr(error, "message", error))) from error
                raise
        failed = int(response.get("failed_step", -1))
        if failed >= 0 or response.get("outcome") == "failed":
            raise StepFailed(failed, str(response.get("error", "")))
        if not response.get("submitted"):
            raise SubmittedUnknown("sequence submission is unknown")
        frame, generation = self._snapshot()
        return SequenceReceipt(
            submitted=True,
            outcome=str(response.get("outcome", "ok")),
            failed_step=failed,
            completed_steps=int(response.get("completed_steps", len(payload))),
            error=str(response.get("error", "")),
            as_of_frame=frame,
            generation=generation,
            last_action=(None if "last_action" not in response
                         else int(response["last_action"])),
        )

    @staticmethod
    def _receipt(result: SequenceReceipt) -> Receipt:
        return Receipt(result.submitted, result.as_of_frame, result.generation)
