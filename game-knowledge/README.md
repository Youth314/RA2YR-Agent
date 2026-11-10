# Yuri’s Revenge 游戏知识

本目录收录供 Agent 查阅的游戏事实和经对局验证的可复用结论：阵营、国家、单位、建筑、武器、规则机制、术语、模式，以及对战复盘形成的观察。未验证的临时笔记、聊天记录和检索实现不纳入。

## 阅读入口

- [词条字段规范](schema.md)：统一游戏类型 ID、Action 类型名、中文名、别名和版本/来源字段。
- [实体知识入口](entities/README.md)：单位、建筑及其他游戏对象的名录和组织方式。
- [规则知识入口](rules/README.md)：机制与名词事实的分类。
- [阵营与国家](entities/factions.md)：侧别、国家变体和国家特色。
- [核心机制](rules/mechanics.md)：采矿、电力、科技、战斗、视野与特殊能力。
- [单位与建筑分类](entities/unit-building-categories.md)：按游戏对象类别查阅。
- [游戏概览与版本](rules/overview.md)：YR、客户端补丁、Mod 和地图情景的边界。
- [模式与胜负条件](rules/modes-and-victory.md)：快速游戏和地图/任务目标边界。
- [常用术语](rules/glossary.md)：规则字段、护甲/弹头、阵营和对象名词。
- [来源与证据](reference/sources.md)：资料来源、可信度和待核问题。
- [单位名录](entities/units.md)、[建筑名录](entities/buildings.md)：规范对象类型名录；建筑 `type_id` 尚待目标规则版本核实。
- [本地规则目录工具](tools/README.md)：从用户选择的本机规则文件提取 `type_id` / `type_name`，不复制游戏规则文件。

## 维护约定

- 名录中的 `type_id` 和 `type_name` 是调用字段，不从显示名称推测；查询与生产/放置的参数用途见[字段规范](schema.md)。
- 每条规则事实标注适用的游戏/规则版本和可追溯来源；不确定的数据标记为待核。
- 对局结论标注对局、版本、证据和适用条件；未复现的猜测不写入。
- 单位/建筑名称只在名录中维护一份；其他知识页通过链接引用，避免重复表格。
- 精简记录 Agent 理解对象、区分规则或直接调用 Action 所需的信息，省略无助于这些目的的背景。
