# 对局生命周期、席位路由、读路径与 Action 运行时

> 所属分支：feat/match-lifecycle-action-runtime
> 状态：实施中（`plans/active/`）
> 范围：MCP server、游戏进程、DSH 会话的身份/生命周期/路由，只读状态，以及 Action 的调度与组合。不涉及具体操作 Action 的语义（建造、交战策略等）。

## 1. 目标

把分散在 `MatchRegistry`、`EnginePort`、`GameLink`、`EventStream`、DSH 插件里的判断收口：

- 统一“当前是哪一局、哪个席位、哪个游戏进程、哪个 DSH 会话”；
- 工具调用、事件、后台脚本走同一条身份链；
- 席位转移、密钥换发有明确且可解析的错误语义；
- `EnginePort` 只保证“当前游戏状态”，同一帧内读取一致；
- Action 是可调度、可组合的函数：模型调用、事件、帧、其他 Action 的调用对它是等价的。

## 2. 身份与所有权

```text
session_id      DSH MCP client ↔ MCP server
match_id        MCP 的逻辑分组（一次联机一个）
seat_id         一个游戏进程/席位实例
seat_index      match 内的逻辑槽位
frame           游戏帧
```

| 概念 | owner | 使用方 |
|---|---|---|
| `seat_id` / `seat_index` | 启动脚本生成并写入 handoff | `MatchRegistry`、读取、事件 |
| `match_id` | `register_match` 生成，handoff 持久化 | 事件信封、DSH 换局重置 |
| lifecycle state | `MatchRegistry` | 工具门禁、Action 取消 |
| `frame` | `EnginePort` 帧时钟 | 读取结果、等待原语 |
| 可见性、字段语义 | `EnginePort` / Action | 查询与视图 |

规则：

- 一个 session 同时只持有一个 seat；`connect_seat` 会释放该 session 之前的 seat；
- `seat_id` 在进程启动时由 Python 生成，格式 `seat-` + 12 位十六进制，写入 handoff；MCP 只读取；
- 端口可复用，因此 `seat_id` 不绑定端口号，只绑定“这次启动的进程实例”；
- `seat_index` 是槽位，跨进程重启保持；`seat_id` 是实例身份，重启即变化；
- `match_id` 由 `register_match` 生成，经环境变量传给启动器；进程存活时以 handoff 为准，MCP 重启后从 handoff 读回，不重新生成；
- session→seat 绑定只存在 MCP 内存；MCP 重启后重新 `connect_seat`，不持久化；`seat_id`/`match_id` 由 handoff 持久化；
- 观战进程不是 seat：不产生 `seat_id`/`seat_index`，不进入 `connect_seat`/`get_seat_keys`；由独立启动脚本拉起，不接 MCP。

### 2.1 host 是角色，不是会话身份

- host 由 preset 区分，host 会话的调用彼此等效；
- MCP 不维护“唯一的 host 会话”，不做 claim/takeover/独占校验；
- 多个 host 会话的并发由使用者保证，机制上不加锁；
- host-only 工具通过 preset 的工具可见性控制，不在 MCP 运行时校验。

## 3. 当前事实与要删除的旧机制

- 一个 MCP server 进程持有一个 `MatchRegistry`，可注册多场 `Match`；一个 `Match` 含多个 `Seat`，一个 `Seat` 对应一个游戏进程/端口；
- `Seat` 目前有 `index/port/target/manager/engine/binding/stream_started`，无 `seat_id`；
- 绑定：`binding.holder` 存 session，`binding.epoch` 在每次 claim 递增；
- 密钥：`connect_seat(key)` claim 后旧 key 失效并换新 key；`connect_game` 是单实例旧残留；`rotate_seat` 是 host-only 换 key；
- host 目前是“首个调用者”，由 `claim_host`/`release_host` 维护；
- Action 目前是同步 dataclass，`invoke`/`on_event` 二选一，`validate_action` 禁止协程；事件回调在接收线程上执行，必须短。

要删除的旧机制：

- `epoch`：它只用于“同一 session 重新 claim 时丢旧队列”，由“`connect_seat` 成功后清该会话队列”取代；
- `rotate_seat` 与 `MatchRegistry.issue_key`：接管已自动轮换 key；
- `connect_game`：`connect_seat` 是唯一席位绑定入口；
- `start_game`、`stop_game`、`get_game_status`：单实例进程工具，由 `start_match`/`stop_match`/`list_matches` 取代；
- `get_current_match`：改名 `register_match`，只注册席位，不再返回钥匙；
- host 的 claim/release/独占校验：host 由 preset 决定。
- `start_match` 只启动配置中的游戏进程，不要求席位已连接（席位可稍后 `connect_seat`）；`list_matches` 实时报告各席进程状态与 match 级聚合（running/starting/partial/stopped/empty），用于发现掉线进程。

## 4. 启动脚本与交接文件

所有启动路径（含测试、MCP 注册）统一走启动脚本。每个 seat 一份 `handoff.json`，放在该 seat 的实例目录；`instance.json` 保持为准备阶段的静态记录，不写运行期字段。

```json
{
  "schema": 1,
  "match_id": "match-...",
  "seat_id": "seat-...",
  "seat_index": 0,
  "pid": 12345,
  "start_time": "...",
  "port": 14521,
  "host": "127.0.0.1",
  "status": "starting"
}
```

要求：

- 端口监听后再原子写入；组件读同一份文件，不各自重新计算；
- 进程退出/端口失效后能识别 stale；
- 单机测试没有 `start_match` 时也生成 `match_id`，格式保持一致；
- 重连判定以进程身份为准：`seat_id` 相同即同一进程/同一局；handoff 缺失时用 `pid + port` 比对；
- `register_match` 发现进程存活且 handoff 存在时复用 `match_id`/`seat_id`，否则生成新的。

## 5. 生命周期

状态分两轴，不混在一个枚举里：

```text
stage:      NONE / LOADING / IN_GAME / EXIT_GAME   （来自游戏）
connection: CONNECTED / DISCONNECTED               （来自 MCP 与进程）
```

- `DISCONNECTED` 表示连不上游戏、不知道游戏内状态；断线期间工具调用返回 `game_disconnected`，恢复后重新读 stage；
- 换局判定：`stage` 回到 `LOADING`、`EXIT_GAME`、roster 变化、frame 回退、进程退出；判定只在 `EnginePort` 一处做；
- 席位连接状态不广播；工具返回明确错误，模型自行转告主持；
- 生命周期变化不触发“快照失效”，只取消该席位的 Action 任务并重置帧缓存。

## 6. 连接与密钥

`connect_seat(key)` 是唯一的席位绑定入口：

```text
消费 key
→ 找到 seat
→ 释放该 session 之前占有的其他 seat
→ 记录旧 holder
→ 旧 key 失效，生成新 key
→ holder = 当前 session
→ 启动/保持事件流
→ 返回 match_id/seat_id/seat_index（in_game 时附 house_id/country）
→ 不返回新 key
```

- 密钥就是能力：谁拿到新 key，谁就能接管；新 key 由使用者、host 或上一持有者通过 `send_message` 传递；
- 旧 session 持有旧 key，接管后无法再 claim；
- `register_match` 取代 `get_current_match`：读取配置、注册/刷新席位，只返回对局摘要，不返回 key；
- 删除 `start_game`、`stop_game`、`get_game_status`、`connect_game`、`rotate_seat`；进程控制由 `start_match`/`stop_match`/`list_matches` 覆盖；
- 新增 host-only（preset 可见性）的 `get_seat_keys`，返回 `match_id` 与每个席位的 `seat_id/seat_index/name/port/holder/key`；
- `get_seat_keys` 不轮换、不改绑；只发布给 host preset；
- 模型通过三处了解钥匙机制：`connect_seat` 的工具描述、玩家/主持 preset 的 role context、`seat_taken_over` 错误文本。内容：钥匙让 MCP 知道你是谁；每次接管换新钥匙，旧钥匙立即失效；失效不是 bug，向主持要新钥匙，不要重试；
- 旧工具在实施期间暂留以保证测试可运行，计划结束前删干净。

## 7. 路由

```text
工具调用：DSH session → MCP session→seat → seat_id/port/EnginePort → Action
事件：EnginePort → Action → MCP 加 target/match/seat → DSH 按 target 投递
```

事件信封：

```text
target(session), match_id, seat_id, seat_index, frame
```

- `target` 用于 DSH 投递；`seat_id` 是信息字段，不参与投递判断；
- 无 `epoch`；换局由 `match_id` 变化重置；
- `connect_seat` 成功后，插件清空该会话的通道队列。

## 8. 席位接管错误

旧 holder 在席位被接管后的调用必须返回明确错误。

| code | 场景 | 模型动作 |
|---|---|---|
| `seat_taken_over` | 曾是 holder，席位被新 session claim | 停止并通知主持，不重试 |
| `seat_key_invalid` | 使用旧/失效 key 调 `connect_seat` | 向主持要新 key，不自动重试 |
| `seat_not_bound` | 当前 session 从未绑定 seat | 先 `connect_seat` |
| `seat_unknown` | seat/key 不存在 | 请求主持重新分配 |
| `match_ended` | 对局已结束 | 停止 |
| `game_disconnected` | 游戏连接不可用 | 等待/重连，不是席位丢失 |

错误载荷：

```json
{
  "isError": true,
  "content": [{
    "type": "text",
    "text": "seat_taken_over: 你的席位已被接管，密钥已换发。不要重试；向主持报告并停止该席位的操作。"
  }],
  "structuredContent": {
    "code": "seat_taken_over",
    "retryable": false,
    "action": "stop_and_notify_host",
    "match_id": "match-...",
    "seat_id": "seat-...",
    "seat_index": 1
  }
}
```

- 不广播 `seat_lost` 事件；工具错误足够；
- 保留最小的 displaced 记忆（session → 上次 seat/match/原因），用于把 `seat_not_bound` 细化为 `seat_taken_over`；成功 claim 时清除，不广播、不落盘。

## 9. 读路径与帧时钟

`EnginePort` 只承诺：**每次读取反映当前游戏状态，同一帧内一致**。

- `refresh_state()` 每次拉取 `game_state`，缓存键是 `(stage, frame, roster)`；命中缓存说明是同一帧；
- `IN_GAME` 时读全量 `map_data`；没有增量协议，也不在引擎侧做增量；
- 不保存跨帧历史、不提供 `revision`/`stale`、不做失效广播；
- 换局/重连时重置帧缓存，旧对象引用自然失效；
- 已知例外：`list_buildable` 不 refresh，返回的 `frame` 是最近观测帧；按 bug 修复（native 响应带查询帧，或先 refresh 再查询）。

帧时钟：

- 每个席位一个共享帧信号，所有等待者共用，不各自轮询；
- `await ctx.wait_frames(n)`：等待帧号到达 `当前帧 + n`，返回实际帧号；
- `ctx.frames()`：异步迭代每次帧推进；
- 空闲时零轮询；存在等待者时才保证帧推进，优先用 native 帧事件，拿不到时用按需泵（频率可配）；
- 计时基于游戏帧，不是墙钟；暂停不走、加速变快。

查询与 Action 直接消费当前状态；记忆（上一帧位置、曾经可见的建筑等）由 Action 自行维护，或由 Action 组合共享。

## 10. Action 运行时

### 10.1 定位

Action 是可被调度、可组合的函数。工具调用、事件处理、后台任务、被其他 Action 调用，都是同一逻辑的不同触发方式，不改变函数本身。

### 10.2 统一入口

```text
trigger = tool_call(args) | game_event(e) | action_call(args) | start(args)
dispatch(action, trigger) → 同一份 Action 逻辑

帧与计时不是 dispatch trigger：Action 在 run 内用 `ctx.wait_frames(n)` / `ctx.frames()`
自行消费帧推进；timer 是建立在帧原语上的库，框架不内置。
```

### 10.3 执行模型

- 每个席位一个线程，线程里跑一个 asyncio loop；
- Action 是 `async def run(ctx, trigger)`，等待通过 `await` 挂起；
- 事件从接收线程经 `call_soon_threadsafe` 投递，不阻塞接收线程；
- `EnginePort` 的同步调用放到线程/命令 worker，不阻塞 loop；
- 席位之间天然隔离（不同进程/端口），各自占一个线程。

### 10.4 原语

框架只提供少量基础原语，其余交给 Action 库：

```text
ctx.world            当前帧一致的世界状态（只读）
ctx.wait_frames(n)   等帧
ctx.frames()         帧迭代
ctx.command(...)     经命令网关下发（串行、带 origin、返回回执）
ctx.on(event, fn)    订阅游戏事件
ctx.publish(name, x) 席位内广播
ctx.require(name)    取已启动的 Action 服务
ctx.actions          实例管理：start/stop/list/get（同 EnginePort.actions）
ctx.notify(...)      通知模型（走现有 notice 通道）
ctx.log(...)         结构化日志
```

### 10.5 组合

- Action 之间可以直接 `await` 调用，像函数一样复用；
- 服务声明 `provides`，使用方声明 `requires`，运行时按依赖启动；provider 未就绪时等待或失败；
- 组合仅限同一席位；跨席位不调用；
- 高阶函数（`retry`、`sequence`、`every`）写在 Action 库里，框架不特殊对待。

### 10.6 timer 是库

timer 不作为框架原语，而是用 `wait_frames` 写出的库：

```python
await timer.sleep(10)              # 等 10 帧
async for f in timer.every(10):    # 每 10 帧一次
    ...
```

需要“一处计时、多方复用”时，再写一个后台 Action 用 `ctx.publish` 广播；框架不内置时钟服务。

### 10.7 命令与并发

- 每席位一个命令网关：单 worker、单在途命令；Action 本身并发运行，只有写串行；
- ra2yrcpp 的 worker 线程串行执行，但 USER 命令队列只按类型排序，**不保证提交顺序**；因此不能依赖原生排序，网关是唯一的写入口；
- 读取无锁，使用当前帧视图；
- “解析目标 + 下发命令”在同一次 `ctx.command()` 内完成，中间不 `await`，这一段天然原子；
- 需要跨 `await` 持有单位时用按对象的租约（unit/building id + TTL），只影响写；其他 Action 对该对象下单返回 `busy`，读不受影响；租约接口预留，默认不强制；
- 所有命令带 origin（模型 / action id），日志可归因。

### 10.8 失败与取消

- 调用链共享取消：父任务取消时，子调用一起取消，避免已停任务继续下发命令；
- 异常默认向上冒泡；库可用 `retry`/`catch` 包装；
- 后台任务根节点的异常由监督者记录、按策略重试/停止，并通知当前 holder；
- 席位级失败（`seat_taken_over`、`match_ended`、`game_disconnected`）由框架统一取消该席位全部任务，Action 不处理；
- 命令被游戏拒绝作为回执返回调用方，由 Action 决定后续。

### 10.9 后台任务的可见性

- 模型可查询在跑的任务、状态、最后错误；
- 启动/停止入口按 preset 决定可见性；
- 后台任务的全部命令带 origin，日志可归因。

### 10.10 加载与默认动作

内置 Action 不再特殊：与用户 Action 走同一个加载器，默认动作以“可同步的配置目录”形式存在。

```text
<home>/learning/
├── actions.json    # modules 入口清单 + default/tools 开关
└── actions/
    ├── __init__.py
    ├── default/    # 主仓维护，sync 时整体替换，自动扫描，.gitignore 忽略
    └── ...         # 用户入口与 helper
```

规则：

- `default/` 自动递归扫描并加载；用户 Action 只加载 `learning/actions.json` 的 `modules` 清单，未登记文件不执行；
- 用户入口按普通 Python 包 `actions.<name>` 导入，清单可写 `frontline.py`、`economy/income.py`；helper/子目录可用相对 import 共享；
- 没有 home 时（测试、脚本）以包内 default 目录为根，使用同一加载器；
- `learning/actions.json` 含 `default`、`modules`、`tools`；清单缺文件、非法路径或导入失败直接报错；
- `sync_actions` 用临时目录原子替换 `learning/actions/default/`，不碰用户文件与开关；想改默认动作就复制成新入口并登记；
- `.gitignore` 忽略 `actions/default/`；默认代码的版本跟主仓/MCP 走，不进 learning 历史；
- 唯一性只做必要限制：`id` 全局唯一（含禁用项）；工具名只需在**启用的工具**之间唯一，禁用项允许重名；
- 游戏逻辑只调用 EnginePort 公开能力；标准库可用于算法，禁止下载/网络/越权文件/权限/子进程/系统设置/绕过 EnginePort；
- 游戏 Action 默认 `requires_game=true`，MCP 在未进对局/进程未 ready 时直接返回 `not_in_game`，不连接引擎等超时；管理 Action 标记 `false`；`connect_seat` 对局前跳过身份探测。
- 迁移：旧 `<home>/actions/` 删除，扩展迁入 `learning/actions/`；`learning/actions.json` 增加 `modules` 入口；
- `register_match` 保存准备快照：`prepare_state.fingerprint` 变化重建 match/钥匙；仅席位名/端口变化原地更新；生成文件或引擎副本与 manifest 不符时拒绝；运行中拒绝变化。
- 模型可见文本写进 Action：`description` 是整体说明，`input_schema` 里每个参数写中文说明；生命周期工具的少量文案留在代码，不再需要“工具集与提示 JSON 严格 1:1”的校验；
- 生命周期工具不属于 actions 目录，也不参与动作开关。

需要放宽 `validate_action` 的同步限制，支持 async；事件订阅、工具暴露、后台声明仍是可选包装。

工具目录热更新（针对 Action 文件，不是对局中替换运行实例）：

- 服务端声明 `tools.listChanged`，提供显式 `reload_actions`；
- 构建新目录，替换每个运行时对新派发使用的 Action 映射；不关闭运行时、不取消运行实例；
- 发送 `notifications/tools/list_changed`；插件重新拉取 `tools/list`，各 preset 重新注册并 dispose 旧注册；
- 运行中的后台实例保持旧代码，只有新启动的实例使用新代码；
- 核心 Python 代码改动仍需重启 MCP。

### 10.11 Action 管理与 `EnginePort.actions`

Action 的生命周期是每席位的一等能力。`EnginePort` 持有可选的 `ActionHost`，只做委托，不 import `actions`；server 在创建席位运行时后挂载，Action 通过 `ctx.actions` 或 `ctx.port.actions` 使用同一对象。

```text
EnginePort.actions: ActionHost | None
ActionHost:
  start(action_id, payload=None, parent=None) -> instance
  stop(instance_id) -> instance
  list(include_finished=False) -> list[instance]
  get(instance_id) -> instance
```

实例记录至少含：`instance_id`、`action_id`、触发来源（`tool`/`event`/`action_call`/`start`）、父实例、状态（`pending`/`running`/`succeeded`/`failed`/`cancelled`）、开始帧与时间、结束帧与时间、结果摘要或错误。结果只保留可序列化摘要，不保留协程或大对象。

- 每次派发创建实例；同步 Action 返回结果并把实例记为 `succeeded`/`failed`；
- `background` Action 的工具调用立即返回 `{instance, status}`，实例继续运行；
- 调用 Action 本身就是启动，不另设通用 `start_action` 工具；
- 后台 Action 默认单例：同一 `action_id` 已有运行实例时返回 `already_running` 与现有实例；声明 `multi_instance` 才允许并存；
- `stop` 幂等；停父实例级联取消子实例；席位级失败取消该席位全部实例；
- 每席位隔离；运行实例始终可见，已结束实例保留最近 32 个（可配置）；
- 未挂载 host 时 `EnginePort.actions` 为 `None`，Action 直接使用时由调用方报明确错误，不静默降级；
- 模型侧只提供两个薄封装 Action：`list_actions`、`stop_action`；二者调用 `port.actions`，作为演示与最小控制面；
- 热更新只替换目录与新派发的实例，运行中的后台实例继续用旧代码；`reload_actions` 不再关闭运行时。

验收方法：

- L1：实例状态迁移、同步/后台返回形状、`stop` 级联、单例/多实例、保留上限、席位隔离、未挂载 host 的错误、两个薄封装的 schema 与转发；
- L2：假 EnginePort 下 `tools/list` 含两个封装；后台调用立即返回并出现在 `list`；`stop` 后状态为 `cancelled`；`reload_actions` 时运行实例存活，新派发使用新动作；
- L3：真机后台 Action 启动后模型可 `list_actions` 查看、`stop_action` 停止，命令不再下发。

## 11. 数据域

审计结论（2026-11，只读核对 proto/parser/Python）：

**已支持，勿再列为缺口**

- units：`weapon`、`target`（仅本机）、`passengers`、`passenger_types`（仅本机）、`inside_transport`、`mission`、`veterancy`、`deployed`、`deploying`；
- buildings：`garrison`、`being_repaired`、`is_primary_factory`；
- 运输内单位不进入列表但保留 ID；建筑驻军不进入单位列表；建筑任一实际占地格可见即整栋可见；
- meta：`match_scores`/`color_scheme` 仅赛后存在；`superweapons` 本机含充能、他方只给类型。

**本轮决策**

- 敌方内部状态置 `null`：`mission`、`veterancy`、`passengers`、`garrison`、`being_repaired`、`is_primary_factory`；`health`、`weapon`、`position`、`type_*`、`owner` 等外形可见信息保留；
- 暴露 `start_credits`、`is_human_player`（对局前即公开的玩家信息）；本机与 `players` 名单都返回；
- 暴露 `deployed`/`deploying`：来自 `UnitClass` 的 `Deployed`/`IsDeploying`，步兵恒 `false`；`undeploying` proto 有字段但 parser 未赋值，不导出；
- `destination`、`selected` 暂不导出，按需再加。

**Python 未暴露（低风险候选）**

- `destination`（FootClass 目的地）、`selected`；`tech_level` 字段存在但 parser 从未赋值，不能当模式用。

**native 未导出（留到 L3 评估）**

- 对局中 color/team/start_position/start_cell、地图名、模式、雷达状态、伪装/潜伏/探测标志；
- `PrerequisiteGroups.radar` 只是前置条件，不是玩家雷达状态；
- 颜色只有赛后 `MatchScore.color_scheme`，对局中 `House` 没有颜色字段；
- 伪装/潜伏只能用地图格 `visibility` 近似，无法区分“看不见”和“伪装”。

**地图语义**

- `visible` 表示当前绘制可见；`shrouded` 表示已探索，两者独立；未探索格只返回坐标与标志，其余 `null`；
- `visible=None` 只表示 proto 缺字段；对象可见性在缺字段时回退 `not shrouded`；
- `shroud_state` 是引擎遮蔽计数（负数已探索、`1` 遮蔽），不是三态枚举。

**L3 必验**

- 敌方裁剪、`health`/`weapon` 保留；
- 运输装车/卸车、驻军进入/撤离、建筑占地可见；
- `deployed`/`deploying` 在 MCV/基地车上的变化；
- `start_credits`/`is_human_player` 与对局前信息一致；
- 地图 `shrouded=true, visible=true`、未知格、`shroud_state` 边界；
- 若后续补 native：颜色/起始位置/雷达/伪装。

## 12. 隐私

- 读取是当前玩家视角，不是全知视图；不可见对象/格不进入列表；
- 敌方内部状态按 §11 置 `null`；外形可见信息保留；
- native raw proto 不直接暴露给上层。

## 13. 兼容与迁移

- `EnginePort` 保留现有查询接口，逐步迁移到 Action；
- `query_buildings` 有 16 个调用点，不做一次性大迁移；
- 旧工具在实施期间暂留，计划结束前删除。

## 14. 实施阶段与检查点

1. handoff 与 `seat_id`：启动脚本生成并写入，MCP 读取。
   - [x] 同一进程多次读取 `seat_id` 稳定；重启后变化。
2. 删除 host 独占、`epoch`、`rotate_seat`/`issue_key`、`connect_game`、`start_game`/`stop_game`/`get_game_status`；`get_current_match` 改名 `register_match`；`connect_seat` 不返回 key。
   - [x] 旧 key 被拒；同 session 重新 claim 幂等；DSH 队列在 claim 后清空。
   - [x] `register_match` 能复用存活进程的 `match_id`/`seat_id`。
   - [x] 钥匙说明出现在 `connect_seat` 描述与玩家/主持 role context。
3. 连接轴与错误码：`DISCONNECTED`、`game_disconnected`、`seat_not_bound`。
   - [x] 断线/恢复工具行为符合错误表。
4. 事件契约：列全 `EnginePort` 必须发出的事件并对齐 native。
   - [x] Action 所需事件无缺失，有测试。
   - 审计：现有 16 个事件已覆盖全部现有 Action；原生没有通用“普通单位受击”，雷达事件也不覆盖“首次发现普通敌方”，两者不进入本计划。
5. 帧时钟与等待原语：`wait_frames`/`frames()`，空闲零轮询。
   - [x] 多等待者共享一个帧源；取消后不再唤醒。
   - [x] 读取返回的 `frame` 与查询时点一致（含 `list_buildable`）。
   - native 没有帧事件，使用“有等待者才启动”的按需泵。
6. Action 运行时与加载：调度线程、统一 dispatch、组合、取消与监督、命令网关、`home/actions` 目录与 sync。
   - [x] 后台 Action 由事件启动；组合调用可用；席位失效时全部取消。
   - [x] 默认动作从 `learning/actions` 加载，`sync_actions` 只更新 `default/`，用户文件与开关不受影响。
   - [x] 修改动作文件后调用 `reload_actions`，模型下一轮看到新工具，无需重启 MCP/DSH；运行实例保留旧代码。
   - [x] 并发写由网关排序，不依赖 ra2yrcpp 队列顺序；读不加锁；解析与下发之间的同步段不 `await`；命令带 origin。
   - [x] `EnginePort.actions` 实例管理、单例/多实例、保留上限、`list_actions`/`stop_action` 薄封装。
7. Action 边界：校验顺序、回执、部分成功、目标竞态、坐标 presence、非 in_game 门禁。
   - [x] 每类行为有明确契约与测试；错误码见 `docs/actions/conventions.md`。
8. 数据域逐个补齐（§11）。
   - [x] 字段可用性明确，无静默 0/空；native 的 color/team/start/雷达/伪装按 §11 留到 L3。
9. 验收：按 §16 的 L1→L5 顺序执行。
   - [x] L1、L2 全绿（802 个 Python 测试、162 个插件测试、构建新鲜度通过）；
   - [ ] L3、L4 实机通过并归档证据；
   - [ ] L5 清理完成，旧机制无残留。

## 15. 预计改动范围

| 位置 | 用途 |
|---|---|
| `src/ra2yr_agent/mcp/` | `MatchRegistry`/`Seat` 去掉 host/epoch，加 `seat_id`、密钥语义 |
| `src/ra2yr_agent/engine_port/` | 帧时钟、一致读取、错误码、事件补齐 |
| `src/ra2yr_agent/actions/` | Action 抽象扩展（async、组合、后台、`id`）；默认动作目录 |
| `src/ra2yr_agent/learning/` | 旧加载器下线，迁移到 `learning/actions` + `modules` 清单 |
| 启动脚本与 handoff | 统一启动、`seat_id`/`match_id` 生成 |
| DSH 插件 | 队列清理、去掉 epoch/`release_host`、preset 可见性 |
| `src/ra2yr_agent/prompts/`、插件 `role.ts` | 钥匙机制说明与工具文案 |
| `docs/`、prompt、catalog | 工具增删与语义 |
| `tests/` | 身份、接管、断线、帧时钟、运行时、Action 契约 |

## 16. 验收

四层门禁，逐层通过后才进入下一层；任一层失败先修复，不跳过。离线项不得用实机结果替代，实机项不得用 mock 替代。

### 16.1 L1 离线单测（无进程、无游戏）

| 主题 | 断言 |
|---|---|
| handoff/`seat_id` | 格式、原子写、stale 识别；进程存活时 `register_match` 复用 `match_id`/`seat_id`，进程退出后生成新的 |
| 密钥 | claim 后旧 key 失效、新 key 可 claim；同 session 重复 claim 幂等；`get_seat_keys` 不轮换；displaced 错误形状 |
| 错误表 | 席位错误码（`seat_taken_over`/`seat_not_bound`/`seat_unknown`/`seat_key_invalid`/`match_ended`/`game_disconnected`）与 Action 边界错误码（`invalid_arguments`/`not_in_game`/`type_unavailable`/`target_unavailable`/`no_usable_units`/`cell_unavailable`/`command_failed`/`cancelled`）的 `structuredContent` 完整，`retryable`/`action` 正确 |
| 加载器 | `default/` 自动扫描；用户 Action 只加载 `learning/actions.json` 的 `modules`，按普通包 `actions.<name>` 导入，未登记文件不执行；清单缺文件/非法路径/重复/导入错误报错；id 重复报错；工具名只在启用集合内查重；无 home 用包内 default，有 home 严格只扫 `learning/actions`（缺 `default/` 用 `sync_actions` 播种） |
| sync | 原子替换 `learning/actions/default/`，用户文件与 `actions.json` 不变；失败时旧目录仍可用 |
| 帧时钟 | 假帧源：`wait_frames(10)` 在 `start+10` 返回；多等待者共享；取消后不再唤醒；空闲时帧源调用次数为 0 |
| 命令网关 | 单 worker；提交顺序即执行顺序；读不排队；origin 标记；对象租约接口预留，默认不强制，`busy` 不列入当前验收 |
| 统一入口 | tool/event/action_call/start 四种 trigger 进入同一逻辑；帧由 Action 用 `ctx.frames()`/`wait_frames` 自行消费，不是独立 dispatch trigger |
| 取消 | 父任务取消传播到子调用；席位级失败取消全部任务 |
| 热更新 | 新目录工具列表正确；运行实例保留旧代码，新派发用新代码 |
| ActionHost | 挂载/未挂载；实例字段与状态迁移；同步与后台返回形状；单例与多实例；保留上限 |
| 实例取消 | `stop` 幂等；父实例取消子实例；席位失败取消全部实例；已结束实例不能再停止 |
| 管理封装 | `list_actions`/`stop_action` 的 schema、转发与 preset 可见性；调用 Action 即启动 |
| 提示词 | `connect_seat` 描述和 role context 含钥匙机制文本 |

### 16.2 L2 集成（真实 MCP stdio + 假 EnginePort/reader）

- `initialize` 返回 `tools.listChanged: true`；
- `reload_actions` 后收到 `notifications/tools/list_changed`；
- 插件测试：收到通知后重新 `tools/list`、按 preset 重新注册、dispose 旧注册；allowlist 里被删的工具跳过并告警；
- 后台 Action：工具调用立即返回实例；`list_actions` 可见；`stop_action` 后实例为 `cancelled` 且子任务不再下发命令；
- `reload_actions` 时后台实例继续运行，新派发使用新文件；旧实例完成后仍可 `get` 到结果；
- `connect_seat` 成功后该会话通道队列清空；
- MCP 重启模拟：注册 → claim → 停 server（保留 handoff）→ 新 server `register_match` → 同一 `match_id`/`seat_id`；旧 key 失效，新 key 可 claim；
- 断线模拟：reader 抛连接错误 → `game_disconnected`，恢复后继续；
- 阶段变化/帧回退 → 帧缓存重置。

### 16.3 L3 实机单席位

1. `register_match` → `connect_seat` → `start_match`；
2. `query_*`、事件投递、`wait_frames` 正常；
3. 一个后台 Action（例如 `match_started` 后展开基地）自动执行并下发命令；
4. 命令网关在真实游戏下有序，后台 Action 与工具调用不互相覆盖；
5. 修改 `learning/actions/` 中的动作文件 → `reload_actions` → 下一轮模型看到新工具，MCP 进程不变；
6. `stop_match` 后进程/端口/handoff 清理干净。

### 16.4 L4 实机双席位

1. 两席位各自 `connect_seat`、`start_match`；
2. 事件按目标投递，不串席；
3. 接管：第二会话 claim seat 1 → 旧会话得到 `seat_taken_over`，旧后台任务全部停止，新 key 可用；
4. 停掉一个游戏进程 → 该席位 `game_disconnected`，另一席位不受影响；
5. 对局结束 → `match_ended`、任务取消、可重新注册；
6. `sync_actions` 只更新 `learning/actions/default/`，用户文件与开关保留。

### 16.5 L5 收尾门禁

- 全仓 grep 旧工具名、`epoch`、`release_host`、`connect_game`：代码、文档、prompt、插件、测试都无残留；
- 文档同步：`docs/runtime/game-process.md`、`docs/actions/README.md`、`docs/plugin/README.md`、`docs/architecture.md`；
- `python3 -m unittest discover -s tests`、插件测试、`CI_DIFF_BASE=main ./scripts/check-ci.sh`、`git diff --check`；
- 验收进程、端口、临时 HOME、handoff、证据目录全部清理。

### 16.6 环境与证据

- 离线使用临时 `RA2YR_AGENT_HOME`，不触碰真实家目录和配置；
- 实机使用两套独立准备目录、独立端口；验收前记录进程/端口基线，结束后对照清理；
- 证据放 `local/evidence/<日期>-<主题>/`（日志、测试输出、工具列表前后对比），实机项标注已验证/未验证；
- L3/L4 需要实机窗口时由使用者配合执行，离线部分先行完成。

### 16.7 只能实机确认的

- ra2yrcpp 并发请求的真实时序；网关只负责把顺序固定，不验证原生排序；
- DSH 收到 `list_changed` 后模型上下文中的工具确实更新；
- native 帧事件是否可用；不可用时验证按需泵路径；
- Python 线程取消只在 `await` 点生效，确认没有“卡死但停不掉”的路径。

## 17. 非目标

- 不定义具体操作 Action（建造、交战策略等）的语义；
- 不做全知视图；
- 不引入长期快照仓库、revision、stale；
- 不做跨席位 Action 调用；
- 不决定 native 是否新增 `PlayerView`。
