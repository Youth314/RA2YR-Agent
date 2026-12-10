# UI 动作边界记录

本文件记录每个 UI 能力调用的引擎入口、证据、输入输出和明确不做的部分。目标是停在 UI 到引擎之间那一层：把 **Action + 上下文**交给引擎自己的点击/命令处理器，由引擎决定生成什么 mission 或 event；不重写 mission、战斗、生产、寻路逻辑。

当前覆盖 F2（移动、攻击、守卫、停止、散开、部署）。执行入口的总体约定见[执行约定](conventions.md)。

## 通用入口链

```text
GScreenClass::GetInputAndUpdate / Update
  → DisplayClass::LeftMouseButtonUp / ObjectClickedAction
  → DisplayClass::ProcessClickCoords (0x692300)  →  cell / object
  → DisplayClass::DecideAction (0x692610)        →  Action
  → ObjectClass::CellClickedAction (vtable 80)
    ObjectClass::ObjectClickedAction (vtable 81) →  Action 分派
  → 引擎内部生成 ClickMission / ClickEvent
  → EventClass 入队
```

**边界在 `CellClickedAction` / `ObjectClickedAction`。** `ClickMission` / `ClickEvent` 是引擎在 Action 分派**之后**才调用的内部函数，只用于观察和验证，不作为执行入口。

证据：`DisplayClass.h` 的 `ProcessClickCoords`、`LeftMouseButtonUp`、`DecideAction`；`ObjectClass.h:144-145` 的两个虚函数；`abi.hpp` 的 `TechnoClass_CellClickedAction`（slot 80）、`TechnoClass_ObjectClickedAction`（slot 81）、`ClickMission`（0x6FFBE0）、`ClickEvent`（0x6FFE00）；`0x4D7DCC` 的 Action 跳转表。

## 动态捕获（单机，GI）

| 动作 | 引擎内部调用 | mission / event | target / cell |
| --- | --- | --- | --- |
| 移动 | ClickMission | mission 2（Move） | target 0，cell 指针 |
| 攻击 | ClickMission | mission 1（Attack） | target 对象指针，cell 0 |
| 强制攻击（Ctrl+地面） | ClickMission | mission 1（Attack） | target 指针，cell 0 |
| 强制移动（Alt+地面） | ClickMission | mission 2（Move） | target 0，cell 指针 |
| 攻击移动（Ctrl+Shift+地面） | ClickMission | mission 2（Move） | target 0，cell 指针 |
| 守卫区域 | ClickMission | mission 11（Area_Guard） | target 指针，cell 0 |
| 护送/守卫单位 | ClickMission | mission 11（Area_Guard） | target 对象指针，cell 0 |
| 停止（S） | ClickEvent | event 6（IDLE） | — |
| 散开（X） | ClickEvent | event 7（SCATTER） | — |
| 部署（D） | ClickEvent | event 9（DEPLOY） | — |

选中单位没有产生 `ClickMission`/`ClickEvent` 记录，说明选择是本地 UI 状态，不经过订单入口。

## 关键结论

- **`ClickMission` / `ClickEvent` 不能作为执行入口**：它们是 Action 分派后的内部结果。直接调 `ClickMission(Mission_Move)` 会绕过 Action 分派，丢失攻击移动等差异。
- **攻击移动（Action 62）与 Move（Action 1）共用同一个处理函数**（跳转表 0x4D7DCC → 0x4D7EB5），UI 内部最终都调 `ClickMission(Mission_Move)`；差异在 Action 和上下文，只有把 Action 62 交给 `CellClickedAction` 才能保留。
- **强制攻击/强制移动与普通攻击/移动共用内部入口和 mission**；差异在 `DecideAction` 选择的 Action/目标。执行层仍应传 Action + 目标，而不是自己决定 mission。
- **守卫区域与守卫单位都走 mission 11**，但目标槽不同；执行层传 Action 26 + 区域/对象，由引擎选择参数槽。
- **停止/散开/部署是命令级动作**，不是鼠标 Action；执行层应调用引擎的命令入口（或对应的 hotkey 命令处理器），由引擎生成 IDLE/SCATTER/DEPLOY，而不是直接构造事件。

## 边界规则

- 只传 **Action + 上下文**（选中集、目标、修饰键、模式）。
- 鼠标动作调用 `CellClickedAction` / `ObjectClickedAction`，保留 Action 语义和建筑等子类覆写。
- 命令级动作（S/X/D、G、K/L 等）调用引擎的命令处理器，由引擎决定事件；找不到命令入口时先记录，不直接调 `ClickEvent`。
- 不直接设置 `Mission`、`Target`、`Destination`，不直接构造 `EventClass`。
- 每个源对象单独派发；目标、归属、存活和帧检查由调用方和 C++ 校验共同完成。

## F2 记录

| 能力 | UI 动作 | Action / 命令 | 执行入口 | 输入 | 输出（由引擎决定） | 状态 |
| --- | --- | --- | --- | --- | --- | --- |
| CAP-MOVE-01 | 左键点地面 | Move(1) | `CellClickedAction(1, cell)` | 选中集 + 目标格 | MEGAMISSION（Move） | 入口已确认，待合成验证 |
| CAP-ATTACK-01 | 左键点目标 | Attack(5) | `ObjectClickedAction(5, target)` | 选中集 + 目标对象 | MEGAMISSION（Attack） | 入口已确认，待合成验证 |
| CAP-ATTACK-02 | Ctrl+左键点目标/地面 | Attack(5) + ctrl | `ObjectClickedAction` / `CellClickedAction` | 选中集 + 目标/格 + ctrl | MEGAMISSION（Attack） | 待验证：Action 是否仍为 5 |
| CAP-FORCEMOVE-01 | Alt+左键点区域/单位 | Move(1) + alt | `CellClickedAction` / `ObjectClickedAction` | 选中集 + 目标 + alt | MEGAMISSION（Move） | 待验证：Action 是否仍为 1 |
| CAP-ATTACKMOVE-01 | Ctrl+Shift+左键点区域 | AttackMoveNav(62) | `CellClickedAction(62, cell)` | 选中集 + 目标格 | 由引擎决定（内部为 Move） | 入口已确认，待合成验证 |
| CAP-GUARD-01 | Ctrl+Alt+左键点区域 | GuardArea(26) | `CellClickedAction(26, cell)` | 选中集 + 区域格 | MEGAMISSION（Area_Guard） | 入口已确认，待合成验证 |
| CAP-GUARD-02 | Ctrl+Alt+左键点单位 | GuardArea(26) | `ObjectClickedAction(26, target)` | 选中集 + 目标对象 | MEGAMISSION（Area_Guard） | 入口已确认，待合成验证 |
| CAP-GUARD-03 | Ctrl+Alt+左键点建筑 | GuardArea(26) | `ObjectClickedAction(26, target)` | 选中集 + 目标建筑 | MEGAMISSION（Area_Guard） | 待验证：预计同单位 |
| CAP-GUARD-04 | G | 命令（待确认） | 命令处理器 | 选中集 | MEGAMISSION（Area_Guard） | 待验证：命令入口 |
| CAP-STOP-01 | S | 命令（待确认） | 命令处理器 | 选中集 | IDLE（event 6） | 待验证：命令入口 |
| CAP-SCATTER-01 | X | 命令（待确认） | 命令处理器 | 选中集 | SCATTER（event 7） | 待验证：命令入口 |
| CAP-DEPLOY-01 | D / 部署光标 | Self_Deploy(4) / 命令 | 命令处理器或部署光标处理 | 选中集 | DEPLOY（event 9） | 待验证：命令入口 |
| CAP-DEPLOY-02 | 部署光标点驻军建筑 | Self_Deploy(4)? | 待验证 | 选中建筑 | 待验证 | 待验证 |

## 命令上下文（G1 进行中）

S/X/D/G/K/L 不是鼠标 Action，入口是 `CommandClass`：

- `CommandClass::Array`（`0x87F658`）保存命令对象；`GetName()` 返回命令名；
- 命令通过虚函数 `Execute(WWKey eInput)` 执行；`WWKey` 是键与修饰键的位标志（Shift/Ctrl/Alt/Release/VirtualKey）。
- 二进制中存在 `Stop`、`Scatter`、`Deploy`、`Guard`、`GuardArea`、`Repair`、`Sell` 等命令名字符串。

执行层应：按命令名找到命令对象 → 调用 `Execute` → 由引擎决定发 `ClickEvent` 还是 mission；**不直接调 `ClickEvent`**。

待验证：`Execute` 的 vtable 索引；`WWKey` 对合成调用应传什么值；命令对象按名字查找是否稳定；S/X/D/G/K/L 各自对应的命令名。

## 现有代码的偏差

`UnitOrder` 现在用 `ClickMission(Mission_Move/Attack/AttackMove)` 直接发 mission，属于**处理后的调用**，不是新的边界模型。它可能和 UI 行为不一致，例如攻击移动：UI 实测内部是 `Mission_Move`，而 `UnitOrder` 发 `Mission_AttackMove`。迁移时不能把这条旧路径当作新执行层的范本。

## 待验证

1. 停止/散开/部署/G/K/L 的引擎命令入口（不是 `ClickEvent`）。
2. 强制攻击/强制移动时 `DecideAction` 返回的 Action 值。
3. `CellClickedAction` 的 `CellStruct*` 参数布局与 `ObjectClickedAction` 的对象参数布局。
4. 攻击移动 `AttackMoveTar(63)` 是否用于对象目标。
5. 多单位选择时每个单位各调一次，以及编队/集合点是否另发事件。

## No-go

- 不直接调 `ClickMission` / `ClickEvent` 作为执行入口；
- 不直接改 `Mission`、`Target`、`Destination` 等对象字段；
- 不重写编队、寻路、射程、视线、伤害、桥梁摧毁；
- 不自行判断“能否攻击/能否到达”，交给引擎入口返回的 bool；
- 不在 UI 层复制 `DecideAction` 的目标选择分支。
