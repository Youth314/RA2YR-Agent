# UI 动作功能流程

本文件描述新增或修改一个 UI 功能时的固定流程。执行边界以[执行约定](conventions.md)为准；能力与入口分别记录在[能力清单](capabilities.md)和[边界记录](boundaries.md)。

## 流程

```text
G0 能力清单 → G1 边界 → G2 proto/适配 → G3 C++ 接线
   → G4 隔离验证 → G5 Python API → G6 actions → G7 清理
```

能力清单已有该功能时，从 G1 开始。

## G0 能力清单

- 从手册或实测确认玩家能力与具体 UI 动作。
- 在[能力清单](capabilities.md)增加 `CAP-*` / `ACT-*` 行：效果、键位、目标、状态。
- 不写代码，不改边界。

## G1 边界

- 确定动作对应的 Action 或命令。
- 鼠标动作使用 `CellClickedAction` / `ObjectClickedAction`；命令动作使用引擎命令处理器。
- 用静态反汇编或动态捕获确认，不靠猜测。
- 在[边界记录](boundaries.md)写明入口、证据、输入、输出、no-go 和待验证项。
- 与用户确认后再进入 G2。

## G2 proto 与 1:1 适配

- 在 `ui.proto` 增加该功能需要的上下文：Action/命令、目标、选中集、修饰键、模式。
- Python 侧只做 1:1 适配和 mock 传输测试，不引入语义封装。
- 保证序列化、默认值和版本检查正确。

## G3 C++ 接线

- 新增 UI 命令 handler，校验帧、对象存活、归属和 Action/目标组合。
- 调用对象虚函数或命令处理器，由引擎决定 mission/event。
- 回填引擎实际入队的事件；注册命令、日志名和能力探测。
- 默认关闭开关，旧路径不改。

## G4 隔离验证

- 调试客户端：能力探测、dry-run/真执行、事件回显。
- 离线 round-trip；实机真人点击与合成调用对比事件字段和 N 帧结果。
- 检查延迟、游戏循环停顿、非法输入拒绝、重复调用幂等。
- 不通过不进入 G5。

## G5 Python API

- 在 `EnginePort` 增加语义方法，复用旧 API 形态，不改旧签名。
- 更新接口文档与测试。

## G6 actions

- 默认 actions 接入新 API。
- 学习区 actions 只提供 API 文档和迁移示例，不代改。
- 旧路径保留，按动作逐个切开关。

## G7 清理

- parity 通过后弃用旧命令和旧 proto。
- 更新文档，确认默认只剩一套实现。

## 每步产物

| 步骤 | 产物 |
| --- | --- |
| G0 | `capabilities.md` 新行 |
| G1 | `boundaries.md` 新记录与用户确认 |
| G2 | proto 字段与 Python 1:1 测试 |
| G3 | C++ handler、注册与开关 |
| G4 | 测试向量与验证记录 |
| G5 | `EnginePort` 方法与 API 文档 |
| G6 | 默认 action 改动与迁移说明 |
| G7 | 旧路径删除与文档收尾 |

## 贯穿规则

- 只传 Action + 上下文；`ClickMission` / `ClickEvent` 只用于观察，不作为执行入口。
- 新内容使用 `Ui` / `ui_` 前缀，只加不改，默认关闭，按族开关。
- 不确定的入口用静态或动态验证确认。
