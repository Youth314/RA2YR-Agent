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

## 检查点

- [x] G0 清单覆盖手册功能并标勘误
- [ ] G1 每能力有入口证据与 no-go
- [x] G2 纯 click / 状态 / 序列契约已落地并构建通过
- [ ] G3 PlanningMode、路径闭环、Beacon 完成
- [ ] G4 回归矩阵通过，无卡顿/越界/模式残留
- [ ] G5 API 文档与测试
- [ ] G6 默认只剩一套实现，诊断探针清理

## 预计改动范围

- `vendor/ra2yrcpp/src`：UI 命令、proto、hook、注册、日志
- `src/ra2yr_agent/engine/ra2yrcpp`：1:1 适配
- `src/ra2yr_agent/engine_port`：语义 API 与路径/信标会话
- `src/ra2yr_agent/actions/default`：接入
- `docs/engine/ui`：能力、边界、proto、API、迁移
- `tests`：向量与单测

## 验收

每族：状态顺序正确，click 时选中/模式/修饰键生效；普通点击与路径/巡逻/信标符合真实操作；单机与联机；旧路径回归；本地检查通过。文档齐全且入口互相链接。

## 其他

- 已证实：纯 click 等价于 `DecideAction` + `LeftMouseButtonUp`；Z 走 `PlanningModeCommandClass 0x536750`；路径闭环走 `0x63AD50`。
- 细节放 `docs/engine/ui/`；`active/` 按切片短周期，合并前清空。
