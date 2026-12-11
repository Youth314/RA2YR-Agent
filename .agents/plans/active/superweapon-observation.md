# 超武观测与玩家颜色

> 所属分支：`feat/superweapon-observation`（从 `main` 切出）

## 概述

让 `game_info.players[]` 的超武信息与游戏右下角 HUD 一致：六类超武对所有人返回充能状态，支援技能只对本机返回；同时返回玩家颜色，便于按 HUD 区分归属。

## 计划步骤

1. 在 `state.py` 定义六类超武集合 `{0,1,2,3,4,7,9}`；本机返回全部已授予项，非本机只返回该集合内的项，充能字段对六类全员输出。
2. 在 `ra2yr.proto` 的 `House` 增加 `color`（r/g/b）与 `color_scheme`；`state_parser.cpp` 从 `HouseClass.Color` 与 `ColorSchemeIndex` 投影。
3. `state.py` 填充 `players[].color` 与 `color_scheme`，从 `unavailable_fields` 移除 `players.color`。
4. 更新 `tests/test_split_state.py` 的可见性/键集合断言，以及 `docs/actions/interfaces.md`、`docs/engine/ui/game-python-api.md`。

## 检查点

- [x] 六类超武对非本机包含 `charged/on_hold/charge_remaining_frames/recharge_frames`
- [x] 非本机支援技能不再出现
- [x] `players[]` 返回 RGB 与 `color_scheme`
- [x] 文档与测试同步

## 预计改动范围

- `vendor/ra2yrcpp/src/ra2/state_parser.cpp`：House 颜色投影
- `vendor/ra2yrcpp/src/protocol/ra2yrproto/ra2yrproto/ra2yr.proto`：House 字段
- `src/ra2yr_agent/engine/state.py`：超武可见性与颜色投影
- `tests/test_split_state.py`、`docs/actions/interfaces.md`、`docs/engine/ui/game-python-api.md`

## 验收

单测覆盖六类/技能/本机/非本机矩阵与颜色字段；原生构建通过；文档描述与返回一致。

## 其他

颜色采用 `{"r","g","b"}` + `color_scheme`；`color` 之前恒为 null，类型变化需在文档写明。
