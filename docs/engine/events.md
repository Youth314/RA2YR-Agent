# 通用事件推送

## 职责与接入

RA2YRCpp 通过同一监听端口的独立 WebSocket 路径 `/events` 主动推送事件；原命令连接与 HTTP 请求协议不变。此路径只接收服务端推送，不创建命令结果队列，客户端发送应用消息会被关闭，普通 HTTP 请求返回 426。Python 使用独立接收线程，不轮询状态、不与命令 socket 竞争读取；EnginePort 和 MCP 的使用方式见[事件发送](../actions/interfaces.md#事件与通知)。

游戏事件只交给 Action：接收器把记录分发给登记在 `actions/` 里的处理器，是否通知模型由该 Action 决定。当前游戏侧接入[工厂产物完成](#工厂产物完成)、[低电力与资金暂停](#低电力与资金暂停)、[己方单位损失](#己方单位损失)、[玩家失败](#玩家失败)和[对局生命周期](#对局生命周期)。C++ Action/hook 调用 `InstrumentationService::publish_event(const ra2yrproto::GameEvent&)`；发布者负责正确的帧号、所属玩家过滤、业务去重和可 JSON 表达的有限数据。不得把内部全图情报不加过滤地公开给模型。`publish_event` 返回 `true` 只表示进入本地队列，不表示任何订阅者已经收到。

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
| `event` | `GameEvent`：名称 `event`、源帧号 `frame`、对象数据 `data`、投递偏好 `interrupt`；Python 原样交给 Action，再由 Action 决定通知名称、字段和 `urgent` |
| `gap` | 明确告知丢失条数 `dropped`，序号为对应缺口末端 |

每次连接先发 `hello` 再发后续事件；新订阅者不会收到 hello 序号以前尚在队列中的记录。事件按序发送，不提供历史重放、逐条确认或 exactly-once 保证。首次订阅需要调用方自行建立状态基线，不能把连接成功解释为已收到之前的事实。

`data` 使用 protobuf `Struct`，映射为 JSON 对象；数值遵循双精度语义，较大整数身份应编码成字符串。Python 把每条记录转成 `{"event", "frame", "data", "interrupt"}` 事实信封交给订阅的 Action；原始流身份与游标只用于接收器的连续性检查，不充当模型可操作的对象 ID。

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

### 安装边界

受检自加载游戏程序 SHA-256 为 `ca9f00105bbb014a41154e201e40d536fcba905f6b65e3f5b804129260ba5a61`。工厂更新函数 `0x4C9B20` 在进度达到 54、挂起并停止计时、结清尾款后，执行 `0x4C9C34` 的七字节指令 `C7 46 60 00 00 00 00`（`mov dword ptr [esi+0x60], 0`），随后继续到 `0x4C9C3B`。hook 在原指令执行后从 `ESI` 取工厂，筛选当前玩家、非空且归属一致的产物，按产物类别决定事件名与 `line`，复制源帧号和字段后入队。

该 hook 仅由本项目自加载安装器显式注册，不放入可被外部 Syringe 无条件安装的 `.syhks00` 列表。安装前读取并严格校验七字节原指令，检查操作系统启用的 SSE 支持；不匹配或不支持时记录告警并跳过该事件源，其他 hook 和通信服务仍按原流程启动。此签名保护不是任意版本兼容保证。新 hook 的 trampoline 单独保存、恢复 x87/MMX、XMM、MXCSR 以及通用寄存器和 flags，避免事件封装代码改变原游戏执行状态；原有 hook 的默认路径不变。

`0x4CA1A0` 会清空完成产品并复位进度，不是进入待放置的转换点。本事件不钩取该函数、EVA 播报或雷达提醒。

## 低电力与资金暂停

这四个事件由已有的游戏循环 hook 每帧比较一次状态产生，只在状态变化时入队；进入对局后的第一帧只建立基线，不补报既有状态。

| 事件 | 触发 | `data` |
| --- | --- | --- |
| `low_power` | 本机供电低于耗电 | `house_id`、`power_output`、`power_drain`、`low_power=true` |
| `power_restored` | 由低电力恢复正常 | 同上，`low_power=false` |
| `production_out_of_funds` | 本机某条产线因资金不足暂停 | `house_id`、`line`、`paused=true`，产品已知时附 `type_id`、`type_name` |
| `production_funds_restored` | 该产线恢复生产 | 同上，`paused=false` |

低电力判定与 `get_player_state` 的 `power` 字段同源（`PowerOutput < PowerDrain` 且耗电非零），描述供需不足，不等于所有断电特效。`production_out_of_funds` 对应工厂 `OnHold`，即引擎在资金不足时自动暂停、资金恢复后继续，与 `get_production_state` 的 `on_hold` 同源；它不是余额阈值判断，阈值与提醒方式由订阅事件的 Action 决定。

两个方向的通知分别由 `low_power` 与 `production_out_of_funds` 处理器产生，都按非紧急投递；禁用对应 Action 即不再通知模型。

每帧只做常数次整数比较与一次工厂数组遍历；只有真正变化时才构造 protobuf 记录进入有界队列。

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

### 安装边界

| 事件 | 地址 | 原指令 | 取值 |
| --- | --- | --- | --- |
| `building_under_attack` | `0x4F93E0` | `83 EC 0C 56 8B 74 24 14`（8 字节） | `ESI` 为建筑、`ECX` 为 House |
| `harvester_under_attack` | `0x7384DC` | `8B 06`（2 字节） | `ESI` 为单位；位于原生「是矿车且属本机」判断之后 |
| `building_destroyed` | `0x441F60` | `83 EC 40`（3 字节） | `ECX` 为建筑 |

三个钩子与其他钩子一样，只由自加载安装器在严格校验原指令后注册；字节不匹配或 SSE 不可用时跳过并记录，其他功能不受影响。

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

## 技能发射

`superweapon_launched` 表示**任意玩家**进入了超级武器的原生效果分发入口。载荷与就绪事件相同：`house_id`、`type`、`id`。钩子位于 `SuperClass::Launch` 的入口、具体类型判定之前，因此不能单独证明通过就绪检查、扣除充能或效果成功；这些结论必须由后续观测确认。

此事件源覆盖所有玩家。超时空源点选择（type 3）和目标阶段（type 4）分别产生一条分发通知，不应把第一条解释成已经完成传送。

**不发布目标位置**。落点要等效果生效才为玩家所知，提前发布等于给模型开天眼。模型需要判断落点时，应当观察效果本身。

### 安装边界

钩点 `0x6CC390`（`SuperClass::Launch`），原指令 `81 EC D4 01 00 00`（`sub esp,0x1d4`，6 字节完整指令）。所有发射最终都经过这里，`ECX` 是 `SuperClass`。

### 安装边界

钩点位于 `0x6CBDD7`，原指令 `8B 80 B4 00 00 00`（`mov eax,[eax+0xB4]`，绝对寻址，可被 trampoline 安全复制）。它在本机判断之后、按类型派发播报之前执行；此时 `ESI` 是 `SuperClass`、`EAX` 是类型序号。

需要实机确认的前提：播报代码位于 `UseChargeDrain == 0` 的分支。如果运行中的规则把某个技能设成充能持续消耗型，该技能不会走播报路径，也就不会产生事件。

## 己方单位损失

`unit_lost` 接入原生本地 `UnitLost` 雷达/EVA 提醒分支，额外要求单位的 Owner 严格等于当前玩家。只复制 `house_id`、`type_id`、`type_name`、`kind`（`infantry`、`vehicle`、`aircraft`，其中舰船归为 `vehicle`）；不发送指针、可操作对象 ID、攻击者或敌方位置。对应 `unit_lost` Action 以非紧急通知投递这些字段。

它表示原生损失提醒的**尝试**，不是完整死亡审计：原生分支排除 `Spawned` 子单位，不覆盖建筑，也不承诺每类销毁路径都经过此分支。hook 位于雷达距离/重复抑制之前，因此事件不保证随后真的出现雷达动画或声音。对象离开观察池、进入运输工具、视野消失、出售或部署均不会由本实现自行推断为损失；不得据此计算精确伤亡总数。

受检程序与建筑 hook 相同。在 `0x4D98F8` 严格校验六字节 `51 B9 07 00 00 00`（`push ecx; mov ecx,7`），回调从 `ESI` 读取单位；后续 `0x4D98FE` 调用 `RadarEventClass::Create`，成功分支引用 `EVA_UnitLost`。类型判定复用 ABI 的 `WhatAmI` 槽 11，随后读取对应具体类的 Type；名称复制有界。不钩全局雷达入口，避免地图合成雷达提醒冒充损失。

## 玩家失败

`player_defeated` 表示一个 House 经过原生 `AcceptDefeat` 写入败北状态，是公开的玩家结果而非单位情报。`data` 只含 `house_id` 和布尔值 `is_local`；`player_defeated` Action 对所有此类事实通知模型，只有 `is_local=true` 才标记紧急。其他玩家败北不等于本机失败，也不等于整局已经退出。

在 `0x4FC0C2` 校验七字节 `C6 86 F5 01 00 00 01`（`mov byte ptr [esi+0x1F5],1`），原指令执行后验证 House 数组索引与指针一致、`Defeated=true` 且处于当前对局；按局次和 House 编号去重。读档、重附着或订阅前已败北的玩家不补报，应查询公开状态建立基线。Win/Lose 函数入口在此 spawner 中已有跳转补丁，本实现不覆盖这些入口。

新增损失/败北 hook 与建筑 hook 一样只由自加载安装器显式安装：原始指令签名不匹配或 SSE/FXSAVE 不可用时跳过并记录错误；回调保存浮点及通用寄存器状态，捕获异常，不跨游戏栈抛出，不等待网络。

## 对局生命周期

`match_lifecycle` Action 处理以下三种事件，只有 `match_ended` 为紧急通知。进程启动、WebSocket 连接和重新附着本身不产生对局事件。

| 事件 | 原生边界 | `data` |
| --- | --- | --- |
| `match_loading` | 本局首次加载进度回调 | `match_id`、`stage="loading"`，可用时附 `house_id` |
| `match_started` | 本局首次游戏循环，读档路径可省略 loading | 相同局次，`stage="ingame"`，可用时附 `house_id` |
| `match_ended` | 已加载或已开始的局次进入场景退出清理 | 相同局次，`stage="exited"`、`result`，可用时附 `house_id` |

`match_id` 是游戏服务进程内递增的局次编号，不跨进程全局唯一；源帧号在新局可重新从零开始，加载期可能仍是旧帧号。重复进度、逐帧回调和重复退出清理只产生一次对应转换；启动时的空清理不产生结束事件。加载未进入游戏就退出时 `result="aborted"`；正常退出时给出 `won`、`lost` 或 `unknown`，绝不因退出就猜测胜负。

引擎会在胜利展示倒计时结束后、退出场景之前清掉 `IsWinner`，所以退出帧单独读标志只能得到 `unknown`。服务端因此每帧采样一次本机 House 的 `IsWinner`、`IsLoser`/`Defeated` 以及放弃标志（`IsGiverUpper`/`IsResigner`），记住第一次确定的结果，退出时发布。新局开始时清空。玩家主动退出而未分胜负、或只加载未进入游戏，仍然没有结果。

结算画面的分数、击杀与损失不在 `match_ended` 中：它在场景退出之后才由结算界面生成，因此单独作为 `match_scores` 事件发布。

### 结算数据

| 事件 | 触发 | `data` |
| --- | --- | --- |
| `match_scores` | 结算界面填充完各玩家统计后 | `winner_index`，以及 `players` 列表，每项含 `name`、`color_scheme`、`alive`、`kills`、`lost`、`built`、`score` |

`players` 按引擎的结算表顺序排列，没有 `house_id`；`winner_index` 指向表中获胜者条目。只发布一次，下一局开始前不会重复。

跳过结算画面（`spawn.ini` 的 `SkipScoreScreen`，默认关闭）或不等结算直接退出时不会产生该事件——这些情况下游戏从未生成统计数据。击杀、损失、建造与分数都来自引擎自己的结算表，不在这里重算。`match_ended` 表示离开场景，不是胜负刚判定时的通知；玩家败北可更早独立到达。

生命周期复用 `UpdateLoadProgress`（`0x643C62`）、`GameLoopBegin`（`0x55DE4F`）和 `ExitGameLoop`（`0x72DFB0`）现有 hook，并为其启用完整浮点保存。场景退出保留通信服务和命令队列对象；录制在已有快照写完后结束 gzip 成员，下局以追加成员方式继续，不截断已有录制。退出时停止接单并让已接受的待执行命令以明确取消错误结束，不遗留永久 pending。下局加载或首帧重建场景存储、类型缓存及败北去重状态，首个快照完成后重新接单，不把上一局命令带入新场景。强杀、崩溃、未经过这些原生入口或断线期间错过的转换无法保证通知，不把 socket 断开伪造成对局结束。纯 C++ 状态机离线测试覆盖重复回调、加载取消、无进度的开始和同进程连续局次；实际游戏覆盖仍需运行验收。

## 断连、缺口与退出

Python 验证 hello 版本、流身份、事件序号和帧大小。握手/首包等待有超时，成功进入接收后不因长时间没有事件而重连；关闭接收器会主动中断阻塞读取。连接失败按间隔重试，错误写入日志而非 MCP stdout，不会自动重发游戏命令。

| 流健康记录 | 含义 |
| --- | --- |
| `event_stream_gap` | 服务端报告丢失或接收器发现序号缺口；`data` 包含 `stream_id` 和 `dropped` |
| `event_stream_resync_required` | 已经建立过流后再次连接成功，连续性不再保证；包含前后流身份及游标 |

这两类不是游戏事实，`frame=0`、`interrupt=false`。默认**只写 warning 日志，不通知模型**——它们说明信息可能不完整，正确反应是重新查询状态。需要提示模型时，可以另写一个 Action 订阅这两个名字。重连不能恢复已经丢失的短暂事实，也不会伪造完成通知。

MCP 初始化完成即启动接收，stdin 结束时停止并回收；独立 Python 使用者需显式 `close()`。需要重新构建 DLL 和 Python 绑定才能使用新协议，旧游戏副本不会因仓库源码修改而自动更新；构建、部署边界见[游戏侧运行环境](../runtime/README.md)。
