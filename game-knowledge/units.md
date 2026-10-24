# RA2/YR 常规战斗单位名称

> 范围：列出标准遭遇战中的战斗单位生产候选（共 73 项），包括窃取科技解锁项及尤里军犬的外阵营兵营路线；排除剧情/战役专属、平民、野生动物、占位、辅助对象、弹药、特效和缺失类型定义。

> 第一列是 ra2yrcpp `ObjectTypeClass.name` 的值，也就是具体 Rules 类型 ID；`TypeClassParser` 将运行时类型名写入该字段，见 [`TypeClassParser`](../vendor/ra2yrcpp/src/ra2/state_parser.cpp#L152-L162)。它不是每行都不同的 `AbstractType` 枚举；对应类别为步兵 `ABSTRACT_TYPE_INFANTRYTYPE`、车辆/海军 `ABSTRACT_TYPE_UNITTYPE`、飞行器 `ABSTRACT_TYPE_AIRCRAFTTYPE`，见 [`ObjectTypeClass`](../vendor/ra2yrcpp/src/protocol/ra2yrproto/ra2yrproto/ra2yr.proto#L213-L223) 和 [`AbstractType`](../vendor/ra2yrcpp/src/protocol/ra2yrproto/ra2yrproto/ra2yr.proto#L48-L90)。英文名取本机规则 `[ID] Name=`；中文译名已确认。

| ra2yrcpp proto 名（`ObjectTypeClass.name`） | English | 中文 |
|---|---|---|
| `E1` | GI | 美国大兵 |
| `E2` | Conscript | 动员兵 |
| `SHK` | Shock Trooper | 磁爆步兵 |
| `ENGINEER` | Engineer | 工程师 |
| `JUMPJET` | Rocketeer | 火箭飞行兵 |
| `GHOST` | SEAL | 海豹部队 |
| `YURI` | Yuri Clone | 尤里复制人 |
| `IVAN` | Crazy Ivan | 疯狂伊文 |
| `DESO` | Desolater | 辐射工兵 |
| `DOG` | Attack Dog | 警犬 |
| `CLEG` | Chrono Legionnaire | 超时空军团兵 |
| `SPY` | Spy | 间谍 |
| `CCOMAND` | Chrono Commando | 超时空突击队 |
| `PTROOP` | Psi-Corp Trooper | 心灵突击队 |
| `CIVAN` | Chrono Ivan | 超时空伊文 |
| `YURIPR` | Yuri Prime | 尤里X |
| `SNIPE` | Sniper | 狙击手 |
| `TANY` | Tanya | 谭雅 |
| `FLAKT` | Flak Trooper | 防空步兵 |
| `TERROR` | Terrorist | 恐怖分子 |
| `SENGINEER` | Soviet Engineer | 苏联工程师 |
| `ADOG` | Allied Attack Dog | 盟军军犬 |
| `YENGINEER` | Yuri Engineer | 尤里工程师 |
| `GGI` | Guardian GI | 重装大兵 |
| `INIT` | Yuri Initiate | 尤里新兵 |
| `BORIS` | Boris | 鲍里斯 |
| `BRUTE` | Yuri Brute | 狂兽人 |
| `VIRUS` | Yuri Virus | 病毒狙击手 |
| `YDOG` | Attack Dog (Yuri version) | 尤里军犬 |
| `YADOG` | Allied Attack Dog (Yuri version) | 尤里警犬 |
| `AMCV` | Allied Construction Vehicle | 盟军机动基地车 |
| `HARV` | War Miner | 武装采矿车 |
| `APOC` | Apocalypse | 天启坦克 |
| `HTNK` | Rhino Heavy Tank | 犀牛坦克 |
| `SAPC` | Armored Transport | 装甲运兵船 |
| `MTNK` | Grizzly Battle Tank | 灰熊坦克 |
| `CARRIER` | Aircraft Carrier | 航空母舰 |
| `V3` | V3 Launcher | V3火箭发射车 |
| `ZEP` | Kirov Airship | 基洛夫空艇 |
| `DRON` | Terror Drone | 恐怖机器人 |
| `HTK` | Flak Track | 防空履带车 |
| `DEST` | Destroyer | 驱逐舰 |
| `SUB` | Typhoon Attack Sub | 台风级攻击潜艇 |
| `AEGIS` | Aegis Cruiser | 神盾巡洋舰 |
| `LCRF` | Landing Craft | 两栖运输艇 |
| `DRED` | Dreadnought | 无畏级战舰 |
| `SHAD` | BlackHawk Transport | 夜鹰直升机 |
| `SQD` | Giant Squid | 巨型乌贼 |
| `DLPH` | Dolphin | 海豚 |
| `SMCV` | Soviet Construction Vehicle | 苏联机动基地车 |
| `TNKD` | Tank Destroyer | 坦克杀手 |
| `TTNK` | Tesla Tank | 磁能坦克 |
| `LTNK` | Lasher Light Tank | 狂风轻坦克 |
| `CMIN` | Chrono Miner | 超时空采矿车 |
| `SREF` | Prism Tank | 光棱坦克 |
| `HYD` | Sea Scorpion | 海蝎（防空船） |
| `MGTK` | Mirage Tank | 幻影坦克 |
| `FV` | IFV | 多功能步兵战车 |
| `DTRUCK` | Demolitions Truck | 自爆卡车 |
| `YHVR` | Hover Transport Yuri | 装甲运兵船 |
| `PCV` | Yuri Construction Vehicle | 尤里机动基地车 |
| `SMIN` | Slave Miner | 奴隶矿车 |
| `YTNK` | Gattling Tank | 盖特机炮坦克 |
| `BFRT` | Battle Fortress | 战斗要塞 |
| `TELE` | Magnetron | 磁电坦克 |
| `CAOS` | Chaos Drone | 神经突击车 |
| `BSUB` | Yuri Boomer | 雷鸣潜艇 |
| `SCHP` | Soviet Siege Chopper | 武装直升机 |
| `MIND` | Master Mind | 精神控制车 |
| `DISK` | Floating Disk | 镭射幽浮 |
| `ROBO` | Robot Tank | 遥控坦克 |
| `ORCA` | Intruder | 入侵者战机 |
| `BEAG` | Black Eagle | 黑鹰战机 |
