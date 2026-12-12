# EVA 语音来源与事件映射（草案）

> 状态：调查草案，未实现。本文只定义“从哪个上游事实接事件”，不hook `VoxClass`、语音队列或音频播放。表中的地址是候选安装点，落实现前必须按 [事件 Hook 边界](event-hooks.md) 逐点读取原字节、比对签名；不得直接照抄地址打补丁。

## 1. 范围与结论

RA2/YR 的 EVA 不是可靠事实源。它是本地音频表现，受队列、优先级、同类去重、`SpeakDelay`、地图触发器和零售数据静音影响。事件系统只在**上游事实源**发事件，EVA key 作为该事件的 `perception` 元数据。

- retail `evamd.ini` 约 136 个 `EVA_*` 段；
- 其中约 80 个 key 在 `gamemd` 中有 `PlayEVA` 字面量/调用点；
- 其余主要来自地图触发器 TAction 21、Ares 扩展、或为不可达/死段；
- 80 个引擎可达 key 中，少数是纯 UI 反馈，少数与现有事件近似但时点不同。

本草案的目标：

1. 覆盖所有**引擎可达且能定位上游源**的 EVA；
2. 明确每个 EVA 对应的语义源事件；
3. 明确哪些只能由触发器播放、哪些零售不可达、哪些不能当事实；
4. 给事件注册表提供 `source_kind`、`data`、`perception.eva[]` 的草案。

## 2. 源事件目录

`status`：`已有` 表示当前 C++/Python 已有事件；`新增` 表示需要新增源；`近似` 表示可复用但语义/时点有偏差；`仅感知` 表示只能作为表现，不可作为行动事实。

| 源事件 | 来源类型 | 覆盖 EVA | 建议 data | 状态/备注 |
| --- | --- | --- | --- | --- |
| `unit_lost` | engine_hook | `EVA_UnitLost` | `house_id,type_id,type_name,kind,cell_x,cell_y` | 已有；hook 在雷达 7 去重之前，可能多报 |
| `building_under_attack` | engine_hook | `EVA_OurBaseIsUnderAttack` | `house_id,type_id,cell_x,cell_y` | 已有；逐建筑 45 帧窗口，原生按 House/雷达 |
| `harvester_under_attack` | engine_hook | `EVA_OreMinerUnderAttack` | `house_id,type_id,cell_x,cell_y` | 已有但不全；超时空/NotifyUnderAttack 路径未覆盖 |
| `player_defeated` | engine_hook | `EVA_YouHaveLost`（本地）、`EVA_PlayerDefeated`（远端） | `house_id,is_local` | 已有；同帧早于 EVA |
| `building_ready_to_place` | engine_hook | `EVA_ConstructionComplete` | `type_id,type_name,line,house_id` | 已有；原生 EVA 在 `StripClass::AI`，可能差 0–数帧 |
| `unit_ready` | engine_hook | `EVA_UnitReady`（近似） | `type_id,type_name,line,house_id` | 已有但偏早；建议新增 `unit_delivered` |
| `low_power` | state | `EVA_LowPower` | `house_id,power_output,power_drain` | 已有；缺“有建造厂”门控，原生一次性/有计时 |
| `superweapon_ready` | engine_hook | 10 个 Ready key | `house_id,type,id` | 已有；type 4 会发事件但无台词 |
| `superweapon_launched` | engine_hook | 6 个 Activated key | `house_id,type,id` | 已有；全玩家；不带目标格 |
| `radar_event` t=8 | engine_hook | `EVA_UnitRepaired` | `type,cell_x,cell_y,name` | 已有原始流；Action 未通知 |
| `radar_event` t=9 | engine_hook | `EVA_BuildingInfiltrated`（弱） | 同上 | 已有原始流；缺 effect/role/type |
| `radar_event` t=10 | engine_hook | `EVA_BuildingCaptured`（普通建筑） | 同上 | 已有原始流；科技建筑不走雷达 10 |
| `radar_event` t=11 | engine_hook | `EVA_BeaconDetected` | 同上 | 已有原始流；本地视角的盟友信标 |
| `radar_event` t=14 | engine_hook | `EVA_BridgeRepaired` | 同上 | 已有原始流 |
| `radar_event` t=15 | engine_hook | `EVA_StructureAbandoned` | 同上 | 已有原始流 |
| `radar_event` t=16 | engine_hook | `EVA_OurAllyIsUnderAttack` | 同上 | 已有原始流 |
| `production_started` | ui/branch | `EVA_Building`、`EVA_Training` | `line,type_id,type_name,resumed` | 新增；侧栏点击分支，不是工厂事件 |
| `production_held` | ui/branch | `EVA_OnHold` | `line,type_id,type_name` | 新增 |
| `production_canceled` | ui/branch | `EVA_Canceled` | `line,type_id,type_name,all` | 新增 |
| `production_refused` | ui/branch | `EVA_UnableToComply` | `line,type_id,reason` | 新增 |
| `superweapon_targeting_requested` | ui/branch | `EVA_SelectTarget` | `sw_type,sw_id,sw_index` | 新增 |
| `build_options_unlocked` | ui/diff | `EVA_NewConstructionOptions` | `type_id,tab` | 新增；`list_buildable` 差集更稳 |
| `unit_delivered` | engine_hook | `EVA_UnitReady` | `type_id,type_name,line,house_id,cell_x,cell_y` | 新增；`Place_Production` 出厂点，雷达 6 门控 |
| `placement_rejected` / `deploy_rejected` | engine_hook | `EVA_CannotDeployHere` | `type_id,cell_x,cell_y,kind` | 新增；放置/展开失败 |
| `rally_point_set` | engine/command | `EVA_NewRallyPointEstablished` | `building_type,cell_x,cell_y` | 新增；原生 `play_eva` 参数可关 |
| `primary_factory_selected` | engine/command | `EVA_PrimaryBuildingSelected` | `building_type,category` | 新增 |
| `building_repair_started` | engine_hook | `EVA_Repairing` | `type_id,cell_x,cell_y` | 新增；维修厂开始服务共用 key |
| `funds_low` | state | `EVA_InsufficientFunds` | `money,factory_count` | 新增；不是 `production_out_of_funds` |
| `building_sold` | engine_hook | `EVA_StructureSold` | `type_id,cell_x,cell_y,refund?` | 新增；`UndeploysInto` 不播 |
| `unit_repaired` | engine_hook/radar | `EVA_UnitRepaired` | `type_id,cell_x,cell_y` | 雷达 8 可复用；hook 在去重前 |
| `unit_promoted` | engine_hook | `EVA_UnitPromoted` | `type_id,cell_x,cell_y,rank` | 新增；轮询只能看可见单位 |
| `superweapon_detected` | engine_hook | 6 个 Detected key | `owner_house_id,type_id,cell_x,cell_y,sw_type,sw_id,list_index` | 新增；按 `[SuperWeaponTypes]` 序号，不是雷达 12 |
| `building_captured` | engine_hook | 普通占领 + 科技建筑 lost/captured + 6 个 `*Captured` | `old_house_id,new_house_id,type_id,cell_x,cell_y,role,tech_building,capture_eva` | 新增；雷达 10 只覆盖普通建筑 |
| `building_infiltrated` | engine_hook | 9 个渗透 key | `owner_house_id,infiltrator_house_id,type_id,cell_x,cell_y,role,effect` | 新增；雷达 9 缺效果/角色 |
| `structure_garrisoned` | engine_hook | `EVA_StructureGarrisoned` | `house_id,type_id,cell_x,cell_y` | 新增 |
| `beacon_placed` | engine_hook | `EVA_BeaconPlaced` | `house_id,slot,cell_x,cell_y` | 新增；遭遇战可能不播 |
| `match_outcome` | state/latch | `EVA_YouAreVictorious`、`EVA_YouHaveLost`、`EVA_MissionAccomplished`、`EVA_MissionFailed` | `house_id,result,campaign` | 新增；`match_ended` 太晚 |
| `alliance_changed` | state_diff | 5 个结盟/请求/解盟 key | `other_house_id,role` | 新增；推荐盟位差分，hook 兜底 |
| `lightning_storm_started` | engine_hook | `EVA_LightningStormCreated`（第二次） | `cell_x,cell_y,owner` | 新增；与发射时播报是两次 |
| `building_online/offline` | engine_hook | `EVA_BuildingOnLine` / `EVA_BuildingOffLine` | `type_id,cell_x,cell_y` | 新增；开局噪声大 |
| `robot_tanks_state` | engine/diff | `EVA_RobotTanksOffline` / `EVA_RobotTanksBackOnline` | `house_id,count,unit_type` | 新增；低优先 |
| `mission_script_eva` | trigger | 任意 DialogList key | `dialog_index,eva_key` | 新增；只表示脚本要求播放，不是事实 |
| `incoming_transmission` | trigger/presentation | `EVA_IncomingTransmission` | 无 | 新增；雷达电影/通讯，纯表现 |

## 3. EVA 明细

### 3.1 侧栏、生产、放置

| EVA key | 源事件 | 说明 |
| --- | --- | --- |
| `EVA_Building` | `production_started` | 非步兵产线开始/恢复；车辆、飞机、舰船、建筑、防御都归此 key |
| `EVA_Training` | `production_started` | 仅步兵 cameo；与 Building 同源，按产线/类型条件分流 |
| `EVA_OnHold` | `production_held` | 右键转 OnHold |
| `EVA_Canceled` | `production_canceled` | 右键放弃；Shift 全部 |
| `EVA_UnableToComply` | `production_refused` | 产线忙/完工无建造者 |
| `EVA_SelectTarget` | `superweapon_targeting_requested` | 仅需手动选目标的超武 |
| `EVA_NewConstructionOptions` | `build_options_unlocked` | 新 cameo；可能多条 |
| `EVA_ConstructionComplete` | `building_ready_to_place` | 建筑完工待放置，不是放置 |
| `EVA_UnitReady` | `unit_delivered` | 真正出厂/雷达 6 接受；当前 `unit_ready` 偏早 |
| `EVA_CannotDeployHere` | `placement_rejected` / `deploy_rejected` | 放不下/展不开 |
| `EVA_NewRallyPointEstablished` | `rally_point_set` | 建造厂/资源目的地不播；项目当前可主动静音 |
| `EVA_PrimaryBuildingSelected` | `primary_factory_selected` | 仅设置路径 |

### 3.2 经济

| EVA key | 源事件 | 说明 |
| --- | --- | --- |
| `EVA_InsufficientFunds` | `funds_low` | 资金 <100 且有产线，按 `SpeakDelay` 重报；不是 `production_out_of_funds` |
| `EVA_LowPower` | `low_power` | 需有建造厂、原生一次性/计时；当前事件缺 CY 门控 |
| `EVA_SilosNeeded` | — | 零售无此 key；Ares only，不注册 |

### 3.3 维修、出售、晋升

| EVA key | 源事件 | 说明 |
| --- | --- | --- |
| `EVA_Repairing` | `building_repair_started` | 建筑维修开关，或维修厂开始付费服务；两个源共用 key |
| `EVA_UnitRepaired` | `unit_repaired` / radar 8 | 维修厂/医院完成；雷达 8 只回完成方 |
| `EVA_StructureSold` | `building_sold` | 出售完成；`UndeploysInto` 不播 |
| `EVA_UnitSold` | — | 零售玩家不可卖单位，只有 Ares；不注册 |
| `EVA_UnitPromoted` | `unit_promoted` | 老兵/精英各一次 |

### 3.4 超级武器

Ready（本机，`superweapon_ready`）：

| Type | EVA key |
| --- | --- |
| 0 | `EVA_NuclearMissileReady` |
| 1 | `EVA_IronCurtainReady` |
| 2 | `EVA_LightningStormReady` |
| 3 | `EVA_ChronosphereReady` |
| 4 | 无台词（源事件仍可能发） |
| 5/6 | `EVA_ReinforcementsReady` |
| 7 | `EVA_PsychicDominatorReady` |
| 8 | `EVA_SpyPlaneReady` |
| 9 | `EVA_GeneticMutatorReady` |
| 10 | `EVA_ForceShieldReady` |
| 11 | `EVA_PsychicRevealReady`（音效，不是语音） |

Activated（全玩家，`superweapon_launched` / `lightning_storm_started`）：

| Type | EVA key | 说明 |
| --- | --- | --- |
| 0 | `EVA_NuclearMissileLaunched` | |
| 1 | `EVA_IronCurtainActivated` | |
| 2 | `EVA_LightningStormCreated` | 发射时一次，风暴开始再播一次 |
| 3 | 无 | 超时空源点阶段 |
| 4 | `EVA_ChronosphereActivated` | 目标阶段 |
| 5/6/8 | 无 | 伞兵/侦察机发射 |
| 7 | `EVA_PsychicDominatorActivated` | retail Dummy，实际无声 |
| 9 | `EVA_GeneticMutatorActivated` | |
| 10/11 | 无 | 力场/心灵探测只有 StartSound |

Detected（`superweapon_detected`，按 `[SuperWeaponTypes]` 列表序号，不是雷达 12）：

| 列表序号 | EVA key |
| --- | --- |
| 0 | `EVA_NuclearSiloDetected` |
| 1 | `EVA_IronCurtainDetected` |
| 2 | `EVA_WeatherDeviceReady` |
| 3 | `EVA_ChronosphereDetected` |
| 7 | `EVA_PsychicDominatorDetected` |
| 9 | `EVA_GeneticMutatorDetected` |
| 4/5/6/8 | 无 |

### 3.5 战斗、损失、占领、渗透

| EVA key | 源事件 | 说明 |
| --- | --- | --- |
| `EVA_OurBaseIsUnderAttack` | `building_under_attack` | 本地建筑遭袭 |
| `EVA_OreMinerUnderAttack` | `harvester_under_attack` | 本地矿车遭袭/超时空 |
| `EVA_OurAllyIsUnderAttack` | radar 16 | 盟友建筑遭袭 |
| `EVA_UnitLost` | `unit_lost` | 本地非 Spawned 单位死亡 |
| `EVA_UnitRepaired` | radar 8 | 见 3.3 |
| `EVA_UnitPromoted` | `unit_promoted` | 见 3.3 |
| `EVA_StructureGarrisoned` | `structure_garrisoned` | 首次进人 |
| `EVA_StructureAbandoned` | radar 15 | 驻军放弃 |
| `EVA_StructureSold` | `building_sold` | 见 3.3 |
| `EVA_BuildingOnLine` | `building_online` | 地图初始化会刷，需基线过滤 |
| `EVA_BuildingOffLine` | `building_offline` | 同上 |
| `EVA_RobotTanksOffline` | `robot_tanks_state` | 失去中心 |
| `EVA_RobotTanksBackOnline` | `robot_tanks_state` | 获得中心 |
| `EVA_BuildingCaptured` | `building_captured` | 普通建筑；旧/新主是本地，雷达 10 接受 |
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

### 3.6 桥梁、信标、胜负、外交

| EVA key | 源事件 | 说明 |
| --- | --- | --- |
| `EVA_BridgeRepaired` | radar 14 | 只发给完成者 |
| `EVA_BeaconPlaced` | `beacon_placed` | 本地放置；遭遇战可能不播 |
| `EVA_BeaconDetected` | radar 11 | 盟友信标；放置者自己收不到 |
| `EVA_YouHaveLost` | `player_defeated` 本地 / `match_outcome` | 本地败北 |
| `EVA_PlayerDefeated` | `player_defeated` 远端 | 远端败北 |
| `EVA_YouAreVictorious` | `match_outcome` | 非战役胜利 |
| `EVA_MissionAccomplished` | `match_outcome` | 战役胜利 |
| `EVA_MissionFailed` | `match_outcome` | 战役失败 |
| `EVA_BattleControlTerminated` | `match_ended` | 退出表现；与 match_outcome 不同 |
| `EVA_AllianceFormed` | `alliance_changed` | 双方/本地结盟 |
| `EVA_EnemyAllianceFormed` | `alliance_changed` | 本地局外 |
| `EVA_RequestingAlliance` | `alliance_changed` | 本地发起 |
| `EVA_AllianceRequested` | `alliance_changed` | 本地被请求 |
| `EVA_AllianceBroken` | `alliance_changed` | 解盟 |

## 4. 只能触发器播放或不可接入

以下 key 在 `gamemd` 中没有 `PlayEVA` 字面量，或 retail 无玩家路径：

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
| 计时/目标/通讯/援军/地图扩展 key | TAction 21 / 雷达电影，不是引擎事实 |

如果必须覆盖这些，只能新增 `mission_script_eva`（data 带 `dialog_index`、`eva_key`），并明确它不是事实；不建议把它混入 `building_captured` 等语义事件。

### 4.1 战役/触发器专属 key

以下 key 没有引擎 `PlayEVA` 字面量，通常只由地图 TAction 21 选择 DialogList 索引播放：

| 类别 | EVA key |
| --- | --- |
| 计时器 | `EVA_TimerStarted`、`EVA_TimerStopped`、`EVA_20MinutesRemaining`、`EVA_10MinutesRemaining`、`EVA_4MinutesRemaining`、`EVA_3MinutesRemaining`、`EVA_2MinutesRemaining`、`EVA_1MinuteRemaining` |
| 任务目标 | `EVA_PrimaryObjectiveAchieved`、`EVA_SecondaryObjectiveAchieved`、`EVA_TertiaryObjectiveAchieved`、`EVA_ObjectiveComplete`、`EVA_NewMissionObjective`、`EVA_NewObjectiveReceived` |
| 通讯/援军 | `EVA_IncomingTransmission`、`EVA_ReinforcementsHaveArrived` |
| 地图 | `EVA_NewTerrainDiscovered` |
| 战役探测 | `EVA_EnemyFleetDetected`、`EVA_EnemyAirArmadaDetected`、`EVA_ArmorBattallianDetected`、`EVA_EnemyInfantryBattalionDetected` |
| 战役状态 | `EVA_EstablishBattlefieldControl`、`EVA_BattlefieldControlOnline`、`EVA_BattleControlOnline`、`EVA_BattleControlTerminated` |
| 升级/其他 | `EVA_UpgradeInProgress`、`EVA_UpgradeComplete`、`EVA_OreMinerOffLine` |

这些 key 若接入，只能作为 `mission_script_eva` 的 perception，不能反推任务目标、援军或地图扩展已经发生。

## 5. 事件与 perception 数据模型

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
- `played` 默认 `unknown`；没有语音 hook，不能声称实际播放；
- 一个源事件可以有多条 EVA，按 `when`/`role` 分流；
- 一个 EVA 可以有多个源事件，但事件名必须不同；
- 触发器来源单独标记，不参与事实推断；
- `match_id` 进入 `dedupe.key`；
- 数值字段统一使用地图格，不使用引擎坐标。

## 6. 现有事件的偏差

| 现有事件 | 对应 EVA | 偏差 |
| --- | --- | --- |
| `unit_ready` | `EVA_UnitReady` | 工厂完成点，早于出厂/雷达 6；应新增 `unit_delivered` 或标注近似 |
| `low_power` | `EVA_LowPower` | 缺“有建造厂”门控；状态转变 vs 原生一次性/计时 |
| `production_out_of_funds` | 无 | 工厂 OnHold，不是 `EVA_InsufficientFunds` |
| `building_under_attack` | `EVA_OurBaseIsUnderAttack` | hook 在雷达去重前，可能多报 |
| `harvester_under_attack` | `EVA_OreMinerUnderAttack` | 覆盖不全 |
| `unit_lost` | `EVA_UnitLost` | 在雷达去重前，可能多报 |
| `radar_event` 9/10 | 渗透/占领 | 缺 effect/role/type；只能回 `Infiltrate`/`ChangeOwner` |
| `radar_event` 12 | `EVA_*Detected` | 语义不同；12 是 RevealToAll 雷达 ping |
| `match_ended` | 胜负 EVA | 退出场景才发，太晚；应补 `match_outcome` |

## 7. 实现顺序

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

### P1

- `placement_rejected`
- `repairing`
- `unit_repaired`
- `structure_garrisoned`
- `beacon_placed`
- `rally_point_set`
- `primary_factory_selected`
- `build_options_unlocked`
- `alliance_changed`
- `superweapon_targeting_requested`

### P2

- `building_online/offline`
- `robot_tanks_state`
- `lightning_storm_started`
- `mission_script_eva`

## 8. 候选安装点（待逐点校验）

| 源 | 候选入口 | 说明 |
| --- | --- | --- |
| `building_captured` | `BuildingClass::ChangeOwner` 0x4483FB 附近 | announce 已过门；需读新/旧主、类型、格子 |
| `building_infiltrated` | `BuildingClass::Infiltrate` 0x4571E0 入口及效果分支 | 需拿 owner/infiltrator/effect/role |
| `unit_delivered` | `Place_Production` 0x4FB63F 附近 | 原生 EVA 门控点 |
| `superweapon_detected` | `BuildingClass::OnConstructionComplete` 0x4468AD 附近 | 按 `[SuperWeaponTypes]` 列表序号 |
| `structure_garrisoned` | `AddGarrisonOccupant` 0x5229AE 附近 | 首次进人 |
| `beacon_placed` | `PlaceBeacon` 0x430BA0 | slot==-1 为本地放置 |
| `funds_low` | `HouseClass::Update` 0x4F8B9B 附近 | 也可状态轮询 |
| `building_sold` | `Mission_Selling` 0x449CE0 附近 | 出售阶段 2 |
| `unit_promoted` | `TechnoClass::AI_Update` 0x6FA0C6/0x6FA134 | 老兵/精英 |
| `match_outcome` | 每帧采样 `Flag_To_Win/Lose` | 推荐 latch，不新增 hook |
| `alliance_changed` | 盟位差分；`MakeAlly/MakeEnemy` 兜底 | 推荐差分 |

地址来自调查副本；与项目记录的受检二进制 SHA 不完全一致。实现前必须按安装器流程验证原字节和寄存器约定。

## 9. 未决项

1. 触发器 EVA 是否纳入：全部 136 段还是只接 80 个引擎可达 key；
2. `EVA_UnitReady` 是否保留现有 `unit_ready` 并新增 `unit_delivered`，还是改现有语义；
3. `low_power` 是否补“有建造厂”门控，还是保留现有状态事件并单独标 EVA 近似；
4. `EVA_UnitPromoted` 轮询只能看可见单位，是否接受；
5. `building_online/offline` 开局噪声是否值得接；
6. `EVA_BeaconPlaced/Detected` 在遭遇战可能不可用，是否需要按 GameMode 隐藏；
7. `EVA_YouHaveLost` 同时可能来自 `player_defeated` 与 `match_outcome`，消费方需要去重；
8. `perception.played` 永远 `unknown`，是否足够，还是另做语音 hook（本草案不做）。

## 10. 参考

- [当前事件语义](events.md)
- [事件 Hook 边界](event-hooks.md)
- [信标](beacons.md)
- `src/ra2yr_agent/actions/default/events.py`
- `vendor/ra2yrcpp/src/hooks_yr.cpp`
- retail `evamd.ini`、`rulesmd.ini`
- vera20k: [eva_producers.rs](https://github.com/YuriPlanet/vera20k/blob/main/src/app/match_runtime/eva_producers.rs)、[sound_dispatch.rs](https://github.com/YuriPlanet/vera20k/blob/main/src/app/match_runtime/sound_dispatch.rs)、[house_eva.rs](https://github.com/YuriPlanet/vera20k/blob/main/src/sim/house_eva.rs)、[sidebar_eva.rs](https://github.com/YuriPlanet/vera20k/blob/main/src/app/input/sidebar_eva.rs)、[house_diplomacy.rs](https://github.com/YuriPlanet/vera20k/blob/main/src/sim/house_diplomacy.rs)
- [Ares EVA Events](http://ares-developers.github.io/Ares-docs/new/superweapons/evaevents.html)
- [ModEnc NeedsEngineer](https://modenc.renegadeprojects.com/NeedsEngineer)
