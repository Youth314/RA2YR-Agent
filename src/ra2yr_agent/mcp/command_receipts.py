"""Normalize command results into the public submission/execution receipt.

The receipt is a command-layer fact: it says what Python submitted and what
the UI layer reports executed.  It never claims a game effect; commands do not
observe, so ``changed`` is normally null and is only false/true when the
preconditions already decide the outcome.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Literal

from ra2yr_agent.engine.ra2yrcpp.async_client import (
    RA2YRCppNotSent, RA2YRCppRejected, RA2YRCppUnknown)
from ra2yr_agent.engine.ra2yrcpp.commands import UiSequenceError
from ra2yr_agent.engine_port.errors import ActionError
from ra2yr_agent.game_api.api import (
    IdentityExpired, NoUsableMembers, StepFailed, SubmittedUnknown)

Submitted = Literal["all", "none", "partial", "unknown"]
Executed = Literal["all", "partial", "none", "unknown"]

_SUBMITTED = frozenset(("all", "none", "partial", "unknown"))
_EXECUTED = frozenset(("all", "none", "partial", "unknown"))
def receipt(*, submitted: Submitted, executed: Executed,
            changed: bool | None = None, reason: str | None = None,
            dropped: Sequence[int] = (), **details: Any) -> dict[str, Any]:
    if submitted not in _SUBMITTED:
        raise ValueError(f"invalid submitted state: {submitted!r}")
    if executed not in _EXECUTED:
        raise ValueError(f"invalid executed state: {executed!r}")
    if submitted == "none":
        executed = "none"
    elif submitted == "unknown":
        executed = "unknown"
    elif submitted == "partial" and executed == "all":
        executed = "partial"
    if changed not in (True, False, None):
        raise ValueError("changed must be true, false, or null")
    unique: list[int] = []
    for value in dropped:
        value = int(value)
        if value not in unique:
            unique.append(value)
    return {
        "submitted": submitted,
        "executed": executed,
        "changed": changed,
        "reason": reason,
        "dropped": unique,
        "details": dict(details),
    }


def from_error(error: BaseException, *, sent: bool | None = None) -> dict[str, Any]:
    if isinstance(error, IdentityExpired):
        return receipt(submitted="none", executed="none",
                       reason="identity_expired")
    if isinstance(error, NoUsableMembers):
        return receipt(submitted="none", executed="none",
                       reason="members_missing", dropped=error.dropped)
    if isinstance(error, ActionError):
        return receipt(submitted="none", executed="none", reason=error.code)
    if isinstance(error, (ValueError, TypeError)):
        return receipt(submitted="none", executed="none",
                       reason="invalid_arguments")
    if isinstance(error, RA2YRCppNotSent):
        return receipt(submitted="none", executed="none", reason="not_sent")
    if isinstance(error, RA2YRCppRejected):
        return receipt(submitted="all", executed="none", reason="rejected")
    if isinstance(error, (RA2YRCppUnknown, SubmittedUnknown)):
        return receipt(submitted="unknown", executed="unknown",
                       reason="transport_unknown")
    if isinstance(error, (StepFailed, UiSequenceError)):
        step = int(getattr(error, "step", 0))
        executed: Executed = "none" if step == 0 else "partial"
        return receipt(submitted="all", executed=executed,
                       reason="step_failed", failed_step=step)
    raise error
