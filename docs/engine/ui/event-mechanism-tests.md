# 事件机制测试用例

测试目标：验证当前事件账本、订阅/通知、原生事件源、EVA perception、命令回执和超时边界。

## 前置

1. 重新 prepare 游戏并部署当前 `libra2yrcpp.dll`；
2. 重启 DSH，只开一个实例；
3. 开一局单人/遭遇战；
4. 先不调用任何工具，确认游戏能稳定进入 `in_game`；
5. 检查 `ra2yrcpp.log` 包含预期 hook，且没有签名不匹配的 `Skipping`。

```python
print(game.observe.game_info())
print(game.events.poll())
```

预期：`stage == "in_game"`，`events.poll()` 返回账本。

## 公共辅助

```python
def events_since(cursor, types=None, wait=120):
    page = None
    for _ in range(max(1, wait // 5)):
        page = game.events.poll(after_id=cursor, limit=200, types=types)
        if page["events"]:
            return page
        game.clock.wait_frames(5)
    return page

def event_named(page, name):
    return [e for e in page["events"] if e["event"] == name]
```

## E0 账本基础

```python
cursor = game.events.poll()["latest_id"]
game.clock.wait_frames(10)
page = game.events.poll(after_id=cursor)
print(page)
```

预期：

- `events` 是列表；
- 每条有 `id`、`event`、`frame`、`data`；
- 有 EVA 映射的事件带 `perception`；
- `after_id` 可连续轮询；
- `events.poll` 本身不唤醒模型。

## E1 生产命令不产生游戏事件

```python
cursor = game.events.poll()["latest_id"]
print(game.commands.produce("MTNK", 1))
print(game.commands.pause("MTNK"))
print(game.commands.resume("MTNK"))
print(game.commands.cancel("MTNK"))
game.clock.wait_frames(20)
print(game.events.poll(after_id=cursor))
```

预期：

- 生产命令返回五字段回执（`submitted/executed/changed/reason/dropped/details`）；
- 账本里没有由命令派生的生产事件：只有引擎事实 `unit_ready`、`building_ready_to_place` 一类，不存在“下令成功/被拒/暂停/取消”这类镜像事件；
- 生产是否开始/完成由 `observe.production_status` 查询；
- `pause` 打在就绪建筑上返回 `not_ready`，不是 `no_op`。

## E2 `low_power`

```python
cursor = game.events.poll()["latest_id"]
# 制造低电力：建耗电建筑，或使用低电力场景
page = events_since(cursor, types=["low_power"])
print(page)
```

预期：

- 出现 `low_power`；
- `data` 有 `house_id/power_output/power_drain`；
- `perception` 为 `EVA_LowPower`；
- 低电力持续期间不反复刷同一条。

## E3 `insufficient_funds`

```python
cursor = game.events.poll()["latest_id"]
# 有产线时把资金降到 100 以下
page = events_since(cursor, types=["insufficient_funds"])
print(page)
```

预期：

- 出现 `insufficient_funds`；
- `data` 有 `house_id/money/factory_count`，且 `money < 100`、`factory_count > 0`；
- `perception` 为 `EVA_InsufficientFunds`；
- 低资金持续期间只出现一次；
- 资金恢复后再次降低，可重新触发一次。

## E4 单位晋升

```python
cursor = game.events.poll()["latest_id"]
# 让一个单位升老兵/精英
page = events_since(cursor, types=["unit_promoted"], wait=300)
print(page)
```

预期：

- `rank` 为 `veteran` 或 `elite`；
- `house_id/type_id/type_name/cell_x/cell_y`；
- `perception` 为 `EVA_UnitPromoted`；
- 不崩溃、不刷屏。

## E5 建筑占领

```python
cursor = game.events.poll()["latest_id"]
# 工程车占领普通建筑
page = events_since(cursor, types=["building_captured"])
print(page)
```

预期：

- `old_house_id/new_house_id/type_id/type_name/cell_x/cell_y/role/tech_building`；
- 普通建筑 `tech_building=false`；
- 再测 `NeedsEngineer` 建筑，检查 `tech_building=true` 和对应 perception；
- 当前不保证 `capture_eva` 字段。

## E6 渗透

分别渗透。`effect` 由引擎自己的类型标志决定（雷达/实验室不会被超武槽吞掉）：

```text
电厂（PowerBonus > 0）：GAPOWR / NAPOWR / NANRCT / YAPOWR → power
矿厂（Storage > 0）：GAREFN / NAREFN / YAREFN → cash
雷达类（Radar）：GARADR / NARADR / YARADR / GAAIRC / 心灵探测仪 → radar
兵营（GDIBarracks/NODBarracks/YuriBarracks）：GAPILE / NAHAND / YABRCK → infantry_veteran
战车工厂（WeaponsFactory）：GAWEAP / NAWEAP / YAWEAP → vehicle_veteran
实验室（类型 ID）：GATECH / NATECH / YATECH → unlock
超武建筑（SuperWeapon/SuperWeapon2）：铁幕 / 超时空 / 基因突变器 / 心灵控制器 / 天气控制器 / 核弹 → superweapon
```

```python
cursor = game.events.poll()["latest_id"]
# 间谍渗透目标
page = events_since(cursor, types=["building_infiltrated"])
print(page)
```

预期：

- `owner_house_id/infiltrator_house_id/type_id/type_name/role/effect`；
- `effect` 与上表一致：雷达不再报 `superweapon`，实验室报 `unlock`，兵营/重工分别报 `infantry_veteran`/`vehicle_veteran`；
- `role` 为 `owner` 或 `infiltrator`；
- perception 按 role/effect 选择 EVA key：`radar`→`EVA_RadarSabotaged`/`EVA_BuildingInfRadarSabotaged`，`power`→`EVA_PowerSabotaged`/`EVA_EnemyBasePoweredDown`，`cash`→`EVA_CashStolen`/`EVA_BuildingInfCashStolen`，`infantry_veteran`/`vehicle_veteran`/`unlock`→`EVA_TechnologyStolen`/`EVA_NewTechnologyAcquired`，其余回落 `EVA_BuildingInfiltrated`；
- `unlock` 的 EVA key 尚未实机核对，按实测记录。

## E7 敌方超武探测

让敌方建造超武建筑：

```python
page = events_since(game.events.poll()["latest_id"],
                    types=["superweapon_detected"], wait=600)
print(page)
```

预期：

- 只对敌方非盟友的六种 HUD 超武建筑（核弹/铁幕/闪电风暴/超时空/心灵控制器/基因突变器）触发；带支持技能或其它 `SuperWeapon` 槽位的建筑（如科技机场、作战实验室）不触发；
- `owner_house_id/type_id/type_name/cell_x/cell_y/sw_type/list_index`；
- 当前没有 `sw_id`，不要断言；
- 雷达 12 的 `radar_event` 不是替代品。

## E8 建筑出售

```python
page = events_since(game.events.poll()["latest_id"],
                    types=["building_sold"])
print(page)
```

预期：

- `type_id/type_name/cell_x/cell_y`；
- perception 为 `EVA_StructureSold`；
- 带 `UndeploysInto` 的建筑可能不触发，按事实记录。

## E9 对局生命周期

```python
page = events_since(game.events.poll()["latest_id"],
                    types=["match_loading", "match_started", "match_ended"],
                    wait=600)
print(page)
```

预期：

- loading/started 各一次；
- ended 不是胜负判决，而是场景退出；
- `match_outcome` 另测。

## E10 订阅、过滤、静音、cooldown

```python
print(game.events.subscribe("test", types=["unit_promoted"],
                            cooldown_frames=30))
print(game.events.list())
print(game.events.mute("unit_promoted"))
print(game.events.list_mutes())
game.events.unsubscribe("test")
```

预期：

- 订阅参数生效；
- 静音后通知不唤醒，但账本仍记录；
- cooldown 只影响通知，不修改账本；
- 事件名过滤不会误匹配。

## E11 回执与失败

```python
print(game.commands.move([unit_id], (10, 20)))
print(game.commands.move([999999], (10, 20)))
print(game.commands.place("GAPOWR", (0, 0)))
```

预期：

- 成功回执有五字段；
- 全丢成员：`submitted="none"`、`executed="none"`、`reason="members_missing"`、`dropped`；
- 未就绪：`reason="not_ready"`；
- 未充能：`reason="not_charged"`；
- 不出现公有 `outcome`。

## E12 超时

```python
game.clock.wait_frames(10**9, timeout=1)
```

预期：

- 快速返回超时/取消；
- 下一次调用仍正常；
- 不出现旧 RPC 回复串到新 worker。

## E13 事件流健康

```python
print(game.events.poll(types=[
    "event_stream_gap", "event_stream_resync_required"]))
```

预期：

- 正常时不出现；
- 断线/重连后可出现；
- 它们是流健康事件，`frame=0`，不是游戏事实；
- 默认只写 warning，不唤醒模型。

## E14 对局结束

对局结束后按当前设计所有 `game_python` 调用都被拒绝。记录实际错误码，不要把它当成事件丢失。

## 结果记录

```text
E0 ledger: pass/fail
E1 production no events: pass/fail
E2 low_power: count=..., data=..., perception=...
E3 insufficient_funds: count=..., data=..., perception=...
E4 unit_promoted: rank=..., type=..., perception=...
E5 captured: old/new=..., role=..., tech=...
E6 infiltrated: effect=..., role=..., perception=...
E7 detected: sw_type=..., list_index=...
E8 sold: ...
E9 lifecycle: ...
E10 subscribe/mute: ...
E11 receipts/errors: ...
E12 timeout: ...
E13 stream health: ...
```

失败时附：`events.poll` 原始记录、`ra2yrcpp.log` 最后 30 行、崩溃时间和帧号。
