# 通用事件推送

## 职责与接入

RA2YRCpp 通过同一监听端口的独立 WebSocket 路径 `/events` 主动推送事件；原命令连接与 HTTP 请求协议不变。此路径只接收服务端推送，不创建命令结果队列，客户端发送应用消息会被关闭，普通 HTTP 请求返回 426。Python 使用独立接收线程，不轮询状态、不与命令 socket 竞争读取；EnginePort 和 MCP 的使用方式见[事件发送](engineport.md#事件发送)。

游戏事件只交给 Action：接收器把记录分发给登记在 `actions/` 里的处理器，是否通知模型由该 Action 决定。当前游戏侧接入的事件源见[建筑完成待放置](#建筑完成待放置)。C++ Action/hook 调用 `InstrumentationService::publish_event(const ra2yrproto::GameEvent&)`；发布者负责正确的帧号、所属玩家过滤、业务去重和可 JSON 表达的有限数据。不得把内部全图情报不加过滤地公开给模型。`publish_event` 返回 `true` 只表示进入本地队列，不表示任何订阅者已经收到。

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
| `event` | `GameEvent`：名称 `event`、源帧号 `frame`、对象数据 `data`、投递偏好 `interrupt`；到达 Python 后包装成 `notice`/`urgent` 信封 |
| `gap` | 明确告知丢失条数 `dropped`，序号为对应缺口末端 |

每次连接先发 `hello` 再发后续事件；新订阅者不会收到 hello 序号以前尚在队列中的记录。事件按序发送，不提供历史重放、逐条确认或 exactly-once 保证。首次订阅需要调用方自行建立状态基线，不能把连接成功解释为已收到之前的事实。

`data` 使用 protobuf `Struct`，映射为 JSON 对象；数值遵循双精度语义，较大整数身份应编码成字符串。Python 把每条记录转成 `{"event", "frame", "data", "interrupt"}` 事实信封交给订阅的 Action；原始流身份与游标只用于接收器的连续性检查，不充当模型可操作的对象 ID。

## 有界缓存与背压

事件名称必须非空且至多 64 UTF-8 字节。完整帧上限 64 KiB，发布入口保守预留包装开销，可能拒绝极限边界附近的数据。队列至多 256 条，满时拒绝新记录，不等待空位；拒绝记录会在后续推送中体现为序号缺口。非法名称或超大记录被直接拒绝，不计入合法事件流。

游戏线程只复制记录到共享队列，不序列化或等待网络发送。网络线程每 10 ms 批量取走待发送记录；队列锁并非无锁或硬实时保证。单订阅连接的用户态发送缓存超过 256 KiB 时关闭该连接，不能让慢客户端造成无限积压。无订阅者时记录也会被消费，不保留为历史。

## 建筑完成待放置

`building_ready_to_place` 表示本机当前玩家的建筑在工厂正常生产更新分支中完成、等待放置。`actions/events.py` 里的 `building_ready` 处理器收到后调用 `notify_agent`，只把 `type_id`、`type_name`、`line`、`house_id` 交给模型。这层映射是唯一的通知来源：删掉该 Action 或把它配置为禁用，就不会再产生建筑完成通知。它不代表建筑已经落地，也不保证消费者处理时该建筑仍待放置；行动必须再次经过现有放置工具的状态和归属校验。接收器按[EnginePort 通知模型](engineport.md#通知模型)把事件交给 Action，不自行通知模型，也不自动放置。

| `data` 字段 | 含义 |
| --- | --- |
| `type_id` | 建筑规则 ID，可传给放置工具 |
| `type_name` | 引擎中的建筑名称 |
| `line` | `structures` 或 `defense`，优先以当前玩家主工厂指针判定，回退到类型 `BuildCat` |
| `house_id` | 当前所属 House 的数组编号，不是内存地址 |

事件只包含自有数据副本，不暴露工厂或产物指针。正常完成分支本身只执行一次，不因建筑继续等待、查询状态或放置失败而重复发出；没有跨读档的全局去重表，也不保证补报通过 `SetObject`、存档恢复或订阅前已经完成的建筑。连接或队列丢失沿用通用流的缺口提示，不自动重放这类业务事件。

### 安装边界

受检自加载游戏程序 SHA-256 为 `ca9f00105bbb014a41154e201e40d536fcba905f6b65e3f5b804129260ba5a61`。工厂更新函数 `0x4C9B20` 在进度达到 54、挂起并停止计时、结清尾款后，执行 `0x4C9C34` 的七字节指令 `C7 46 60 00 00 00 00`（`mov dword ptr [esi+0x60], 0`），随后继续到 `0x4C9C3B`。hook 在原指令执行后从 `ESI` 取工厂，筛选当前玩家、非空建筑产物及一致归属，复制源帧号和字段后入队。

该 hook 仅由本项目自加载安装器显式注册，不放入可被外部 Syringe 无条件安装的 `.syhks00` 列表。安装前读取并严格校验七字节原指令，检查操作系统启用的 SSE 支持；不匹配或不支持时记录告警并跳过该事件源，其他 hook 和通信服务仍按原流程启动。此签名保护不是任意版本兼容保证。新 hook 的 trampoline 单独保存、恢复 x87/MMX、XMM、MXCSR 以及通用寄存器和 flags，避免事件封装代码改变原游戏执行状态；原有 hook 的默认路径不变。

`0x4CA1A0` 会清空完成产品并复位进度，不是进入待放置的转换点。本事件不钩取该函数、EVA 播报或雷达提醒。

## 断连、缺口与退出

Python 验证 hello 版本、流身份、事件序号和帧大小。握手/首包等待有超时，成功进入接收后不因长时间没有事件而重连；关闭接收器会主动中断阻塞读取。连接失败按间隔重试，错误写入日志而非 MCP stdout，不会自动重发游戏命令。

| 流健康记录 | 含义 |
| --- | --- |
| `event_stream_gap` | 服务端报告丢失或接收器发现序号缺口；`data` 包含 `stream_id` 和 `dropped` |
| `event_stream_resync_required` | 已经建立过流后再次连接成功，连续性不再保证；包含前后流身份及游标 |

这两类不是游戏事实，`frame=0`、`interrupt=false`。默认**只写 warning 日志，不通知模型**——它们说明信息可能不完整，正确反应是重新查询状态。需要提示模型时，可以另写一个 Action 订阅这两个名字。重连不能恢复已经丢失的短暂事实，也不会伪造完成通知。

MCP 初始化完成即启动接收，stdin 结束时停止并回收；独立 Python 使用者需显式 `close()`。需要重新构建 DLL 和 Python 绑定才能使用新协议，旧游戏副本不会因仓库源码修改而自动更新；构建、部署边界见[游戏侧运行环境](../game-runtime.md)。
