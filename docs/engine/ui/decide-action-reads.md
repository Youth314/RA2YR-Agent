# DecideAction 读取内容

> 注意：玩家鼠标点击不直接调用本函数；玩家路径是 `0x4D7D50` → 对象 vtable `+0x70`。本文件只记录 `DecideAction` 这条被 AI/其他路径使用的入口。

本文件记录 `DisplayClass::DecideAction`（`0x692610`）实际读取的参数、全局和对象字段。用于确定 L2 决策依据；不确定处标为待核对。

## 函数

```cpp
Action DecideAction(const CellStruct& cell, ObjectClass* object, DWORD unknown);
```

`this` 是 `DisplayClass`（`0x87F7E8`）。参数在栈上：`cell`、`object`、`unknown`。

## 直接读取

| 地址/字段 | 含义 | 置信度 |
| --- | --- | --- |
| `[esp+0x24]` | 点击格 `CellStruct` | 高 |
| `[esp+0x28]` | 点击对象 `ObjectClass*` | 高 |
| `[esp+0x2c]` | 第三个参数，传入值未解码 | 高（地址）/低（语义） |
| `0xA83D4C` | `HouseClass::CurrentPlayer` | 高 |
| `CurrentPlayer+0x30` | 当前玩家 House 的某个 ID/索引 | 中 |
| `0x880990` | `CurrentBuildingType`，非零时直接返回 0（正在放置建筑） | 高 |
| `0x880998` | `RepairMode`，影响 Action 0xA/0xF | 高（偏移）/待实测（Action 语义） |
| `0x880999` | `SellMode`，影响 Action 0xC/0xE | 高（偏移）/待实测（Action 语义） |
| `0x88099A` | `PowerToggleMode`，影响 Action 0x22 | 高（偏移）/待实测（Action 语义） |
| `0x88099B` | `PlanningMode`，进入路径点/规划分支 | 高 |
| `0x88099C` | `PlaceBeaconMode`，Action 0x3C（PlaceBeacon=60） | 高 |
| `0x8809A0` | 当前超武槽 `CurrentSWTypeIndex`，非 -1 时调用超武类型 vtable | 高 |
| `0x8809A4` | `unknown_11BC`，非零时 Action 0x30（DragWaypoint=48） | 高（偏移）/低（语义） |
| `0xA8EC08` / `0xA8EC0C` | `GameOptionsClass::KeyForceSelect1/2`，L2 直接检查 | 高 |
| `0x87F770` | `InputManagerClass::Instance`，用于 `IsKeyPressed`（`0x54F5C0`），只用于 `KeyForceSelect1/2` | 高 |
| `0xA8ECC8` | 入口处的全局开关，非零走特殊分支 | 低 |
| `0xA8ED6B` | 另一个全局开关 | 低 |
| `0xB056C0` | cell 高度/lepton 换算常量 | 中 |
| `0x89C3B0` | 传给 `0x431090` 的对象，疑似地图/区域检查 | 低 |

## 目标对象字段

`object` 非空时读取：

| 偏移/方法 | 含义 | 置信度 |
| --- | --- | --- |
| `+0x41A` | 布尔状态，影响是否可操作 | 低 |
| `+0x220` | 等于 2 时进入一分支 | 低 |
| `+0x3D4` | 布尔状态 | 低 |
| `+0x6E7` | 布尔状态 | 低 |
| `+0x6ED` | 等于 0x0F 时进入一分支 | 低 |
| `+0x520` | 类型指针；后续读 `+0x154A`、`+0xEE4`、`+0x1573` | 中 |
| vtable `+0x2C` | `WhatAmI()` | 高 |
| vtable `+0x3C` | 归属 House | 中 |
| vtable `+0x48` | 坐标/位置 | 中 |
| vtable `+0x80`、`+0x84`、`+0x94`、`+0x98`、`+0x138` | 目标可攻击/可维修/可进入等判定 | 中 |

## 调用的 helper

| 地址 | 观察到的行为 | 置信度 |
| --- | --- | --- |
| `0x565730` | 坐标 → `CellClass*`（按 256 lepton 换算） | 高 |
| `0x5657A0` | `CellStruct` → `CellClass*`（`y*512+x`） | 高 |
| `0x5023B0` | 扫描 `CurrentPlayer` 的对象列表，找 cell 上的对象 | 高 |
| `0x502460` | 按对象/House 继续筛选 | 中 |
| `0x431090` | 用 `0x89C3B0` 和坐标做空间/对象拾取 | 中 |
| `0x50B6F0` | `HouseClass::IsCurrentPlayer` | 高 |
| `0x4870D0` | 读取 `CellClass+0x7C` 的 House 占用计数 | 高 |
| `0x5090F0` | 选中规划路径的可加点检查：点数低于 `MaxWaypointPathLength` 且 `CurrentWaypointIndex == -1` | 高 |
| `0x763BA0` | `WaypointPathClass::GetWaypointAfter`，判断目标路径点之后是否还有节点 | 高 |
| `0x578460` | 路径点/规划检查 | 中 |
| `0x578080` / `0x586360` / `0x5865E0` | 放置/路径点相关检查 | 低 |
| `0x54F5C0` | `InputManagerClass::IsKeyPressed` | 高 |

## 没有直接读的内容

- **选中集**：没有直接遍历 `TechnoClass::Array` 或读 `IsSelected`；选中集主要在 L3 执行阶段使用。
- **Action/Mission/Event**：不读取这些结果；它自己返回 Action。
- **鼠标屏幕坐标**：L2 只拿到 L1 解析后的 cell/object。

## 对记录设计的含义

L2 决策依据至少包括：

- 点击 `cell` / `object`；
- `CurrentPlayer`；
- 模式字节（地址已定位，具体字段名按能力组核对）；
- 强制键状态；
- 目标对象 ID（重放时让游戏自己重新解析状态）。

选中集虽然不被 L2 直接读取，但 L3 执行需要它；重放时应恢复选中集。

## 待核对

- `RepairMode`/`SellMode`/`PowerToggleMode` 分支产出的 Action 值与枚举名不一致，需要按能力组实测确认；
- `0x8809A4`（`unknown_11BC`）的语义；
- `0x5023B0`、`0x431090`、`0x763BA0` 的准确语义；
- 目标对象各布尔偏移的含义；
- 第三个参数 `unknown` 的用途。
