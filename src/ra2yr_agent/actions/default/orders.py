"""Order Actions: they dispatch to the game loop and never await outcomes."""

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




def unit_order_schema(actions: list[str], target_fields: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "required": ["action", *target_fields],
        "anyOf": [{"required": ["unit_ids"]}, {"required": ["group"]}],
        "properties": {
            "unit_ids": {"type": "array", "minItems": 1, "uniqueItems": True,
                         "items": {"type": "integer", "minimum": 0}},
            "group": {"type": "string", "minLength": 1, "maxLength": 32},
            "action": {"enum": actions},
            **target_fields,
        },
        "additionalProperties": False,
    }


def validate_unit_selection(arguments: Mapping[str, Any]) -> None:
    """A batch comes either from explicit IDs or from a session group name."""
    has_ids = "unit_ids" in arguments
    has_group = "group" in arguments
    require(has_ids != has_group, "provide exactly one of unit_ids or group")


def validate_beacon_target(arguments: Mapping[str, Any]) -> None:
    """A beacon is named by slot or by cell, never by both and never by half.

    Leaving both out is allowed: the port accepts it only while the player holds
    exactly one beacon.
    """
    has_slot = "slot" in arguments
    has_cell = "cell_x" in arguments or "cell_y" in arguments
    require(not (has_slot and has_cell),
            "provide either slot or cell_x/cell_y, not both")
    require(("cell_x" in arguments) == ("cell_y" in arguments),
            "provide both cell_x and cell_y, or neither")


def remove_all_beacons(port: Any, arguments: Mapping[str, Any]) -> dict[str, Any]:
    """Delete every beacon the local player owns, one slot at a time.

    Slots are the only stable handle, so each removal re-reads the row it names;
    a failure stops the batch and reports the last error rather than retrying.
    """

    def own_rows() -> list[dict[str, Any]]:
        rows = (port.get_player_state() or {}).get("beacons") or []
        return sorted((row for row in rows if row.get("mine")),
                      key=lambda row: row.get("slot", 0))

    removed = []
    for row in own_rows():
        slot = row.get("slot")
        if not isinstance(slot, int):
            continue
        receipt = port.remove_beacon(slot=slot)
        removed.append({"slot": receipt["slot"], "cell_x": receipt["cell_x"],
                        "cell_y": receipt["cell_y"]})
    return {"removed": removed, "count": len(removed)}


ACTIONS = (
    Action(
        name="order_units_to_cell",
        description='向当前观测到且属于本机玩家的单位下达地图格命令。unit_ids 与 group 必须且只能提供一个。回执只确认下令，不代表到达或攻击成功；提交结果未知时不要整批重发。',
        input_schema=_described(unit_order_schema(["move", "attack_move", "attack_ground"], {
            "x": {"type": "integer", "minimum": 0},
            "y": {"type": "integer", "minimum": 0},
        }), {'unit_ids': '接受命令的单位观测 ID，来自 query_units。',
 'group': '接受命令的会话分组名称，由 set_group 设置；失效成员会被跳过并报告，全部不可用时不下令。',
 'action': '地图格操作：move 移动，attack_move 沿途交战并移动，attack_ground 攻击地图格本身，适用于没有可选对象目标时。',
 'x': '目标地图格横坐标，不是引擎坐标。',
 'y': '目标地图格纵坐标，不是引擎坐标。'}),
        validate=validate_unit_selection,
        invoke=lambda port, arguments: port.order_units_to_cell(**dict(arguments)),
    ),
    Action(
        name="order_units_to_target",
        description='向当前观测到且属于本机玩家的单位下达对象目标命令。unit_ids 与 group 必须且只能提供一个。回执只确认下令，不代表攻击、占领、维修或进入成功；需后续观测确认，提交结果未知时不要整批重发。',
        input_schema=_described(unit_order_schema(["attack", "capture", "repair", "enter", "guard"], {
            "target_id": {"type": "integer", "minimum": 0},
        }), {'unit_ids': '接受命令的单位观测 ID，来自 query_units。',
 'group': '接受命令的会话分组名称，由 set_group 设置；失效成员会被跳过并报告，全部不可用时不下令。',
 'action': '对象操作：attack 攻击；capture、repair 让工程师进入目标，由游戏判定实际占领或维修效果；enter '
           '进入运输载具或驻军建筑，效果由目标类型决定；guard 保护友方目标。',
 'target_id': '当前观测到的目标单位或建筑 ID，来自 query_units 或 query_buildings。'}),
        validate=validate_unit_selection,
        invoke=lambda port, arguments: port.order_units_to_target(**dict(arguments)),
    ),
    Action(
        name="order_units",
        description='向当前观测到且属于本机玩家的单位下达无需目标或目的地的命令。unit_ids 与 group 必须且只能提供一个。回执只确认下令，不保证动作完成；提交结果未知时不要整批重发。',
        input_schema=_described(unit_order_schema(["stop", "deploy", "unload", "guard", "scatter"], {}), {'unit_ids': '接受命令的单位观测 ID，来自 query_units。',
 'group': '接受命令的会话分组名称，由 set_group 设置；失效成员会被跳过并报告，全部不可用时不下令。',
 'action': '单位操作：stop 停止，但不保证立即中断正在进行的部署或进入；deploy 部署；unload 由运输载具卸下载员；guard 原地警戒，可让矿车恢复采矿；scatter '
           '散开。'}),
        validate=validate_unit_selection,
        invoke=lambda port, arguments: port.order_units(**dict(arguments)),
    ),
    Action(
        name="sell_buildings",
        description='出售当前观测到且属于本机玩家的建筑。每座建筑能否出售由游戏决定；建筑消失和资金到账发生在回执之后，需后续观测确认。',
        input_schema=_described({
            "type": "object",
            "required": ["building_ids"],
            "properties": {
                "building_ids": {"type": "array", "minItems": 1, "uniqueItems": True,
                                 "items": {"type": "integer", "minimum": 0}},
            },
            "additionalProperties": False,
        }, {'building_ids': '要出售的建筑观测 ID，来自 query_buildings。'}),
        invoke=lambda port, arguments: port.sell_buildings(**dict(arguments)),
    ),
    Action(
        name="redeploy_building",
        description='将一座当前观测到且属于本机玩家的已展开建筑回收成单位并派往地图格。仅适用于能回收成单位的建筑；新单位在随后几帧才出现，需要重新观测后再向它下令。依赖游戏的基地车可回收选项，本运行时会启用该选项。',
        input_schema=_described({
            "type": "object",
            "required": ["building_id", "x", "y"],
            "properties": {
                "building_id": {"type": "integer", "minimum": 0},
                "x": {"type": "integer", "minimum": 0},
                "y": {"type": "integer", "minimum": 0},
            },
            "additionalProperties": False,
        }, {'building_id': '要回收的建筑观测 ID，来自 query_buildings。',
 'x': '回收后前往的地图格横坐标，不是引擎坐标。',
 'y': '回收后前往的地图格纵坐标，不是引擎坐标。'}),
        invoke=lambda port, arguments: port.redeploy_building(**dict(arguments)),
    ),
    Action(
        name="set_building_repair",
        description='设置当前观测到且属于本机玩家的建筑的维修状态。维修持续消耗资金并逐步恢复生命值，修满后自行结束；回执不代表血量已恢复，需后续观测确认。',
        input_schema=_described({
            "type": "object",
            "required": ["building_ids", "on"],
            "properties": {
                "building_ids": {"type": "array", "minItems": 1, "uniqueItems": True,
                                 "items": {"type": "integer", "minimum": 0}},
                "on": {"type": "boolean"},
            },
            "additionalProperties": False,
        }, {'building_ids': '要设置维修状态的建筑观测 ID，来自 query_buildings。',
 'on': 'true 开启维修，false 停止维修；重复设置同一状态不会反转开关。'}),
        invoke=lambda port, arguments: port.set_building_repair(**dict(arguments)),
    ),
    Action(
        name="set_primary_factory",
        description='将一座当前观测到且属于本机玩家的建筑设为其产线的主工厂，影响后续单位的出厂位置。只设置、不取消：建筑已经是主工厂时返回 changed=false 且不发送引擎事件；无法担任主工厂的建筑会被拒绝。需后续查询 is_primary_factory 和产线状态确认。',
        input_schema=_described({
            "type": "object",
            "required": ["building_id"],
            "properties": {"building_id": {"type": "integer", "minimum": 0}},
            "additionalProperties": False,
        }, {'building_id': '要设为主工厂的建筑观测 ID，来自 query_buildings。'}),
        invoke=lambda port, arguments: port.set_primary_factory(**dict(arguments)),
    ),
    Action(
        name="set_rally_point",
        description='设置一座当前观测到且属于本机玩家的工厂的集结点；可用 query_buildings 的 rally_point 回读（可能滞后一帧；null 表示未知，不等于没有集结点）。',
        input_schema=_described({
            "type": "object",
            "required": ["building_id", "x", "y"],
            "properties": {
                "building_id": {"type": "integer", "minimum": 0},
                "x": {"type": "integer", "minimum": 0},
                "y": {"type": "integer", "minimum": 0},
            },
            "additionalProperties": False,
        }, {'building_id': '要设置集结点的工厂建筑观测 ID，来自 query_buildings。',
 'x': '集结点的地图格横坐标，不是引擎坐标。',
 'y': '集结点的地图格纵坐标，不是引擎坐标。'}),
        invoke=lambda port, arguments: port.set_rally_point(**dict(arguments)),
    ),
    Action(
        name="unload_building",
        description='让一座当前观测到且属于本机玩家的建筑释放驻军，需后续查询 garrison 确认。运输载具卸载请改用 order_units，指定 action=unload。',
        input_schema=_described({
            "type": "object",
            "required": ["building_id"],
            "properties": {"building_id": {"type": "integer", "minimum": 0}},
            "additionalProperties": False,
        }, {'building_id': '要释放驻军的建筑观测 ID，来自 query_buildings。'}),
        invoke=lambda port, arguments: port.unload_building(**dict(arguments)),
    ),
    Action(
        name="launch_superweapon",
        description='向地图格派发当前玩家的一项超级武器或支援技能，包括核弹、闪电风暴、铁幕、伞兵、侦察机和力场护盾。目标必须是地图格，不能是单位或建筑。单人对局直接发射；联机对局按当前玩家的网络事件派发，各席位同帧执行。回执不代表效果已生效，需后续观测确认。',
        input_schema=_described({
            "type": "object",
            "required": ["superweapon", "x", "y"],
            "properties": {
                "superweapon": {"type": "integer", "minimum": 0, "maximum": 11},
                "x": {"type": "integer", "minimum": 0},
                "y": {"type": "integer", "minimum": 0},
            },
            "additionalProperties": False,
        }, {'superweapon': '技能类型序号，来自 get_game_info 中当前玩家的 superweapons；类型 3、4 必须改用 '
                'launch_chronosphere，同时指定源区域和目标区域。',
 'x': '目标地图格横坐标，不是引擎坐标。',
 'y': '目标地图格纵坐标，不是引擎坐标。'}),
        invoke=lambda port, arguments: port.launch_superweapon(**dict(arguments)),
    ),
    Action(
        name="launch_chronosphere",
        description='在同一条命令中派发超时空传送的源区域和目标区域两阶段。单人对局直接执行；联机对局按当前玩家的网络事件依次派发两阶段，各席位同帧执行。回执只确认阶段派发，不保证传送成功，需要随后观测单位位置。失败时可能已有部分操作派发，或提交结果未知，绝不自动重试。',
        input_schema=_described({
            "type": "object",
            "required": ["source_x", "source_y", "target_x", "target_y"],
            "properties": {
                name: {"type": "integer", "minimum": 0, "maximum": 32767}
                for name in ("source_x", "source_y", "target_x", "target_y")
            },
            "additionalProperties": False,
        }, {'source_x': '源区域中心的地图格横坐标，不是引擎坐标。',
 'source_y': '源区域中心的地图格纵坐标，不是引擎坐标。',
 'target_x': '目标区域中心的地图格横坐标，不是引擎坐标。',
 'target_y': '目标区域中心的地图格纵坐标，不是引擎坐标。'}),
        invoke=lambda port, arguments: port.launch_chronosphere(**dict(arguments)),
    ),
    Action(
        name="set_group",
        description='将一组当前观测到且属于本机玩家的单位命名，之后单位命令可用 group 代替重复传入 unit_ids。分组仅存在于当前会话；重启或新对局后旧 ID 失效，下令工具会跳过并报告。若已有同名分组，则替换它。',
        input_schema=_described({
            "type": "object",
            "required": ["name", "unit_ids"],
            "properties": {
                "name": {"type": "string", "minLength": 1, "maxLength": 32},
                "unit_ids": {"type": "array", "minItems": 1, "uniqueItems": True,
                             "items": {"type": "integer", "minimum": 0}},
            },
            "additionalProperties": False,
        }, {'name': '要创建或替换的会话分组名称。', 'unit_ids': '分组成员的单位观测 ID，来自 query_units。'}),
        invoke=lambda port, arguments: port.set_group(**dict(arguments)),
    ),
    Action(
        name="query_groups",
        description='列出会话中的分组及每个成员当前是否有效。单位被摧毁、离开地图或不再被观测到时，成员会变为无效；可用 set_group 重建分组。',
        input_schema=_described({"type": "object", "properties": {},
                      "additionalProperties": False}, {}),
        invoke=lambda port, arguments: port.query_groups(**dict(arguments)),
    ),
    Action(
        name="clear_group",
        description='移除一个会话分组的记录，不改变其中单位已有的命令。名称不存在时会在结果中说明，不作为错误处理。',
        input_schema=_described({
            "type": "object",
            "required": ["name"],
            "properties": {"name": {"type": "string", "minLength": 1, "maxLength": 32}},
            "additionalProperties": False,
        }, {'name': '要移除的会话分组名称。'}),
        invoke=lambda port, arguments: port.clear_group(**dict(arguments)),
    ),
    Action(
        name="place_beacon",
        description='在当前玩家的地图格放置一个信标，返回引擎填入的 slot 与该格坐标。仅 LAN/Internet 对局可用：单人、战役和遭遇战没有其他席位能看到信标，会直接报错。每名玩家最多 3 个，满了要先删除。放置会广播给其他席位并触发接收方的雷达事件；回执只确认引擎已创建，盟友是否已看到要用 get_player_state 的 beacons 回读。',
        input_schema=_described({
            "type": "object",
            "required": ["cell_x", "cell_y"],
            "properties": {
                "cell_x": {"type": "integer", "minimum": 0},
                "cell_y": {"type": "integer", "minimum": 0},
            },
            "additionalProperties": False,
        }, {'cell_x': '信标所在的地图格横坐标，不是引擎坐标。',
 'cell_y': '信标所在的地图格纵坐标，不是引擎坐标。'}),
        invoke=lambda port, arguments: port.place_beacon(**dict(arguments)),
    ),
    Action(
        name="remove_beacon",
        description='删除当前玩家的一个信标并广播删除。用 slot 或 cell_x/cell_y 指定，二者互斥；都不给时只在玩家仅有一个信标时生效，有多个会要求改用 slot。只能删除自己的信标，别人的信标无法删除。删除后槽位立即释放，用 get_player_state 的 beacons 确认结果。',
        input_schema=_described({
            "type": "object",
            "properties": {
                "slot": {"type": "integer", "minimum": 0, "maximum": 2},
                "cell_x": {"type": "integer", "minimum": 0},
                "cell_y": {"type": "integer", "minimum": 0},
            },
            "additionalProperties": False,
        }, {'slot': '要删除的信标槽位 0–2，来自 get_player_state 的 beacons[].slot。',
 'cell_x': '按位置指定时的地图格横坐标；该格必须恰好有 1 个自己的信标。',
 'cell_y': '按位置指定时的地图格纵坐标；该格必须恰好有 1 个自己的信标。'}),
        validate=validate_beacon_target,
        invoke=lambda port, arguments: port.remove_beacon(**dict(arguments)),
    ),
    Action(
        name="set_beacon_text",
        description='设置当前玩家的一个信标的文字并广播给其他席位。用 slot 或 cell_x/cell_y 指定，二者互斥；都不给时只在玩家仅有一个信标时生效。文字按 UTF-16 编码单元计数，上限 127，超出时整条命令报错而不是截断；空串表示清除文字，换行和 NUL 不允许。只能修改自己的信标。',
        input_schema=_described({
            "type": "object",
            "required": ["text"],
            "properties": {
                "text": {"type": "string"},
                "slot": {"type": "integer", "minimum": 0, "maximum": 2},
                "cell_x": {"type": "integer", "minimum": 0},
                "cell_y": {"type": "integer", "minimum": 0},
            },
            "additionalProperties": False,
        }, {'text': '要显示的信标文字，可为空串表示清除；按 UTF-16 编码单元计数，最多 127 个。',
 'slot': '要修改的信标槽位 0–2，来自 get_player_state 的 beacons[].slot。',
 'cell_x': '按位置指定时的地图格横坐标；该格必须恰好有 1 个自己的信标。',
 'cell_y': '按位置指定时的地图格纵坐标；该格必须恰好有 1 个自己的信标。'}),
        validate=validate_beacon_target,
        invoke=lambda port, arguments: port.set_beacon_text(**dict(arguments)),
    ),
    Action(
        name="remove_all_beacons",
        description='删除当前玩家的全部信标（最多 3 个），逐个广播删除；没有自己的信标时返回空列表而不是报错。中途失败时可能已经删掉一部分，需要用 get_player_state 的 beacons 重新核对，不要整批重试。',
        input_schema=_described({"type": "object", "properties": {},
                                 "additionalProperties": False}, {}),
        invoke=remove_all_beacons,
    ),
)
