# 放置预览判定接入查询

> 所属分支：待建 `feat/place-preview-query`（从 `main` 切出）

## 概述

现在 `place_query` 只返回 `0x4A8EB0`、`0x4A9070`、`0x464AC0` 三个布尔，和游戏预览的逐格红/绿不同源。目标：新增只读查询，按 foundation 逐格返回红/绿与原因，保留旧接口；先在真实对局只读验证，控制引擎崩溃风险。

## 计划步骤

1. 只读探针：真实对局读 `0x880990`、`0x1180`、`0x1181`、`0x11AC` 与 `0x47EC90` 逐格结果，确认红/绿来源及点击是否用悬停缓存。
2. 拆分 `0x47EC90` 的判定与绘制（或临时设置 `0x880990` 后恢复并抑制绘制），封装无副作用判定。
3. 新 native/proto：输入 `type` 与候选 `anchors`，返回 `top_left`、`cells[{x,y,green,reason}]`、`all_green`、`footprint_reasons`。
4. Python 适配：新增 `EnginePort.place_preview` 并在 `game_python.observe` 暴露；`place_query` 保留旧字段。
5. 验证三用例（脚下有兵、远离基地、地图边缘/水域），对比查询逐格结果与游戏红格。

## 检查点

- [x] 探针完成，确认 `0x1180/0x1181` 与逐格判定的实际来源
- [x] 实机确认：`can_place=false` 时点击拒绝、三项全真时落点成功；逐格 `green` 不含 `can_place`
- [x] 建筑 footprint 查询接入（引擎逐格对象表，Python 侧）
- [x] `cells.can_exist` 接入引擎 `CanThisExistHere`（0x47C620；社区名 `IsClearToBuild`）
- [ ] 判定与绘制分离，查询不产生视觉副作用
- [x] proto/native 返回逐格 verdict 与整体原因
- [x] Python 面接入，旧接口兼容
- [ ] 三个真实用例与视觉一致，无崩溃或卡顿

## 预计改动范围

- 引擎：`vendor/ra2yrcpp/src/ra2/abi.*`、`commands_yr.cpp`、proto
- 适配：`src/ra2yr_agent/engine/ra2yrcpp`、`engine_port/api.py`、`mcp/game_python*.py`
- 文档：`docs/engine/ui/game-python-api.md`、`docs/actions/*`
- 测试：proto/native 探针、EnginePort、game_python

## 验收

- 真实对局三用例逐格结果与游戏红格一致；异常或崩溃时保留日志并停止重试。
- `CI_DIFF_BASE=main ./scripts/check-ci.sh` 与 `python3 scripts/check_docs.py` 通过。
- 探针与临时对局目录归档并清理。

## 其他

- 游戏崩溃风险：探针阶段只读、单次小批量、独立对局实例，先跑通读值再接判定。
- `0x47EC90` 会绘制 PLACE.SHP；`0x464AC0` 游戏未使用，旧字段保留但标注。
