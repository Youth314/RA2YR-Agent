# commands 统一清理 UI 状态

> 所属分支：`feat/command-clean-state`（从 `feat/superweapon-observation` 栈式切出）

## 概述

在 `commands.*` 地图点击命令前统一右键，清掉选中、维修/变卖/信标/路径和待放置建筑，避免残留模式吃掉点击；同时统一 `primary` 与 `place` 的右键入口，在 `ui_superweapon` 失败路径复位超武槽，并让攻击组命令在成员消失时对幸存者继续。

## 计划步骤

1. 在 `game_python` 增加 `_RESET_BEFORE` 方法集合与 `_reset_ui()`：`ui_right_click()` 后等待 5 帧，再执行原逻辑。
2. 集合包含 `move/force_move/attack/force_attack/attack_move/guard/stop/deploy/scatter/enter/path/repair/sell/redeploy/set_rally/primary/place/fire/chronosphere/beacon_place/beacon_remove`；排除 `produce/pause/resume/cancel/beacon_text` 与所有 `ui.*`。
3. 在 `ui_superweapon` 增加 scope guard：`action == 0` 抛错或任何异常退出时都把 `0x11B8` 复位为 -1。
4. `place` 删除内部 `ui_right_click()`，统一由 `_reset_ui()` 执行；`chronosphere` 仅入口重置，内部失败右键保留。
5. 增加测试：重置顺序、排除项、`place` 不双右键、`chronosphere` 两段之间不重置、`ui_superweapon` 失败后槽复位。
6. `GameCommands._order` 派发前剔除已消失成员；`StepFailed` step 0 刷新后对幸存者重试一次；全丢返回 `rejected`；`SequenceReceipt` 增加 `dropped`，部分执行返回 `partial`。

## 检查点

- [x] 每条纳入的 commands 在执行前置一次右键
- [x] 生产类、`beacon_text`、`ui.*` 不触发重置
- [x] `primary` 在 `_select` 前重置；`place` 不再重复右键
- [ ] `ui_superweapon` 失败后 `0x11B8` 为 -1，后续点击不被超武槽吃掉
- [x] 5 帧等待为内部常量，测试可替换
- [x] attack/attack_move 成员缺失时剔除并对幸存者重试

## 预计改动范围

- `src/ra2yr_agent/mcp/game_python.py`：重置集合与 helper
- `vendor/ra2yrcpp/src/commands_game.cpp`：`ui_superweapon` 失败路径复位 `0x11B8`
- `tests/test_game_python.py`、`tests/test_game_commands.py`：重置与成员缺失测试
- `src/ra2yr_agent/game_api/api.py`、`src/ra2yr_agent/game_commands/core.py`：`dropped` 与 step 0 重试
- `docs/engine/ui/game-python-api.md`：清理与成员缺失行为说明

## 验收

失败放置后 `commands.fire` 可直接成功；维修/变卖/路径/放置残留不影响后续点击；`ui_superweapon` 失败后 `0x11B8` 复位，下一次 move/attack/place 不被超武分支吃掉；攻击组中有成员消失时对幸存者继续并返回 `dropped`；生产命令不额外右键；测试通过。

## 其他

本切片只覆盖 `_order` 组命令的成员缺失；`repair/sell` 的逐建筑跳过与完整 `submitted/executed` 回执仍由 `command-receipts` 计划处理。
