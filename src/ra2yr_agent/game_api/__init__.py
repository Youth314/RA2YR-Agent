"""Thin operation API for the UI command protos."""

from .api import (
    Click,
    GameAPI,
    GameAPIError,
    IdentityExpired,
    IdentityResolver,
    NoUsableMembers,
    PathLoop,
    Receipt,
    SequenceReceipt,
    SetModifiers,
    SetMode,
    SetSelection,
    StepFailed,
    SubmittedUnknown,
    Wait,
)

__all__ = [
    "Click", "GameAPI", "GameAPIError", "IdentityExpired",
    "IdentityResolver", "NoUsableMembers", "PathLoop", "Receipt", "SequenceReceipt",
    "SetModifiers", "SetMode", "SetSelection", "StepFailed",
    "SubmittedUnknown", "Wait",
]
