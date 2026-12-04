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

证据：`DisplayClass.h` 的 `ProcessClickCoords`、`LeftMouseButtonUp`、`DecideAction`；`ObjectClass.h:144-145` 的两个虚函数；`abi.hpp` 的 `ClickMission`（0x6FFBE0）、`ClickEvent`（0x6FFE00）、`TechnoClass_CellClickedAction`（slot 80）、`TechnoClass_ObjectClickedAction`（slot 81）。

## 边界规则

- 首选调用对象的 `CellClickedAction` / `ObjectClickedAction`，保留建筑等子类的覆写（例如建筑 repack 只走自己的 cell 点击处理）。
- 对象虚函数不可用或语义不匹配时，回退到 `ClickMission` / `ClickEvent`。
- 不直接设置 `Mission`、不写对象状态、不复制目标选择、射程、寻路、伤害等逻辑。
- 每个源对象单独派发；目标、归属、存活和帧检查由调用方和 C++ 校验共同完成。

## F2 记录

| 能力 | UI 动作 | Action | 首选入口 | 回退 | 输入 | 输出 | 状态 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| CAP-MOVE-01 | 左键点地面 | Move(1) | `CellClickedAction(1, cell)` | `ClickMission(Mission_Move, 0, cell, 0)` | 选中集 + 目标格 | MEGAMISSION（Move） | 待验证：虚函数 vs ClickMission |
| CAP-ATTACK-01 | 左键点目标 | Attack(5) | `ObjectClickedAction(5, target)` | `ClickMission(Mission_Attack, target, 0, 0)` | 选中集 + 目标对象 | MEGAMISSION（Attack） | 待验证 |
| CAP-ATTACK-02 | Ctrl+左键点目标/地面 | Attack(5) | 同 Attack | 同 Attack；地面目标用 cell 指针走 `ClickMission` | 选中集 + 目标/格 + ctrl | MEGAMISSION（Attack） | 待验证：Ctrl 只影响 DecideAction 还是也改入口 |
| CAP-FORCEMOVE-01 | Alt+左键点区域/单位 | Move(1) | `CellClickedAction(1, cell)` | `ClickMission(Mission_Move, 0, cell, 0)` | 选中集 + 目标格 + alt | MEGAMISSION（Move） | 待验证：Alt 是否只影响 DecideAction |
| CAP-ATTACKMOVE-01 | Ctrl+Shift+左键点区域 | AttackMoveNav(62)/AttackMoveTar(63) | `CellClickedAction(62, cell)` | `ClickMission(Mission_AttackMove, 0, cell, 0)` | 选中集 + 目标格 | MEGAMISSION（AttackMove） | 待验证：Nav/Tar 选择 |
| CAP-GUARD-01 | Ctrl+Alt+左键点区域 | GuardArea(26) | `CellClickedAction(26, cell)` | `ClickMission(Mission_Area_Guard, 0, cell, 0)` | 选中集 + 区域格 | MEGAMISSION（Area_Guard） | 待验证 |
| CAP-GUARD-02 | Ctrl+Alt+左键点单位 | GuardArea(26) | `ObjectClickedAction(26, target)` | `ClickMission(Mission_Area_Guard, 0, target, 0)` | 选中集 + 目标对象 | MEGAMISSION（Area_Guard） | 待验证：第三参数槽 |
| CAP-GUARD-03 | Ctrl+Alt+左键点建筑 | GuardArea(26) | 同 Guard 单位 | 同 Guard 单位 | 选中集 + 目标建筑 | MEGAMISSION（Area_Guard） | 待验证 |
| CAP-GUARD-04 | G | GuardArea(26) | — | 逐对象 `ClickMission(Mission_Area_Guard)` | 选中集 | MEGAMISSION（Area_Guard） | 现有路径 |
| CAP-STOP-01 | S | — | — | `ClickEvent(IDLE)` | 选中集 | IDLE | 现有路径 |
| CAP-SCATTER-01 | X | — | — | `ClickEvent(SCATTER)` | 选中集 | SCATTER | 现有路径 |
| CAP-DEPLOY-01 | D / 部署光标 | Self_Deploy(4) | — | `ClickEvent(DEPLOY)` 或 `DeployObject` | 选中集 | DEPLOY | 现有路径 |
| CAP-DEPLOY-02 | 部署光标点驻军建筑 | Self_Deploy(4)? | 待验证 | 待验证 | 选中建筑 | 待验证 | 待验证 |

## 已确认的现有路径

- 移动：现有 `UnitOrder` 用 `ClickMission(Mission_Move, 0, cell, 0)`；
- 攻击：`ClickMission(Mission_Attack, target, 0, 0)`；
- 攻击移动：`ClickMission(Mission_AttackMove, 0, cell, 0)`；
- 守卫：`ClickMission(Mission_Area_Guard, 0, cell, 0)`；
- 护送/守卫目标：`ClickMission(Mission_Area_Guard, 0, target, 0)`，第三参数槽放目标对象；
- 停止：`ClickEvent(IDLE)`；
- 散开：`ClickEvent(SCATTER)`；
- 部署：`ClickEvent(DEPLOY)`；
- 进入/占领（F3）：`GetActionForTarget` 后走 `ObjectClickedAction`。

## 待验证

1. `CellClickedAction` 是否与 UI 左键点击完全等价；移动/攻击是否应优先走虚函数而不是 `ClickMission`。
2. Ctrl 强制攻击是否只改变 `DecideAction` 的 Action/光标，点击处理器仍收到 `Attack`。
3. Alt 强制移动是否只改变 `DecideAction`，点击处理器仍收到 `Move`。
4. 攻击移动用 `AttackMoveNav(62)` 还是 `AttackMoveTar(63)`，取决于目标是地面还是对象。
5. 守卫目标时目标对象放在 `ClickMission` 的哪个参数槽；现有代码放在第三参数（`nearest_target_cell`）。
6. 地面强制攻击时现有代码把 cell 指针放进 `target_object` 槽；这是否是 UI 的真实行为。
7. 撤出驻军是否走 `DEPLOY` 事件。

## No-go

- 不直接改 `Mission`、`Target`、`Destination` 等对象字段；
- 不重写编队、寻路、射程、视线、伤害、桥梁摧毁；
- 不自行判断“能否攻击/能否到达”，交给引擎入口返回的 bool；
- 不在 UI 层复制 `DecideAction` 的目标选择分支。
