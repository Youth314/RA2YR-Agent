# UI 动作验证记录

本文件只记录已在游戏内确认过实际效果的能力，以及确认时的入口与限制。能力本身的手册依据与事件归并见[能力清单](capabilities.md)和[UI 调用形态](call-forms.md)。

## 已确认

| CAP / ACT | 操作 | 调用 | 确认依据 | 限制 |
| --- | --- | --- | --- | --- |
| CAP-SELECT-01 / ACT-SELECT-01a | 选择己方单位 | `ui_select(id)` | GI 出现正常选中效果 | — |
| CAP-SELECT-01 / ACT-SELECT-01b | 选择敌方单位 | `ui_select(id)` | 敌方 IFV 出现正常选中/查看效果 | — |
| CAP-SELECT-03 / ACT-SELECT-03a | 增选、删选结果 | `ui_select(*ids)` | 两个 GI 增选、删回一个的视觉效果正确 | 直接设置选中集，不模拟 Shift 点击手势 |
| CAP-SELECT-09 / ACT-SELECT-09a | 右键取消选择/命令 | `ui_right_click()` | 选中集与当前模式被清除 | — |
| CAP-MOVE-01 / ACT-MOVE-01a | 移动到地面 | `ui_click_cell(x, y)` | 超时空军团兵实际移动到目标/最近可走格 | 建筑占地等不可走格可能不移动 |
| CAP-FORCEMOVE-01 / ACT-FORCEMOVE-01a | 强制移动 | `ui_click_cell(x, y, modifiers=2)`、`ui_click_object(id, cell, modifiers=2)` | GI 对建筑格停在最近可走格；超时空军团兵对 CY 对象正常移动 | 对象目标可能停在建筑外围 |
| CAP-ATTACK-01 / ACT-ATTACK-01a | 攻击敌方单位 | `ui_select(id)`、`ui_click_object(target, cell)` | 我方 GGI 与敌方 GGI 实际交战，敌方生命从 100 降到 5 | — |
| CAP-ATTACK-02 / ACT-ATTACK-02b | 强制攻击友方对象 | `ui_click_object(id, cell, modifiers=1)` | GI 对己方 CY 实际开火；捕获 `force_fire=true`、`force_move=false` | 需要可写 `pKey` 等捕获约束不涉及本接口 |
| CAP-ATTACKMOVE-01 / ACT-ATTACKMOVE-01a | 攻击移动 | `ui_click_cell(x, y, modifiers=5)` | Prism Tank 以攻击移动姿态到达狗旁 `(100,106)` | 目标是己方单位时只验证姿态与移动 |
| CAP-GUARD-04 / ACT-GUARD-04a | 原地守卫 | `ui_command(name="GuardObject")` | IFV 进入原地守卫状态 | — |
| CAP-STOP-01 / ACT-STOP-01a | 停止 | `ui_command(name="StopObject")` | 用户确认 IFV 停止行为正常 | 位置采样受移动/到达影响，未作为独立判定 |
| CAP-SCATTER-01 / ACT-SCATTER-01a | 散开 | `ui_command(name="ScatterObject")` | GI 连续 5 次执行，间隔 1 秒，全部正常 | — |
| CAP-DEPLOY-01 / ACT-DEPLOY-01a | 部署/收起 | `ui_command(name="DeployObject")` | IFV 有部署反应；GI 展开、再次执行收起 | — |
| CAP-PROD-02 / ACT-PROD-02a | 点击侧栏 cameo 开始生产 | `ui_sidebar_cameo(tab, item_type, item_index)` | 点击 `7:0` 后 Power Plant 进入生产，进度 `5/54` | 图标可能短暂消失后重绘；只实现左键开始生产 |
| CAP-PLACE-01 / ACT-PLACE-01a | 放置已生产建筑 | `ui_place_building(type, cell)` | Power Plant `(93,134)`、非对称 3×3 的 Ore Refinery `(89,133)` 均精确落点；生产线清空 | 同一循环内完成 Begin→偏移清零→LeftUp |
| CAP-SUPER-02 / ACT-SUPER-02a | 超武对地发射 | `ui_superweapon(index, cell)` | LightningStorm、AmericanParaDrop 实际消耗并进入冷却 | index 是 SuperWeaponType 枚举，不是列表下标 |
| CAP-SUPER-02 / ACT-SUPER-02b | 超武对对象发射 | `ui_superweapon(index, cell, target_id)` | ForceShield 对己方 CY 实际消耗并进入 `on_hold` | cell-only 不会消耗 ForceShield |
| CAP-GUARD-01 / ACT-GUARD-01a | 守卫区域（Ctrl+Alt） | `UiSequence[set_modifiers(ctrl,alt), click(cell)]` / `game.commands.guard(cell)` | 普通移动 `last_action=1`；Ctrl+Alt 点击 `last_action=26`，到达后 mission 为 `AREA_GUARD(11)`；但合成键下光标仍不显示盾牌 | 未通过：Action/mission 与光标视觉不一致，待查；不要据此标 guard 通过 |
| CAP-SPY-02 / ACT-SPY-02b | 强制伪装成己方步兵 | `ui_select(spy)` + `ui_click_object(own_infantry, modifiers=1)` | Spy 对己方警犬伪装成功；捕获 `force_fire=true` | 目标是步兵；目标类型需允许伪装 |
| CAP-RALLY-01 / ACT-RALLY-01a | 设置集结点 | `ui_select(barracks)` + `ui_click_cell(ground)` | 集结点与移动到该格的 GI 重合；引擎把 Move 执行层转为集结点 | 不需要传 action |
| CAP-REPAIR-01 / ACT-REPAIR-01a | 维修建筑 | `ToggleRepair` + `ui_click_object` | 受损兵营 437→500，实际回血；高层路由内部用 Action 0xA | — |
| CAP-SELL-01 / ACT-SELL-01a | 出售建筑 | `ToggleSell` + `ui_click_object` | 电厂消失，资金 +400；内部用 Action 0xC | — |
| CAP-PROD-03 / ACT-PROD-03a | 暂停生产 | `ui_sidebar_cameo(..., right_click=True)` | 当前 Power Plant 进入 `paused=true` | — |
| CAP-PROD-04 / ACT-PROD-04a | 恢复生产 | `ui_sidebar_cameo(...)` | 当前项恢复 `paused=false` | — |
| CAP-PROD-05 / ACT-PROD-05a | 取消当前生产 | 右键当前 cameo 两次 | 生产线清空 | — |
| CAP-PROD-06 / ACT-PROD-06a | 移除排队项 | `ui_sidebar_cameo(..., right_click=True)` | GI queue count 2→1→0；随后左键恢复当前项 | 右键同 cameo 会同时暂停当前项 |
| CAP-PROD-07 / ACT-PROD-07a | 取消就绪建筑 | 右键就绪 cameo | 就绪项清空并退款 | — |
| CAP-PROD-08 / ACT-PROD-08a | 取消全部排队 | `ui_sidebar_cameo(..., right_click=True, shift=True)` | 当前与队列清空 | 排队项移除（PROD-06）未单独验证 |

## 未确认或存在限制

- 框选、Shift 增删选手势、编队持久化未实现；`UiSelect` 只覆盖选中集结果。
- 守卫区域：Action 26/mission AREA_GUARD 可观测，但合成 Ctrl+Alt 时光标仍非盾牌，视觉语义未解释，暂不通过。
- 放置位置可能受当前光标 cell 影响，尚未做原子化光标覆盖。
- 侧栏 cameo 的按压/重绘路径仍可能与真实鼠标点击有差异；右键暂停/恢复/取消已通过。
- 维修/变卖已通过 `0x4AB9B0` 的 Action 0xA/0xC 触发，并由 `UiClick` 自动路由。
- Ctrl+Alt 守卫已通过 `DecideAction → LeftMouseButtonUp`；不要硬编码 action。
- 间谍 Ctrl 强制伪装已通过（对己方警犬）。
- 超武只确认 LightningStorm、AmericanParaDrop、ForceShield；ChronoSphere 两段式和其他超武未确认。
- 多选批量、联机同步、所有建筑/防御/海军的放置未系统验证。
