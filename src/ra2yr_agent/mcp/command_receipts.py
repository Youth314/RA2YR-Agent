"""Normalize command results into the public submission/execution receipt.

The receipt is a command-layer fact: it says what Python submitted and what
the UI layer reports executed.  It never claims a game effect; callers observe
that separately and put it in ``changed``.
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
_REASON_ORDER = (
    "transport_unknown", "step_failed", "rejected", "no_effect_observed",
    "observation_failed", "no_op",
)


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


def merge_receipts(parts: Sequence[dict[str, Any]]) -> dict[str, Any]:
    if not parts:
        return receipt(submitted="none", executed="none")

    def merge_state(key: str) -> str:
        values = [part[key] for part in parts]
        if "unknown" in values:
            return "unknown"
        if all(value == "none" for value in values):
            return "none"
        if all(value == "all" for value in values):
            return "all"
        return "partial"

    submitted = merge_state("submitted")
    executed = merge_state("executed")
    changed: bool | None
    observed = [part.get("changed") for part in parts]
    if any(value is True for value in observed):
        changed = True
    elif observed and all(value is False for value in observed):
        changed = False
    else:
        changed = None
    reasons = [part.get("reason") for part in parts if part.get("reason")]
    reason = (min(reasons, key=lambda value: (
        _REASON_ORDER.index(value) if value in _REASON_ORDER
        else len(_REASON_ORDER))) if reasons else None)
    dropped: list[int] = []
    details: dict[str, Any] = {}
    for part in parts:
        for value in part.get("dropped", ()):
            if int(value) not in dropped:
                dropped.append(int(value))
        details.update(part.get("details") or {})
    return receipt(submitted=submitted, executed=executed, changed=changed,
                   reason=reason, dropped=dropped, **details)


def from_sequence(sequence: Any, *, dropped: Sequence[int] = (),
                  changed: bool | None = None,
                  reason: str | None = None,
                  **details: Any) -> dict[str, Any]:
    outcome = str(getattr(sequence, "outcome", "unknown"))
    failed = int(getattr(sequence, "failed_step", -1))
    if getattr(sequence, "submitted", False) is False:
        submitted: Submitted = "none"
    elif failed < 0 and outcome == "unknown":
        submitted = "unknown"
    elif failed < 0:
        submitted = "all"
    else:
        submitted = "partial"
    if submitted == "none":
        executed: Executed = "none"
    elif submitted == "unknown":
        executed = "unknown"
    elif failed == 0:
        executed = "none"
    elif failed > 0:
        executed = "partial"
    else:
        executed = "all"
    return receipt(submitted=submitted, executed=executed, changed=changed,
                   reason=reason, dropped=dropped, **details)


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
