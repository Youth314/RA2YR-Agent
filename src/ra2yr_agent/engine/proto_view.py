"""Read-only protobuf view that hides runtime process addresses."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any


_PRIVATE_FIELDS = {
    "ra2yrproto.ra2yr.House": frozenset({"self"}),
    "ra2yrproto.ra2yr.Factory": frozenset(
        {"owner", "object", "queued_objects"}
    ),
}


def _is_private_field(message: Any, name: str) -> bool:
    return name.startswith("pointer_") or name in _PRIVATE_FIELDS.get(
        message.DESCRIPTOR.full_name, ()
    )


def _wrap_value(value: Any, field: Any) -> Any:
    if field.label == field.LABEL_REPEATED:
        if field.message_type is not None:
            return tuple(ReadOnlyProtoView(item) for item in value)
        return tuple(value)
    if field.message_type is not None:
        return ReadOnlyProtoView(value)
    return value


class ReadOnlyProtoView:
    """Expose the upstream message field names while withholding addresses."""

    __slots__ = ("_message",)

    def __init__(self, message: Any) -> None:
        object.__setattr__(self, "_message", message)

    def __getattr__(self, name: str) -> Any:
        message = object.__getattribute__(self, "_message")
        field = message.DESCRIPTOR.fields_by_name.get(name)
        if field is None or _is_private_field(message, name):
            raise AttributeError(name)
        return _wrap_value(getattr(message, name), field)

    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError("protobuf views are read-only")

    def __dir__(self) -> list[str]:
        message = object.__getattribute__(self, "_message")
        safe = [
            name
            for name in message.DESCRIPTOR.fields_by_name
            if not _is_private_field(message, name)
        ]
        return sorted(set(safe + ["field_names", "has_field", "to_dict"]))

    @property
    def field_names(self) -> tuple[str, ...]:
        message = object.__getattribute__(self, "_message")
        return tuple(
            name
            for name in message.DESCRIPTOR.fields_by_name
            if not _is_private_field(message, name)
        )

    def has_field(self, name: str) -> bool:
        message = object.__getattribute__(self, "_message")
        field = message.DESCRIPTOR.fields_by_name.get(name)
        if field is None or _is_private_field(message, name):
            raise AttributeError(name)
        try:
            return bool(message.HasField(name))
        except ValueError:
            return True

    def to_dict(self) -> dict[str, Any]:
        """Return present fields with proto names, excluding runtime addresses."""
        message = object.__getattribute__(self, "_message")
        output: dict[str, Any] = {}
        for field, value in message.ListFields():
            if _is_private_field(message, field.name):
                continue
            if field.label == field.LABEL_REPEATED:
                if field.message_type is not None:
                    output[field.name] = [ReadOnlyProtoView(item).to_dict() for item in value]
                else:
                    output[field.name] = list(value)
            elif field.message_type is not None:
                output[field.name] = ReadOnlyProtoView(value).to_dict()
            else:
                output[field.name] = value
        return output

    def __repr__(self) -> str:
        message = object.__getattribute__(self, "_message")
        return f"ReadOnlyProtoView({message.DESCRIPTOR.full_name})"
