# UI 动作能力清单

本文件按“能力（CAP）→ 动作（ACT）”两级记录玩家在游戏界面上的操作能力，供 UI 动作层的接口设计、验证向量与旧路径迁移对照使用。清单描述游戏本身的能力与事件对应，不代表 UI 动作层已经实现。

证据标记：**实测** 为游戏内确认；**手册** 为官方手册原文；**待验证** 为尚未确认。事件列是按现有引擎路径的预期，未经逐项捕获验证的在状态列标为待验证。手册页码指 Steam 版英文手册（RA2 与 Yuri's Revenge）。

## 手册勘误

| 事项 | 结论 | 依据 |
| --- | --- | --- |
| 下单按键 | 左键选择并下达命令，右键取消/撤销；右键拖动移动视角 | 实测；RA2 p.20/p.23 |
| 攻击移动 | Ctrl+Shift + 左键移动到区域 | 实测；YR p.3 |
| 守卫系列 | Ctrl+Alt 同时按 + 左键点击区域/单位/建筑 | 实测；YR p.5 |
| 维修/出售 | 先按 K/L 进入模式，再点击目标 | 实测；YR p.6 |
| 类型选择 | 选中单位后按 T；不支持双击单位全选同类型 | 实测；YR p.4 |
| 全选 | P 选中屏内可攻击单位，连按两次选中全图；当前选中集没有可攻击单位时（无任何选中或选中集不含可攻击单位），按一次 P 直接全选全图 | 实测；YR p.6 |
| 轮换选择 | Y 在精英→老兵→新兵间轮换；U 按血量低→高轮换；无选中时对屏幕内单位轮换 | 实测 |
| U 键 | YR 手册写作 “Page User”，实际为血量筛选；RA2 手册写作 “Cycle through health” | 实测；RA2 手册键盘表 |
| M/N | 按坐标选择，具体逻辑待确认 | 待验证；YR p.6 |
| 电力开关 | 游戏中未发现该功能 | 实测 |
| 结盟 | 有方向，A 对 B 结盟只影响 A 的敌我判断 | 待验证；RA2 p.27 |

## F1 选择与编队

本地状态，不产生事件。

| CAP | 能力 | ACT | 动作 | 目标 | 手册 | 事件 | 状态 | 备注 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| CAP-SELECT-01 | 选择单位 | ACT-SELECT-01a | 左键点击 | 己方单位 | RA2 p.23 | 无 | 实测 | |
| CAP-SELECT-01 | 选择单位 | ACT-SELECT-01b | 左键点击 | 敌方单位/建筑 | RA2 p.23 | 无 | 实测 | 查看目标 |
| CAP-SELECT-02 | 框选 | ACT-SELECT-02a | 左键拖框 | 矩形内单位 | RA2 p.23 | 无 | 手册 | |
| CAP-SELECT-03 | 增删选 | ACT-SELECT-03a | Shift+左键点击 | 单位 | YR p.6 | 无 | 手册 | 已选中则移除 |
| CAP-SELECT-04 | 类型选择 | ACT-SELECT-04a | 选中单位后按 T | 屏内同类型 | YR p.4 | 无 | 实测 | |
| CAP-SELECT-04 | 类型选择 | ACT-SELECT-04b | 再按 T/双击按钮 | 全图同类型 | YR p.4 | 无 | 待验证 | 双击对象无效 |
| CAP-SELECT-05 | 编队 | ACT-SELECT-05a | Ctrl+1–9 | — | YR p.3 | 无 | 手册 | 覆盖旧编队 |
| CAP-SELECT-05 | 编队 | ACT-SELECT-05b | 1–9 | — | YR p.3 | 无 | 手册 | |
| CAP-SELECT-05 | 编队 | ACT-SELECT-05c | 双击 1–9 | — | YR p.3 | 无 | 手册 | 视角居中 |
| CAP-SELECT-06 | 全选可攻击单位 | ACT-SELECT-06a | P（单击） | 屏内可攻击单位 | YR p.6 | 无 | 实测 | 仅当选中集含可攻击单位时；工程师、MCV、运输船不被选中，筛选规则待确认 |
| CAP-SELECT-06 | 全选可攻击单位 | ACT-SELECT-06b | P（连按两次） | 全图可攻击单位 | YR p.6 | 无 | 实测 | |
| CAP-SELECT-06 | 全选可攻击单位 | ACT-SELECT-06c | P（选中集无可攻击单位） | 全图可攻击单位 | YR p.6 | 无 | 实测 | 无任何选中或选中集不含可攻击单位；此时单击即全图 |
| CAP-SELECT-07 | 轮换选择 | ACT-SELECT-07a | Y | 选中集中的精英/老兵/新兵 | YR p.6 | 无 | 实测 | 精英→老兵→新兵循环 |
| CAP-SELECT-07 | 轮换选择 | ACT-SELECT-07b | U | 选中集中的血量分档 | RA2 手册键盘表 | 无 | 实测 | 低→高；按绿/黄/红分档 |
| CAP-SELECT-07 | 轮换选择 | ACT-SELECT-07c | Y（无选中时） | 屏内同类单位 | YR p.6 | 无 | 实测 | U 无选中时的行为待验证 |
| CAP-SELECT-08 | 单位导航 | ACT-SELECT-08a | M | 上一个单位 | YR p.6 | 无 | 待验证 | 按坐标选择，逻辑待确认 |
| CAP-SELECT-08 | 单位导航 | ACT-SELECT-08b | N | 下一个单位 | YR p.6 | 无 | 待验证 | 同上 |
| CAP-SELECT-09 | 取消选择 | ACT-SELECT-09a | 右键点击 | — | RA2 p.23 | 无 | 实测 | |

## F2 移动、攻击与单位动作

| CAP | 能力 | ACT | 动作 | 目标 | 手册 | 事件 | 状态 | 备注 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| CAP-MOVE-01 | 移动 | ACT-MOVE-01a | 左键点击 | 地面 | RA2 p.23 | MEGAMISSION | 实测 | 绿色/红色光标 |
| CAP-ATTACK-01 | 攻击 | ACT-ATTACK-01a | 左键点击 | 敌方或中立单位 | RA2 p.23 | MEGAMISSION | 实测 | 无特殊操作的单位会直接攻击中立目标 |
| CAP-ATTACK-01 | 攻击 | ACT-ATTACK-01b | 左键点击 | 敌方或中立建筑 | RA2 p.23 | MEGAMISSION | 实测 | 如灰熊坦克攻击未进驻的白色建筑 |
| CAP-ATTACK-02 | 强制攻击 | ACT-ATTACK-02a | Ctrl+左键点击 | 地面 | RA2 p.3/p.29 | MEGAMISSION | 实测 | 普通围墙直接点击即可攻击，友方墙需 Ctrl |
| CAP-ATTACK-02 | 强制攻击 | ACT-ATTACK-02b | Ctrl+左键点击 | 友方/中立对象 | RA2 p.3/p.29 | MEGAMISSION | 实测 | 友方墙需 Ctrl |
| CAP-FORCEMOVE-01 | 强制移动 | ACT-FORCEMOVE-01a | Alt+左键点击 | 区域/单位 | YR p.3 | ? | 待验证 | 碾压 |
| CAP-ATTACKMOVE-01 | 攻击移动 | ACT-ATTACKMOVE-01a | Ctrl+Shift+左键点击 | 区域 | YR p.3 | MEGAMISSION | 实测 | |
| CAP-GUARD-01 | 守卫区域 | ACT-GUARD-01a | Ctrl+Alt+左键点击 | 区域 | YR p.5 | MEGAMISSION | 实测 | 到达后守卫 |
| CAP-GUARD-02 | 护送单位 | ACT-GUARD-02a | Ctrl+Alt+左键点击 | 单位 | YR p.5 | MEGAMISSION | 实测 | |
| CAP-GUARD-03 | 守卫建筑 | ACT-GUARD-03a | Ctrl+Alt+左键点击 | 建筑 | YR p.5 | MEGAMISSION | 实测 | |
| CAP-GUARD-04 | 原地守卫 | ACT-GUARD-04a | G | — | YR p.3 | MEGAMISSION | 手册 | |
| CAP-STOP-01 | 停止 | ACT-STOP-01a | S | — | YR p.3 | IDLE | 手册 | |
| CAP-SCATTER-01 | 散开 | ACT-SCATTER-01a | X | — | YR p.3 | SCATTER | 手册 | |
| CAP-DEPLOY-01 | 部署 | ACT-DEPLOY-01a | D | 己方单位 | YR p.3 | DEPLOY | 手册 | |
| CAP-DEPLOY-01 | 部署 | ACT-DEPLOY-01b | 点击部署光标 | 己方单位 | YR p.3 | DEPLOY | 手册 | |
| CAP-DEPLOY-02 | 撤出驻军 | ACT-DEPLOY-02a | 点击部署光标 | 己方驻军建筑 | RA2 p.27 | ? | 待验证 | |

## 覆盖范围

当前收录 F1、F2。事件名对应引擎 `EventClass` 类型。
