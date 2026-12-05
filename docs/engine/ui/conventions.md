# UI 动作层约定

本文件是 UI 动作层的执行边界约定，适用于所有新增的 UI 动作、proto、C++ 适配和 Python 封装。仓库根 `AGENTS.md`、`docs/AGENTS.md` 与计划规则仍然优先。

## 1. 执行边界（必须遵守）

- **只把 Action + 上下文交给引擎**：选中集、目标、修饰键、模式。
- 鼠标点击走对象的 `CellClickedAction` / `ObjectClickedAction`，由引擎自己做 Action 分派。
- 命令级动作（S/X/D/G/K/L 等）走引擎的命令处理器，由引擎决定事件。
- **不直接调用 `ClickMission` / `ClickEvent` 作为执行入口**；它们是 Action 分派之后的内部函数，只用于观察和验证。
- 不直接设置 `Mission`、`Target`、`Destination`，不直接构造 `EventClass`。
- 不重写编队、寻路、射程、视线、伤害、桥梁摧毁等游戏逻辑。

## 2. 原因

`ClickMission(Mission_Move)` 是引擎已经处理完的结果。直接调用它等于绕过 Action 分派，会丢失只在 Action/上下文里存在的差异。攻击移动就是例子：Action 62（AttackMoveNav）与 Move（Action 1）共用处理函数，UI 内部最终都发 `Mission_Move`；如果执行层直接发 mission，就无法区分普通移动和攻击移动。

## 3. 命名与隔离

- 新东西一律带 `Ui` / `ui_` 前缀；旧东西不改名。
- 新 proto/命令/模块放在 UI 命名空间或 `ui_*` 文件；默认关闭，按族开关。
- 只加不改；行为变更从 F2 起必须并行路径 + 开关 + parity。
- 旧命令（`UnitOrder` 等）保留到 parity 通过，不把旧的处理后调用当作新层范本。

## 4. 验证

- 不确定的 Action/入口映射，用静态反汇编 + 动态捕获确认，不靠猜测。
- 捕获 `ClickMission` / `ClickEvent` 只能作为“引擎实际决定了什么”的证据，不能反过来成为执行入口。
- 每族验收：真人点击 vs 合成调用的行为一致；事件与结果按该族要求对比。

## 5. 文档

- 能力清单：`capabilities.md`。
- 边界记录：`boundaries.md`。
- 入口与命名变化时同步更新本文件；不要让约定只存在于对话或未跟踪的草稿里。

## 6. 发现偏差时

停下，记录偏差，取得确认，更新本文件，再继续；不要用“先跑通再说”的临时入口绕过边界。
