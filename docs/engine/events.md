# 通用事件推送

## 职责与接入

RA2YRCpp 通过同一监听端口的独立 WebSocket 路径 `/events` 主动推送事件；原命令连接与 HTTP 请求协议不变。此路径只接收服务端推送，不创建命令结果队列，客户端发送应用消息会被关闭，普通 HTTP 请求返回 426。Python 使用独立接收线程，不轮询状态、不与命令 socket 竞争读取；EnginePort 和 MCP 的使用方式见[事件发送](../actions/interfaces.md#事件与通知)。

游戏侧事件进入 EnginePort 的事件流；可信 Python 使用者可通过 `EnginePort.subscribe_events` 接收原始事件。MCP 服务只把登记在 `actions/` 中的事件处理 Action 接入通知路径，是否通知模型由该 Action 决定。当前游戏侧事件包括[工厂产物完成](#工厂产物完成)、[低电力与资金不足](#低电力与资金不足)、[己方遭袭与建筑损失](#己方遭袭与建筑损失)、[技能就绪](#技能就绪)、[技能发射](#技能发射)、[雷达事件](#雷达事件)、[己方单位损失](#己方单位损失)、[玩家失败](#玩家失败)、[对局生命周期](#对局生命周期)和 [P0 EVA 源事件](#p0-eva-源事件)。C++ hook 调用 `InstrumentationService::publish_event(const ra2yrproto::GameEvent&)`；发布者负责正确的帧号、所属玩家过滤、业务去重和可 JSON 表达的有限数据。不得把内部全图情报不加过滤地公开给模型。`publish_event` 返回 `true` 只表示进入本地队列，不表示任何订阅者已经收到。各事件 hook 的二进制位置、签名和安装约束见[实现边界](event-hooks.md)。

```cpp
ra2yrproto::GameEvent event;
event.set_event("example");
event.set_frame(frame);
event.set_interrupt(false);
(*event.mutable_data()->mutable_fields())["line"].set_string_value("structures");
service->publish_event(event);
```

`example` 仅用于说明公共发布接口，不是自动生成的游戏事件。事件只承载拥有的数据，不跨线程保留游戏对象裸指针；消费事件后行动仍须检查最新状态。

## 线协议

协议定义在 [core.proto](../../vendor/ra2yrcpp/src/protocol/ra2yrproto/ra2yrproto/core.proto)。每条 WebSocket 二进制消息直接序列化一个 `EventStreamMessage`，不是命令协议的 `Response` 包装。

| 字段 | 语义 |
| --- | --- |
| `stream_id` | 本次服务实例的身份，不是对局 ID；同一服务内切局仍需业务源管理自己的局次 |
| `sequence` | 发布的事件序号；合法事件即使因队列满被丢弃也占用序号 |
| `hello` | 首包，`protocol_version=1`，其序号为订阅时最新发布序号 |
| `event` | `GameEvent`：名称 `event`、源帧号 `frame`、对象数据 `data`、投递偏好 `interrupt`；EnginePort 原样交给订阅者，MCP 仅由对应 Action 决定通知名称、字段和 `urgent` |
| `gap` | 明确告知丢失条数 `dropped`，序号为对应缺口末端 |

每次连接先发 `hello` 再发后续事件；新订阅者不会收到 hello 序号以前尚在队列中的记录。事件按序发送，不提供历史重放、逐条确认或 exactly-once 保证。首次订阅需要调用方自行建立状态基线，不能把连接成功解释为已收到之前的事实。

事件里的 `frame` 是源帧号；观测工具每次调用是独立快照，跨调用不保证同帧，非紧急事件也可能晚于观测帧送达。需要一致状态时重新查询，不要把不同调用的帧号当成同一时刻。

`data` 使用 protobuf `Struct`，映射为 JSON 对象；数值遵循双精度语义，较大整数身份应编码成字符串。Python 把每条记录转成 `{"event", "frame", "data", "interrupt"}` 事实信封交给 EnginePort 订阅者；原始流身份与游标只用于接收器的连续性检查，不充当模型可操作的对象 ID。

## 有界缓存与背压

事件名称必须非空且至多 64 UTF-8 字节。完整帧上限 64 KiB，发布入口保守预留包装开销，可能拒绝极限边界附近的数据。队列至多 256 条，满时拒绝新记录，不等待空位；拒绝记录会在后续推送中体现为序号缺口。非法名称或超大记录被直接拒绝，不计入合法事件流。

游戏线程只复制记录到共享队列，不序列化或等待网络发送。网络线程每 10 ms 批量取走待发送记录；队列锁并非无锁或硬实时保证。单订阅连接的用户态发送缓存超过 256 KiB 时关闭该连接，不能让慢客户端造成无限积压。无订阅者时记录也会被消费，不保留为历史。

## 工厂产物完成

`building_ready_to_place` 与 `unit_ready` 出自同一个工厂完成分支：进度到达 54、工厂挂起时发出。前者表示建筑完成并等待放置，后者表示单位作为完成品留在工厂里；两者都**不**表示产物已经落地、出厂或能接受地图命令，行动前仍需重新观测。

| 事件 | `data` 字段 |
| --- | --- |
| `building_ready_to_place` | `type_id`、`type_name`、`line`、`house_id` |
| `unit_ready` | `type_id`、`type_name`、`line`、`house_id` |

`line` 优先以当前玩家该产线的主工厂指针判定，建筑在指针不匹配时回退到类型 `BuildCat`；建筑取 `structures` 或 `defense`，单位取 `infantry`、`vehicles`、`naval` 或 `aircraft`。`house_id` 是当前所属 House 的数组编号，不是内存地址。

这层映射是唯一的通知来源：`actions/events.py` 的 `building_ready` 处理器收到 `building_ready_to_place` 后调用 `notify_agent`，`unit_ready` 处理器做同样的转换；禁用对应的 Action 即不再产生该类通知。

事件只包含自有数据副本，不暴露工厂或产物指针，也不提供可操作对象 ID。正常完成分支本身只执行一次，不因产物继续等待、查询状态或放置失败而重复发出；没有跨读档的全局去重表，也不保证补报通过 `SetObject`、存档恢复或订阅前已经完成的产物。连接或队列丢失沿用通用流的缺口提示，不自动重放这类业务事件。

实现位置、受检二进制指纹、原指令签名和安装边界见[工厂产物完成 hook](event-hooks.md#工厂产物完成)。清空完成产品并复位进度的函数不是进入待放置的转换点；本事件不钩取该函数、EVA 播报或雷达提醒。

## 低电力与资金不足

这两个事件只由 `HouseClass::AI` 的原生 EVA 条件触发，不是状态差分；`insufficient_funds` 在低资金期间只发一次边沿，资金恢复后重新武装。

| 事件 | 触发 | `data` |
| --- | --- | --- |
| `low_power` | 原生低电力 EVA 条件成立且一次性门控未触发 | `house_id`、`power_output`、`power_drain` |
| `insufficient_funds` | 原生资金不足 EVA 条件成立：本地玩家、可用资金 <100、工厂数 >0 | `house_id`、`money`、`factory_count` |

EVA key 只作为 `perception`：`low_power` → `EVA_LowPower`，`insufficient_funds` → `EVA_InsufficientFunds`。不发布电力恢复、资金恢复或工厂 `OnHold` 状态事件。

## 己方遭袭与建筑损失

这三个事件都只描述**本机玩家自己的**对象。攻击者信息在钩子处拿不到，也不发送：`building_under_attack` 的原生函数根本没有攻击者参数，`harvester_under_attack` 虽然有，但属于敌方情报，主动丢弃。

| 事件 | 触发 | `data` |
| --- | --- | --- |
| `building_under_attack` | 本机建筑收到原生遭袭通知 | `house_id`、`type_id`、`type_name`、`cell_x`、`cell_y` |
| `harvester_under_attack` | 本机矿车在伤害路径中触发原生提醒 | 同上，另加 `kind="vehicle"` |
| `building_destroyed` | 本机建筑被摧毁 | 同上 |

`cell_x`、`cell_y` 是该对象自己的格子，不是攻击来源。

**遭袭是高频事件**，同一对象有抑制窗口：建筑 45 帧、矿车 90 帧。窗口内只发一条，不累计伤害次数。收到事件表示「游戏认为它正在挨打」，不是「造成了多少伤害」。

`building_destroyed` 与出售、被占领共用移除路径，因此以**血量 ≤ 0** 作为区分：卖掉和被占领的建筑血量是正的。同一栋楼每局最多报一次。

hook 地址、安装器实际校验的完整签名字节和寄存器约定见[遭袭与建筑损失 hook](event-hooks.md#遭袭与建筑损失)。

## 技能就绪

`superweapon_ready` 表示本机玩家的某个超级武器或技能充能完毕，作为一条**通知**送达。

| `data` | 含义 |
| --- | --- |
| `house_id` | 当前所属 House 的数组编号 |
| `type` | 超武类型序号，0–11 |
| `id` | 类型的规则 ID，例如 `ForceShieldSpecial` |

类型序号与内容的对应：0 核弹、1 铁幕、2 闪电风暴、3 超时空、4 超时空第二阶段、5 伞兵、6 美国伞兵、7 心灵控制器、8 间谍机、9 基因突变器、10 电力护盾、11 心灵探测。

两种伞兵共用同一条播报，因此只能靠 `type` 区分；超时空第二阶段原生不播报，也就不会产生事件。

**只有本机的技能会触发**：引擎在调用播报前已经用指针比较确认了「这个技能属于当前玩家」，本条事件直接落在那个判断之后，不需要额外过滤，也不会泄露敌方充能情况。

事件跟随原生就绪播报，不额外去重；查询当前状态仍是必要的。超时空进入源点选择阶段后，旧计时器可能令它在等待目标点时再次播报就绪，这不代表完成了一轮重新充能，也不能作为可以新开一笔两阶段操作的依据。

实现位置、签名字节和原生播报分支前提见[技能就绪 hook](event-hooks.md#技能就绪)。

## 技能发射

`superweapon_launched` 表示**任意玩家**进入了超级武器的原生效果分发入口。载荷与就绪事件相同：`house_id`、`type`、`id`。钩子位于 `SuperClass::Launch` 的入口、具体类型判定之前，因此不能单独证明通过就绪检查、扣除充能或效果成功；这些结论必须由后续观测确认。

此事件源覆盖所有玩家。超时空 type 3 只是源点选择，可取消，不发布 `superweapon_launched`；type 4 是目标/确认阶段，才发布一条分发通知。

`superweapon_launched` 本身不带目标位置；超武的目标格由雷达事件 `radar_event`（type 13）发布，因为引擎在发射/落点时已经把该格放到玩家雷达上。需要判断落点时读 `radar_event`，不要把发射事件当作命中确认。

实现位置与签名字节见[技能发射 hook](event-hooks.md#技能发射)。

## 己方单位损失

`unit_lost` 接入原生本地 `UnitLost` 雷达/EVA 提醒分支，额外要求单位的 Owner 严格等于当前玩家。只复制 `house_id`、`type_id`、`type_name`、`kind`（`infantry`、`vehicle`、`aircraft`，其中舰船归为 `vehicle`）以及损失位置的 `cell_x`、`cell_y`；不发送指针、可操作对象 ID 或攻击者。对应 `unit_lost` Action 以非紧急通知投递这些字段。

它表示原生损失提醒的**尝试**，不是完整死亡审计：原生分支排除 `Spawned` 子单位，不覆盖建筑，也不承诺每类销毁路径都经过此分支。hook 位于雷达距离/重复抑制之前，因此事件不保证随后真的出现雷达动画或声音。对象离开观察池、进入运输工具、视野消失、出售或部署均不会由本实现自行推断为损失；不得据此计算精确伤亡总数。

hook 地址、签名字节和类型读取细节见[单位损失 hook](event-hooks.md#单位损失)。

## 雷达事件

`radar_event` 来自原生 `RadarEventClass::Create`——玩家屏幕上雷达提示的唯一创建入口。它只发布引擎愿意让当前玩家知道的提醒，不是全知情报；每个客户端只收到自己的雷达通知。

| 事件 | `type` | 含义 |
| --- | --- | --- |
| `enemy_sensed` | 5 | 侦测到隐身/潜地目标 |
| `unit_repaired` | 8 | 修理完成 |
| `building_infiltrated` | 9 | 建筑被渗透 |
| `building_captured` | 10 | 建筑被占领 |
| `beacon_placed` | 11 | 信标投放 |
| `superweapon_detected` | 12 | 发现敌方超武 |
| `superweapon_activated` | 13 | 超武发射/生效，带目标格 |
| `bridge_repaired` | 14 | 桥梁修复 |
| `garrison_abandoned` | 15 | 驻军建筑被放弃 |
| `ally_base_attacked` | 16 | 盟友基地被攻击 |

`data` 为 `type`、`cell_x`、`cell_y` 和可读的 `name`。`type` 是引擎枚举值，`name` 是上表的名字；未知类型不带 `name`。

`actions/default/events.py` 的 `superweapon_activated` 处理器只把 type 13 转成模型通知，字段为 `cell_x`、`cell_y`；其他雷达类型仍只进入原始事件流。`superweapon_launched` 仍不带目标格。

投递范围按类型不同：8（载具在维修厂修好）和 14（桥修复）只发给完成操作的玩家，12 只发给敌方，13 发给所有玩家，9 和 10 在双方都发（渗透方与被渗透方、占领方与被占领方同帧收到）；11 只发给同阵营，放信标的人自己也不收。占领中立或科技建筑不会产生 10，游戏只播 EVA，需要另查建筑归属确认结果。以上范围是实机观测结果，消费方不应假设所有雷达事件都会送到每个客户端。

0–2（Combat/Noncombat/DropZone）只由地图触发器注入，3/4/6/7 已有 `building_under_attack`、`harvester_under_attack`、`unit_ready`、`unit_lost` 等专用事件，因此不重复发布。hook 在引擎自己的去重之前触发，Python 侧按“同类型 + 8 帧内 + 3 格内”合并连续重复，窗口锚定最后一条记录；引擎的 ping 本身存活 100–600 帧，长尾由消费方处理。读档路径直接构造雷达记录、绕过 `Create`，读档后不会补报。

类型 13 是超武目标格的来源：引擎在发射/落点时自己把目标格放到玩家雷达上（闪电风暴开云、核弹落点、超时空/铁幕/心灵控制器/基因突变器发射），所以这里发布的是玩家本来就能看到的位置，不是额外情报。

## 玩家失败

`player_defeated` 表示一个 House 经过原生 `AcceptDefeat` 写入败北状态，是公开的玩家结果而非单位情报。`data` 只含 `house_id` 和布尔值 `is_local`；`player_defeated` Action 对所有此类事实通知模型，只有 `is_local=true` 才标记紧急。其他玩家败北不等于本机失败，也不等于整局已经退出。

原指令执行后的状态核验、按局次去重和安装器签名保护见[玩家失败 hook](event-hooks.md#玩家失败)。读档、重附着或订阅前已败北的玩家不补报，应查询公开状态建立基线。

## 对局生命周期

`match_lifecycle` Action 处理以下三种事件，只有 `match_ended` 为紧急通知。进程启动、WebSocket 连接和重新附着本身不产生对局事件。

| 事件 | 原生边界 | `data` |
| --- | --- | --- |
| `match_loading` | 本局首次加载进度回调 | `match_id`、`stage="loading"`，可用时附 `house_id` |
| `match_started` | 本局首次游戏循环，读档路径可省略 loading | 相同局次，`stage="ingame"`，可用时附 `house_id` |
| `match_ended` | 已加载或已开始的局次进入场景退出清理 | 相同局次，`stage="exited"`、`result`，可用时附 `house_id` |

`match_id` 是游戏服务进程内递增的局次编号，不跨进程全局唯一；源帧号在新局可重新从零开始，加载期可能仍是旧帧号。重复进度、逐帧回调和重复退出清理只产生一次对应转换；启动时的空清理不产生结束事件。加载未进入游戏就退出时 `result="aborted"`；正常退出时给出 `won`、`lost` 或 `unknown`，绝不因退出就猜测胜负。

引擎会在胜利展示倒计时结束后、退出场景之前清掉 `IsWinner`，所以退出帧单独读标志只能得到 `unknown`。服务端因此每帧采样一次本机 House 的 `IsWinner`、`IsLoser`/`Defeated` 以及放弃标志（`IsGiverUpper`/`IsResigner`），记住第一次确定的结果，退出时发布。新局开始时清空。玩家主动退出而未分胜负、或只加载未进入游戏，仍然没有结果。

结算画面的统计在场景退出之后才由结算界面生成，不包含在 `match_ended` 中，也不作为独立事件发布。需要在结算表生成后调用 `get_game_info`，读取返回的 `match_scores` 快照；字段和数据不可用时的行为见[对局信息接口](../actions/interfaces.md#get_game_info)。

`match_ended` 表示离开场景，不是胜负刚判定时的通知；玩家败北可更早独立到达。

场景退出时通信服务保留，但命令通道停止接单；已接受但未执行的命令以明确取消错误结束。下局在首个快照完成后才重新接单，不把上一局命令带入新场景。生命周期 hook 与状态重置细节见[对局生命周期 hook](event-hooks.md#对局生命周期)。强杀、崩溃、未经过原生生命周期入口或断线期间错过的转换无法保证通知；断连不能伪造成对局结束。

## 断连、缺口与退出

Python 验证 hello 版本、流身份、事件序号和帧大小。握手/首包等待有超时，成功进入接收后不因长时间没有事件而重连；关闭接收器会主动中断阻塞读取。接收器以游戏是否在运行作为生命周期判据：先探测桥接端口，端口未监听时静默等待，出现后才连接，游戏退出后回到等待；连接与断开各记一条日志，连接阶段的错误写入日志而非 MCP stdout，不会自动重发游戏命令。这样不带游戏启动 DSH 不会产生重连噪声，也不会因为等待席位绑定而错过开局事件。

| 流健康记录 | 含义 |
| --- | --- |
| `event_stream_gap` | 服务端报告丢失或接收器发现序号缺口；`data` 包含 `stream_id` 和 `dropped` |
| `event_stream_resync_required` | 已经建立过流后再次连接成功，连续性不再保证；包含前后流身份及游标 |

这两类不是游戏事实，`frame=0`、`interrupt=false`。默认**只写 warning 日志，不通知模型**——它们说明信息可能不完整，正确反应是重新查询状态。需要提示模型时，可以另写一个 Action 订阅这两个名字。重连不能恢复已经丢失的短暂事实，也不会伪造完成通知。

MCP 不在初始化时启动接收：席位在 `connect_seat` 时启动（首次使用该席位工具时启动），stdin 结束时停止并回收；独立 Python 使用者需显式 `close()`。需要重新构建 DLL 和 Python 绑定才能使用新协议，旧游戏副本不会因仓库源码修改而自动更新；构建、部署边界见[游戏侧运行环境](../runtime/README.md)。

## P0 EVA 源事件

EVA 来源与 canonical 映射见 [EVA 来源](eva-sources.md)。P0 新增事件只描述上游事实，EVA 作为 `perception` 元数据，不 hook `VoxClass`。

| 事件 | 触发 | `data` |
| --- | --- | --- |
| `match_outcome` | 本机首次确定胜负，早于退出场景 | `house_id,result` |
| `building_captured` | 工程车占领，旧/新主之一是本地 | `old_house_id,new_house_id,type_id,type_name,cell_x,cell_y,role,tech_building` |
| `building_infiltrated` | 渗透通知被本地雷达接受，owner 或渗透者是本地 | `owner_house_id,infiltrator_house_id,type_id,type_name,cell_x,cell_y,role,effect`（effect 见下表） |
| `superweapon_detected` | 敌方超武建筑完工/被本地发现 | `owner_house_id,type_id,type_name,cell_x,cell_y,sw_type,list_index` |
| `building_sold` | 本地建筑完成出售 | `type_id,type_name,cell_x,cell_y` |
| `unit_promoted` | 本地单位晋升老兵/精英 | `house_id,type_id,type_name,cell_x,cell_y,rank` |

`building_infiltrated.effect` 按引擎自己的渗透分支（`FUN_004571e0` 读的建筑类型标志）分类，不按 `type_id` 列表：

| `effect` | 判据 | 引擎效果 |
| --- | --- | --- |
| `radar` | `Radar` | 重置该玩家黑幕，已探索视野变黑；永久失去这一次已探索的视野，之后可重新探索 |
| `power` | `PowerBonus > 0` | 电力破坏 |
| `cash` | `Storage > 0` | 资金被盗（减半） |
| `infantry_veteran` | 兵营标志（`GDIBarracks`/`NODBarracks`/`YuriBarracks`） | 之后生产的步兵出厂即老兵；不叠加；工程师、狗等不可升级单位不受影响 |
| `vehicle_veteran` | `WeaponsFactory` | 之后生产的载具出厂即老兵（含直升机等）；不叠加 |
| `unlock` | 作战实验室（`GATECH`/`NATECH`/`YATECH`） | 解锁该玩家的隐藏单位 |
| `superweapon` | `SuperWeapon`/`SuperWeapon2` | 超武充能重置 |
| `unknown` | 其他 | 无（复制中心、维修厂、指挥中心等不可被渗透） |

`perception` 按 `role` 与 `effect` 选 EVA key：`radar`→`EVA_RadarSabotaged`/`EVA_BuildingInfRadarSabotaged`，`power`→`EVA_PowerSabotaged`/`EVA_EnemyBasePoweredDown`，`cash`→`EVA_CashStolen`/`EVA_BuildingInfCashStolen`，`infantry_veteran`/`vehicle_veteran`/`unlock`→`EVA_TechnologyStolen`/`EVA_NewTechnologyAcquired`，其余回落到 `EVA_BuildingInfiltrated`。`unlock` 的 EVA key 尚未实机核对。

`superweapon_launched` 对超时空只发布 Type 4（目标/确认阶段）；Type 3 只是源点选择，可取消，不再作为发射事件。需要准备动作时另设 `superweapon_targeting`，不默认通知。

`radar_event` 仍保留全部原始雷达记录；上述语义事件不替代雷达流，消费方按 canonical 源选择，避免同一事实重复通知。P0 实机验收步骤见 [EVA P0 源事件测试用例](eva-p0-tests.md)。
