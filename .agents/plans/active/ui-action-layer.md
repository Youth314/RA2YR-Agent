# UI 动作层（动作级）与旧订单路径迁移

> 所属分支：`feat/ui-action-layer`（从 `main` 切出；首个切片可用 `feat/ui-action-layer-foundation`）

## 概述

把 ra2yrcpp 的订单入口统一到“UI 决策点”的动作级执行器：C++ 提供受校验的通用执行器、事件回显和开关；Python 提供能力/动作语义表。旧路径保留并逐族迁移。范围只到 UI→引擎入口，不重写 mission、战斗、生产、寻路等游戏逻辑。执行层遵守 [UI 动作执行约定](../../docs/engine/ui/conventions.md)：只传 Action + 上下文，`ClickMission`/`ClickEvent` 只用于观察，不作为执行入口。

## 计划步骤

1. G0 能力清单：通读手册，建立 `CAP-*`/`ACT-*` 两级清单与手册勘误。
2. G1 边界：每能力记录引擎入口、证据、输入输出、明确不做的事；逐族与用户确认。
3. G2 契约：`ui.proto` + Python 1:1 适配（mock 传输可测）。
4. G3 C++ 接线：handler、注册、能力探测、日志、开关；部署。
5. G4 验证：调试客户端（离线 round-trip、实机效果、性能/安全）。
6. G5 Python API：EnginePort 语义方法，复用旧 API 形态。
7. G6 actions：默认 actions 接入；学习区只发 API 文档。
8. G7 清理：旧命令/旧 proto 弃用与删除，文档收尾。

## 检查点

- [x] G0 清单覆盖手册功能并标勘误
- [ ] G1 每能力有入口证据与 no-go
- [ ] G2 proto/adapter 测试通过
- [ ] G3 旧路径零改动、构建通过
- [ ] G4 测试向量通过、无卡顿/越界
- [ ] G5 API 文档与测试
- [ ] G6 默认 actions 全绿
- [ ] G7 默认只剩一套实现

## 预计改动范围

- `vendor/ra2yrcpp/src`：新 UI 模块、proto、注册、日志
- `src/ra2yr_agent/engine/ra2yrcpp`：1:1 适配
- `src/ra2yr_agent/engine_port`：新 API
- `src/ra2yr_agent/actions/default`：接入
- `tools/ui_probe`：调试客户端
- `docs/engine/ui`：能力、边界、proto、probe、API、迁移
- `tests`：向量与单测

## 验收

每族：真人点击 vs 合成调用的事件字段一致、N 帧后结果一致；执行入口符合 UI 动作执行约定；单机与联机；旧路径回归通过；本地检查通过。文档齐全且入口互相链接。

## 其他

- 决策记录：目录（D1）、proto 包（D2）、Ctrl 强制攻击路径。
- 路线图与细节放 `docs/engine/ui/`；`active/` 计划按切片短周期，合并前清空。
