"""Build Actions: what can be produced, and the commands that change production."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


from ra2yr_agent.actions.base import Action, require
from copy import deepcopy


def _described(schema, texts):
    """Copy a schema and attach the model-facing parameter text."""
    result = deepcopy(schema)
    for name, text in texts.items():
        result["properties"][name]["description"] = text
    return result




def _validate_produce(arguments: Mapping[str, Any]) -> None:
    value = arguments.get("type")
    require(isinstance(value, str) and bool(value.strip()),
            "type must be a nonempty string")
    count = arguments.get("count", 1)
    require(not isinstance(count, bool) and isinstance(count, int) and 1 <= count <= 64,
            "count must be an integer from 1 to 64")


def _validate_place(arguments: Mapping[str, Any]) -> None:
    value = arguments.get("type")
    require(isinstance(value, str) and bool(value.strip()),
            "type must be a nonempty string")
    for key in ("x", "y"):
        raw = arguments.get(key)
        require(not isinstance(raw, bool) and isinstance(raw, int) and raw >= 0,
                f"{key} must be a nonnegative integer cell index")


def _validate_place_query(arguments: Mapping[str, Any]) -> None:
    value = arguments.get("type")
    require(isinstance(value, str) and bool(value.strip()),
            "type must be a nonempty string")
    cells = arguments.get("cells")
    require(isinstance(cells, list) and bool(cells),
            "cells must be a nonempty list of [x, y] pairs")
    for pair in cells:
        require(isinstance(pair, list) and len(pair) == 2,
                "each cell must be an [x, y] pair")
        for coordinate in pair:
            require(not isinstance(coordinate, bool) and isinstance(coordinate, int)
                    and coordinate >= 0,
                    "cell coordinates must be nonnegative integers")


def _validate_control(arguments: Mapping[str, Any]) -> None:
    count = arguments.get("count", 1)
    require(not isinstance(count, bool) and isinstance(count, int) and 1 <= count <= 64,
            "count must be an integer from 1 to 64")


ACTIONS = (
    Action(
        name="list_buildable",
        description='查询当前玩家的可建造类型及其可用状态。结果里的 buildable 是引擎当前可建造类型总数，returned 是本次筛选后的条目数；frame 是本次查询前刷新到的帧；判定本身由引擎实时查询。永久不可造或前置/科技等级未满足的类型不会返回。',
        input_schema=_described({
            "type": "object",
            "properties": {
                "include_unavailable": {"type": "boolean", "default": False},
                "kind": {"oneOf": [{"enum": ["building", "unit", "infantry", "aircraft"]},
                                   {"type": "null"}]},
                "line": {"oneOf": [{"enum": ["structures", "defense", "infantry",
                                             "vehicles", "naval", "aircraft"]},
                                   {"type": "null"}]},
            },
            "additionalProperties": False,
        }, {'include_unavailable': '是否同时返回已解锁但暂时不可建造的类型；永久不可造的类型不会返回；返回项的 available 表示当前能否建造，该参数只影响 returned 的条目。',
 'kind': '按类型分类筛选；省略或为 null 时不限制分类。分类不代表产线，不能据此判断生产能否并行。',
 'line': '按生产线筛选；省略或为 null 时不限制产线。'}),
        invoke=lambda port, arguments: port.list_buildable(**dict(arguments)),
    ),
    Action(
        name="produce",
        description='为当前玩家提交一种类型的生产请求，接受后即返回，不等待生产完成。不同产线并行推进，同一产线内逐项排队，单位排在该产线已有物品之后。建筑一次只生产一个，放置后产线才能开始生产下一座。用 get_production_state 跟踪进度，用 list_buildable 查询可接受的类型。类型不在列表时，接口无法判断是名字错误还是前置/科技等级未满足。',
        input_schema=_described({
            "type": "object",
            "required": ["type"],
            "properties": {
                "type": {"type": "string", "minLength": 1},
                "count": {"type": "integer", "minimum": 1, "maximum": 64, "default": 1},
            },
            "additionalProperties": False,
        }, {'type': '要生产的类型标识或名称，取自 list_buildable。', 'count': '请求生产的数量；建筑只能请求一座。confirmed 是引擎接受的数量，不表示资金足够或生产完成；资金不足由产线 on_hold 表现。'}),
        invoke=lambda port, arguments: port.produce(**dict(arguments)),
        validate=_validate_produce,
    ),
    Action(
        name="place_query",
        description='只读查询：让引擎判断这些格能否放下指定建筑，不实际放置。返回合法格 legal 与每格的 proximity、proximity_extra、can_place 判定，并附 frame（查询前最近一次观测帧）。',
        input_schema=_described({
            "type": "object",
            "required": ["type", "cells"],
            "properties": {
                "type": {"type": "string", "minLength": 1},
                "cells": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 1024,
                    "items": {
                        "type": "array",
                        "minItems": 2,
                        "maxItems": 2,
                        "items": {"type": "integer", "minimum": 0},
                    },
                },
            },
            "additionalProperties": False,
        }, {'type': '待放置建筑的类型标识或名称。', 'cells': '候选格列表，每项是 [x, y] 地图格坐标，不是引擎坐标；一次最多 1024 格。'}),
        invoke=lambda port, arguments: port.place_query(**dict(arguments)),
        validate=_validate_place_query,
    ),
    Action(
        name="place_building",
        description='在指定地图格放置 get_production_state 中已完工、等待放置的建筑。整块占地由引擎判定；坐标必填，不自动选址。该格不可放时返回 proximity、proximity_extra、can_place 三项逐格原因。',
        input_schema=_described({
            "type": "object",
            "required": ["type", "x", "y"],
            "properties": {
                "type": {"type": "string", "minLength": 1},
                "x": {"type": "integer", "minimum": 0},
                "y": {"type": "integer", "minimum": 0},
            },
            "additionalProperties": False,
        }, {'type': '待放置建筑的类型标识或名称。', 'x': '放置位置的地图格横坐标，不是引擎坐标。', 'y': '放置位置的地图格纵坐标，不是引擎坐标。'}),
        invoke=lambda port, arguments: port.place_building(**dict(arguments)),
        validate=_validate_place,
    ),
    Action(
        name="control_production",
        description='控制当前玩家的一条产线，并返回更新后的产线状态。cancel_current 要求存在在产物品；remove_queued 必须指定 type，count 必须等于该类型排队数量，清空整批排队项。多人对局通过引擎网络事件同步。',
        input_schema=_described({
            "type": "object",
            "required": ["action", "line"],
            "properties": {
                "action": {"enum": ["suspend", "resume", "cancel_current", "remove_queued"]},
                "line": {"enum": ["structures", "defense", "infantry",
                                  "vehicles", "naval", "aircraft"]},
                "type": {"type": ["string", "null"]},
                "count": {"type": "integer", "minimum": 1, "maximum": 64, "default": 1},
            },
            "additionalProperties": False,
        }, {'action': '产线操作：suspend 暂停在产物品，resume 恢复生产，cancel_current 取消在产物品，remove_queued 清空该类型的整批排队项；多人通过引擎网络事件同步。',
 'line': '要操作的生产线。',
 'type': '要从队列移除的类型标识或名称，仅供 remove_queued 使用。',
 'count': 'remove_queued 要清空的该类型排队数量，必须等于当前队列数量。'}),
        invoke=lambda port, arguments: port.control_production(**dict(arguments)),
        validate=_validate_control,
    ),
)
