# UI 动作能力清单

本文件按“能力（CAP）→ 动作（ACT）”两级记录玩家在游戏界面上的操作能力，供 UI 动作层的接口设计、验证向量与旧路径迁移对照使用。清单描述游戏本身的能力与事件对应，不代表 UI 动作层已经实现。调用形态归并见[UI 调用形态](call-forms.md)。

证据标记：**实测** 为在游戏内确认过行为，不表示已捕获事件或协议；**手册** 为官方手册原文；**待验证** 为尚未确认。事件列是按现有引擎路径的预期，未经逐项捕获验证的在状态列标为待验证。手册页码指 Steam 版英文手册（RA2 与 Yuri's Revenge）。

## 手册勘误

| 事项 | 结论 | 依据 |
| --- | --- | --- |
| 下单按键 | 左键选择并下达命令，右键取消/撤销；右键拖动移动视角 | 实测；RA2 p.20/p.23 |
| 攻击移动 | Ctrl+Shift + 左键移动到区域 | 实测；YR p.3 |
| 守卫系列 | Ctrl+Alt 同时按 + 左键点击区域/单位/建筑 | 实测；YR p.5 |
| 维修/出售 | 先按 K/L 进入模式，再点击目标 | 实测；YR p.6 |
| 类型选择 | T 按当前选中集判断：未覆盖屏内同类型时扩选屏内，已覆盖时扩选全图；无选中时无反应；不是连按或双击 | 实测；YR p.4 |
| 全选 | P 选中屏内可攻击单位；屏内没有可攻击单位时（无论是否选中），单击直接全选全图；连按两次总是全图 | 实测；YR p.6 |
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
| CAP-SELECT-04 | 类型选择 | ACT-SELECT-04a | 按 T（选中未覆盖屏内同类型） | 屏内同类型 | YR p.4 | 无 | 实测 | |
| CAP-SELECT-04 | 类型选择 | ACT-SELECT-04b | 按 T（选中已覆盖屏内同类型） | 全图同类型 | YR p.4 | 无 | 实测 | 不是连按或双击 |
| CAP-SELECT-04 | 类型选择 | ACT-SELECT-04c | 按 T（无选中时） | — | YR p.4 | 无 | 实测 | 无反应 |
| CAP-SELECT-05 | 编队 | ACT-SELECT-05a | Ctrl+1–9 | — | YR p.3 | 无 | 手册 | 覆盖旧编队 |
| CAP-SELECT-05 | 编队 | ACT-SELECT-05b | 1–9 | — | YR p.3 | 无 | 手册 | |
| CAP-SELECT-05 | 编队 | ACT-SELECT-05c | 双击 1–9 | — | YR p.3 | 无 | 手册 | 视角居中 |
| CAP-SELECT-06 | 全选可攻击单位 | ACT-SELECT-06a | P（单击，屏内有可攻击单位） | 屏内可攻击单位 | YR p.6 | 无 | 实测 | 工程师、MCV、运输船不被选中；筛选规则待确认 |
| CAP-SELECT-06 | 全选可攻击单位 | ACT-SELECT-06b | P（连按两次） | 全图可攻击单位 | YR p.6 | 无 | 实测 | |
| CAP-SELECT-06 | 全选可攻击单位 | ACT-SELECT-06c | P（单击，屏内无可攻击单位） | 全图可攻击单位 | YR p.6 | 无 | 实测 | 与选中集无关；屏内只有工程师等非可攻击单位时同样触发 |
| CAP-SELECT-07 | 轮换选择 | ACT-SELECT-07a | Y | 选中集中的精英/老兵/新兵 | YR p.6 | 无 | 实测 | 精英→老兵→新兵循环 |
| CAP-SELECT-07 | 轮换选择 | ACT-SELECT-07b | U | 选中集中的血量分档 | RA2 手册键盘表 | 无 | 实测 | 低→高；按绿/黄/红分档 |
| CAP-SELECT-07 | 轮换选择 | ACT-SELECT-07c | Y/U（无选中时） | 屏内同类单位 | YR p.6 | 无 | 实测 | Y 与 U 同一逻辑 |
| CAP-SELECT-08 | 单位导航 | ACT-SELECT-08a | M | 上一个单位 | YR p.6 | 无 | 待验证 | 按坐标选择，逻辑待确认 |
| CAP-SELECT-08 | 单位导航 | ACT-SELECT-08b | N | 下一个单位 | YR p.6 | 无 | 待验证 | 同上 |
| CAP-SELECT-09 | 取消选择/命令 | ACT-SELECT-09a | 右键点击 | — | RA2 p.23 | 无 | 实测 | 同时取消当前命令与选择 |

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

## F3 进入与占领

| CAP | 能力 | ACT | 动作 | 目标 | 手册 | 事件 | 状态 | 备注 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| CAP-ENTER-01 | 进入维修厂 | ACT-ENTER-01a | 选中车辆后左键点击 | 己方维修厂 | RA2 p.28 | MEGAMISSION | 手册 | 光标变 enter |
| CAP-ENTER-02 | 矿车回矿厂 | ACT-ENTER-02a | 选中矿车后左键点击 | 己方矿厂 | RA2 p.24 | MEGAMISSION | 手册 | |
| CAP-ENTER-03 | 医院治疗 | ACT-ENTER-03a | 选中伤兵后左键点击 | 己方医院 | RA2 p.26 | — | 实测（YR 不可用） | YR 改为占领后全体己方步兵缓慢回血，无法再进入 |
| CAP-ENTER-04 | 进驻民用建筑 | ACT-ENTER-04a | 选中步兵后左键点击 | 民用建筑 | RA2 p.27 | MEGAMISSION | 手册 | GI/Conscript |
| CAP-ENTER-05 | 撤出驻军 | ACT-ENTER-05a | 点击部署光标 | 己方驻军建筑 | RA2 p.27 | ? | 待验证 | |
| CAP-CAPTURE-01 | 工程师占领 | ACT-CAPTURE-01a | 选中工程师后左键点击 | 敌方/中立建筑 | RA2 p.27 | MEGAMISSION | 手册 | 部分建筑不可占领：多数防御建筑、超级武器、阵营特色建筑（矿石精炼器、工业工厂、复制中心）等 |
| CAP-CAPTURE-02 | 工程师修桥 | ACT-CAPTURE-02a | 选中工程师后左键点击 | 桥头小屋 | RA2 p.27 | ? | 待验证 | |
| CAP-SPY-01 | 间谍渗透 | ACT-SPY-01a | 选中间谍后左键点击 | 敌方建筑 | RA2 p.27 | MEGAMISSION | 手册 | 进入后触发对应效果 |
| CAP-SPY-02 | 间谍伪装 | ACT-SPY-02a | 选中间谍后左键点击 | 任意步兵 | 手册未提 | ? | 实测 | 可伪装成敌方或中立步兵（市民、猴子、奶牛等） |
| CAP-SPY-02 | 间谍伪装 | ACT-SPY-02b | Ctrl+左键点击 | 己方步兵 | 手册未提 | ? | 实测 | 强制伪装成己方单位 |
| CAP-TRANSPORT-01 | 进入运输载具 | ACT-TRANSPORT-01a | 选中单位后左键点击 | 己方运输载具 | 手册 | MEGAMISSION | 手册 | 步兵与装甲单位均可进入运输船 |

## F4 建筑模式

| CAP | 能力 | ACT | 动作 | 目标 | 手册 | 事件 | 状态 | 备注 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| CAP-REPAIR-01 | 维修建筑 | ACT-REPAIR-01a | 按 K 后点击 | 己方建筑 | YR p.6 | REPAIR | 实测 | 不能先选建筑再按 K；点完不退出，右键退出；被占领建筑也可维修 |
| CAP-REPAIR-01 | 维修建筑 | ACT-REPAIR-01b | 点扳手按钮后点击 | 己方建筑 | RA2 p.21 | REPAIR | 手册 | 等价路径 |
| CAP-SELL-01 | 出售建筑 | ACT-SELL-01a | 按 L 后点击 | 己方建筑 | YR p.6 | SELL | 实测 | 不能先选建筑再按 L；点完不退出，右键退出 |
| CAP-SELL-01 | 出售建筑 | ACT-SELL-01b | 点美元按钮后点击 | 己方建筑 | RA2 p.21 | SELL | 手册 | 等价路径 |
| CAP-PLACE-01 | 放置建筑 | ACT-PLACE-01a | 点 READY 头像后点击地面 | 地面格 | RA2 p.25 | PLACE | 手册 | 占地格全绿才能放；手上同时只能有一个建筑 |
| CAP-PLACE-01 | 放置建筑 | ACT-PLACE-01b | 右键取消 | — | 实测 | ? | 实测 | 取消当前放置 |
| CAP-PLACE-01 | 放置建筑 | ACT-PLACE-01c | Q/W/E/R 切页并拿取就绪建筑 | 就绪建筑 | YR p.5 | ? | 实测 | 有就绪建筑时直接进入放置；暂未复现失效，先按始终生效处理 |
| CAP-RALLY-01 | 设置集结点 | ACT-RALLY-01a | 选中建筑后左键点击地面 | 地面格 | RA2 p.25 | ? | 手册 | 可按住 Alt 再左键，避免误选单位；事件类型待确认 |
| CAP-PRIMARY-01 | 设置主工厂 | ACT-PRIMARY-01a | 选中单个非主工厂后再次左键点击 | 己方工厂 | 实测 | ? | 实测 | 多选时不生效；光标显示为 deploy 图标 |

## F5 超级武器

| CAP | 能力 | ACT | 动作 | 目标 | 手册 | 事件 | 状态 | 备注 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| CAP-SUPER-01 | 选择超武 | ACT-SUPER-01a | 点击侧栏超武图标 | 已就绪超武 | 手册 | 无 | 待验证 | 设置当前超武，光标变化 |
| CAP-SUPER-02 | 发射超武 | ACT-SUPER-02a | 选择后左键点击 | 地面格 | 手册 | SPECIAL_PLACE | 手册 | 核弹、铁幕、闪电风暴、心灵控制器、基因突变器、间谍机等 |
| CAP-SUPER-02 | 发射超武 | ACT-SUPER-02b | 选择后左键点击 | 单位/区域 | 手册 | SPECIAL_PLACE | 待验证 | 部分超武以单位或区域为目标 |
| CAP-SUPER-03 | 超时空传送 | ACT-SUPER-03a | 选中单位 → 点超武图标 → 点目标格 | 源单位 + 目标格 | 手册 | SPECIAL_PLACE ×2 | 手册 | 两段式，源与目标分别入队 |
| CAP-SUPER-04 | 取消超武选择 | ACT-SUPER-04a | 右键点击 | — | 待验证 | 无 | 待验证 | |

超武类型与目标（`SuperWeaponType` 枚举值）：

| 类型 | 值 | 目标 |
| --- | --- | --- |
| Nuke | 0 | 地面格 |
| IronCurtain | 1 | 地面格/区域 |
| LightningStorm | 2 | 地面格 |
| ChronoSphere | 3 | 源单位 + 目标格（两段） |
| ChronoWarp | 4 | 源单位 + 目标格（两段） |
| ParaDrop | 5 | 地面格 |
| AmerParaDrop | 6 | 地面格 |
| PsychicDominator | 7 | 地面格 |
| SpyPlane | 8 | 地面格 |
| GeneticMutator | 9 | 地面格 |
| ForceShield | 10 | 地面格；只能对己方建筑使用，非法目标不会放出；是否可对盟友建筑待验证 |
| PsychicReveal | 11 | 地面格；揭示目标周围迷雾 |

## F6 侧栏生产

| CAP | 能力 | ACT | 动作 | 目标 | 手册 | 事件 | 状态 | 备注 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| CAP-PROD-01 | 切换生产页签 | ACT-PROD-01a | Q/W/E/R | 建筑/防御/步兵/车辆页 | YR p.5 | 无 | 手册 | 页签本地切换 |
| CAP-PROD-02 | 生产单位/建筑 | ACT-PROD-02a | 左键点击图标 | 可建造项 | RA2 p.22 | PRODUCE | 手册 | 连点排队 |
| CAP-PROD-03 | 暂停生产 | ACT-PROD-03a | 右键点击当前项头像 | 当前生产项 | RA2 p.24 | SUSPEND | 手册 | |
| CAP-PROD-04 | 恢复生产 | ACT-PROD-04a | 左键点击当前项头像 | 当前生产项 | RA2 p.24 | RESUME | 手册 | |
| CAP-PROD-05 | 取消当前生产 | ACT-PROD-05a | 再次右键点击当前项头像 | 当前生产项 | RA2 p.24 | CANCEL_CURRENT | 手册 | 退款 |
| CAP-PROD-06 | 移除排队项 | ACT-PROD-06a | 右键点击排队项 | 排队项 | 待验证 | REMOVE_QUEUED | 待验证 | 逐个移除 |
| CAP-PROD-07 | 取消就绪建筑 | ACT-PROD-07a | 右键点击就绪建筑图标 | 就绪建筑 | 实测 | CANCEL_CURRENT? | 实测 | 单位和建筑都退款；已消耗的时间不返还 |
| CAP-PROD-08 | 取消全部排队 | ACT-PROD-08a | 暂停后 Shift+右键 | 当前生产队列 | 实测 | ABANDON_ALL（46） | 实测 | 清空排队 |

## F7 视角与小地图

| CAP | 能力 | ACT | 动作 | 目标 | 手册 | 事件 | 状态 | 备注 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| CAP-CAM-01 | 雷达移动命令 | ACT-CAM-01a | 有选中时点击雷达 | 雷达格 | RA2 p.21 | MEGAMISSION | 手册 | 与左键移动同类 |
| CAP-CAM-01 | 雷达镜头移动 | ACT-CAM-01b | 无选中时点击雷达 | 雷达格 | RA2 p.21 | 无 | 手册 | 本地镜头 |
| CAP-CAM-02 | 拖动/边缘滚屏 | ACT-CAM-02a | 右键拖动/屏幕边缘 | — | RA2 p.20 | 无 | 实测 | 右键拖动已确认 |
| CAP-CAM-03 | 跟随/回基地/事件跳转 | ACT-CAM-03a | F / H / Space | — | YR p.5–6 | 无 | 手册 | |
| CAP-CAM-04 | 书签 | ACT-CAM-04a | Ctrl+F1–F4 创建，F1–F4 跳转 | — | YR p.6 | 无 | 手册 | |

## F8 路径点与规划

| CAP | 能力 | ACT | 动作 | 目标 | 手册 | 事件 | 状态 | 备注 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| CAP-WAYPOINT-01 | 设置路径点 | ACT-WAYPOINT-01a | 按住 Z + 点击若干点 + 松开 | 地面格 | RA2 p.32 | PLAN*/MEGAMISSION | 待验证 | 松开 Z 才开始移动 |
| CAP-WAYPOINT-01 | 设置路径点 | ACT-WAYPOINT-01b | Ctrl+Shift+Z + 逐点点击 | 地面格 | 实测 | PLAN*/MEGAMISSION | 实测 | 移动攻击路径；需保持 Z/路径模式到点完 |
| CAP-WAYPOINT-01 | 设置路径点 | ACT-WAYPOINT-01c | Ctrl+Z + 点击目标 | 单位/地面 | 实测 | PLAN*/MEGAMISSION | 实测 | 依次强制攻击；需保持 Z/路径模式到点完 |
| CAP-WAYPOINT-02 | 巡逻 | ACT-WAYPOINT-02a | 点击未占用节点 | 路径节点 | RA2 p.32 | PLAN* | 待验证 | 成环 |
| CAP-WAYPOINT-03 | 删除路径点 | ACT-WAYPOINT-03a | 点按钮 → 点路径点 → DEL | 路径点 | RA2 p.33 | PLAN* | 待验证 | |
| CAP-PLAN-01 | Planning Mode | ACT-PLAN-01a | 待验证 | — | YR p.12 | PLAN* | 待验证 | 用户未理解其操作；与 Way Points 关系待确认 |

路径点数量上限由规则决定，超出时游戏会显示原生提示并拒绝；上限、检查字段和 API 回执见[路径点上限与原生检查](game-python-api.md#路径点上限与原生检查)。

## F9 会话与社交

| CAP | 能力 | ACT | 动作 | 目标 | 手册 | 事件 | 状态 | 备注 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| CAP-ALLY-01 | 结盟 | ACT-ALLY-01a | 点击敌方单位 + A | 敌方单位/House | RA2 p.27 | ALLY? | 待验证 | 两人局不支持结盟，外交界面也无法结盟；3 人以上是否可用待验证 |
| CAP-CHEER-01 | 欢呼 | ACT-CHEER-01a | C | — | YR p.5 | ALLCHEER? | 待验证 | |
| CAP-BEACON-01 | 放置信标 | ACT-BEACON-01a | B → Enter 写字 → Enter | 地面格 | YR p.4 | PLACE_BEACON | 手册 | 命令已存在 |
| CAP-BEACON-02 | 选中信标 | ACT-BEACON-02a | 左键点击信标 | 已放置信标 | 实测 | 无 | 实测 | 编辑/删除前必须先选中 |
| CAP-BEACON-03 | 编辑信标 | ACT-BEACON-03a | 选中信标 → Enter 编辑 → Enter | 已放置信标 | YR p.4 | SET_BEACON_TEXT | 手册 | |
| CAP-BEACON-04 | 删除信标 | ACT-BEACON-04a | 选中信标 → DEL | 已放置信标 | YR p.4 | REMOVE_BEACON | 手册 | |
| CAP-CHAT-01 | 聊天 | ACT-CHAT-01a | Enter/Backspace/\ | — | YR p.4 | MESSAGE | 手册 | |
| CAP-TAUNT-01 | 嘲讽 | ACT-TAUNT-01a | F5–F12 | — | YR p.6 | MESSAGE? | 手册 | |
| CAP-DIPLO-01 | 外交界面 | ACT-DIPLO-01a | Tab | — | YR p.5 | 无 | 手册 | 本地对话框 |

## 覆盖范围

当前收录 F1–F9。事件名对应引擎 `EventClass` 类型。
