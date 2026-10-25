# Action 目录

> 本文件由 `scripts/gen_action_docs.py` 从 `src/ra2yr_agent/actions/` 生成，请勿手工编辑。
> 当前共 38 个 Action：25 个工具、13 个事件处理器。

## 工具

出现在 `tools/list`，可经 `tools/call` 调用。

| 名称 | 说明 | 参数 |
| --- | --- | --- |
| `refresh_state` | Probe game frame; refresh shared observations once per frame/roster, or force a refresh. | `force`（boolean, 默认 False） |
| `get_game_info` | Read game stage/frame and public player roster, countries and defeat status. Unknown start positions are null. | 无 |
| `get_player_state` | Read only the current player's identity, money and power, or player=null outside a game. | 无 |
| `query_units` | Check current frame and query pooled observations by ID, English type name, owner and visibility. Invisible records are last-seen, possibly destroyed; never hidden real-time data. Omitting fields returns a short default row; fields=['*'] returns every field, and naming fields also adds id/visible/observed_frame. | `id`（integer | null）<br>`type_name`（string | null）<br>`owner`（oneOf）<br>`visible`（boolean | null, 默认 True）<br>`fields`（array | null） |
| `query_buildings` | Check current frame and query pooled observations by ID, English type name, owner and visibility. Invisible records are last-seen, possibly destroyed; never hidden real-time data. Omitting fields returns a short default row; fields=['*'] returns every field, and naming fields also adds id/visible/observed_frame. | `id`（integer | null）<br>`type_name`（string | null）<br>`owner`（oneOf）<br>`visible`（boolean | null, 默认 True）<br>`fields`（array | null） |
| `get_map_cells` | Read one map rectangle as the local player sees it: a 1x1 request is a single cell. Defaults to land_type and shrouded; name other fields explicitly. Shrouded cells are unexplored, so they carry only their coordinate and the shrouded flag, never guessed terrain. passability is the engine's raw value, not a verdict about whether a unit can enter. | `x`（integer, 必填）<br>`y`（integer, 必填）<br>`width`（integer, 默认 1）<br>`height`（integer, 默认 1）<br>`fields`（array | null） |
| `get_production_state` | Report the current player's six production lines in sidebar order. A line only has a factory while it is in use, so has_factory says whether the line is active right now; idle lines still appear with current=null. current is what the line is building, queue holds the items behind it, progress counts up to total, and ready_to_place marks a finished building that waits for place_building. | 无 |
| `list_buildable` | Ask the engine which types the current player can build right now. Verdicts come from the game's own CanBuild check, not from prerequisites alone; include_unavailable also reports unlocked-but-blocked types. line is the production line: different lines build in parallel, the same line queues one at a time. | `include_unavailable`（boolean, 默认 False）<br>`kind`（oneOf）<br>`line`（oneOf） |
| `produce` | Queue production of one type for the current player and return once the engine accepted the order, not when the item finishes. Units queue behind whatever the line already builds; buildings are produced one at a time and must be placed before the line starts another. Use get_production_state to follow progress and list_buildable to discover the accepted types. | `type`（string, 必填）<br>`count`（integer, 默认 1） |
| `place_building` | Place a completed building on a legal cell. Without x and y the server searches outward from the centre of the player's base and lets the engine pick the first legal cell; with x and y it places at that cell index if the engine allows it. Only buildings waiting in get_production_state can be placed. | `type`（string, 必填）<br>`x`（integer | null）<br>`y`（integer | null） |
| `control_production` | Change one production line of the current player. suspend and resume pause and unpause the line, cancel_current abandons the item being built, remove_queued drops count items of the given type from the queue. Returns the updated line. | `action`（enum, 必填）<br>`line`（enum, 必填）<br>`type`（string | null）<br>`count`（integer, 默认 1） |
| `order_units_to_cell` | Issue move, attack_move orders to currently observed, locally owned units using IDs from query_units. x/y are map cell indices, not engine coordinates. action=attack_ground attacks the cell itself when there is no object to target. | `unit_ids`（array）<br>`group`（string）<br>`action`（enum, 必填）<br>`x`（integer, 必填）<br>`y`（integer, 必填） |
| `order_units_to_target` | Issue attack, capture, repair, enter orders to currently observed, locally owned units using IDs from query_units. target_id identifies a currently observed unit or building. capture and repair both use the engineer enter/capture mission; the game decides whether the target is repaired or captured. enter covers boarding a transport and garrisoning a building: it dispatches the action the game computes for that target, so the target type decides the effect. action=guard protects a friendly target, matching the protect cursor in the game. | `unit_ids`（array）<br>`group`（string）<br>`action`（enum, 必填）<br>`target_id`（integer, 必填） |
| `order_units` | Issue stop, deploy, unload, guard, scatter orders to currently observed, locally owned units using IDs from query_units. No target or destination is required. deploy uses the unit's native deployment action; unload leaves a transport; guard issues the same area-guard mission as the in-game guard command, so miners resume harvesting; scatter spreads the formation. | `unit_ids`（array）<br>`group`（string）<br>`action`（enum, 必填） |
| `sell_buildings` | Sell currently observed, locally owned buildings using IDs from query_buildings. The game decides whether each sale happens; the building disappears and credits arrive later. | `building_ids`（array, 必填） |
| `redeploy_building` | Repack one deployed building and send it to a map cell, matching a click on open ground with that building selected. Only buildings that unpack into a unit work this way. The game queues the repack, so the new unit appears over the following frames; observe before ordering it around. Requires the game's MCV-repack option, which this runtime enables. | `building_id`（integer, 必填）<br>`x`（integer, 必填）<br>`y`（integer, 必填） |
| `set_building_repair` | Set the repair state of currently observed, locally owned buildings using IDs from query_buildings. Repair drains credits and heals over time. | `building_ids`（array, 必填）<br>`on`（boolean, 必填） |
| `set_primary_factory` | Make one currently observed, locally owned building the primary factory of its production line, using an ID from query_buildings. The engine derives the line from the building type and rejects buildings that cannot lead one. | `building_id`（integer, 必填） |
| `set_rally_point` | Move where one currently observed, locally owned factory sends newly produced units, using an ID from query_buildings and a map cell. The engine keeps no readable rally state, so confirm it by watching where the next unit goes. | `building_id`（integer, 必填）<br>`x`（integer, 必填）<br>`y`（integer, 必填） |
| `unload_building` | Order one currently observed, locally owned building to release its garrison, using an ID from query_buildings. Emptying a transport is order_units with action unload instead. | `building_id`（integer, 必填） |
| `launch_superweapon` | Fire one superweapon or support power of the current player at a map cell: nuclear or lightning strikes, Iron Curtain, and also the support powers such as paradrop, spy plane and force shield, which the engine classifies the same way. The type index comes from get_game_info's player superweapons; the target is a cell, never a unit or building. Whether it can fire is decided by the engine. A dispatched receipt is not effect confirmation. For types 3 and 4 use launch_chronosphere with both source and target cells instead. | `superweapon`（integer, 必填）<br>`x`（integer, 必填）<br>`y`（integer, 必填） |
| `launch_chronosphere` | Dispatch the Chronosphere source and destination phases in one command. All four coordinates are map cell indices. Only local single-player matches are supported. Both cells and native stage dependencies are validated before selecting the source. The receipt confirms stage dispatch, not teleport success; verify units' positions afterward. A failure can leave a partial or unknown submission: never retry it automatically. | `source_x`（integer, 必填）<br>`source_y`（integer, 必填）<br>`target_x`（integer, 必填）<br>`target_y`（integer, 必填） |
| `set_group` | Name a set of currently observed, locally owned units so the order tools can take group instead of repeating unit_ids. Groups exist only in this session: a restart or a new match leaves stale IDs behind, which the order tools then skip and report. Replaces any group of the same name. | `name`（string, 必填）<br>`unit_ids`（array, 必填） |
| `query_groups` | List the session's groups with each member's current validity. A member becomes invalid when the unit is destroyed, leaves the map or is no longer observed; rebuild the group with set_group. | 无 |
| `clear_group` | Forget a session group. Its units keep whatever orders they already have; clearing an unknown name is reported rather than treated as an error. | `name`（string, 必填） |

## 事件处理器

不进入 `tools/list`，也经 `tools/call` 调用时会返回 unknown tool。

| 名称 | 说明 | 订阅的事件 |
| --- | --- | --- |
| `building_ready` | Notify the model when one of its buildings is ready to place. | `building_ready_to_place` |
| `unit_lost` | Notify the model when a unit is lost. | `unit_lost` |
| `player_defeated` | Notify the model when a player is defeated; urgent for the local player. | `player_defeated` |
| `match_lifecycle` | Notify the model when a match loads, starts or ends; urgent on ending. | `match_loading`<br>`match_started`<br>`match_ended` |
| `match_scores` | Notify the model with the score screen totals once the game builds it. It appears after the match ends; a skipped or aborted exit has none. | `match_scores` |
| `unit_ready` | Notify the model when a unit finishes production in its factory. | `unit_ready` |
| `low_power` | Notify the model when local power runs short or recovers. | `low_power`<br>`power_restored` |
| `production_out_of_funds` | Notify the model when a production line stops for lack of funds or resumes. | `production_out_of_funds`<br>`production_funds_restored` |
| `building_under_attack` | Notify the model when one of its buildings is attacked. | `building_under_attack` |
| `harvester_under_attack` | Notify the model when one of its harvesters is attacked. | `harvester_under_attack` |
| `building_destroyed` | Notify the model when one of its buildings is destroyed. | `building_destroyed` |
| `superweapon_ready` | Notify the model when one of its superweapons or skills is ready. | `superweapon_ready` |
| `superweapon_launched` | Notify the model when any player fires a superweapon; the target is not known yet. | `superweapon_launched` |
