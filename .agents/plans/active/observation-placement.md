# 观测查询、建筑放置与对局流程修复
> 所属分支：`fix/observation-placement`。

## 概述
两席位对局暴露：对象可见性用“已探索”位判断，导致己方建筑在未探索区查不到；`place_building` 内置自动选址、失败无可诊断信息；开赛事件流依赖玩家先调用工具。按[职责边界](../../../docs/engine/README.md#职责边界)处理，文档与测试隔离已在 `9a06d08`、`bfe3e42` 完成。引擎侧已核实：建筑放置只增加当前视野计数、不写永久探索位，现场现象是引擎语义，问题在用错字段。

## 计划步骤
1. A 可见性（引擎侧）：`parse_MapData` 复用 `parse_Cell`，全量与增量统一为 `shrouded = !(CopyFlags & 0x8)`；填充 proto 已有但未用的 `Cell.visibility`（绘制可见性）与 `Cell.shroud_state`（ShroudCounter）；清理 `valid_cell_objects` 静态残留，并按 `get_valid_cells()` 数量重建 `cells`。
2. A 可见性（Python 侧）：`_visible_cell` 改用 `visibility` 判断对象是否收录；`shrouded` 保持“已探索”语义且单调；`get_map_cells` 返回 `visible`/`shroud_state`。
3. A 投影修复：新增 `type_id`；`weapon` 从建筑 schema 摘除；建筑 `type_name_zh` 从 schema 摘除（单位保留现状）；明确 `list_buildable` 的 `buildable`/`returned`；`unit_lost` 补位置；过滤 `health.current <= 0` 的对象。
4. A 工具文本：`place_building` 补“整块 footprint 由引擎判定”，`produce` 补“建筑 `count` 必须为 1”。
5. B 放置（最小封装）：EnginePort 暴露只读 `place_query(type, cells)`；`place_building(type, x, y)` 坐标必填，删除 `base_cell`/`candidate_cells` 与自动选址分支，不新增 preview 工具或方法。诊断留在引擎侧：`PlaceQuery` 加加法字段 `verdicts`（`coordinates` 仍只含合法格），分别调用 `0x4A8EB0`、`0x4A9070`、`0x464AC0`；不提供 footprint（`GetFoundationWidth/Height` 会让游戏线程卡死）；`invalid destination cell` 改为说明该格在地图可玩区域之外。
6. B vendor：同步 `SOURCES.json` 的 `local_changes`，重建 `scripts/build_engine.py` 并核对 `check_build_current.py`。
7. C 流程与权限：文档与主持提示词补开赛流程（读局→按用户要求分配→同步开局信息→用户授权后起局）与“异常只上报”，权限只用提示词约束；MCP 侧 `connect_seat` 幂等启动事件流并尽力补 `house_id`/`country`（游戏未启动时返回空、不阻断连接），`start_match` 校验各席位就绪，删除 `_start_events` 死分支并修正事件文档；`get_current_match` 返回已准备实例 `spawn.ini` 的配置声明，含 `PlayerCount`、`Side`、`Color`、`Credits`、`GameSpeed`、`TechLevel`、`ShortGame`、`FogOfWar` 与起始路点；EnginePort 的 `start_position`/`start_cell`/`color`/`team` 保持 `null` 与 `unavailable_fields`（`team` 在 `spawn.ini` 无对应字段，起始格需要路点换算）。

## 检查点
- [x] 文档：职责边界、非原生事件口径、观测字段与自动选址说明、Action 重启说明
- [x] 测试：宿主学习工作区与进程级日志状态隔离
- [x] A：`visibility` 字段就绪；己方建筑可查且同格可见；单位进入未探索格后下一批快照转为可见（正常玩法放不进未探索区，建筑那条以单测为准）
- [x] A：投影与字段修复完成（`type_id`、`weapon`、`type_name_zh`、`list_buildable`、`unit_lost`、`health<=0`）
- [x] B：坐标必填、`place_query` 只读、失败返回逐格原因、无 preview 接口
- [ ] C：开赛前各席位事件流就绪；身份与 `spawn.ini` 配置声明可查；流程与权限文档合入

## 预计改动范围
| 位置 | 内容 |
| --- | --- |
| `vendor/ra2yrcpp`：`state_parser.cpp`、`ra2yr.proto`、`hooks_yr.cpp`、`commands_yr.cpp`、`commands_yr.proto`、`abi.*` | 可见性字段、探索位统一、静态残留、逐格判定，按 `SOURCES.json` 登记 |
| `src/ra2yr_agent/engine/observations.py`、`state.py`、`object_pool.py`、`production.py` | 收录过滤、字段投影、移除选址策略 |
| `src/ra2yr_agent/engine_port/api.py`、`engine/ra2yrcpp/commands.py`、`actions/build.py`、`actions/observe.py`、`prompts/tools/*.json` | `place_query`、坐标必填、查询字段、工具文本 |
| `src/ra2yr_agent/mcp/server.py`、`harness-plugins/dsh/dsh-ra2yr-agent/src/role.ts`、`src/client/*` | 事件流就绪、身份回执、`spawn.ini` 配置声明、主持约束 |
| `tests/`、`docs/engine/`、`docs/actions/`、`docs/plugin/` | 回归测试与说明 |

## 验收
1. 建筑放在未探索区后：`query_buildings(owner="self")` 立即查到，同格 `get_map_cells` 仍报 `shrouded=true`、`visible=true`。正常玩法进不去未探索格，实机以“己方建筑可查 + 同格可见”为准，放置逻辑由单测覆盖。
2. 单位走入未探索格后 1 帧内该格转为可见、对象被收录；离开视野后对象转为 `visible=false` 历史行。
3. 逐字段查询（含 `fields=["*"]`）不再出现 `game operation failed`；`type_id` 可用；建筑请求 `weapon` 由 schema 明确拒绝。
4. `health.current<=0` 的对象不出现在查询结果里。
5. 放置：坐标必填；失败返回逐格原因（`proximity`、`proximity_extra`、`can_place`）；`place_query` 与 `place_building` 结论一致。
6. 只 `connect_seat` 的席位在 `start_match` 前已订阅事件流，未就绪时起局被拒绝；回执含 `house_id`/`country` 或明确的“尚未开局”；`get_current_match` 含 `spawn.ini` 配置声明。
7. `python3 -m unittest discover -s tests -v`、`CI_DIFF_BASE=main ./scripts/check-ci.sh` 通过；vendor 改动后重建引擎并通过 `check_build_current.py`。

## 其他
- 内置 Action 只做对 EnginePort 的最小转发，不加入客户端过滤、聚合或兜底逻辑；便利能力由外置 Action 承担，内置项后续可整体禁用。
- 判定口径：返回结果不明确时，先分清“游戏有但没接”（补接线）与“本来就不该有该接口”（删除或不改），再动 EnginePort。
- 暂不接 `is_human_player`、`start_credits`、`type_array_index`；需要时按原生数据接线。
- 已核实的引擎事实：`IsShrouded` 是“未永久揭开”（含邻居放宽）；建筑只走 `RevealArea2`（加视野计数、置 NoFog），永久揭开只由 `RevealArea1` 的 `Unshroud` 写入；`IsFogged` 恒 false、`Flags::Explored` 为死位，不能用于判断可见性。
- 风险：多人下 shroud 是否逐家维护未证实；`Shroudedness` 作为绘制状态需一次实机确认；`CanPlaceHere` 内部规则不公开，地形/占用只能近似归因。
