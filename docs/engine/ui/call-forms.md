# UI 调用形态

本文件从“调用形态”而不是“每个能力一个接口”的角度整理 UI 动作层。一个形态对应游戏里一个可复用的入口；能力清单里的 `CAP/ACT` 是该形态的参数组合和前置条件。

## 原则

- 形态由游戏入口和参数形状决定，不由能力名决定；
- 同一形态覆盖多个 `CAP`，不为每个能力新增 proto 或注入点；
- 不记录或依赖 `ClickMission`/`ClickEvent` 等引擎结果；
- 形态只描述“怎么调用 UI”，不描述引擎内部怎么解析。

## 形态清单

| 形态 | 游戏入口 | 输入 | 覆盖 |
| --- | --- | --- | --- |
| `Select` | 选择 UI + 编队/类型/轮换键 | 对象集合/类型/编队/筛选/框选 | F1 |
| `Click` | `0x4AE750(target, cell, action)` | cell 或对象引用 + 修饰键 + 选中集 | F2、F3、部分 F4/F5/F7/F8 |
| `Command` | `CommandClass::Execute` | 命令名（如 `StopObject`、`ScatterObject`、`DeployObject`、`GuardObject`）+ 选中集 | F2 的 S/X/D/G，F4 的 K/L |
| `ModeToggle` | 维修/出售/规划/信标按钮或热键 | 模式 + 开关 | F4、F8 |
| `Place` | `0x4FB840(CurrentPlayer, factory, building)` → `0x4AB9B0` | 已完成建筑 + 目标 cell | F4 放置 |
| `Superweapon` | `0x692610` 取 Action → `0x4AB9B0` | SuperWeaponType（0..11）+ 目标 cell/object | F5 |
| `Sidebar` | `0x6A7590` 页签；cameo `0x6AAD00` | 页签 + 项目 + 操作 | F6 |
| `Camera` | `GScreenClass`/`DisplayClass`/小地图 | 区域 + cell/像素 + 跟随/书签 | F7 |
| `Waypoint` | 规划模式 + 点击 | 模式 + 路径点 + 每点任务 | F8 |
| `Social` | 聊天/外交/信标 UI | House/频道/消息/信标 | F9 |

侧栏 cameo（建造图标）通过 `CameoClass::Action(0x6AAD00)` 点击；必须传可写的 `pKey`、`flags=0x1`，并校验 cameo 指针、parent 与 grid。当前只暴露左键开始生产，右键取消尚未接入。

## F1 选择

F1 全部归入 `Select`，区别在 `source`：

| CAP | ACT | 形态字段 |
| --- | --- | --- |
| CAP-SELECT-01 | 点击选择 | `source=click`，对象 |
| CAP-SELECT-02 | 框选 | `source=drag`，矩形 |
| CAP-SELECT-03 | Shift 增删选 | `source=click`，`shift=true` |
| CAP-SELECT-04 | T 类型选择 | `source=type`，类型 |
| CAP-SELECT-05 | 编队 | `source=group`，编队号，`ctrl` 决定覆盖/读取 |
| CAP-SELECT-06 | P 全选 | `source=filter`，`filter=attackable`，范围屏内/全图 |
| CAP-SELECT-07 | Y/U 轮换 | `source=filter`，`filter=veterancy/health` |
| CAP-SELECT-08 | M/N 导航 | `source=step`，方向 |
| CAP-SELECT-09 | 右键取消 | `source=cancel` |

## F2 单位动作

F2 的鼠标动作全部是 `Click`，区别只在 `target.kind`、修饰键和模式：

| CAP | 形态 |
| --- | --- |
| CAP-MOVE-01 | `Click(cell)` |
| CAP-ATTACK-01 | `Click(object)` |
| CAP-ATTACK-02 | `Click(cell/object, force_fire=true)` |
| CAP-FORCEMOVE-01 | `Click(cell/object, force_move=true)` |
| CAP-ATTACKMOVE-01 | `Click(cell, attack_move=true)` |
| CAP-GUARD-01/02/03 | `Click(cell/object, guard=true)` |
| CAP-STOP-01 | `Command(Stop)` |
| CAP-SCATTER-01 | `Command(Scatter)` |
| CAP-DEPLOY-01a | `Command(Deploy)` |
| CAP-DEPLOY-01b | `Click(object)`，部署光标 |
| CAP-GUARD-04 | `Command(Guard)` |

结论：F2 不需要 10 个接口，只需要 `Click` + `Command` 两个形态，差异放在上下文字段。

## F3 进入与占领

F3 全部是 `Click(object)`：

| CAP | 差异 |
| --- | --- |
| ENTER-01/02/03/04 | 选中单位类型 + 目标建筑类型 |
| ENTER-05 | 部署光标 |
| CAPTURE-01/02 | 选中工程师 + 目标 |
| SPY-01 | 选中间谍 + 目标 |
| SPY-02 | 选中间谍 + 目标；`ctrl` 决定伪装友方 |
| TRANSPORT-01 | 选中单位 + 运输载具 |

结论：F3 和 F2 共用 `Click`，不需要新形态。

## F4 建筑模式

| CAP | 形态 |
| --- | --- |
| REPAIR-01 | `ModeToggle(repair)` → `Click(object)` |
| SELL-01 | `ModeToggle(sell)` → `Click(object)` |
| PLACE-01 | `Place(building_type, cell)` |
| PLACE-01b | `Command(CancelPlacement)` |
| RALLY-01 | `Click(cell)`，选中建筑，`alt` 防误选 |
| PRIMARY-01 | `Click(object)`，选中单个工厂 |

`ModeToggle` 是状态变更，不是一次性动作；后续 `Click` 依赖它。

## F5 超级武器

| CAP | 形态 |
| --- | --- |
| SUPER-01 | `Superweapon(index, stage=select)` |
| SUPER-02 | `Superweapon(index, stage=launch, target)` |
| SUPER-03 | `Superweapon(index, stage=source/target)` ×2 |
| SUPER-04 | `Command(CancelSuperweapon)` |

超武是多阶段流程，`Superweapon` 需要 `stage`。

## F6 侧栏生产

全部归入 `Sidebar`：

| CAP | 操作 |
| --- | --- |
| PROD-01 | `tab=...` |
| PROD-02 | `action=produce` |
| PROD-03 | `action=suspend` |
| PROD-04 | `action=resume` |
| PROD-05 | `action=cancel` |
| PROD-06 | `action=remove_queued` |
| PROD-07 | `action=cancel_ready` |
| PROD-08 | `action=cancel_all` |

## F7 视角与小地图

| CAP | 形态 |
| --- | --- |
| CAM-01a 雷达移动命令 | `Click(cell)`，有选中 |
| CAM-01b 雷达镜头 | `Camera(cell)`，无选中 |
| CAM-02 拖动/边缘滚屏 | `Camera(scroll)` |
| CAM-03 跟随/回基地/事件跳转 | `Camera(follow/home/event)` |
| CAM-04 书签 | `Camera(bookmark, index)` |

雷达点击是否走同一个 `Click` 需要确认；镜头类没有引擎事件，是本地状态。

## F8 路径点与规划

| CAP | 形态 |
| --- | --- |
| WAYPOINT-01a | `Waypoint(mode=move, path)` |
| WAYPOINT-01b | `Waypoint(mode=attack_move, path)` |
| WAYPOINT-01c | `Waypoint(mode=force_attack, path)` |
| WAYPOINT-02 | `Waypoint(mode=patrol, path)` |
| WAYPOINT-03 | `Waypoint(mode=delete, path)` |
| PLAN-01 | `ModeToggle(planning)` |

路径点是多步流程，`Z` 按住期间逐点累积，松开才执行；不能压成单次 `Click`。

路径点数量受规则和当前 House 的规划路径槽限制，超限时游戏会显示原生提示；上限与 API 回执见[路径点上限与原生检查](game-python-api.md#路径点上限与原生检查)。

## F9 社交

待补能力清单后归入 `Social`：结盟、聊天频道、信标、嘲讽、欢呼。

## Proto 方向

```proto
message UiCall {
  UiContext context = 1;
  oneof form {
    SelectForm select = 10;
    ClickForm click = 11;
    CommandForm command = 12;
    ModeToggleForm mode_toggle = 13;
    PlaceForm place = 14;
    SuperweaponForm superweapon = 15;
    SidebarForm sidebar = 16;
    CameraForm camera = 17;
    WaypointForm waypoint = 18;
    SocialForm social = 19;
  }
}
```

能力表只填 `form + context + 校验`，不新增消息类型。字段级说明见[UI 调用字段](ui-call-schema.md)。

## 待确认

- 选择是否经过 `DecideAction`，还是独立选择路径；
- 鼠标 `Click` 与雷达点击是否共用入口；
- 侧栏生产的实际入口和参数；
- 超武选择/发射的入口；
- `CommandClass::Execute`：已定位到 `0x533F50`，按名字遍历 `CommandClass::Array`，调用 `GetName`（vtable+4）匹配后执行 `Execute(WWKey=0)`（vtable+0x20）；调用示例是 `SidebarUp/Down`，带修饰键的热键路径仍待确认；
- 侧栏生产：`FactoryClass::DemandProduction`（`0x4C9C70`）、`Suspend`（`0x4C9E60`）、`Unsuspend`（`0x4C9EA0`）、`AbandonProduction`（`0x4C9FF0`）、`RemoveOneFromQueue`（`0x4CA620`）；侧栏 UI 调用点在 `0x4FA5D1`、`0x4FA9A5`、`0x4FA628` 一带，具体入口仍待确认；
- 路径点模式的实际入口；
- 镜头/书签/跟随是否值得进入同一 proto；
- F9 的能力清单。
