# RA2/YR 建筑名称对照

> 范围：标准遭遇战中双方可建造的建筑，以及可占领的中立科技建筑。排除战役专属、平民建筑、地形装饰、灯光与占位对象。

> 查表键是**投影层规范化后的显示名**，即 `EnginePort` 实际返回的英文名。原版描述中存在拼写怪癖（如 `Allied Pill Box`、`Allied Prism Cannon`），这些已在下方"已规范化的名称"一节列明对应关系。

> 命名规则：建造厂、矿厂、兵营、战车工厂、作战实验室、船坞、维修厂这类**双方共有的建筑加阵营前缀**；本阵营独有的建筑（磁能反应堆、光棱塔、心灵控制塔等）直接使用自身名称。

## 盟军

| 英文名（API 原样） | 中文 |
|---|---|
| `Allied Construction Yard` | 盟军建造厂 |
| `Allied Power Plant` | 电厂 |
| `Allied Ore Refinery` | 盟军矿厂 |
| `Allied Ore Processor` | 矿石精炼器 |
| `Allied Barracks` | 盟军兵营 |
| `Allied War Factory` | 盟军战车工厂 |
| `Allied Airforce Command Headquarters` | 空军指挥部 |
| `Allied American Airforce Command Headquarters` | 空军指挥部（美国） |
| `Allied Service Depot` | 盟军维修厂 |
| `Allied Battle Lab` | 盟军作战实验室 |
| `Allied Shipyard` | 盟军船坞 |
| `Allied Spy Satellite Uplink` | 间谍卫星 |
| `Allied Gap Generator` | 裂缝产生器 |
| `Allied Grand Cannon` | 巨炮 |
| `Allied Prism Tower` | 光棱塔 |
| `Allied Patriot Missile System` | 爱国者导弹 |
| `Allied Pillbox` | 机枪碉堡 ? |
| `Allied Wall` | 围墙 ? |
| `Allied Chronosphere` | 超时空传送仪 |
| `Allied Weather Control Device` | 天气控制器 |
| `Allied Robot Control Center` | 机器人控制中心 |

## 苏军

| 英文名（API 原样） | 中文 |
|---|---|
| `Soviet Construction Yard` | 苏军建造厂 |
| `Soviet Tesla Reactor` | 磁能反应堆 |
| `Soviet Nuclear Reactor` | 核反应堆 |
| `Soviet Ore Refinery` | 苏军矿厂 |
| `Soviet Industrial Plant` | 工业工厂 |
| `Soviet Barracks` | 苏军兵营 |
| `Soviet War Factory` | 苏军战车工厂 |
| `Soviet Radar Tower` | 雷达塔 |
| `Soviet Service Depot` | 苏军维修厂 |
| `Soviet Battle Lab` | 苏军作战实验室 |
| `Soviet Shipyard` | 苏军船坞 |
| `Soviet Tesla Coil` | 磁暴线圈 |
| `Soviet Sentry Gun` | 哨戒炮 |
| `Soviet Flak Cannon` | 防空炮 |
| `Soviet Battle Bunker` | 战斗碉堡 |
| `Soviet Wall` | 围墙 ? |
| `Soviet Iron Curtain Device` | 铁幕装置 |
| `Soviet Nuclear Missile Silo` | 核弹发射井 |

## 尤里

| 英文名（API 原样） | 中文 |
|---|---|
| `Yuri Construction Yard` | 尤里建造厂 |
| `Yuri Bio-Reactor` | 生化反应堆 |
| `Yuri Ore Refinery` | 尤里矿厂 |
| `Yuri Barracks` | 尤里兵营 |
| `Yuri War Factory` | 尤里战车工厂 |
| `Yuri Submarine Pen` | 尤里船坞 |
| `Yuri Battle Lab` | 尤里作战实验室 |
| `Yuri Psychic Sensor` | 心灵感应器 |
| `Yuri Cloning Vats` | 复制中心 |
| `Yuri Gattling Cannon` | 盖特机炮 |
| `Yuri Psychic Tower` | 心灵控制塔 |
| `Yuri Grinder` | 部队回收厂 ? |
| `Yuri Tank Bunker` | 坦克碉堡 |
| `Yuri Citadel Wall` | 城墙 |
| `Yuri Genetic Mutator Device` | 基因突变器 |
| `Yuri Psychic Dominator` | 心灵控制器 |

## 中立科技建筑（可占领）

| 英文名（API 原样） | 中文 |
|---|---|
| `Tech Machine Shop` | 机械商店 ? |
| `Tech Outpost` | 前哨站 |
| `Tech Hospital` | 医院 |
| `Tech Airport` | 机场 |
| `Tech Oil Derrick` | 油井 |
| `Tech Secret Lab` | 秘密实验室 |
| `Tech Civilian Power Plant` | 民用发电厂 |
| `Bridge repair hut` | 桥梁维修小屋 |

## 通用

| 英文名（API 原样） | 中文 |
|---|---|
| `Sandbags` | 沙袋 |

## 已规范化的名称

投影层把下列原版描述改成了更通顺的显示名；查表键使用右列。

| 原版描述 | 投影层显示名 |
|---|---|
| `Allied Prism Cannon` | `Allied Prism Tower` |
| `Allied Pill Box` | `Allied Pillbox` |
| `Allied Patriot Missile` | `Allied Patriot Missile System` |
| `Allied Chrono Sphere` | `Allied Chronosphere` |
| `Allied Weather Controller` | `Allied Weather Control Device` |
| `Allied SpySat Uplink` | `Allied Spy Satellite Uplink` |
| `Yuri Puppet Master` | `Yuri Psychic Dominator` |
| `Yuri Bio Reactor` | `Yuri Bio-Reactor` |

## 待确认

标 `?` 的条目仍需核对：

- `Allied Pillbox`：机枪碉堡，还是直接叫"碉堡"。
- `Allied Wall` / `Soviet Wall`：是否也按前缀规则写作"盟军围墙 / 苏军围墙"。
- `Yuri Grinder`："部队回收厂"还是"回收站"。
- `Tech Machine Shop`："机械商店"还是"机械厂"。

## 待补

- 中文名定稿后生成 `src/ra2yr_agent/engine/building_names.py`，与 [`unit_names.py`](../src/ra2yr_agent/engine/unit_names.py) 同构。
- 本表不区分国家归属与科技等级，同一建筑在不同国家下的可造性由引擎 `CanBuild` 判断。
