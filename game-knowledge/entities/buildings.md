# YR 建筑名称对照

> 范围：标准遭遇战中双方可建造的建筑，以及可占领的中立科技建筑。排除战役专属、平民建筑、地形装饰、灯光与占位对象。

> `type_name` 是查询建筑时使用的投影层英文名；少数对象由引擎投影规范化，规则文件名称与规范名的对应关系见下方“名称映射”。规范化实现见 [`engine/state.py`](../../src/ra2yr_agent/engine/state.py#L152-L162)。

> `type_id` 尚未按目标运行规则逐项核实，因此暂标为 `待核`，不可把该占位值用于 Action 调用。查询可使用准确的 `type_name`；生产/放置优先使用 `list_buildable` 返回的 `type_id`。建造列表字段定义见 [`buildable.py`](../../src/ra2yr_agent/engine/buildable.py#L30-L43)。共有建筑使用阵营前缀，侧别独有建筑按自身名称列出。
>
> 适用语境为 YR 标准遭遇战建筑候选及可占领的中立科技建筑；具体规则/客户端版本尚未标记。`type_name` 来自当前项目维护的观测名称表；投影层规范化规则见 [来源实现](../../src/ra2yr_agent/engine/state.py#L152-L162)。

## 盟军

| `type_id` | `type_name`（English / Action 查询名） | 中文名 | 别名 |
|---|---|---|---|
| `待核` | `Allied Construction Yard` | 盟军建造厂 | `[]` |
| `待核` | `Allied Power Plant` | 电厂 | `[]` |
| `待核` | `Allied Ore Refinery` | 盟军矿厂 | `[]` |
| `待核` | `Allied Ore Processor` | 黄金矿精炼器 | `[]` |
| `待核` | `Allied Barracks` | 盟军兵营 | `[]` |
| `待核` | `Allied War Factory` | 盟军战车工厂 | `[]` |
| `待核` | `Allied Airforce Command Headquarters` | 空军指挥部 | `[]` |
| `待核` | `Allied American Airforce Command Headquarters` | 空军指挥部（美国） | `[]` |
| `待核` | `Allied Service Depot` | 盟军维修厂 | `[]` |
| `待核` | `Allied Battle Lab` | 盟军作战实验室 | `[]` |
| `待核` | `Allied Shipyard` | 盟军船坞 | `[]` |
| `待核` | `Allied Spy Satellite Uplink` | 间谍卫星 | `[]` |
| `待核` | `Allied Gap Generator` | 裂缝产生器 | `[]` |
| `待核` | `Allied Grand Cannon` | 巨炮 | `[]` |
| `待核` | `Allied Prism Tower` | 光棱塔 | `[]` |
| `待核` | `Allied Patriot Missile System` | 爱国者导弹 | `[]` |
| `待核` | `Allied Pillbox` | 机枪碉堡 | `[]` |
| `待核` | `Allied Wall` | 盟军围墙 | `[]` |
| `待核` | `Allied Chronosphere` | 超时空传送仪 | `[]` |
| `待核` | `Allied Weather Control Device` | 天气控制器 | `[]` |
| `待核` | `Allied Robot Control Center` | 机器人控制中心 | `[]` |

## 苏军

| `type_id` | `type_name`（English / Action 查询名） | 中文名 | 别名 |
|---|---|---|---|
| `待核` | `Soviet Construction Yard` | 苏军建造厂 | `[]` |
| `待核` | `Soviet Tesla Reactor` | 磁能反应堆 | `[]` |
| `待核` | `Soviet Nuclear Reactor` | 核反应堆 | `[]` |
| `待核` | `Soviet Ore Refinery` | 苏军矿厂 | `[]` |
| `待核` | `Soviet Industrial Plant` | 工业工厂 | `[]` |
| `待核` | `Soviet Barracks` | 苏军兵营 | `[]` |
| `待核` | `Soviet War Factory` | 苏军战车工厂 | `[]` |
| `待核` | `Soviet Radar Tower` | 雷达塔 | `[]` |
| `待核` | `Soviet Service Depot` | 苏军维修厂 | `[]` |
| `待核` | `Soviet Battle Lab` | 苏军作战实验室 | `[]` |
| `待核` | `Soviet Shipyard` | 苏军船坞 | `[]` |
| `待核` | `Soviet Tesla Coil` | 磁暴线圈 | `[]` |
| `待核` | `Soviet Sentry Gun` | 哨戒炮 | `[]` |
| `待核` | `Soviet Flak Cannon` | 防空炮 | `[]` |
| `待核` | `Soviet Battle Bunker` | 战斗碉堡 | `[]` |
| `待核` | `Soviet Wall` | 苏军围墙 | `[]` |
| `待核` | `Soviet Iron Curtain Device` | 铁幕装置 | `[]` |
| `待核` | `Soviet Nuclear Missile Silo` | 核弹发射井 | `[]` |

## 尤里

| `type_id` | `type_name`（English / Action 查询名） | 中文名 | 别名 |
|---|---|---|---|
| `待核` | `Yuri Construction Yard` | 尤里建造厂 | `[]` |
| `待核` | `Yuri Bio-Reactor` | 生化反应堆 | `[]` |
| `待核` | `Yuri Ore Refinery` | 尤里矿厂 | `[]` |
| `待核` | `Yuri Barracks` | 尤里兵营 | `[]` |
| `待核` | `Yuri War Factory` | 尤里战车工厂 | `[]` |
| `待核` | `Yuri Submarine Pen` | 尤里船坞 | `[]` |
| `待核` | `Yuri Battle Lab` | 尤里作战实验室 | `[]` |
| `待核` | `Yuri Psychic Sensor` | 心灵感应器 | `[]` |
| `待核` | `Yuri Cloning Vats` | 复制中心 | `[]` |
| `待核` | `Yuri Gattling Cannon` | 盖特机炮 | `[]` |
| `待核` | `Yuri Psychic Tower` | 心灵控制塔 | `[]` |
| `待核` | `Yuri Grinder` | 部队回收厂 | `[]` |
| `待核` | `Yuri Tank Bunker` | 坦克碉堡 | `[]` |
| `待核` | `Yuri Citadel Wall` | 城墙 | `[]` |
| `待核` | `Yuri Genetic Mutator Device` | 基因突变器 | `[]` |
| `待核` | `Yuri Psychic Dominator` | 心灵控制器 | `[]` |

## 中立科技建筑（可占领）

| `type_id` | `type_name`（English / Action 查询名） | 中文名 | 别名 |
|---|---|---|---|
| `待核` | `Tech Machine Shop` | 机械商店 | `[]` |
| `待核` | `Tech Outpost` | 前哨站 | `[]` |
| `待核` | `Tech Hospital` | 医院 | `[]` |
| `待核` | `Tech Airport` | 科技机场 | `[]` |
| `待核` | `Tech Oil Derrick` | 油井 | `[]` |
| `待核` | `Tech Secret Lab` | 秘密实验室 | `[]` |
| `待核` | `Tech Civilian Power Plant` | 民用发电厂 | `[]` |
| `待核` | `Bridge repair hut` | 桥梁维修小屋 | `[]` |

## 名称映射

观测投影会将部分规则英文名称规范为以下显示名；Action 查询按右列使用。

| 规则名称 | 观测显示名 |
|---|---|
| `Allied Prism Cannon` | `Allied Prism Tower` |
| `Allied Pill Box` | `Allied Pillbox` |
| `Allied Patriot Missile` | `Allied Patriot Missile System` |
| `Allied Chrono Sphere` | `Allied Chronosphere` |
| `Allied Weather Controller` | `Allied Weather Control Device` |
| `Allied SpySat Uplink` | `Allied Spy Satellite Uplink` |
| `Yuri Puppet Master` | `Yuri Psychic Dominator` |
| `Yuri Bio Reactor` | `Yuri Bio-Reactor` |

## 适用限制

本表是对象名称和类型字段对照，不代替国家归属、科技前置或当前对局可建造性判断；同一建筑在不同国家/模式下的可造性由引擎规则决定。
