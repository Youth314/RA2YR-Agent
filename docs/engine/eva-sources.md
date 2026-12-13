# EVA 语音来源与事件映射

> 状态：P0 已实现；P1/P2 仍为草案。本文只定义“从哪个上游事实接事件”，不 hook `VoxClass`、语音队列或音频播放。P0 的 C++ 安装点已按签名接入并通过构建；实机验证前仍须按 [事件 Hook 边界](event-hooks.md) 复核。

## 1. 范围与原则

RA2/YR 的 EVA 是本地音频表现，不是可靠事实源。它受队列、优先级、同类去重、`SpeakDelay`、地图触发器和零售数据静音影响。事件系统只在**上游事实源**发事件，EVA key 作为该事件的 `perception` 元数据。

- retail `evamd.ini` 约 136 个 `EVA_*` 段；
- 约 80 个 key 在 `gamemd` 中有 `PlayEVA` 字面量/调用点；
- 其余主要来自地图触发器 TAction 21、Ares 扩展，或不可达/死段。

本草案遵循：

1. **一个事实一个 canonical 事件**；同一 EVA 只指定一个默认来源。
2. 现有事件能表达同一事实时，只增加 `perception.eva`，不造新事件。
3. 现有事件时点、数据或门控不足时，新增语义事件，不改变旧事件含义。
4. `radar_event` 作为低层观测流，不默认映射 EVA；需要角色/效果/归属时，从引擎函数接语义事件。
5. 触发器 EVA 单独标记为 `trigger`，只表示“脚本要求播放”，不能反推事实。
6. 没有真实语音 hook，`played` 默认 `unknown`，不声称玩家一定听到。

## 2. 现有事件直接复用

这些事件已经存在于当前实现；EVA 只作为 perception 附加。

| canonical 事件 | 覆盖 EVA | 现有 data | 说明 |
| --- | --- | --- | --- |
| `unit_lost` | `EVA_UnitLost` | `house_id,type_id,type_name,kind,cell_x,cell_y` | 与原生损失分支同源；hook 在雷达 7 去重前，可能多报 |
| `building_under_attack` | `EVA_OurBaseIsUnderAttack` | `house_id,type_id,type_name,cell_x,cell_y` | 逐建筑窗口，原生按 House/雷达；可能多报 |
| `harvester_under_attack` | `EVA_OreMinerUnderAttack` | 同上 + `kind=vehicle` | 只覆盖 `ReceiveDamage` 路径；超时空/NotifyUnderAttack 未覆盖 |
| `player_defeated` | `EVA_YouHaveLost`（本地）、`EVA_PlayerDefeated`（远端） | `house_id,is_local` | 同帧早于 EVA |
| `building_ready_to_place` | `EVA_ConstructionComplete` | `type_id,type_name,line,house_id` | 原生 EVA 在 `StripClass::AI`，可能差 0–数帧 |
| `low_power` | `EVA_LowPower` 条件 | `house_id,power_output,power_drain` | 建议补 `has_construction_yard`，`perception` 用该条件 |
| `superweapon_ready` | 10 个 Ready key | `house_id,type,id` | type 4 无台词；本机 |
| `superweapon_launched` | 6 个 Activated key | `house_id,type,id` | **只发已确认阶段**；超时空只发 type 4 |
| `match_ended` | `EVA_BattleControlTerminated` | `match_id,stage,result` | 退出表现，不是胜负 EVA 时刻 |

`unit_ready` 也是现有事件，但**不是** `EVA_UnitReady` 的 canonical 源：它在工厂完成点发出，早于真正出厂。`EVA_UnitReady` 使用新增的 `unit_delivered`；`unit_ready` 保留旧语义。

## 3. 新增语义事件

这些是“现有事件不够用”才新增的事件；每个事件可以覆盖多条 EVA。

| canonical 事件 | 来源类型 | 覆盖 EVA | 建议 data | 优先级 |
| --- | --- | --- | --- | --- |
| `production_started` | ui/branch | `EVA_Building`、`EVA_Training` | `line,type_id,type_name,resumed` | P0 |
| `production_held` | ui/branch | `EVA_OnHold` | `line,type_id,type_name` | P0 |
| `production_canceled` | ui/branch | `EVA_Canceled` | `line,type_id,type_name,all` | P0 |
| `production_refused` | ui/branch | `EVA_UnableToComply` | `line,type_id,reason` | P0 |
| `superweapon_targeting_requested` | ui/branch | `EVA_SelectTarget` | `sw_type,sw_id,sw_index` | P1 |
| `build_options_unlocked` | ui/diff | `EVA_NewConstructionOptions` | `type_id,tab` | P1 |
| `unit_delivered` | engine_hook | `EVA_UnitReady` | `type_id,type_name,line,house_id,cell_x,cell_y` | P0 |
| `placement_rejected` / `deploy_rejected` | engine_hook | `EVA_CannotDeployHere` | `type_id,cell_x,cell_y,kind` | P1 |
| `rally_point_set` | engine/command | `EVA_NewRallyPointEstablished` | `building_type,cell_x,cell_y` | P1 |
| `primary_factory_selected` | engine/command | `EVA_PrimaryBuildingSelected` | `building_type,category` | P1 |
| `building_repair_started` | engine_hook | `EVA_Repairing` | `type_id,cell_x,cell_y` | P1 |
| `unit_repaired` | engine_hook | `EVA_UnitRepaired` | `type_id,cell_x,cell_y` | P1 |
| `funds_low` | state | `EVA_InsufficientFunds` | `money,factory_count` | P0 |
| `building_sold` | engine_hook | `EVA_StructureSold` | `type_id,cell_x,cell_y,refund?` | P0 |
| `unit_promoted` | engine_hook | `EVA_UnitPromoted` | `type_id,cell_x,cell_y,rank` | P0 |
| `superweapon_detected` | engine_hook | 6 个 Detected key | `owner_house_id,type_id,cell_x,cell_y,sw_type,sw_id,list_index` | P0 |
| `building_captured` | engine_hook | 普通占领 + 科技建筑 lost/captured + 6 个 `*Captured` | `old_house_id,new_house_id,type_id,cell_x,cell_y,role,tech_building,capture_eva` | P0 |
| `building_infiltrated` | engine_hook | 9 个渗透 key | `owner_house_id,infiltrator_house_id,type_id,cell_x,cell_y,role,effect` | P0 |
| `structure_garrisoned` | engine_hook | `EVA_StructureGarrisoned` | `house_id,type_id,cell_x,cell_y` | P1 |
| `structure_abandoned` | engine_hook | `EVA_StructureAbandoned` | `house_id,type_id,cell_x,cell_y` | P1 |
| `ally_base_attacked` | engine_hook | `EVA_OurAllyIsUnderAttack` | `house_id,type_id,cell_x,cell_y` | P1 |
| `bridge_repaired` | engine_hook | `EVA_BridgeRepaired` | `house_id,cell_x,cell_y` | P1 |
| `beacon_placed` | engine_hook | `EVA_BeaconPlaced` | `house_id,slot,cell_x,cell_y` | P1 |
| `beacon_detected` | engine_hook | `EVA_BeaconDetected` | `owner_house_id,cell_x,cell_y` | P1 |
| `match_outcome` | state/latch | `EVA_YouAreVictorious`；`EVA_YouHaveLost` 仅无先前本地败北时 | `house_id,result` | P0 |
| `alliance_changed` | state_diff | 5 个结盟/请求/解盟 key | `other_house_id,role` | P1 |
| `building_online` / `building_offline` | engine_hook | `EVA_BuildingOnLine` / `EVA_BuildingOffLine` | `type_id,cell_x,cell_y` | P2 |
| `robot_tanks_state` | engine/diff | `EVA_RobotTanksOffline` / `EVA_RobotTanksBackOnline` | `house_id,count,unit_type` | P2 |
| `mission_script_eva` | trigger | 任意 DialogList key | `dialog_index,eva_key` | P2 |
| `incoming_transmission` | trigger/presentation | `EVA_IncomingTransmission` | 无 | P2 |

`building_infiltrated` 的 P0 实现记录 owner/infiltrator/type/cell，并按建筑类型给出 `effect`：电厂 `power`、矿厂/精炼厂 `cash`、雷达 `radar`、兵营/工厂/实验室 `tech`、带 `SuperWeapon=` 的建筑 `superweapon`；未知类型保持 `unknown`。电厂包含盟军 `GAPOWR`、苏军 `NAPOWR`、核电站 `NANRCT`、尤里 `YAPOWR` 和民用 `CAPOWR`。

`production_started/held/canceled/refused` 的 P0 接线来自 agent 的 Python UI 命令入口，尚未覆盖真人侧栏点击；C++ `SelectClass::Action` 分支留待后续。

`EVA_LightningStormCreated` 有两个实际播放点：发射时和风暴 Process 再次播放。默认 canonical 源是 `superweapon_launched(type=2)`；`lightning_storm_started` 只作为可选记录源，不重复默认通知。

## 4. 低层观测与触发器

以下不默认映射 EVA，只保留为 raw 观测或触发器记录：

| 事件/源 | 处理 |
| --- | --- |
| `radar_event` 全部类型 | 原始雷达流；不直接作为 EVA canonical 源 |
| `event_stream_gap` / `event_stream_resync_required` | 流健康，不是游戏事实 |
| `mission_script_eva` | 只表示地图脚本要求播放；不表示任务目标/援军/地图扩展已发生 |
| `incoming_transmission` | 通讯/雷达电影，纯表现 |

雷达 7/3/4 分别已有 `unit_lost`、`building_under_attack`、`harvester_under_attack`；雷达 8/14/15/16 改由 `unit_repaired`、`bridge_repaired`、`structure_abandoned`、`ally_base_attacked` 提供语义；雷达 9/10 改由 `building_infiltrated`、`building_captured` 提供角色/效果；雷达 13 仍保留为超武落点原始观测，可与 `superweapon_launched` 关联。

## 5. EVA 明细

### 5.1 侧栏、生产、放置

| EVA key | canonical 源 | 说明 |
| --- | --- | --- |
| `EVA_Building` | `production_started` | 非步兵产线开始/恢复；车辆、飞机、舰船、建筑、防御都归此 key |
| `EVA_Training` | `production_started` | 仅步兵 cameo；与 Building 同源，按类型条件分流 |
| `EVA_OnHold` | `production_held` | 右键转 OnHold |
| `EVA_Canceled` | `production_canceled` | 右键放弃；Shift 全部 |
| `EVA_UnableToComply` | `production_refused` | 产线忙/完工无建造者 |
| `EVA_SelectTarget` | `superweapon_targeting_requested` | 仅需手动选目标的超武 |
| `EVA_NewConstructionOptions` | `build_options_unlocked` | 新 cameo；可能多条 |
| `EVA_ConstructionComplete` | `building_ready_to_place` | 建筑完工待放置，不是放置 |
| `EVA_UnitReady` | `unit_delivered` | 真正出厂/雷达 6 接受；`unit_ready` 不是 canonical |
| `EVA_CannotDeployHere` | `placement_rejected` / `deploy_rejected` | 放不下/展不开 |
| `EVA_NewRallyPointEstablished` | `rally_point_set` | 建造厂/资源目的地不播；项目当前可主动静音 |
| `EVA_PrimaryBuildingSelected` | `primary_factory_selected` | 仅设置路径 |

### 5.2 经济

| EVA key | canonical 源 | 说明 |
| --- | --- | --- |
| `EVA_InsufficientFunds` | `funds_low` | 资金 <100 且有产线，按 `SpeakDelay` 重报；不是 `production_out_of_funds` |
| `EVA_LowPower` | `low_power` + `has_construction_yard` | 原生需建造厂、一次性/计时；现有事件补字段后条件映射 |
| `EVA_SilosNeeded` | — | 零售无此 key；Ares only，不注册 |

### 5.3 维修、出售、晋升

| EVA key | canonical 源 | 说明 |
| --- | --- | --- |
| `EVA_Repairing` | `building_repair_started` | 建筑维修开关，或维修厂开始付费服务；两个源共用 key |
| `EVA_UnitRepaired` | `unit_repaired` | 维修厂/医院完成；不再用雷达 8 直接映射 |
| `EVA_StructureSold` | `building_sold` | 出售完成；`UndeploysInto` 不播 |
| `EVA_UnitSold` | — | 零售玩家不可卖单位，只有 Ares；不注册 |
| `EVA_UnitPromoted` | `unit_promoted` | 老兵/精英各一次 |

### 5.4 超级武器

Ready（本机，`superweapon_ready`）：

| Type | EVA key |
| --- | --- |
| 0 | `EVA_NuclearMissileReady` |
| 1 | `EVA_IronCurtainReady` |
| 2 | `EVA_LightningStormReady` |
| 3 | `EVA_ChronosphereReady` |
| 4 | 无台词（源事件可能发，但 `perception` 为空） |
| 5/6 | `EVA_ReinforcementsReady` |
| 7 | `EVA_PsychicDominatorReady` |
| 8 | `EVA_SpyPlaneReady` |
| 9 | `EVA_GeneticMutatorReady` |
| 10 | `EVA_ForceShieldReady` |
| 11 | `EVA_PsychicRevealReady`（音效，不是语音） |

Activated（全玩家，`superweapon_launched`）：

| Type | EVA key | 说明 |
| --- | --- | --- |
| 0 | `EVA_NuclearMissileLaunched` | |
| 1 | `EVA_IronCurtainActivated` | |
| 2 | `EVA_LightningStormCreated` | 发射时一次；风暴开始重播不默认再通知 |
| 3 | 无 | 超时空源点阶段；**不发布 `superweapon_launched`** |
| 4 | `EVA_ChronosphereActivated` | 超时空第二段/确认传送才发 |
| 5/6/8 | 无 | 伞兵/侦察机发射 |
| 7 | `EVA_PsychicDominatorActivated` | retail Dummy，实际无声 |
| 9 | `EVA_GeneticMutatorActivated` | |
| 10/11 | 无 | 力场/心灵探测只有 StartSound |

Detected（`superweapon_detected`，按 `[SuperWeaponTypes]` 列表序号）：

| 列表序号 | EVA key |
| --- | --- |
| 0 | `EVA_NuclearSiloDetected` |
| 1 | `EVA_IronCurtainDetected` |
| 2 | `EVA_WeatherDeviceReady` |
| 3 | `EVA_ChronosphereDetected` |
| 7 | `EVA_PsychicDominatorDetected` |
| 9 | `EVA_GeneticMutatorDetected` |
| 4/5/6/8 | 无 |

### 5.5 战斗、损失、占领、渗透

| EVA key | canonical 源 | 说明 |
| --- | --- | --- |
| `EVA_OurBaseIsUnderAttack` | `building_under_attack` | 本地建筑遭袭 |
| `EVA_OreMinerUnderAttack` | `harvester_under_attack` | 本地矿车遭袭/超时空 |
| `EVA_OurAllyIsUnderAttack` | `ally_base_attacked` | 盟友建筑遭袭；不再用雷达 16 直接映射 |
| `EVA_UnitLost` | `unit_lost` | 本地非 Spawned 单位死亡 |
| `EVA_StructureGarrisoned` | `structure_garrisoned` | 首次进人 |
| `EVA_StructureAbandoned` | `structure_abandoned` | 驻军放弃；不再用雷达 15 直接映射 |
| `EVA_StructureSold` | `building_sold` | 见 5.3 |
| `EVA_BuildingOnLine` | `building_online` | 地图初始化会刷，需基线过滤 |
| `EVA_BuildingOffLine` | `building_offline` | 同上 |
| `EVA_RobotTanksOffline` | `robot_tanks_state` | 失去中心 |
| `EVA_RobotTanksBackOnline` | `robot_tanks_state` | 获得中心 |
| `EVA_BuildingCaptured` | `building_captured` | 普通建筑；旧/新主是本地 |
| `EVA_TechBuildingLost` | `building_captured` | `NeedsEngineer=yes`，旧主本地 |
| `EVA_TechBuildingCaptured` | `building_captured` | 新主本地，按类型 `CaptureEvaEvent` |
| `EVA_OilRefineryCaptured` | `building_captured` | `CaptureEvaEvent` 条件 |
| `EVA_HospitalCaptured` | 同上 | |
| `EVA_MachineShopCaptured` | 同上 | |
| `EVA_AirfieldCaptured` | 同上 | |
| `EVA_SecretLabCaptured` | 同上 | |
| `EVA_RepairFacilityCaptured` | 同上 | |
| `EVA_BuildingInfiltrated` | `building_infiltrated` | 渗透者侧/owner 超武重置 |
| `EVA_RadarSabotaged` | `building_infiltrated` | owner 侧，effect=radar |
| `EVA_BuildingInfRadarSabotaged` | `building_infiltrated` | 渗透者侧 |
| `EVA_PowerSabotaged` | `building_infiltrated` | owner 侧，effect=power |
| `EVA_EnemyBasePoweredDown` | `building_infiltrated` | 渗透者侧 |
| `EVA_CashStolen` | `building_infiltrated` | owner 侧，effect=cash |
| `EVA_BuildingInfCashStolen` | `building_infiltrated` | 渗透者侧 |
| `EVA_TechnologyStolen` | `building_infiltrated` | owner 侧，effect=tech |
| `EVA_NewTechnologyAcquired` | `building_infiltrated` | 渗透者侧 |

### 5.6 桥梁、信标、胜负、外交

| EVA key | canonical 源 | 说明 |
| --- | --- | --- |
| `EVA_BridgeRepaired` | `bridge_repaired` | 不再用雷达 14 直接映射 |
| `EVA_BeaconPlaced` | `beacon_placed` | 本地放置；遭遇战可能不播 |
| `EVA_BeaconDetected` | `beacon_detected` | 盟友信标；不再用雷达 11 直接映射 |
| `EVA_YouHaveLost` | `player_defeated`（本地） | 本地败北；`match_outcome` 不重复默认映射 |
| `EVA_PlayerDefeated` | `player_defeated`（远端） | 远端败北 |
| `EVA_YouAreVictorious` | `match_outcome` | 非战役胜利 |
| `EVA_MissionAccomplished` | P1 | P0 的 `match_outcome` 未提供 campaign 标记 |
| `EVA_MissionFailed` | P1 | P0 的 `match_outcome` 未提供 campaign 标记 |
| `EVA_BattleControlTerminated` | `match_ended` | 退出表现；与 match_outcome 不同 |
| `EVA_AllianceFormed` | `alliance_changed` | 双方/本地结盟 |
| `EVA_EnemyAllianceFormed` | `alliance_changed` | 本地局外 |
| `EVA_RequestingAlliance` | `alliance_changed` | 本地发起 |
| `EVA_AllianceRequested` | `alliance_changed` | 本地被请求 |
| `EVA_AllianceBroken` | `alliance_changed` | 解盟 |

## 6. 不可达或触发器专属

以下 key 没有引擎 `PlayEVA` 字面量，或 retail 无玩家路径：

| EVA key | 原因 |
| --- | --- |
| `EVA_CriticalUnitLost` | 仅 TAction 21 |
| `EVA_CriticalStrucureLost` | 仅 TAction 21；不是“建筑被毁” |
| `EVA_YouHaveResigned` | 无字面量，retail 不播 |
| `EVA_PlayerResigned` | 无字面量，retail 不播 |
| `EVA_StructureRepaired` | 无 producer |
| `EVA_UnitSold` | 零售玩家不可卖单位；Ares only |
| `EVA_SilosNeeded` | 零售无此 EVA；Ares only |
| `EVA_BaseDefensesOffLine` | 无字面量 |
| `EVA_BuildingInfTechStolen` | 死段 |
| `EVA_BuildingInfiltratedPowerSabotaged` | 死段 |
| `EVA_EnemyPowerRestored` | 死段 |

### 6.1 战役/触发器专属 key

以下 key 没有引擎字面量，通常只由 TAction 21 选择 DialogList 索引播放：

| 类别 | EVA key |
| --- | --- |
| 计时器 | `EVA_TimerStarted`、`EVA_TimerStopped`、`EVA_20MinutesRemaining`、`EVA_10MinutesRemaining`、`EVA_4MinutesRemaining`、`EVA_3MinutesRemaining`、`EVA_2MinutesRemaining`、`EVA_1MinuteRemaining` |
| 任务目标 | `EVA_PrimaryObjectiveAchieved`、`EVA_SecondaryObjectiveAchieved`、`EVA_TertiaryObjectiveAchieved`、`EVA_ObjectiveComplete`、`EVA_NewMissionObjective`、`EVA_NewObjectiveReceived` |
| 通讯/援军 | `EVA_IncomingTransmission`、`EVA_ReinforcementsHaveArrived` |
| 地图 | `EVA_NewTerrainDiscovered` |
| 战役探测 | `EVA_EnemyFleetDetected`、`EVA_EnemyAirArmadaDetected`、`EVA_ArmorBattallianDetected`、`EVA_EnemyInfantryBattalionDetected` |
| 战役状态 | `EVA_EstablishBattlefieldControl`、`EVA_BattlefieldControlOnline`、`EVA_BattleControlOnline` |
| 升级/其他 | `EVA_UpgradeInProgress`、`EVA_UpgradeComplete`、`EVA_OreMinerOffLine` |

这些只能作为 `mission_script_eva` 的 perception，不能反推任务目标、援军或地图扩展已经发生。

## 7. 数据模型

事件只描述事实：

```json
{
  "event": "building_captured",
  "frame": 1234,
  "data": {
    "type_id": "GAPOWR",
    "type_name": "Power Plant",
    "cell_x": 10,
    "cell_y": 20,
    "old_house_id": 1,
    "new_house_id": 0,
    "role": "new_owner",
    "tech_building": false,
    "capture_eva": null
  }
}
```

EVA 只作为感知元数据：

```json
{
  "perception": {
    "eva": [
      {"key": "EVA_BuildingCaptured", "when": "!tech_building", "role": "either"},
      {"key": "EVA_TechBuildingLost", "when": "tech_building", "role": "old_owner"},
      {"key": "EVA_TechBuildingCaptured", "when": "tech_building", "role": "new_owner"},
      {"key": "EVA_OilRefineryCaptured", "when": "capture_eva == 'EVA_OilRefineryCaptured'", "role": "new_owner"}
    ],
    "played": "unknown",
    "audible": "unverified"
  }
}
```

约定：

- `source_kind`：`engine_hook`、`ui`、`state_diff`、`trigger`、`presentation`；
- `played` 默认 `unknown`；没有语音 hook，不声称实际播放；
- 一个源事件可以有多条 EVA，按 `when`/`role` 分流；
- 每个 EVA 只指定一个 canonical 默认源；
- 触发器来源单独标记，不参与事实推断；
- `match_id` 进入 `dedupe.key`；
- 数值字段统一使用地图格，不使用引擎坐标。

## 8. 现有事件偏差

| 现有事件 | 对应 EVA | 偏差 |
| --- | --- | --- |
| `unit_ready` | 不直接映射 | 工厂完成点，早于出厂/雷达 6；EVA 用 `unit_delivered` |
| `low_power` | `EVA_LowPower` | 缺“有建造厂”门控；加字段后条件映射 |
| `production_out_of_funds` | 无 | 工厂 OnHold，不是 `EVA_InsufficientFunds`；后者用 `funds_low` |
| `building_under_attack` | `EVA_OurBaseIsUnderAttack` | hook 在雷达去重前，可能多报 |
| `harvester_under_attack` | `EVA_OreMinerUnderAttack` | 覆盖不全 |
| `unit_lost` | `EVA_UnitLost` | 在雷达去重前，可能多报 |
| `radar_event` 8/14/15/16 | 不直接映射 | 语义不足；使用新 semantic 事件 |
| `radar_event` 9/10 | 不直接映射 | 缺 effect/role/type；使用 capture/infiltrate |
| `radar_event` 12 | 不映射 Detected | 语义不同；12 是 RevealToAll 雷达 ping |
| `match_ended` | `EVA_BattleControlTerminated` | 退出场景才发；胜负用 `match_outcome` |
| `superweapon_launched` | Activated | 超时空 type 3 不发布；只发 type 4 |

## 9. 实现顺序

### P0

1. `unit_delivered`
2. `match_outcome`
3. `building_captured`
4. `building_infiltrated`
5. `superweapon_detected`
6. `funds_low`
7. `production_started/held/canceled/refused`
8. `building_sold`
9. `unit_promoted`
10. `superweapon_launched` 只发 type 4

### P1

- `placement_rejected`
- `building_repair_started`
- `unit_repaired`
- `structure_garrisoned`
- `structure_abandoned`
- `ally_base_attacked`
- `bridge_repaired`
- `beacon_placed`
- `beacon_detected`
- `rally_point_set`
- `primary_factory_selected`
- `build_options_unlocked`
- `alliance_changed`
- `superweapon_targeting_requested`

### P2

- `building_online/offline`
- `robot_tanks_state`
- `lightning_storm_started`（只记录，不重复通知）
- `mission_script_eva`

## 10. 候选安装点（待逐点校验）

| 源 | 候选入口 | 说明 |
| --- | --- | --- |
| `building_captured` | `BuildingClass::ChangeOwner` 0x4483FB 附近 | announce 已过门；需读新/旧主、类型、格子 |
| `building_infiltrated` | `BuildingClass::Infiltrate` 0x4571E0 入口及效果分支 | 需拿 owner/infiltrator/effect/role |
| `unit_delivered` | `Place_Production` 0x4FB63F 附近 | 原生 EVA 门控点 |
| `superweapon_detected` | `BuildingClass::OnConstructionComplete` 0x4468AD 附近 | 按 `[SuperWeaponTypes]` 列表序号 |
| `structure_garrisoned` | `AddGarrisonOccupant` 0x5229AE 附近 | 首次进人 |
| `structure_abandoned` | `CheckAutoSellOrCivilian` 0x4582D3 附近 | 驻军放弃 |
| `bridge_repaired` | `InfantryClass::PerCellProcess` 0x519BC4 附近 | 修桥完成 |
| `beacon_placed` | `PlaceBeacon` 0x430BA0 | slot==-1 为本地放置 |
| `beacon_detected` | `PlaceBeacon` 0x430F16 附近 | 本地视角盟友信标 |
| `funds_low` | `HouseClass::Update` 0x4F8B9B 附近 | 也可状态轮询 |
| `building_sold` | `Mission_Selling` 0x449CE0 附近 | 出售阶段 |
| `unit_promoted` | `TechnoClass::AI_Update` 0x6FA0C6/0x6FA134 | 老兵/精英 |
| `match_outcome` | 每帧采样 `Flag_To_Win/Lose` | 推荐 latch，不新增 hook |
| `alliance_changed` | 盟位差分；`MakeAlly/MakeEnemy` 兜底 | 推荐差分 |

地址来自调查副本；与项目记录的受检二进制 SHA 不完全一致。实现前必须按安装器流程验证原字节和寄存器约定。

## 11. 未决项

1. 触发器 EVA 是否纳入：建议只做 `mission_script_eva`，默认 record，不混入事实；
2. `unit_ready` 是否长期保留：建议保留，新增 `unit_delivered`；
3. `low_power` 是否补 `has_construction_yard`：建议补字段，不改变事件；
4. `EVA_UnitPromoted` 轮询只能看可见单位：建议只用 hook，不用轮询兜底；
5. `building_online/offline` 是否值得接：建议 P2、默认 record；
6. `EVA_BeaconPlaced/Detected` 在遭遇战不可用：建议按 GameMode 隐藏 perception；
7. `EVA_YouHaveLost` 去重：建议 `player_defeated` 本地为 canonical，`match_outcome` 不重复；
8. `superweapon_targeting` 是否保留 type 3 准备事件：建议单独 record，不默认通知。

## 12. 测试

P0 实机验收清单见 [EVA P0 源事件测试用例](eva-p0-tests.md)。

## 13. 参考

- [当前事件语义](events.md)
- [事件 Hook 边界](event-hooks.md)
- [信标](beacons.md)
- `src/ra2yr_agent/actions/default/events.py`
- `vendor/ra2yrcpp/src/hooks_yr.cpp`
- retail `evamd.ini`、`rulesmd.ini`
- vera20k: [eva_producers.rs](https://github.com/YuriPlanet/vera20k/blob/main/src/app/match_runtime/eva_producers.rs)、[sound_dispatch.rs](https://github.com/YuriPlanet/vera20k/blob/main/src/app/match_runtime/sound_dispatch.rs)、[house_eva.rs](https://github.com/YuriPlanet/vera20k/blob/main/src/sim/house_eva.rs)、[sidebar_eva.rs](https://github.com/YuriPlanet/vera20k/blob/main/src/app/input/sidebar_eva.rs)、[house_diplomacy.rs](https://github.com/YuriPlanet/vera20k/blob/main/src/sim/house_diplomacy.rs)
- [Ares EVA Events](http://ares-developers.github.io/Ares-docs/new/superweapons/evaevents.html)
- [ModEnc NeedsEngineer](https://modenc.renegadeprojects.com/NeedsEngineer)
