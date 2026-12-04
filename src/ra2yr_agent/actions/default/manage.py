"""Thin model-facing wrappers over the seat's Action host.

Starting is the Action call itself; these only expose inspection and stop.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ra2yr_agent.actions.base import Action


def _host(port: Any) -> Any:
    host = getattr(port, "actions", None)
    if host is None:
        raise ValueError("action host is not attached; this server has no Action runtime")
    return host


def _list(port: Any, arguments: Mapping[str, Any]) -> Any:
    return _host(port).list(include_finished=arguments.get("include_finished", False))


def _stop(port: Any, arguments: Mapping[str, Any]) -> Any:
    return _host(port).stop(arguments["instance"])


ACTIONS = (
    Action(
        name="list_actions",
        description=(
            "列出本席位当前运行中的 Action 实例，以及最近结束的实例（可选）。"
            "每项含 instance、action_id、触发来源、父实例、状态、开始/结束帧、结果或错误。"
            "调用某个 Action 本身就是启动它；用 stop_action 停止。"
        ),
        input_schema={
            "type": "object",
            "properties": {
                "include_finished": {
                    "type": "boolean", "default": False,
                    "description": "是否同时返回最近结束的实例（默认只看运行中）。",
                },
            },
            "additionalProperties": False,
        },
        invoke=_list,
        requires_game=False,
    ),
    Action(
        name="stop_action",
        description=(
            "停止一个正在运行的 Action 实例，并级联取消它启动的子实例。"
            "实例已结束或已取消时是幂等的，直接返回当前状态；停止不存在的实例会报错。"
        ),
        input_schema={
            "type": "object",
            "properties": {
                "instance": {
                    "type": "string", "minLength": 1,
                    "description": "list_actions 返回的实例 ID。",
                },
            },
            "required": ["instance"],
            "additionalProperties": False,
        },
        invoke=_stop,
        requires_game=False,
    ),
)
