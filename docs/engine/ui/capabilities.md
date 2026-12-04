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
| CAP-SELECT-06 | 全选/导航 | ACT-SELECT-06a | P | 全图己方单位 | YR p.6 | 无 | 手册 | |
| CAP-SELECT-06 | 全选/导航 | ACT-SELECT-06b | M/N | 上/下一个单位 | YR p.6 | 无 | 手册 | |
| CAP-SELECT-06 | 全选/导航 | ACT-SELECT-06c | Y | 老兵/精英 | YR p.6 | 无 | 手册 | |
| CAP-SELECT-07 | 取消选择 | ACT-SELECT-07a | 右键点击 | — | RA2 p.23 | 无 | 实测 | |

## F2 移动、攻击与单位动作

| CAP | 能力 | ACT | 动作 | 目标 | 手册 | 事件 | 状态 | 备注 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| CAP-MOVE-01 | 移动 | ACT-MOVE-01a | 左键点击 | 地面 | RA2 p.23 | MEGAMISSION | 实测 | 绿色/红色光标 |
| CAP-ATTACK-01 | 攻击 | ACT-ATTACK-01a | 左键点击 | 敌方单位 | RA2 p.23 | MEGAMISSION | 实测 | |
| CAP-ATTACK-01 | 攻击 | ACT-ATTACK-01b | 左键点击 | 敌方建筑 | RA2 p.23 | MEGAMISSION | 实测 | |
| CAP-ATTACK-02 | 强制攻击 | ACT-ATTACK-02a | Ctrl+左键点击 | 地面 | RA2 p.3/p.29 | MEGAMISSION | 手册 | 桥、墙 |
| CAP-ATTACK-02 | 强制攻击 | ACT-ATTACK-02b | Ctrl+左键点击 | 友方/中立对象 | RA2 p.3/p.29 | MEGAMISSION | 手册 | |
| CAP-FORCEMOVE-01 | 强制移动 | ACT-FORCEMOVE-01a | Alt+左键点击 | 区域/单位 | YR p.3 | 待验证 | 待验证 | 碾压 |
| CAP-ATTACKMOVE-01 | 攻击移动 | ACT-ATTACKMOVE-01a | Ctrl+Shift+左键点击 | 区域 | YR p.3 | MEGAMISSION | 实测 | |
| CAP-GUARD-01 | 守卫区域 | ACT-GUARD-01a | Ctrl+Alt+左键点击 | 区域 | YR p.5 | MEGAMISSION | 实测 | 到达后守卫 |
| CAP-GUARD-02 | 护送单位 | ACT-GUARD-02a | Ctrl+Alt+左键点击 | 单位 | YR p.5 | MEGAMISSION | 实测 | |
| CAP-GUARD-03 | 守卫建筑 | ACT-GUARD-03a | Ctrl+Alt+左键点击 | 建筑 | YR p.5 | MEGAMISSION | 实测 | |
| CAP-GUARD-04 | 原地守卫 | ACT-GUARD-04a | G | — | YR p.3 | MEGAMISSION | 手册 | |
| CAP-STOP-01 | 停止 | ACT-STOP-01a | S | — | YR p.3 | IDLE | 手册 | |
| CAP-SCATTER-01 | 散开 | ACT-SCATTER-01a | X | — | YR p.3 | SCATTER | 手册 | |
| CAP-DEPLOY-01 | 部署 | ACT-DEPLOY-01a | D | 己方单位 | YR p.3 | DEPLOY | 手册 | |
| CAP-DEPLOY-01 | 部署 | ACT-DEPLOY-01b | 点击部署光标 | 己方单位 | YR p.3 | DEPLOY | 手册 | |
| CAP-DEPLOY-02 | 撤出驻军 | ACT-DEPLOY-02a | 点击部署光标 | 己方驻军建筑 | RA2 p.27 | 待验证 | 待验证 | |

## 覆盖范围

当前收录 F1、F2。事件名对应引擎 `EventClass` 类型。
