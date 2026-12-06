# UI 输入层结构

本文件用结构图说明玩家键鼠输入经过的层，以及哪一层适合记录和重放。目标是调用与玩家操作等价的方法，同时不进入语义晦涩的引擎内部。

## 层级图

```text
┌──────────────────────────────────────────────────────────────┐
│ 玩家                                                          │
│   鼠标移动/左键/右键/键盘                                      │
└───────────────────────────┬──────────────────────────────────┘
                            │
┌───────────────────────────▼──────────────────────────────────┐
│ L0 原始 IO                                                    │
│ GScreenClass::GetInputAndUpdate / Update(keyCode, mouseXY)    │
│ 只给键码和屏幕坐标，不解析游戏对象                             │
└───────────────────────────┬──────────────────────────────────┘
                            │
┌───────────────────────────▼──────────────────────────────────┐
│ L1 坐标/对象解析                                              │
│ DisplayClass::ProcessClickCoords(screen → cell/object)        │
│ 使用游戏自己的投影、视角、对象拾取                             │
└───────────────────────────┬──────────────────────────────────┘
                            │
┌───────────────────────────▼──────────────────────────────────┐
│ L2 UI 决策（记录边界）                                        │
│ 玩家点击：0x4AB9B0 → 0x4AE750                                  │
│   0x4AE750(ObjectClass* target, CellStruct cell, Action)       │
│   遍历 CurrentObjects，调对象 vtable +0x70 计算 Action          │
│   再调 CellClickedAction(0x4D7D50) 执行                         │
│ 注意：DecideAction(0x692610) 主要被 AI/其他路径调用，不是玩家路径 │
└───────────────────────────┬──────────────────────────────────┘
                            │
┌───────────────────────────▼──────────────────────────────────┐
│ L3 UI 处理器（执行边界）                                      │
│ 0x4AE750(target, cell, action) 地面/对象点击派发                │
│ CellClickedAction(0x4D7D50) / ObjectClickedAction(0x4D74E0)    │
│ CommandClass::Execute(WWKey)                                  │
│ 玩家点击/按键真正走的 UI 处理函数                              │
└───────────────────────────┬──────────────────────────────────┘
                            │
┌───────────────────────────▼──────────────────────────────────┐
│ L4 引擎内部（不使用）                                         │
│ ClickMission / ClickEvent / Mission / Event                   │
│ 代码路径晦涩，语义可能与 UI 呈现不一致                         │
└──────────────────────────────────────────────────────────────┘
```

## 状态从哪来

| 状态 | 位置 |
| --- | --- |
| 模式、放置、超武、框选、跟随 | `DisplayClass`（`0x87F7E8`） |
| 按键、强制开火/移动/选择 | `InputManagerClass`（`0x87F770`） |
| 选中集 | `TechnoClass::Array`（`0xA8EC78`）+ `ObjectClass::IsSelected` |
| 本地玩家 | `HouseClass::CurrentPlayer`（`0xA83D4C`） |
| 光标类型/小地图状态 | `MouseClass` |
| 侧栏页签/生产 | `SidebarClass` / `TabClass`（同一复合对象） |

这些状态是**读取**的，不是调用入口。

## 方法表

| 层 | 方法 | 输入 | 作用 | 用法 |
| --- | --- | --- | --- | --- |
| L0 | `GScreenClass::Update` | 键码、鼠标坐标 | 原始输入分发 | 只观察，不重放 |
| L1 | `ProcessClickCoords` | 屏幕点 | 屏幕 → cell/object | 解析目标 |
| L2 | `0x4AE750` | target/cell/action | 遍历选中集，调对象 `+0x70` 得 Action | 重放点击 |
| L3 | `CellClickedAction` / `ObjectClickedAction` | Action/target/cell | 执行一次点击的 UI 效果 | 由 L2 调用 |
| L3 | `CommandClass::Execute` | `WWKey` | 执行键盘命令 | 重放热键 |
| L4 | `ClickMission` / `ClickEvent` | 内部参数 | 引擎下单/事件 | 不使用 |

## 为什么不从 L4 反推

L4 的代码是引擎实现细节，语义可能与玩家看到的不一致：

- 间谍伪装：UI 呈现“伪装”，内部可能走 Attack 分支，没有独立的 Disguise Action；
- 只看代码容易得出“间谍有武器、能攻击”的错误结论；
- 引擎可能用取巧方式合并多种行为，Action/Mission 名字不保证等于玩家语义。

因此 L4 只能作为**效果验证**，不能作为能力建模的依据。

## 记录 L2 决策依据

记录的是 `0x4AE750`/对象 `+0x70` 做判断时看到的东西，而不是它的返回值。

- `click.cell` / `click.object`：L1 解析出的点击目标；
- `selection`：当前选中对象 ID；
- `modifiers`：Ctrl/Alt/Shift、强制开火/移动/选择；
- `modes`：出售、维修、规划、信标、电力；
- `placement`：当前放置建筑类型/占地；
- `super_index`：当前超武槽；
- `player`：当前玩家 House；
- `target`：目标对象 ID（不记录伪装的“显示类型”，让游戏在重放时自己解析）；
- `frame`：过期检查。

对象 `+0x70` 返回的 Action 只是中间产物，不进入记录。

## 重放方式

1. 恢复记录中的选中集、模式和玩家状态；
2. 地面点击调用 `0x4AE750(nullptr, cell, Action::Move)`；
3. 对象点击调用 `0x4AE750(target, cell, Action::Move)`，由对象 `+0x74` 重新计算动作；
4. 用状态变化验证实际效果。

`0x4AE750` 会把 cell 夹进当前战术视图，且 `CellClickedAction` 会拒绝视野外目标；因此远处 cell 需要先移动镜头，或由上层显式提供 `FocusCell`。

对外可以封装成一个 `ClickCell(context)`/`ClickObject(context)`，不暴露 Action。这样重放的是“决策依据”，不是“决策结果”。

## 自动降级与对象差异

游戏会对非法/不支持的组合自动降级（例如 MCV 的攻击移动退化为移动），并按对象类型走不同的点击处理实现。调用底层 `Action`/`CellClickedAction` 会绕过这层降级和校验，需要自行补规则；因此重放应停在 `0x4AE750` 这类上层 UI 入口，让游戏自己决定降级和拒绝。

## 边界

- 不使用原始 IO 重放；
- 不直接调用 `ClickMission`/`ClickEvent`；
- 不根据 Action/Mission 名字推断玩家意图；
- 只在选中集/模式等前置状态匹配时重放；
- 联机效果需要单独验证。
