# 实验性逐 House 接管命令

本页描述一个默认关闭的实验性 RA2YRCpp 协议命令。它不是常规 Python API 或 MCP 工具；启用并调用会修改运行中的对局。

## 注册条件

构建产物包含 `ra2yrproto.commands.ExperimentalHouseControl`。只有游戏进程环境中存在 `RA2YRCPP_EXPERIMENTAL_HOUSE_CONTROL=1` 时才注册；正常启动的游戏不暴露该命令。

生产命令 `ra2yrproto.commands.ProductionControl` 与可建造查询 `ra2yrproto.commands.ListBuildable` 则始终注册，供 [EnginePort](README.md) 的生产与放置命令使用；前者只控制本机玩家的产线，后者查询本机可建造类型。

## 动作与限制

命令支持四个动作：`INSPECT` 只读；`ACQUIRE` 记录原值并关闭目标 House 的原生 AI 决策标志；`RELEASE_UNIT` 让一个单位脱离所属队伍并标记为不可招募；`RESTORE` 恢复仍可恢复的原值。

`ACQUIRE` 的目标 House 必须未战败、不是多玩家被动方、既非人类控制也非玩家控制，并且不能是全局当前玩家；AI 等级还须落在合理范围内。`ACQUIRE` 会拒绝在该 House 已持有租约时重复获取，以免覆盖原始快照。`RELEASE_UNIT` 与 `RESTORE` 必须提供匹配的非零租约 ID；命令处理器会用租约保存的 House 地址和 `UniqueID` 再核验身份。请求也应带回 `INSPECT`/`ACQUIRE` 返回的 `house_unique_id`，非零时引擎会在查找阶段校验它。

`ACQUIRE` 只关闭 `Production`、`AutocreateAllowed`、`AITriggersActive`、`AutoBaseBuilding`、`IQLevel` 与 `IQLevel2`，不修改 `IsHumanPlayer`、`IsInPlayerControl` 或全局 `HouseClass::CurrentPlayer`。这些标志不等同于“停用全部原生 AI”：已存在的队伍、脚本游标、单位任务与自主行为仍可能运行。返回结果同时给出引擎全局玩家指针，用于确认接管没有切换当前玩家。

`INSPECT` 最多列出 64 个目标 House 的单位。`RELEASE_UNIT` 仅接受存在、存活且在地图上的目标单位；该单位必须属于目标 House，并处于该 House 自己的有效队伍中。队伍至少有两名成员，成员链中目标单位须恰好出现一次；可用 `expected_team_unique_id` 防止队伍身份变化后误操作。脱离操作本身不可逆，返回的 `requires_restart` 为真表示队伍关系无法恢复；`RESTORE` 只能恢复策略字段和仍可确认身份的单位招募标志，不会重建队伍关系，完整回退需要重开一局。
