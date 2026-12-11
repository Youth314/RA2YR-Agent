# 放置预览判定接入查询

> 所属分支：`feat/place-preview-query`

## 概述

`place_query` 在原有 `proximity`、`proximity_extra`、`can_place` 三个整块 flag 外，逐 foundation 格返回 `shrouded`、`occupied`、`can_exist`、`green`、`reason`。`can_exist` 直接调用引擎 `CellClass::CanThisExistHere`（`0x47C620`，点击闸门的逐格检查），覆盖对象、overlay/墙、斜坡与地形可建；超范围时 verdict 返回 `reason="out_of_range"` 并跳过逐格。新增 `observe.building_footprint(id)` 读取建筑实际占地，旧字段与接口保留。

## 计划步骤

1. 反汇编定位预览与点击路径，确认 `0x4A8EB0`、`0x4A9070`、`0x464AC0` 三个整块判定。
2. 逐格接入遮蔽来源与 `CellClass` 对象链，输出 `shrouded`/`occupied`。
3. 接入 `CanThisExistHere` 作为逐格 `can_exist`，补 `blocked` 与 verdict 级 `out_of_range`。
4. 新增 `building_footprint`（引擎逐格对象表）。
5. 实机验证正常、占格、矿、超范围用例。

## 检查点

- [x] 探针完成，确认 `0x1180/0x1181` 与逐格判定来源
- [x] 实机确认：`can_place=false` 时点击拒绝、三项全真时落点成功
- [x] 建筑 footprint 查询接入（引擎逐格对象表，Python 侧）
- [x] `cells.can_exist` 接入引擎 `CanThisExistHere`（`0x47C620`；社区名 `IsClearToBuild`）
- [x] 逐格判定以 `CanThisExistHere` 路线实现，查询不调用绘制
- [x] proto/native 返回逐格 verdict 与整体原因
- [x] Python 面接入，旧接口兼容
- [x] 真实用例与视觉一致（正常、占格、矿、超范围），无崩溃或卡顿

## 预计改动范围

- 引擎：`vendor/ra2yrcpp/src/ra2/abi.*`、`commands_yr.cpp`、proto
- 适配：`src/ra2yr_agent/engine/ra2yrcpp`、`engine_port/api.py`、`mcp/game_python*.py`
- 文档：`docs/engine/ui/game-python-api.md`、`docs/actions/*`
- 测试：`tests/*`

## 验收

- 真实对局：正常格、单位占格、矿/宝石、超范围四类结果与引擎一致；无崩溃。
- `RA2YR_AGENT_HOME="$PWD/build/agent-home" CI_DIFF_BASE=main ./scripts/check-ci.sh` 与 `python3 scripts/check_docs.py` 通过。
- 临时探针脚本位于 `tmp/`（gitignore），不进入提交。

## 其他

- `0x464AC0` 是点击闸门，`legal` 要求三项全真；逐格 `cells` 只用于解释。
- 本机 CI 的 vendor 校验需要可写 scratch，使用 `RA2YR_AGENT_HOME=build/agent-home`。
