# UI 动作边界记录

本文件记录每个 UI 能力调用的引擎入口、证据、输入输出和明确不做的部分。目标是停在 UI 到引擎之间那一层：调用引擎自己的点击处理器或事件入口，不重写 mission、战斗、生产、寻路逻辑。

当前覆盖 F2（移动、攻击、守卫、停止、散开、部署）。

## 通用入口链

```text
GScreenClass::GetInputAndUpdate / Update
  → DisplayClass::LeftMouseButtonUp / ObjectClickedAction
  → DisplayClass::ProcessClickCoords (0x692300)  →  cell / object
  → DisplayClass::DecideAction (0x692610)        →  Action
  → ObjectClass::CellClickedAction (vtable 80)
    ObjectClass::ObjectClickedAction (vtable 81) →  ClickMission / ClickEvent
  → EventClass 入队
```

UI 的实际调用方式（动态捕获确认）：Action 分派函数用 `call [vtable+0x378]` 调 `ClickMission`，用 `call [vtable+0x374]` 调 `ClickEvent`；`0x378/4` 与 `0x374/4` 是对象虚表槽，不是固定函数调用。

证据：`DisplayClass.h` 的 `ProcessClickCoords`、`LeftMouseButtonUp`、`DecideAction`；`ObjectClass.h:144-145` 的两个虚函数；`abi.hpp` 的 `ClickMission`（0x6FFBE0）、`ClickEvent`（0x6FFE00）；`0x4D7DCC` 的 Action 跳转表（Action-1，最大 0x3E，表在 `0x4D8244`/`0x4D8270`）。

## 动态捕获（单机，GI）

| 动作 | 调用 | mission / event | target / cell | caller |
| --- | --- | --- | --- | --- |
| 移动 | ClickMission | mission 2（Move） | target 0，cell 指针 | 0x4D8237 |
| 攻击 | ClickMission | mission 1（Attack） | target 对象指针，cell 0 | 0x4D8105 |
| 强制攻击（Ctrl+地面） | ClickMission | mission 1（Attack） | target 指针（地面时像 cell），cell 0 | 0x4D8105 |
| 强制移动（Alt+地面） | ClickMission | mission 2（Move） | target 0，cell 指针 | 0x4D8237 |
| 攻击移动（Ctrl+Shift+地面） | ClickMission | mission 2（Move） | target 0，cell 指针 | 0x4D8237 |
| 守卫区域 | ClickMission | mission 11（Area_Guard） | target 指针（像 cell），cell 0 | 0x4D7E83 |
| 护送/守卫单位 | ClickMission | mission 11（Area_Guard） | target 对象指针，cell 0 | 0x4D7CC0 |
| 停止（S） | ClickEvent | event 6（IDLE） | — | 0x730EF1 |
| 散开（X） | ClickEvent | event 7（SCATTER） | — | 0x731023 |
| 部署（D） | ClickEvent | event 9（DEPLOY） | — | 0x730D1B |

选中单位没有产生 `ClickMission`/`ClickEvent` 记录，说明选择是本地 UI 状态，不经过订单入口。

## 关键结论

- **Action 62（AttackMoveNav）与 Action 1（Move）共用同一个处理函数**（跳转表 0x4D7DCC → 0x4D7EB5）。UI 在攻击移动时最终仍调用 `ClickMission(Mission_Move)`；因此**只调 `ClickMission(Mission_Move)` 会丢失攻击移动语义**，必须调 `CellClickedAction(62)`。
- **强制攻击与普通攻击走同一入口、同一 mission**；差异在 `DecideAction` 选择的 Action/目标，以及目标是否是可攻击对象。地面强制攻击把目标指针放在 `target_object` 槽。
- **强制移动与普通移动走同一入口、同一 mission**；差异在 `DecideAction` 的 Action/目标。
- **守卫区域与守卫单位都走 mission 11**，但目标放在不同参数槽：区域用 cell 指针，单位用对象指针。
- 停止/散开/部署走 `ClickEvent`，事件 ID 分别为 6/7/9；UI 通过虚表 `+0x374` 调用。
- 首选入口应是 **`CellClickedAction` / `ObjectClickedAction`（带 Action）**，而不是直接 `ClickMission`；后者只适合没有 Action 语义差异的路径。

## 边界规则

- 首选调用对象的 `CellClickedAction` / `ObjectClickedAction`，保留 Action 语义和建筑等子类覆写。
- 只有在 Action 明确且无差异时，才回退到 `ClickMission` / `ClickEvent`。
- 不直接设置 `Mission`、不写对象状态、不复制目标选择、射程、寻路、伤害等逻辑。
- 每个源对象单独派发；目标、归属、存活和帧检查由调用方和 C++ 校验共同完成。

## F2 记录

| 能力 | UI 动作 | Action | 首选入口 | 回退 | 输入 | 输出 | 状态 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| CAP-MOVE-01 | 左键点地面 | Move(1) | `CellClickedAction(1, cell)` | `ClickMission(Mission_Move, 0, cell, 0)` | 选中集 + 目标格 | MEGAMISSION（Move） | 实测：UI 经 vtable 0x378 → ClickMission(Mission_Move) |
| CAP-ATTACK-01 | 左键点目标 | Attack(5) | `ObjectClickedAction(5, target)` | `ClickMission(Mission_Attack, target, 0, 0)` | 选中集 + 目标对象 | MEGAMISSION（Attack） | 实测 |
| CAP-ATTACK-02 | Ctrl+左键点目标/地面 | Attack(5) | 同 Attack | 同 Attack；地面目标用 target 槽放 cell 指针 | 选中集 + 目标/格 + ctrl | MEGAMISSION（Attack） | 实测：入口/mission 同普通攻击 |
| CAP-FORCEMOVE-01 | Alt+左键点区域/单位 | Move(1) | `CellClickedAction(1, cell)` | `ClickMission(Mission_Move, 0, cell, 0)` | 选中集 + 目标格 + alt | MEGAMISSION（Move） | 实测：入口/mission 同普通移动 |
| CAP-ATTACKMOVE-01 | Ctrl+Shift+左键点区域 | AttackMoveNav(62) | `CellClickedAction(62, cell)` | 不推荐 `ClickMission(Mission_AttackMove)`，UI 实际是 Mission_Move | 选中集 + 目标格 | MEGAMISSION（Move，带 Action 语义） | 实测：Action 62 与 Move 共用处理函数 |
| CAP-GUARD-01 | Ctrl+Alt+左键点区域 | GuardArea(26) | `CellClickedAction(26, cell)` | `ClickMission(Mission_Area_Guard, 0, cell, 0)` | 选中集 + 区域格 | MEGAMISSION（Area_Guard） | 实测 |
| CAP-GUARD-02 | Ctrl+Alt+左键点单位 | GuardArea(26) | `ObjectClickedAction(26, target)` | `ClickMission(Mission_Area_Guard, 0, target, 0)` | 选中集 + 目标对象 | MEGAMISSION（Area_Guard） | 实测 |
| CAP-GUARD-03 | Ctrl+Alt+左键点建筑 | GuardArea(26) | 同 Guard 单位 | 同 Guard 单位 | 选中集 + 目标建筑 | MEGAMISSION（Area_Guard） | 待验证：预计同单位 |
| CAP-GUARD-04 | G | GuardArea(26) | — | 逐对象 `ClickMission(Mission_Area_Guard)` | 选中集 | MEGAMISSION（Area_Guard） | 现有路径 |
| CAP-STOP-01 | S | — | — | `ClickEvent(IDLE)` | 选中集 | IDLE（event 6） | 实测 |
| CAP-SCATTER-01 | X | — | — | `ClickEvent(SCATTER)` | 选中集 | SCATTER（event 7） | 实测 |
| CAP-DEPLOY-01 | D / 部署光标 | Self_Deploy(4) | — | `ClickEvent(DEPLOY)` | 选中集 | DEPLOY（event 9） | 实测 |
| CAP-DEPLOY-02 | 部署光标点驻军建筑 | Self_Deploy(4)? | 待验证 | 待验证 | 选中建筑 | 待验证 | 待验证 |

## 待验证

1. `CellClickedAction(62)` 是否完整复现攻击移动；`AttackMoveTar(63)` 是否用于对象目标。
2. 守卫建筑是否与守卫单位同路径。
3. 撤出驻军是否走 `DEPLOY` 事件。
4. 强制攻击/强制移动时 `DecideAction` 返回的 Action 值（需捕获 DecideAction 返回值）。
5. `CellClickedAction` 的 `CellStruct*` 参数布局与 `ObjectClickedAction` 的对象参数布局。
6. 多单位选择时是否每个单位各调一次，以及编队/集合点是否另发事件。

## No-go

- 不直接改 `Mission`、`Target`、`Destination` 等对象字段；
- 不重写编队、寻路、射程、视线、伤害、桥梁摧毁；
- 不自行判断“能否攻击/能否到达”，交给引擎入口返回的 bool；
- 不在 UI 层复制 `DecideAction` 的目标选择分支。
