# EVA P0 源事件测试用例

> 适用版本：P0 源事件（`6cb500f`、`36b75d6`、`f8cfaff` 及之后的文档修正）。测试前必须重新准备游戏并重启 DSH；本文是实机验收清单，不是自动化测试。

## 1. 前置

```python
info = game.observe.game_info()
print(info["stage"], info["frame"])
print(game.events.poll())
```

确认：

- 已进入 `in_game`；
- `game.events.poll()` 可用；
- 当前席位有可见单位/建筑。

测试时建议减少默认通知干扰：

```python
# 只静音高频通知，事件仍会入账本
for name in ("unit_ready", "production_out_of_funds"):
    game.events.mute(name)
```

### 公共辅助

```python
def events_since(cursor, types=None, wait=60):
    for _ in range(wait // 5):
        page = game.events.poll(after_id=cursor, limit=200, types=types)
        if page["events"]:
            return page
        game.clock.wait_frames(5)
    return page

def event_named(page, name):
    return [e for e in page["events"] if e["event"] == name]
```

记录游标：

```python
cursor = game.events.poll()["latest_id"]
```

## 2. 事件账本基础

### E0 账本与感知字段

```python
cursor = game.events.poll()["latest_id"]
game.clock.wait_frames(10)
page = game.events.poll(after_id=cursor)
print(page)
```

预期：

- `page["events"]` 是列表；
- 每条有 `id`、`event`、`frame`、`data`；
- 有 EVA 映射的事件带 `perception`；
- `next_after_id` 可继续轮询；
- `events.poll` 不会唤醒模型。

## 3. 生产与出厂

### E1 `unit_delivered`

生产一个单位并等它真正离厂：

```python
cursor = game.events.poll()["latest_id"]
game.commands.produce("E1", 1)       # 替换为当前可造单位
game.clock.wait_frames(60)
page = events_since(cursor, types=["unit_delivered", "unit_ready"])
print(page["events"])
```

预期：

- 出现 `unit_delivered`；
- `data.type_id/type_name/house_id/cell_x/cell_y` 合理；
- `perception[0].key == "EVA_UnitReady"`；
- 旧的 `unit_ready` 是工厂完成事件，不等同于 `unit_delivered`。

如果只看到 `unit_ready` 没有 `unit_delivered`，说明出厂 hook 没执行或单位被堵在工厂。

### E2 `production_*` 命令入口

```python
cursor = game.events.poll()["latest_id"]
print(game.commands.produce("E1", 1))
game.clock.wait_frames(30)
print(events_since(cursor, types=["production_started"]))

cursor = game.events.poll()["latest_id"]
print(game.commands.pause("E1"))
game.clock.wait_frames(30)
print(events_since(cursor, types=["production_held"]))

cursor = game.events.poll()["latest_id"]
print(game.commands.resume("E1"))
game.clock.wait_frames(30)
print(events_since(cursor, types=["production_started"]))

cursor = game.events.poll()["latest_id"]
print(game.commands.cancel("E1"))
game.clock.wait_frames(30)
print(events_since(cursor, types=["production_canceled"]))
```

预期：

- `production_started` 带 `resumed=false`；
- `production_held` 带 `type_id/line`；
- resume 的 `production_started` 带 `resumed=true`；
- cancel 的 `all` 为 `false`；`cancel(all=True)` 为 `true`；
- 全部只覆盖 agent 的 `commands.*` / Python UI 命令，不覆盖真人侧栏点击。

## 4. 占领

### E3 普通建筑占领

```python
cursor = game.events.poll()["latest_id"]
# 用工程师占领一座普通建筑
game.commands.enter([engineer_id], target_building_id)
game.clock.wait_frames(45)
page = events_since(cursor, types=["building_captured"])
print(page)
```

预期：

- `old_house_id/new_house_id/type_id/type_name/cell_x/cell_y`；
- `role` 是 `old_owner` 或 `new_owner`（取决于当前视角）；
- `tech_building=false`；
- `perception` 至少包含 `EVA_BuildingCaptured`。

### E4 科技建筑占领

占领 `NeedsEngineer` 建筑，例如油厂/机场/维修厂/实验室：

```python
page = events_since(cursor, types=["building_captured"])
print(page)
```

预期：

- `tech_building=true`；
- 旧主视角：`EVA_TechBuildingLost`；
- 新主视角：`EVA_TechBuildingCaptured`；
- 普通非科技占领不应出现这两个 key。

如果测试油厂，`capture_eva` 当前 C++ 未填，仍按科技建筑 key 或普通 key 判定；`capture_eva` 是已知 P1 缺口。

## 5. 渗透

### E5 渗透效果映射

分别渗透以下建筑：

| 建筑 | `effect` | owner 侧 EVA | 渗透者侧 EVA |
| --- | --- | --- | --- |
| `GAPOWR`/`NAPOWR`/`NANRCT`/`YAPOWR`/`CAPOWR` | `power` | `EVA_PowerSabotaged` | `EVA_EnemyBasePoweredDown` |
| `GAREFN`/`NAREFN`/`YAREFN` | `cash` | `EVA_CashStolen` | `EVA_BuildingInfCashStolen` |
| `NARADR`/`GARADR`/`YARADR` | `radar` | `EVA_RadarSabotaged` | `EVA_BuildingInfRadarSabotaged` |
| `GAPILE`/`NAHAND`/`YABRCK`/`GAWEAP`/`NAWEAP`/`YAWEAP`/`GATECH`/`NATECH`/`YATECH` | `tech` | `EVA_TechnologyStolen` | `EVA_NewTechnologyAcquired` |
| 带 `SuperWeapon=` 的建筑 | `superweapon` | 按无对应 key 处理 | 按无对应 key 处理 |

```python
cursor = game.events.poll()["latest_id"]
game.commands.enter([spy_id], target_building_id)
game.clock.wait_frames(45)
page = events_since(cursor, types=["building_infiltrated"])
print(page)
```

预期：

- `owner_house_id` 与 `infiltrator_house_id` 正确；
- `role` 为当前视角的 `owner` 或 `infiltrator`；
- `effect` 与上表一致，未知建筑为 `unknown`；
- `perception[0].key` 与 role/effect 对应；
- 事件只在雷达通知接受后出现，失败渗透不应产生。

### E6 渗透失败

- 无雷达/被拦截/目标无效时尝试渗透；
- 检查 `building_infiltrated` 不出现。

## 6. 超武

### E7 `superweapon_detected`

让敌方建造核弹/铁幕/天气/超时空/心灵控制器/基因突变器。

```python
cursor = game.events.poll()["latest_id"]
# 等敌方超武建筑完工/被本地发现
page = events_since(cursor, types=["superweapon_detected"], wait=600)
print(page)
```

预期：

- 只有非本机、非盟友的敌方超武建筑触发；
- `owner_house_id/type_id/cell_x/cell_y/list_index`；
- `perception` 按 `sw_type` 映射：
  - 0 NuclearSiloDetected
  - 1 IronCurtainDetected
  - 2 WeatherDeviceReady
  - 3 ChronosphereDetected
  - 7 PsychicDominatorDetected
  - 9 GeneticMutatorDetected
- 没有 `sw_id` 是已知缺口，不要断言；
- 雷达 12 的原始 `radar_event` 不应被当作 `superweapon_detected` 的替代。

### E8 超时空只发第二段

```python
cursor = game.events.poll()["latest_id"]
# 第一段：选源点
game.commands.chronosphere(source, target)  # 观察中间阶段
game.clock.wait_frames(2)
first = game.events.poll(after_id=cursor, types=["superweapon_launched"])
print("after source", first)
# 第二段：目标确认
game.clock.wait_frames(30)
second = events_since(cursor, types=["superweapon_launched"])
print("after target", second)
```

预期：

- 第一段不产生 `superweapon_launched`；
- 第二段产生一条，`data.type == 4`；
- `perception[0].key == "EVA_ChronosphereActivated"`；
- 雷达 13 目标格是另一条 `radar_event`，不是 launch。

## 7. 其他 P0 事件

### E9 `building_sold`

```python
cursor = game.events.poll()["latest_id"]
game.commands.sell([building_id])
game.clock.wait_frames(60)
print(events_since(cursor, types=["building_sold"]))
```

预期：

- `type_id/cell_x/cell_y`；
- `perception` 为 `EVA_StructureSold`；
- `UndeploysInto` 部署建筑出售不应产生该 EVA（事件是否出现按事实定义判断）。

### E10 `unit_promoted`

```python
cursor = game.events.poll()["latest_id"]
# 让单位升老兵/精英
page = events_since(cursor, types=["unit_promoted"], wait=300)
print(page)
```

预期：

- `rank` 为 `veteran` 或 `elite`；
- `type_id/cell_x/cell_y`；
- `perception` 为 `EVA_UnitPromoted`。

### E11 `funds_low`

```python
cursor = game.events.poll()["latest_id"]
# 有产线时把资金降到 100 以下
page = events_since(cursor, types=["funds_low"], wait=120)
print(page)
```

预期：

- `money < 100` 且有产线时出现一次；
- `factory_count` 合理；
- 不把 `production_out_of_funds` 当成 `EVA_InsufficientFunds`；
- 首帧已经低于 100 时不补报，这是已知 P0 行为。

### E12 `match_outcome`

```python
cursor = game.events.poll()["latest_id"]
# 结束一局
page = events_since(cursor, types=["match_outcome"], wait=600)
print(page)
```

预期：

- `result` 为 `won/lost`；
- 本地败北时 `player_defeated` 已经给出 `EVA_YouHaveLost`，`match_outcome(lost)` 不应再重复该 EVA；
- 非战役胜利给 `EVA_YouAreVictorious`；
- campaign 的 `MissionAccomplished/MissionFailed` 暂不测（P1 缺口）。

## 8. 结果记录

```text
E0 账本: pass/fail, event ids=...
E1 unit_delivered: pass/fail, type=..., cell=..., perception=...
E2 production_*: pass/fail, receipts=...
E3 capture normal: pass/fail, old/new=..., role=...
E4 capture tech: pass/fail, tech=..., perception=...
E5 infiltrate: effect=..., role=..., key=...
E6 infiltrate failed: pass/fail
E7 detected: sw_type=..., key=...
E8 chrono: type3/type4=...
E9 sold: ...
E10 promoted: rank=...
E11 funds_low: money=..., factory_count=...
E12 outcome: result=..., duplicate=...
```

失败时附：

- `game.events.poll` 原始记录；
- `observe` 返回；
- 帧号；
- `ra2yrcpp.log` 中的 hook 安装/异常行。

## 9. 已知不测/限制

- `building_infiltrated` 的 `capture_eva` 字段未填；
- `production_*` 不覆盖真人侧栏点击；
- `match_outcome` 不提供 campaign 标记；
- C++ hook 的签名匹配失败会在日志中跳过，不会伪造事件；
- 画面/EVA 声音不作为事实判定依据，只看账本与观测。
