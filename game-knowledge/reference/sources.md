# 来源、证据等级与未决项

本知识库当前只支持 Yuri’s Revenge（YR）。

## 来源优先级

1. 目标 YR 客户端实际生效的 `rulesmd.ini`、地图/场景文件和客户端版本，用于核实该环境的规则与对象数据。
2. 随 YR 发行的说明书和科技树，用于确认设计概念、单位描述和操作，不替代精确运行数据。
3. ModEnc/ModEnc² 技术文档，用于解释 YR 规则文件字段和引擎配置；不是官方平衡表，部分内容可能未核实或过时。
4. 社区 Wiki、攻略、论坛和视频可作为线索；重要结论需交叉验证并记录 YR 版本、模式和日期。

## 已参考来源

- [ModEnc² Sides](https://modenc2.markjfox.net/Sides) 与 [Countries](https://modenc2.markjfox.net/Countries)：side/country 分组、规则内部名称和国家差异字段说明。
- [ModEnc² InfantryTypes](https://modenc2.markjfox.net/InfantryTypes)、[VehicleTypes](https://modenc2.markjfox.net/VehicleTypes)、[Weapons](https://modenc2.markjfox.net/Weapons) 和 [Warheads](https://modenc2.markjfox.net/Warheads)：对象、武器与弹头的规则结构说明。
- [ModEnc² ShortGame](https://modenc2.markjfox.net/ShortGame)：说明该多人设置标志的默认值、适用范围和“最后建筑被毁即淘汰”含义。
- [CnCNet YR 客户端发布记录](https://github.com/CnCNet/cncnet-yr-client-package/releases)：YR 在线客户端版本和变更记录。
- [社区托管的 `rulesmd.ini` 样本](https://github.com/hzhangxyz/rulesmd.ini)：参考对象字段结构；样本所对应的精确 YR 发行版/补丁尚未确认，不能替代目标客户端实际规则。

## 当前未完成核验

- 尚未针对一个明确的 YR 客户端/规则版本，对全部单位、建筑、武器、弹头及其前置/数值完成机器化枚举和差分。
- 建筑 `type_id` 需从与目标 Action 运行环境一致的 `list_buildable` / YR rules 数据核实；不可根据命名习惯猜测。
- 国家特色、可生产状态、秘密实验室/地图/战役单位和获胜条件需按 YR 版本及模式核对。
- 精确资源收入、电力阈值、伤害矩阵、视野/隐形、经验门槛和超级武器限制待按目标 YR 版本核验。

使用这些资料时应标明 YR 客户端/规则版本、地图和模式。旧版本、Mod 数据或社区资料不得误称为当前 YR 官方参数。
