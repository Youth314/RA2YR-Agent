# commands 回执契约（submitted / executed）

> 所属分支：`feat/command-receipts`（从 `main` 切出）

## 概述

把 `commands.*` 的混合回执收敛为两轴：`submitted`（Python 是否发出）与 `executed`（引擎是否执行 UI 动作），用 `changed/reason/dropped` 表达观测与失败；移除 `outcome`，避免同名字段多义。

## 计划步骤

1. 定义命令回执：`submitted: all|none|partial|unknown`、`executed: all|partial|none|unknown`、`changed: true|false|null`、`reason`、`dropped`；聚合时 unknown 优先；no-op/rejected/no-effect 用 `reason` 区分。
2. 原语层只补必要字段：`ui_click`/`ui_superweapon` 返回 `last_action`/`executed`；序列继续用 `failed_step/completed_steps`；native `submitted` 改名或标为 `accepted`，不直接当命令 `submitted`。
3. 在 `game_python` 的 commands 边界加统一 wrapper：捕获 `StepFailed`/`UiSequenceError`/`RA2YRCppError`/`ValueError` 转收据；`async_client` 暴露 `sent` 并区分 not_sent/rejected/unknown。
4. 先落 `attack/move/attack_move`、`fire`、`place`：step0→`submitted=all/executed=none/reason=step_failed`；step>0→partial；`fire` 补 `on_hold/charged_before/index`，无效果→`executed=all/changed=false/reason=no_effect_observed`；`place` 同理。
5. 推广 `repair/sell/stop/enter/primary`，再 `produce/pause/resume/cancel/beacon/chronosphere/path`；同步测试与 `game-python-api.md`，删除 `outcome`。

## 检查点

- [ ] `commands.*` 不再返回 `outcome`
- [ ] `submitted` 来自 Python transport，不复制 native `submitted`
- [ ] 四态聚合规则确定，unknown 优先
- [ ] no-op/rejected/no-effect 三种 `reason` 可区分
- [ ] `attack/move/fire/place` 首批用例通过
- [ ] 异常在 commands 边界转收据，worker 不再只看到 RuntimeError

## 预计改动范围

- `src/ra2yr_agent/mcp/game_python.py`：commands wrapper 与分支收据
- `src/ra2yr_agent/game_api/api.py`：`StepFailed` 字段与失败返回
- `src/ra2yr_agent/engine/ra2yrcpp/async_client.py`：`sent`/错误分类
- `src/ra2yr_agent/engine_port/api.py`、`src/ra2yr_agent/game_commands/core.py`：原语适配与 `on_missing`
- `vendor/ra2yrcpp/src/commands_game.cpp`：`last_action`/`executed`
- `tests/test_game_python.py`、`tests/test_game_api.py`、`docs/engine/ui/game-python-api.md`

## 验收

首批命令（`move/attack/attack_move`、`fire`、`place`）在死成员、step0/step>0、`fire` 无充能消耗、`place` 未落点等场景返回两轴收据且不抛；全部 commands 的 `outcome` 键移除；测试与文档同步；验收临时环境按需清理。

## 其他

`on_missing` 默认 skip（组命令与 repair/sell），`ui.select`/单目标 reject；`dropped` 在 skip 落地时一并实现。`last_action` v1 只保证最后一次点击，不承诺 per-op。`produce` 部分接受用 `details.accepted`/`reason=partially_accepted`，不占用 `executed`。
