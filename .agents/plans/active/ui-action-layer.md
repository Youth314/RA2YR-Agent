# UI 动作层（动作级）与旧订单路径迁移

> 所属分支：`feat/ui-action-layer`（从 `main` 切出；首个切片可用 `feat/ui-action-layer-foundation`）

## 概述

把 ra2yrcpp 的订单入口统一到“UI 决策点”：调用方提供已解析的 `cell/object`、选中集、模式和修饰键；点击内部走 `DecideAction → LeftMouseButtonUp`，由游戏决定 Action。状态、模式和路径会话按显式顺序执行，旧路径逐族迁移。范围只到 UI→引擎入口，观察仍遵循 [UI 动作执行约定](../../docs/engine/ui/conventions.md)。

## 计划步骤

1. G0 能力清单：手册 `CAP-*`/`ACT-*` 与勘误。
2. G1 边界：每能力入口、证据、输入输出与 no-go。
3. G2 契约：纯 `UiClick{cell,object}`；独立选中/模式/修饰键；`UiSequence` 原子执行；调用方不传 Action。
4. G3 C++：`DecideAction`/`LeftMouseButtonUp`、模式 setter、PlanningMode、路径闭环、Beacon、注册与日志。
5. G4 验证：移动/攻击/守卫/维修/变卖/路径/巡逻/信标；旧路径回归。
6. G5 Python/actions：EnginePort 语义 API、路径会话、Beacon、默认 actions。
7. G6 清理：旧命令/proto、诊断 hook、文档与测试。

## 里程碑

1. M1：`game.ui` 接 `GameAPI`；实现 `GameCommands`（move/attack/guard/repair/sell/path）；`game_python` 只注入 `GameAPI`、`GameCommands` 与观察。
2. M2：SessionRouter（session 内串行、session 间并行、全局生命周期 lane）；事件 hub、订阅、`game.notify`、outbox 与取消。
3. M3：默认 actions 迁移；A/B 后删除可完整替代的旧 MCP tools 与 EnginePort gameplay 公开面。
4. M4：路径/巡逻、Wait、总 deadline、资源限制与性能调优。

## M1 设计

- 公开层：`game.ui` 是原语层；`game.commands` 是默认语义层；旧 `game.orders/production/buildings/beacons/superweapon` 默认不暴露，仅在 `RA2YR_DEBUG_API=1` 时挂到 `game.debug`。
- 方法：`move/force_move/attack/force_attack/attack_move/guard`、`repair/sell/set_rally`；显式语义方法共享内部 order builder。
- 批量：`repair/sell` 接收建筑列表，一次序列。
- 选中集：每个操作显式设置，不复用上一次选中。
- 冲突：发送前在 GameCommands 校验；逐项矩阵确认。
- 回执：只返回提交结果，不等待效果。
- 规划：保留 `CommandRequest → validate → plan → sequence` 边界，后续 FramePlanner 聚合。

## 内部重构顺序

1. P0：抽 `transport/snapshot/identity/ui_plan/dispatch`，保留公开签名；recording transport 做 proto 序列 parity。
2. P1：`ui_sequence` 失败可见、`ui_select` 未知地址报错、修饰键只作用于其后 click。
3. P2：probe/project 两级快照、按 instance generation 键控、去除不必要全量刷新。
4. P3：维修/出售/集结点/主工厂/放置/生产适配器迁移，原生 fallback 逐项删除。
5. P4：移动/攻击/守卫等单位命令迁移，保留 per-unit rejected 反馈。
6. P5：超武 stage、路径会话、`ui_state`；依赖 proto/C++ 扩展。
7. P6：删双路径、旧命令/proto，更新文档与测试。

## 检查点

- [x] G0 清单覆盖手册功能并标勘误
- [ ] G1 每能力有入口证据与 no-go
- [x] G2 纯 click / 状态 / 序列契约已落地并构建通过
- [ ] G3 PlanningMode、路径闭环、Beacon 完成
- [ ] G4 回归矩阵通过，无卡顿/越界/模式残留
- [ ] G5 API 文档与测试
- [ ] G6 默认只剩一套实现，诊断探针清理
- [ ] P0 内部分层完成，recording parity 通过
- [ ] P1 序列失败可见，修饰键作用域正确
- [ ] P2 两级快照与 generation 键控完成
- [ ] P3–P4 能力迁移，原生 fallback 有明确清单
- [ ] P5–P6 stage/路径/状态完成，双路径删除
- [x] M1 GameAPI/GameCommands 接入 game_python
- [x] game_python 三层门面（observe/commands/ui）与受控 debug；旧写路径默认不可达
- [ ] M2 SessionRouter、事件/notify/outbox 完成
- [ ] M3 默认 actions 迁移，旧 tools 删除
- [ ] M4 路径/Wait/deadline/性能验证完成
- [x] E2E harness 可驱动真实对局默认场景（不依赖 DSH 预设）
- [x] 单预设 ra2yr：工作区工具 + game_python；删除 host/test 预设与角色/学习掩码
- [x] 删除共享 learning 仓库（Python 包、脚本、学习技能与文档）

## 预计改动范围

- `vendor/ra2yrcpp/src`：UI 命令、proto、hook、注册、日志
- `src/ra2yr_agent/engine/ra2yrcpp`：1:1 适配
- `src/ra2yr_agent/engine_port`：语义 API 与路径/信标会话
- `src/ra2yr_agent/mcp`：SessionRouter、事件 hub、notify、worker 生命周期
- `src/ra2yr_agent/actions/default`：接入
- `docs/engine/ui`：能力、边界、proto、API、迁移
- `tests`：向量与单测

## 验收

每族：状态顺序正确，click 时选中/模式/修饰键生效；普通点击与路径/巡逻/信标符合真实操作；序列失败不静默；单机与联机；旧路径 parity 与回归通过；不同 session 并行、同 session 串行、事件不串台；本地检查通过。文档齐全且入口互相链接。

## 其他

- 已证实：纯 click 等价于 `DecideAction` + `LeftMouseButtonUp`；Z 走 `PlanningModeCommandClass 0x536750`；路径闭环走 `0x63AD50`。
- 细节放 `docs/engine/ui/`；`active/` 按切片短周期，合并前清空。
