"""Read-only Actions: state, roster, pooled observations and production view."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ra2yr_agent.engine.map import (DEFAULT_MAP_FIELDS, MAP_FIELDS,
                                    validate_map_area, validate_map_fields)
from ra2yr_agent.engine.object_pool import BUILDING_FIELDS, UNIT_FIELDS, validate_query

from ra2yr_agent.actions.base import Action, empty_object_schema
from copy import deepcopy


def _described(schema, texts):
    """Copy a schema and attach the model-facing parameter text."""
    result = deepcopy(schema)
    for name, text in texts.items():
        result["properties"][name]["description"] = text
    return result




def query_schema(name: str, fields: frozenset[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "id": {"type": ["integer", "null"], "minimum": 0},
            "type_name": {"type": ["string", "null"], "minLength": 1},
            "owner": {"oneOf": [{"enum": ["self"]}, {"type": "integer", "minimum": 0},
                                {"type": "null"}]},
            "visible": {"type": ["boolean", "null"], "default": True},
            "fields": {
                "type": ["array", "null"], "uniqueItems": True,
                "items": {"type": "string", "enum": sorted(fields) + ["*"]},
            },
        },
        "additionalProperties": False,
    }


def _validate_query(kind: str):
    def check(arguments: Mapping[str, Any]) -> None:
        validate_query(arguments.get("id"), arguments.get("type_name"),
                       arguments.get("owner"), arguments.get("visible", True),
                       arguments.get("fields"), kind=kind)
    return check


def _invoke_query(method: str):
    def run(port: Any, arguments: Mapping[str, Any]) -> Any:
        return getattr(port, method)(**dict(arguments))
    return run


def _validate_map_query(arguments: Mapping[str, Any]) -> None:
    """Reject a bad rectangle or field list before the game is touched."""
    validate_map_area(arguments.get("x"), arguments.get("y"),
                      arguments.get("width", 1), arguments.get("height", 1))
    validate_map_fields(arguments.get("fields"))


ACTIONS = (
    Action(
        name="get_game_info",
        description='读取对局阶段、帧号及公开的玩家名单、国家和败北状态。未知出生位置返回 null。',
        input_schema=_described(empty_object_schema(), {}),
        invoke=lambda port, arguments: port.get_game_info(),
    ),
    Action(
        name="get_player_state",
        description='只读取当前玩家的身份、资金、电力与地图信标；未进入对局时 player=null。beacons 只包含自己与盟友的信标，slot 是删除或改字的句柄。',
        input_schema=_described(empty_object_schema(), {}),
        invoke=lambda port, arguments: port.get_player_state(),
    ),
    Action(
        name="query_units",
        description='检查当前帧并查询已观测单位，各筛选条件取交集。不可见记录只保留最后可见状态，对象可能已被摧毁，不能当作隐藏对象的实时数据。',
        input_schema=_described(query_schema("query_units", UNIT_FIELDS), {'id': '按 query_units 返回的观测 ID 筛选；省略或为 null 时不限制 ID。不要自行构造或跨会话沿用 ID。',
 'type_name': '按类型键筛选：接受规则 ID、英文显示名和单位中文名，大小写不敏感；中文名可能命中多个类型。省略或为 null 时不限制类型。',
 'owner': '按归属筛选：self 表示本机玩家，玩家编号来自 get_game_info 的 house_id；整数写成数字，不要写成字符串。省略或为 null 时不限制归属。',
 'visible': '按当前可见性筛选：true 只返回当前可见记录，false 只返回最后可见的历史记录，null 不限制可见性。',
 'fields': '选择返回字段；省略或为 null 时返回精简字段，使用 fields=["*"] 时返回全部字段，不能与其他字段混用。显式指定字段时自动补上 '
           'id、visible、observed_frame。'}),
        invoke=_invoke_query("query_units"),
        validate=_validate_query("units"),
    ),
    Action(
        name="query_buildings",
        description='检查当前帧并查询已观测建筑；建筑任一实际占地格可见即视为当前可见，各筛选条件取交集。不可见记录只保留最后可见状态，对象可能已被摧毁，不能当作隐藏对象的实时数据。',
        input_schema=_described(query_schema("query_buildings", BUILDING_FIELDS), {'id': '按 query_buildings 返回的观测 ID 筛选；省略或为 null 时不限制 ID。不要自行构造或跨会话沿用 ID。',
 'type_name': '按类型键筛选：接受规则 ID 和英文显示名，大小写不敏感。省略或为 null 时不限制类型。',
 'owner': '按归属筛选：self 表示本机玩家，玩家编号来自 get_game_info 的 house_id；整数写成数字，不要写成字符串。省略或为 null 时不限制归属。',
 'visible': '按当前可见性筛选：true 只返回当前可见记录，false 只返回最后可见的历史记录，null 不限制可见性。',
 'fields': '选择返回字段；省略或为 null 时返回精简字段，使用 fields=["*"] 时返回全部字段，不能与其他字段混用。显式指定字段时自动补上 '
           'id、visible、observed_frame。'}),
        invoke=_invoke_query("query_buildings"),
        validate=_validate_query("buildings"),
    ),
    Action(
        name="get_map_cells",
        description='读取本机玩家所见的一块矩形地图区域，一次最多读取 1024 格。shrouded 格子尚未探索，只提供坐标和未探索标志，不猜测地形；visible 与 shrouded 都是该格的原始探索位，互为反值。passability 不是单位能否进入的判定。',
        input_schema=_described({
            "type": "object",
            "required": ["x", "y"],
            "properties": {
                "x": {"type": "integer", "minimum": 0},
                "y": {"type": "integer", "minimum": 0},
                "width": {"type": "integer", "minimum": 1, "maximum": 64, "default": 1},
                "height": {"type": "integer", "minimum": 1, "maximum": 64, "default": 1},
                "fields": {
                    "type": ["array", "null"], "uniqueItems": True,
                    "items": {"type": "string", "enum": sorted(MAP_FIELDS) + ["*"]},
                },
            },
            "additionalProperties": False,
        }, {'x': '矩形起点的地图格横坐标，不是引擎坐标。',
 'y': '矩形起点的地图格纵坐标，不是引擎坐标。',
 'width': '矩形沿横坐标方向覆盖的格数。',
 'height': '矩形沿纵坐标方向覆盖的格数。',
 'fields': '选择返回字段；省略或为 null 时返回 land_type、shrouded 和 visible，使用 fields=["*"] 时返回全部字段，不能与其他字段混用。每格始终带有 '
           'x、y、shrouded。'}),
        validate=_validate_map_query,
        invoke=lambda port, arguments: port.get_map_cells(**dict(arguments)),
    ),
    Action(
        name="get_production_state",
        description='按侧边栏顺序返回当前玩家的六条产线。has_factory 表示产线当前是否活跃；空闲产线仍会列出，current=null。current 是在产物品，queue 是后续队列，progress 向 total 递增，ready_to_place 表示建筑已完工、等待 place_building 放置。',
        input_schema=_described(empty_object_schema(), {}),
        invoke=lambda port, arguments: port.get_production_state(),
    ),
)
