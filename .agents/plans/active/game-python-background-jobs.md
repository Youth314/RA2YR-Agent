# game_python 后台作业与席位写入租约

> 所属分支：`feat/game-python-jobs`（从 `feat/event-runtime-python` 切出；若该分支已合并，则从 `main` 切出）
> 基线提交：`69ddecf`（`feat/event-runtime-python`，Actions 层已退役、事件账本已落地）
> 状态：`drafts/`，实施前需移入 `active/`

## 1. 目标与边界

### 1.1 目标

1. 让 `game_python` 的调用体验与 DSH `bash` 一致：
   - 前台调用按 `timeout_s` 等待；超时后**不杀脚本**，转为后台运行并返回 job id（promoted）。
   - `run_in_background=true` 立即返回 DSH job id。
   - 脚本输出增量进入作业输出；模型用现有 `job_output`/`job_kill`/`job_list` 读取、终止、查看。
   - 作业完成由 `tool-jobs` 发完成通知，空闲 Agent 被唤醒；前台等待已收走的结果不重复通知。
2. 所有 `game_python` 运行有 30 分钟硬上限，避免后台脚本永久占用席位。
3. 引入每席位写入租约：读不加锁；写按“语义流程”串行；脚本可用 `game.exclusive()` 圈定跨多个 RPC 的不可插入段。
4. 输出有界，溢出只标记 `lossy`，不补偿；不实现 spill 文件。
5. 修复当前 `game_python` 的生命周期缺口：`stop_match`、`match_ended`、`connect_seat`、`MCPServer.close()`、`reset`、TTL 都要正确取消/释放。
6. 文档、提示词、测试同步；保持现有同步 `game_python` 工具对非 DSH 客户端可用。

### 1.2 非目标

- 事件 handler 自由回调（用户在后续独立计划中实现）。本计划只提供 handler 可复用的写入租约接口与契约。
- 多 worker / 多活动 run / 只读脚本与前台写入并行。
- spill 文件、MCP tasks/progress、协议通道从 stdout 拆出、强安全沙箱。
- 重新引入 Actions 层或任何独立游戏工具。

## 2. 当前代码事实（实施前必读）

- MCP 固定发布 6 个生命周期工具 + `game_python`（[catalog.py](../../src/ra2yr_agent/mcp/catalog.py)）。`game_python` 是唯一游戏操作入口。
- `GamePythonRunner`（[game_python.py](../../src/ra2yr_agent/mcp/game_python.py)）按 client 持有 worker；worker 进程常驻、单线程顺序执行一次一个 run；当前 `run()` 同步等待，超时杀 worker、命名空间丢失。
- `_rpc` 目前以 `method.startswith("commands.") or method in _WRITE_UI` 判定“写”，写结果经 `_normalize_write` 归一为 `{submitted, executed, changed, reason, dropped, details}` 回执（[command_receipts.py](../../src/ra2yr_agent/mcp/command_receipts.py)）。`_RESET_BEFORE` 命令会先 `ui_right_click` 并等帧。
- `_rpc` 在独立线程执行，`rpc_timeout` 当前等于 `timeout_s`；worker 的 `Rpc.call` 用 `select` 等待，超时后继续下一 RPC，存在迟到回复错配风险。
- worker 用 `StringIO` 捕获 stdout/stderr，只有结束时一次性返回；协议与用户输出共用 `sys.__stdout__`（[game_python_worker.py](../../src/ra2yr_agent/mcp/game_python_worker.py)）。
- 事件机制：`EventHub` 每会话有事件账本，`events.subscribe/poll/mute`；当前没有 handler 回调（[events.py](../../src/ra2yr_agent/mcp/events.py)）。
- `EnginePort` 的读路径由 `_reader_lock` 保护；`_production_lock` 保护生产 read-modify-write；C++ 的 `ui_sequence_queue` 已把每个 UI job（单条命令或 `ui_sequence`）逐个在 game loop 执行（[commands_game.cpp](../../vendor/ra2yrcpp/src/commands_game.cpp)）。因此**原语级**已有串行化；缺口在 Python 侧多步流程和未来 handler 的并发写。
- DSH 预设已挂载 `tool-bash`、`tool-jobs`，`ra2yr-tools` 当前只发布 `connect_seat` 与 `game_python`（[cordis.patch.yml](../../harness-plugins/dsh/dsh-ra2yr-agent/cordis.patch.yml)）。`ctx.jobs` 提供通用 job、`job_output/job_kill/job_list` 与完成通知。
- DSH 的 MCP 客户端不支持 MCP tasks/progress；每条 MCP 工具调用有 `toolCallTimeoutMs`（默认 180s，见 [config.ts](../../harness-plugins/dsh/dsh-ra2yr-agent/src/config.ts)）。

## 3. 总体架构

```text
模型
 └─ mcp__ra2yr__game_python（DSH 适配器，见 §7）
      ├─ 调 MCP: game_python_start / read / cancel / current（内部工具，见 §6）
      ├─ 登记 DSH job: ctx.jobs.start({kind:'game_python', owner, ...})
      ├─ 轮询 read → job.append(delta)
      ├─ 前台: ctx.jobs.wait(timeout) → 正常结果 / promoted
      └─ 后台: 立即返回 job id
模型
 └─ job_output / job_kill / job_list（DSH 原生，不改）
```

职责边界：

- **DSH `ctx.jobs`**：job id、状态、owner、输出环形缓冲、wait、kill、remove、完成通知、空闲唤醒、`tool-jobs` 的模型面工具。适配器不得再实现一套。
- **MCP**：run 句柄（start/read/cancel/current）、worker 生命周期、输出缓冲与游标、写入租约、超时/取消、席位生命周期、游戏 RPC。
- **模型**：仍只看到 `game_python` 抽象；后台作业复用 `job_*`。

关键不变量：

1. 每席位最多一个活动 run；第二活动 run 请求返回 `run_active`。
2. `game_python_start/read/cancel/current` 必须快速返回；不能把整个脚本等待挂在一次 MCP 调用上。
3. 输出帧一定先于该 run 的 `result`；父进程读到 `result` 前先消费完之前所有输出。
4. 适配器在 resolve job 的 `done` 之前完成最后一次 `read` 与 `job.append`。
5. 只有 run 的在途 RPC 处理线程结束后，才释放 run 的写入租约并把 run 标为终态；无法在宽限内结束时置席位为 poisoned（`seat_closed`）。
6. 读 RPC（`observe.*`/`clock.*`/`events.*`/`groups.*`/`docs.*`/`ui.sidebar_cameos` 等）不获取写入租约。
7. 租约只隔离其他 Python 写入者，不冻结游戏；读-决策-写之间游戏状态仍会变化。

## 4. 席位写入租约（SeatWriteGate）

### 4.1 API 与语义

新增 `src/ra2yr_agent/seat_lease.py`：

```python
class SeatBusyError(RuntimeError):
    owner: str
    holder: str
    since: float

class SeatClosedError(RuntimeError): ...

class SeatWriteGate:
    def acquire(self, owner: str, *, timeout: float = 0.0) -> None
    def release(self, owner: str) -> None
    def release_all(self, owner: str) -> None
    def close(self) -> None
    def poison(self, reason: str) -> None
    def snapshot(self) -> dict[str, object]
    @contextmanager
    def flow(self, owner: str, *, timeout: float = 2.0): ...
```

- 每席位一个 gate；owner 是字符串 token（`run:<run_id>`、未来的 `handler:<id>`）。
- 可重入：同一 owner 再次 acquire 只增加 depth；`release` 减 depth，归零释放并唤醒等待者。
- 非 owner 等待 `timeout` 秒；超时抛 `SeatBusyError(owner, holder, since)`；`timeout=0` 立即失败。
- `close()` 拒绝新 acquire（抛 `SeatClosedError`），不强制打断当前 owner；等待者被唤醒。
- `poison(reason)` 关闭 gate 并记录原因；用于“在途写无法确认结束”的席位。
- 等待时不得持有 `_production_lock`/`_reader_lock`/`EventHub._lock` 等锁。
- 宿主：`matches.Seat` 增加 `write_gate: SeatWriteGate = field(default_factory=SeatWriteGate, repr=False)`；`MatchRegistry.retire()` 关闭；`MCPServer` 无 registry 时使用服务器级 fallback gate。
- runner 只释放自己的 run 租约，不关闭 seat gate；gate 随 seat 退休/服务关闭而关闭。

### 4.2 写方法分类

把当前 `_WRITE_UI` 与 `is_write` 逻辑移到 `game_python_spec.py`（或单独的 `write_methods.py`），所有入口共用：

- **gated 写**（需写入租约）：
  - `commands.*`（全部）；
  - `ui.select`、`ui.click`、`ui.click_object`、`ui.set_mode`、`ui.command`、`ui.sidebar_tab`、`ui.sidebar_cameo`、`ui.right_click`、`ui.superweapon`、`ui.superweapon_click`、`ui.beacon_place`、`ui.beacon_select`、`ui.beacon_delete`、`ui.path_loop`、`ui.area_guard`、`ui.sequence`；
  - 仍可经 `_dispatch` 调用的旧/调试写：`orders.*`、`production.produce|control|place`、`buildings.*`（写方法）、`beacons.*`、`superweapon.*`（`Debug` 命名空间通过同一组 RPC 方法，不单独前缀）；
  - 保守：`ui.sidebar_cameo` 即使 `item_type=-1` 也按写处理（实现简单）。
- **不 gated 的读/本地操作**：`observe.*`、`clock.*`、`docs.*`、`events.*`、`groups.*`、`notify`、`capabilities`、`ui.sidebar_cameos`、`production.place_query`。
- **回执归一**（`_normalize_write`）只覆盖公开 `commands.*` + 当前 `_WRITE_UI`，与现有行为一致；旧/调试写被 gated 但不改变返回结构。
- 单一函数 `gate_write(method) -> bool` 和 `receipt_write(method) -> bool`；测试遍历 `method_table()` 与 `_dispatch` 分支，保证没有遗漏。

### 4.3 与 runner 的集成

`_rpc` 在 `_dispatch` 之前：

1. 若 `gate_write(method)`：
   - 若 run 已持租约（`exclusive=True` 且已首次获得）→ 直接执行。
   - 否则尝试 `gate.acquire(run_owner, timeout=GATE_WAIT_S)`（`GATE_WAIT_S=2.0`）。
   - `SeatBusyError`/`SeatClosedError`：
     - `receipt_write` 方法返回 `receipt(submitted="none", executed="none", reason="seat_busy" / "seat_closed", ...)`；
     - 非回执写方法抛 `GamePythonError`（worker 侧得到异常字符串）。
   - 成功且 `exclusive=True` → 记录 `run_lease_held=True`，直到 run 终态释放。
   - 成功且 `exclusive=False` → 在本次 RPC 结束的 `finally` 中 `release`。
2. `exclusive=True` 的首次写才升级；只读 run 永不获取。`exclusive=False` 仅保证单 RPC 原子。
3. `_reset_ui` 在 `_dispatch` 内、写 RPC 的租约之后执行，因此被覆盖。
4. 释放时机：run 终态且无在途 RPC 后 `release_all(run_owner)`；`close`/取消/硬超时/换席同理；在途 RPC 未结束时不得释放（见 §5.7）。
5. 同步 `game_python` 工具等价于 `exclusive=True` 的 run。

### 4.4 `game.exclusive()`

worker 增加上下文管理器：

```python
with game.exclusive(timeout=2.0):
    ...  # 多个 game.* 调用
```

- `__enter__` 调内部 RPC `seat.acquire`；`__exit__` 调 `seat.release`（异常也释放）。
- `seat.acquire` 由父进程当前活动 run 代理：返回 `{acquired: true}` 或 `{acquired: false, owner, since}`；worker 在 false 时抛 `SeatBusy`（Python 异常，带 holder/since），不把它变成回执。
- 重入与 run 租约：
  - 父进程维护 `run_lease_held` 和块的 depth。`exclusive=True` 且未持有 run 租约时，进入块先获取一次 run 租约，再获取一次块 depth（同一 owner depth=2）；块退出释放块 depth（depth=1，run 租约继续到 run 结束）。
  - `exclusive=True` 已持有 run 租约时，进入块只加块 depth，退出减回原 depth。
  - `exclusive=False` 时，块只持有块 depth，退出归零释放。
  - run 终态统一 `release_all(run_owner)`。
- 不提供跨 `game_python` 调用的锁句柄；run 结束统一释放，避免崩溃遗留。

### 4.5 并发保证与边界

- 保证：同一时刻最多一个 owner 处于 gated 写流程；每个 `commands.*` RPC 内部多步不会被其他 owner 插入；`game.exclusive()` 范围内的多个 RPC 不被插入。
- 不保证：读之间、读写之间的状态一致性；读-决策-写（TOCTOU）仍由脚本在写前重新观察/校验。
- 现有 C++ UI 队列继续保证单个 UI job 原子；本 gate 保护“Python 语义流程”的粒度。
- 未来事件 handler 契约：任何发出 gated 写的 handler 必须以 `owner="handler:<id>"` 使用 `seat.write_gate.flow(...)`；读 handler 不需要；不得在持有 `EventHub._lock` 时等待 gate；拿不到 gate 时按事件策略 fail-fast 或排队。接口与测试在本计划中提供，handler 调度本身不在本计划实现。
- 锁序固定：`gate` → `_production_lock` → `_reader_lock`。gate acquire 必须在进入端口前完成；`game.exclusive` 等待期间不得持任何其他锁。

### 4.6 gate 测试

新增 `tests/test_seat_lease.py`：重入/嵌套、跨线程互斥、超时错误、`release_all`、close/poison、等待不持其他锁、`flow` 异常释放；模拟 handler owner 与 run owner 的互斥；只读 RPC 不被阻塞。

## 5. MCP 执行层

### 5.1 worker 协议

父→worker（逐行 JSON，stdin）：

- `{"type":"init","workspace":"/abs/path"}`（保持）。
- `{"type":"run","run_id":"<opaque>","code":<str|null>,"file":<str|null>}`（去掉当前 `rpc_timeout`）。
- 不在协议内做逐 RPC 超时；由父进程拒绝迟到回复。

worker→父（stdout）：

- `{"type":"ready","pid":<int>,"python":"<version>"}`：init 完成后发送；父进程最多等 5 秒，超时杀 worker。
- `{"type":"rpc","id":<int>,"method":"...","params":{...}}`（保持）。
- `{"type":"output","run_id":"<id>","seq":<int>,"stream":"stdout"|"stderr","text":"..."}`：`seq` 每 run 从 1 单调递增；单个 `text` ≤ 64KiB（按字符，必要时拆分）；`ensure_ascii=True`；空文本不发。
- `{"type":"result","run_id":"<id>","ok":<bool>,"exception":<null|{type,message,traceback}>}`：**不再包含 stdout/stderr**；所有 output 帧必须先于 result 写出。

worker 改动：

- 用线程安全的 `_Emitter` 替换 `StringIO`；实现 `write/flush/writelines`、`encoding/errors/isatty` 等最小属性；`write` 分块发送 output 帧；在 run 结束、发送 result 前 flush。
- `Rpc`：删除 `select`/`timeout` 逻辑；只做请求/回复；不因超时继续下一个调用。父进程杀 worker 即可终止阻塞读取。
- `main`：init 后发送 ready；结果不回传输出；`result` 只含异常；保留 `namespace`、`__file__`、`sys.path`、audit hook。
- 仍已知的边界：用户代码直接写 `sys.__stdout__`/fd 1 会污染协议；本计划不修，文档说明。audit hook 不能阻止线程；用户线程在 run 结束后写的帧按 run_id 丢弃并记录。
- 父进程对非 JSON 行、超大单行、未知 frame 的处理：标记 worker 协议错误，杀 worker，run 以 `error/WorkerExited` 或 `error/ProtocolError` 终态；stderr 环形缓冲带入 detail。

### 5.2 worker 进程管理

- `Popen(..., start_new_session=True, stderr=PIPE)`；保存 stdout reader 线程；stderr 单独线程写入有界环形缓冲（保留最后 8KiB）。
- `close()`：发送终止信号给进程组（`os.killpg`，POSIX），等待有界（如 2s），失败再 `SIGKILL`，关闭流；幂等。
- 启动失败/ready 超时：杀进程组、清理线程、抛错；启动耗时计入 run 的硬上限。
- 空闲 TTL 只在无活动 run 时由 `_ensure` 检查；TTL 到期关闭 worker，下次 start 重建。终态记录保留与 worker 是否存活无关（输出在父进程）。

### 5.3 RunRecord 与状态机

每个 runner 维护：

```text
active_run: RunRecord | None
terminal_runs: dict[run_id, RunRecord]     # 有界保留
request_ids: dict[request_id, run_id]      # 幂等与恢复
```

`RunRecord` 字段（建议 dataclass）：

- `run_id`（不透明字符串，建议 `secrets.token_hex(8)`；服务生命周期内不复用）
- `request_id`（客户端提供的幂等键，可空）
- `status`：`running | ok | error | timeout | cancelled`
- `started_at`/`ended_at`（monotonic + wall clock 可选）
- `code_hash`/`file`（日志/诊断；不必存完整代码）
- `exclusive`、`run_lease_held`、`gate` 引用
- `exception`（结构化 `{type,message,traceback}` 或 null）
- `chunks: deque[OutputChunk]`（`seq/stream/text`），`first_seq`，`last_seq`，`text_size`
- `terminal_event: threading.Event`（读等待用）
- `closing`/`cancelled`/`timed_out` 标志
- `rpc_active`（是否有在途 RPC 处理线程）、`supervisor` 线程
- `stderr_tail`
- `worker_generation`

状态转换：

```text
(no run) --start--> running --result ok--> ok
                         |--result error--> error
                         |--hard cap/kill--> timeout
                         |--cancel--> cancelled
                         |--worker EOF--> error (WorkerExited)
```

- 终态只设置一次（first-wins）。
- 终态后把 active_run 清空，放入 terminal_runs（超过容量淘汰最旧）；terminal_runs 过期（默认 600s）后 read 返回 `run_unknown`。
- `reset` 不拒绝终态；有活动 run 时返回 `run_active`。reset 关闭 worker（清命名空间）后启动新 worker；旧终态记录可清除。

### 5.4 start

`GamePythonRunner.start(*, code, file, reset=False, exclusive=True, request_id=None) -> dict`：

1. 校验 `code`/`file` 二选一、file 在工作区内；解析 workspace 相对路径（同当前逻辑）。
2. 若 `request_id` 已映射到运行中/保留中的 run → 返回该 run 的 `{run_id,status}`（不重启、不重复执行）。
3. 若有活动 run → 抛 `RunActiveError(run_id)`（MCP 映射为 `run_active`）。
4. `_ensure(reset)`：无活动 run 时按 TTL/reset 重建 worker；启动失败抛错。
5. 创建 `RunRecord`，分配 run_id；写入 `run` 帧；启动/复用 supervisor 与看门狗；返回 `{run_id, status:"running", workspace}`。start 不等脚本执行。
6. `exclusive` 只影响写租约策略（§4.3），不改变执行。
7. 硬上限 1800s 从 start 开始计时；`max_runtime_s` 为 runner 构造参数（默认 1800，测试可设小值）。看门狗到点杀 worker、置 `timed_out`；supervisor 完成终态处理。

### 5.5 read

```text
game_python_read(run_id, cursor=0, max_bytes=65536)
```

- `cursor` 是**chunk 序号**（绝对、单调）：读取 `seq >= cursor` 的 chunk；不消费、可重试、幂等。
- 返回：
  ```json
  {
    "run_id": "...",
    "chunks": [{"seq": 1, "stream": "stdout", "text": "..."}],
    "next_cursor": 2,
    "eof": false,
    "status": "running",
    "exception": null,
    "lost": false,
    "workspace": "...",
    "reset": false
  }
  ```
- `next_cursor` = 最后一个返回 chunk 的 `seq+1`；没有返回则等于传入 cursor（若 cursor 超尾，收敛到 `last_seq+1`）。
- `lost=true` 当 `cursor < first_seq`（旧 chunk 已被缓冲淘汰）；此时从 `first_seq` 开始返回，`next_cursor` 为最后返回 `seq+1`。适配器据此设 `gapBefore`。
- `max_bytes` 是返回文本总字符预算（默认 65536，最大 262144）；chunk 不拆分；若首个 chunk 超过预算仍返回该 chunk 并受单 chunk 上限约束。
- `eof=true` 当 run 已终态；即使 `eof=true` 且本次带 chunk，调用方也要消费到无新 chunk 才能视为读完。终态后 `status/exception` 可直接返回。
- 读终态 run：允许在保留窗口内读；未知/过期返回 `run_unknown`。
- 空 run_id/类型错误由 schema 拒绝。

### 5.6 cancel / current

- `cancel(run_id, reason=None)`：
  - 未知 run → `run_unknown`；
  - 已终态 → `{run_id, outcome:"already-finished", status}`；
  - 运行中 → 置 cancelled 标志、杀 worker/进程组；等 supervisor 处理完在途 RPC 后置终态 `cancelled`；返回 `{run_id, outcome:"cancellation-requested", status:"running"}`。幂等。
- `current()`：返回当前活动 run 的 `{run_id, request_id, status, started_at, ...}`；无活动时返回最近终态 run（保留窗口内）或 `{run_id:null}`。用于 start 响应丢失后的恢复。
- 取消后命名空间丢失（worker 被杀），文档说明；不自动重放。

### 5.7 RPC 执行、超时与在途写

- supervisor 从 stdout 行队列读取；遇到 `rpc` 时启动/复用一个 RPC 处理线程执行 `_rpc`；worker 在收到回复前不会推进，supervisor 等待该线程结束再继续。
- 每个 RPC 有 `rpc_timeout_s`（默认 120，runner 构造参数），用 watchdog/计时器计时；到点：
  1. 标记 run 失败（exception `{type:"RpcTimeout", message:"..."}` 或 timeout），杀 worker 进程组；
  2. **不立即释放租约**：等在途 RPC 线程返回；返回后释放、置终态。
  3. 在途 RPC 超过宽限（默认 5s）仍未返回：调用 `gate.poison("in-flight write")` 并把 runner/席位标记 `seat_closed`；不释放/不复用 gate；后续 start 返回 `seat_closed`，需要停止并重新注册/启动对局以获得新 seat/gate（单纯 `connect_seat` 重绑不清除 poison）。终态在宽限结束后可返回 `failed`/`seat_closed`；DSH job 相应失败。
- 取消/硬超时/close 也遵循同样原则：杀 worker 后等待在途 RPC 返回再释放 gate；不能确认就 poison。
- 删除 worker 侧的 RPC 超时（避免迟到回复被下一次 RPC 读错）；所有 RPC 超时由父进程负责。
- 父进程收到 RPC 结果后写回 worker：`{"ok":true,"result":...}` 或 `{"ok":false,"error":"..."}`；worker 的 `Rpc.call` 保持字符串错误；`seat.acquire/release` 用成功结果传递 acquired 状态。
- worker 退出/EOF：若未收到 result，按 cancelled/timed_out/WorkerExited 分类；stderr 尾部进入 exception.message 或 detail；等在途 RPC 返回后释放 gate 并终态。

### 5.8 同步 `game_python` 兼容层

- 保持现有输入 schema（`code`/`file`、`timeout_s` 1–120 默认 30、`reset`）和结果字段（`status`=ok/error/timeout、`stdout`、`stderr`、`exception`、`last_call_may_have_submitted`、`workspace`、`reset`），供测试/非 DSH 客户端使用。
- 实现：`start(exclusive=True)` → 等终态或 `timeout_s`；超时则 `cancel`/杀 worker，返回 timeout（`last_call_may_have_submitted=true`）；正常/错误从 chunks + result 组装 stdout/stderr/exception。活动 run 存在时返回 `run_active`。
- 不把同步调用作为后台作业的等待路径；DSH 适配器使用内部工具。

### 5.9 生命周期清理

| 事件 | 对 runner/run 的动作 | 对 gate | 对 DSH job |
| --- | --- | --- | --- |
| `connect_seat` 换席/重绑 | 关闭 previous/client 的 runner；取消活动 run；等在途 RPC | 正常释放旧 run 租约；若 poison 则 seat gate 已关闭，需重建 seat | 适配器轮询读为 cancelled/failed；job 结算 |
| `stop_match` | 对该 match 所有 seat 的 holder 关闭 runner（在 `registry.stop` 前后均可，建议 stop 前取消避免写停服中的游戏） | 释放 run 租约；不关闭 seat gate | job 结算 |
| `match_ended` 通知 | 通知 holder 后关闭其 runner；`_bound_seat` 后续返回 match_ended | 释放 run 租约 | job 结算 |
| `register_match` 替换/retire 旧 match | 关闭旧 match 所有 seat 的 runner | `MatchRegistry.retire` 关闭 gate | job 结算 |
| `MCPServer.close()` | 先关闭所有 runner（取消 run、杀进程、等在途 RPC），再关 router；有界等待 | 关闭 seat/fallback gate | 连接断开/轮询失败，job failed/cancelled |
| `reset` | 仅无活动 run 时允许；关闭 worker 后重建 | 保留 gate | 不适用 |
| TTL | 仅无活动 run 时关闭 worker | 不变 | 不适用 |
| 取消/硬超时 | 杀 worker；等在途 RPC；终态 | 终态后释放或 poison | job killed/failed |
| 插件重载/连接断开 | 适配器 `ctx.effect` 清理轮询并调用 cancel；MCP 子进程退出会杀 worker | 随子进程/seat 结束 | `done` 有界 settle |

实现要求：

- `server._drop_game_python(client)` 改为“取消并关闭 runner（有界）”；新增 `_drop_game_python_for_seats(seats)` / `_drop_game_python_for_match(match)`。
- `_notify_seat` 的 `match_ended` 分支先发送通知，再关闭 runner。
- `_match_lifecycle` 的 `stop_match` 先收集 match seats/holders，关闭对应 runner，再调用 registry.stop。
- `MCPServer.close` 顺序：关闭 runner（先取消 run）→ router.close → 其他清理；关闭期间不再接受新的 start（runner 标记 closing）。
- gate 关闭点：`MatchRegistry.retire`（seat 销毁）与 `MCPServer.close`（fallback/全部 seat）；`stop_match` 不关闭 gate（允许重启）。
- `poison` 后被关闭的 gate 不得复用；新 start 返回 `seat_closed`；重启对局/重新注册会创建新 seat/gate。

## 6. MCP 工具、server 与 catalog

### 6.1 工具表

`SYSTEM_TOOLS` 增加 4 个内部工具（连同现有 `game_python` 共 5 个；总工具 6+5=11）：

- `game_python`：现有同步兼容工具，schema/返回不变。
- `game_python_start`：启动 run。
- `game_python_read`：按 cursor 读取。
- `game_python_cancel`：取消。
- `game_python_current`：恢复/查询当前 run。

内部工具不加入 `ra2yr-tools` 的发布 allowlist；DSH 适配器通过 `connection.call/callAs` 调用。`tools/list` 仍列出它们（其他 MCP 客户端可见），文档标注内部/管理用途。

### 6.2 schema（精确）

`game_python_start`：

```json
{
  "type": "object",
  "properties": {
    "code": {"type": "string"},
    "file": {"type": "string"},
    "reset": {"type": "boolean", "default": false},
    "exclusive": {"type": "boolean", "default": true},
    "request_id": {"type": "string", "minLength": 1}
  },
  "additionalProperties": false
}
```

返回 `{run_id, status:"running", workspace, reset}`。`code`/`file` 二选一由执行层校验（schema 无法表达）。

`game_python_read`：

```json
{
  "type": "object",
  "properties": {
    "run_id": {"type": "string", "minLength": 1},
    "cursor": {"type": "integer", "minimum": 0, "default": 0},
    "max_bytes": {"type": "integer", "minimum": 1, "maximum": 262144, "default": 65536}
  },
  "required": ["run_id"],
  "additionalProperties": false
}
```

返回见 §5.5。

`game_python_cancel`：`{run_id: string, reason?: string}`，返回 `{run_id, outcome, status}`。
`game_python_current`：无参数，返回 `{run_id: string|null, request_id?, status?, started_at?, ...}`。

### 6.3 错误与 isError

- 新增/使用 `ToolError` 码：
  - `run_active`（retryable=true, action="wait_or_cancel"；消息含活动 run_id；适配器可用 `current` 查详情）
  - `run_unknown`（retryable=false, action="stop"）
  - `seat_closed`（retryable=false, action="restart_match"；poison/seat 退休）
  - 现有 `invalid_arguments`、`not_in_game`、`game_disconnected`、`seat_not_bound` 等保持。
- `game_python_start/read/cancel/current` 的控制错误走 `ToolError` → MCP `isError:true`；run 自身终态（`error`/`timeout`/`cancelled`）在 `read` 返回中作为数据，**不**设置 `isError`（否则适配器会把脚本失败当成控制调用失败）。
- 同步 `game_python` 保持现状：`status` 为 `error`/`timeout` 时 `isError:true`。
- 实现 `_dispatch_tool` 的 `failed` 判定按工具名区分，不能一律用 `value.status in {error,timeout}`。
- worker 侧写错误继续用回执（`reason=seat_busy/seat_closed/command_failed`）；`game.exclusive` 的失败是 worker 异常，不转回执。
- `command_receipts._REASON_ORDER` 加入 `seat_busy`、`seat_closed`（用于合并与排序）。

### 6.4 server 改动

- 新增 `_game_python_control(name, arguments, client, workspace)`；`_dispatch_tool` 在 system 分支按 name 分派（同步 `game_python` vs 控制工具）。
- `_game_python`（同步）保留现有校验与 `_require_game`；内部改为调用 runner.start + wait。
- runner 查找/创建：`_runner_for(client, workspace)` 逻辑沿用 `_game_runners` 键（client）、port/workspace 变化时关闭旧 runner；`GamePythonRunner` 构造参数增加 `gate`（seat gate 或 fallback）。控制工具 `read/cancel/current` 不要求 workspace；`start` 需要。
- `_game_python`/`start` 先 `_require_game(client)` 与 `_port(client)`（保持现有行为：无对局时不启动 worker）。
- `_game_python` 的 `_seat_lock` 只保护 runner 创建/查找和同步等待的串行；不要把整个后台 run 放在锁内；控制工具应快速返回。`SessionRouter` 已按会话串行工具调用。
- `catalog.py`：加入 4 个工具定义与 `SYSTEM_NAMES`；输入 schema 使用 `tool_input_schema`（提示词源文件补充 description/parameters）。
- `_dispatch_tool` 的结果：`structuredContent` 保留（读的 chunks 列表不能作为顶层 structuredContent，MCP schema 要求 record；把 chunks 放在 `{run_id, chunks, ...}` record 内）；`content` 为 JSON 文本。
- 生命周期清理见 §5.9；`_port`/`_seat_port` 附加 seat gate。

### 6.5 测试（server/catalog）

- `tests/test_mcp_server.py`：工具列表包含 11 个；控制工具分派；`run_active`/`run_unknown`/`seat_closed`；`read` 的 isError 语义；同步工具兼容；`stop_match`/`match_ended`/`connect_seat`/`close` 关闭 runner；workspace 变化重建 runner；standalone server 无 registry 的 fallback gate。
- `tests/test_matches.py`：Seat 带 gate；`retire` 关闭；`stop` 不关闭；替换 match 关闭旧 gate。
- `tests/test_command_receipts.py`：seat_busy/seat_closed reason 排序与合并。

## 7. DSH 适配器

### 7.1 组合位置

- 新文件 `harness-plugins/dsh/dsh-ra2yr-agent/src/game-python.ts`，`package.json` 增加 `./game-python` export 与 `@deepseek-ai/dsh-jobs` peerDependency。
- `cordis.patch.yml` 在预设 `plugins` 内、`tool-jobs`/`ra2yr-tools` 之后新增一行：

  ```yaml
  - id: ra2yr-game-python
    name: 'dsh-ra2yr-agent/game-python'
  ```

- `ra2yr-tools.config.tools` 删除 `game_python`（保留 `connect_seat`）；适配器注册同名公开工具 `mcp__ra2yr__game_python`。这样模型仍看到同一个名字，且不会出现重复注册/整代工具回滚。
- 适配器不发布 `game_python_start/read/cancel/current`；它们只由适配器调用。
- 若 `ctx.jobs` 不可用：不发布工具并记录错误日志（预设已挂 `tool-jobs`，这是组合错误）。`inject` 需要 `tools`、`ra2yrConnection`、`jobs`；使用 `ctx.inject(['jobs'], ...)` 参考 `tool-bash`。
- 不新增 system prompt section；如需，必须加入 `sections.ts` 的 `TOOL_SECTIONS`。游戏的用法约定放服务端 `mcp:ra2yr` 指令与工具描述。

### 7.2 工具 schema 与描述

公开工具 `mcp__ra2yr__game_python`，参数：

- `code?: string`、`file?: string`（二选一）
- `timeout_s?: number`：前台等待预算，默认 120，范围 1–600；后台时忽略。
- `reset?: boolean`：默认 false。
- `run_in_background?: boolean`：默认 false。
- `exclusive?: boolean`：默认 true（写租约策略，见 §4）。
- `description?: string`：可选；job label，默认取 `file` 或代码首个非空行（截断 120 字符）。

工具描述应说明：前台等待超时转后台；后台用 `job_output`/`job_kill`/`job_list`；30 分钟硬上限；输出会截断/丢失标记；同席位同时只有一个活动脚本；`exclusive` 与 `game.exclusive()` 的用途；不要依赖跨调用的命名空间（超时/取消/崩溃会丢）。`tool:jobs` prompt 已有“及时收作业”的通用说明。

### 7.3 JobSpec 与注册

```ts
declare module '@deepseek-ai/dsh-jobs' {
  interface JobKindMap {
    game_python: 'game_python'
  }
}
```

`ctx.jobs.start` 必须提供：

- `kind: 'game_python'`
- `label`：非空（description 或默认）
- `owner: exec.agent.id`（无 agent 时报错；owner 是完成通知与访问围栏必需）
- `toolCall: { callId: exec.callId, rootCallId: exec.rootCallId }`
- `outputLimitBytes`：默认 262144（模型单次 read 上限；与 MCP/DSH ring 匹配）
- `run(job)`：同步返回 `{ done: Promise<JobOutcome>, cancel(reason?) }`

流程：

1. `execute` 校验参数与 `exec.agent`；生成 `request_id = randomUUID()`（每次 execute 一个；若重试需复用同一个，适配器不自动重试，但恢复逻辑按 request_id 匹配）。
2. 调 MCP `game_python_start`（经 `connection.call`，带 agent 身份与 workspace），解析 `structuredContent`；失败（如 `run_active`）直接抛工具错误，不登记 job。
3. `ctx.jobs.start(...)`；若注册抛错（无 controller/配额），调用 `game_python_cancel(run_id)` 后抛错。
4. `run` 内启动轮询循环；不等待第一次读取；立即返回 hooks。
5. 后台：返回 `{kind:'background', jobId, label}`；不等待。
6. 前台：`timeoutMs` 从 `timeout_s` 换算/夹取；`ctx.jobs.wait(jobId, timeoutMs, owner, exec.signal)`。
   - `exec.signal` 中止：`ctx.jobs.kill(jobId, owner, 'tool call aborted')`，无 signal 地 `wait` 到 settle（有界），settled 后 `remove`，抛 `HarnessError(..., TOOL_ABORTED)`（与 tool-bash 一致）。
   - 等待超时仍是 running/stopping：做一次消费读 `ctx.jobs.read(jobId, owner)`，返回 promoted（保留 job）；输出文本含已产生输出与“已转后台、用 job_output/job_kill”的指引。
   - 已 settled：`ctx.jobs.read(jobId, owner)` 取 chunks + `result`，`ctx.jobs.remove(jobId, owner)`；返回前台结果（组装 stdout/stderr、exception、status 等）。
7. 返回结构建议：
   - background: `{kind:'background', jobId, label}`
   - promoted: `{kind:'promoted', jobId, timeoutMs, output}`
   - foreground: `{kind:'foreground', status, stdout, stderr, exception, last_call_may_have_submitted, workspace, reset}`

   `output.render` 负责把三种渲染成模型文本；`presentCall/presentResult` 用通用卡片（可参考 tool-bash，不必做终端样式）。

### 7.4 轮询与输出

- 轮询 `game_python_read(run_id, cursor)`，间隔 250ms；用可取消的 sleep（AbortController/定时器），cancel/teardown 立即唤醒。
- 每次返回的 chunks 依序 `job.append(text, {channel: stream})`；若该次 `lost=true`，第一个追加的 chunk 带 `{gapBefore: true}`（无 chunk 时记住，下一次追加带）。
- `eof=true` 前做最后一次 read，确保所有 chunk 已 append；之后才 resolve `done`。
- `done` 的 `JobOutcome`：
  - `status`：MCP `ok`→`completed`；`error`/`timeout`→`failed`（detail 带异常类型/消息/超时）；`cancelled`→`killed`（detail 带原因）；
  - `detail`：短句，如 `exit: ok`、`TypeError: ...`、`timeout: max runtime`、`worker exited`；
  - `result`：JSON 字符串，包含终态的 `{status, exception, workspace, reset, last_call_may_have_submitted}`，供 `job_output` 首次终态读取/前台组装。
- MCP 连接/调用失败：轮询按退避重试（例如 250ms→1s，最多 5 次/3 秒）；仍失败则 `failed`，detail 带错误；连接恢复后不重放旧 run（用 `game_python_current` 尽力取消）。
- `cancel(reason)`：同步触发 `game_python_cancel`（`callAs(sessionId, ...)`），中止本地 sleep/轮询；轮询继续到终态或 5 秒超时后 settle `killed`/`failed`；`done` 永不拒绝。
- teardown/插件卸载：`ctx.effect` 清理所有活动轮询并尽力取消远端 run；`done` 必须 settle。
- 使用 `connection.callAs(sessionId, ...)` 做 read/cancel，避免 Agent 被 dispose 后失去身份；start 用 `connection.call`（需要 workspace `_meta`）。

### 7.5 适配器测试

新增 `harness-plugins/dsh/dsh-ra2yr-agent/tests/game-python.test.mjs`：

- 用 `registerHooks` stub `@deepseek-ai/schemastery`/`@deepseek-ai/dsh-tools`（或加载真实模块，参照现有测试）；用 fake `ctx.jobs`（实现 start/wait/read/remove/kill/list）、fake `ra2yrConnection`（记录 call/callAs 并返回构造的 CallToolResult）、fake tools/logger/effect。
- 用例：前台正常（wait settled → read/remove → 结果字段）；前台超时 promoted（wait running → read 一次 → 保留 job）；前台 abort（wait 拒绝 → kill/wait/remove → TOOL_ABORTED）；后台启动返回 job id；轮询把 stdout/stderr append 进 job；lost→gapBefore；终态前 final read 且 done 在 append 后；cancel 调用 game_python_cancel 并 settle killed；start 响应丢失时用 current(request_id) 找到并取消；无 agent/无 jobs 的错误；description label 回退；reset/exclusive 透传。
- 更新 `preset-composition.test.mjs`（预设包含适配器行；`ra2yr-tools.tools` 只剩 `connect_seat`；适配器注册 game_python）、`preset-messaging.test.mjs`（agent-facing 列表变化）、`tool-mask.test.mjs`（如果需要）、`sections.test.mjs`（无新 section 则不动）。
- 命令：`node build.mjs test --dsh-root <DSH checkout>`（本机为 `/home/youthz/deepseek-harness`）；`node build.mjs typecheck --dsh-root <...>`。

## 8. 文件级改动清单

### Python

- 新增 `src/ra2yr_agent/seat_lease.py`：`SeatWriteGate`/错误/测试辅助。
- `src/ra2yr_agent/mcp/game_python_spec.py`：写分类表（`gate_write`/`receipt_write`）、`game.exclusive` 文档/能力表项。
- `src/ra2yr_agent/mcp/game_python.py`：worker 进程管理、协议、RunRecord、start/read/cancel/current、同步 wrapper、RPC 在途/超时、gate 接入、30 分钟上限、TTL/reset/close、stderr 环形缓冲、进程组。
- `src/ra2yr_agent/mcp/game_python_worker.py`：`_Emitter`/output 帧、ready、result 去 stdout/stderr、Rpc 去 timeout、`Exclusive`/`game.exclusive`、`seat.acquire/release` 调用、审计/清理。
- `src/ra2yr_agent/mcp/server.py`：控制工具分派、runner 查找/创建、gate 传递、`stop_match`/`match_ended`/`connect_seat`/`close` 清理、isError 按工具区分、fallback gate。
- `src/ra2yr_agent/mcp/catalog.py`：4 个内部工具 schema/描述。
- `src/ra2yr_agent/mcp/errors.py`：`run_active`/`run_unknown`/`seat_closed` helpers；`ToolError` 如需 details 字段。
- `src/ra2yr_agent/mcp/command_receipts.py`：`_REASON_ORDER` 增加 seat_busy/seat_closed。
- `src/ra2yr_agent/mcp/matches.py`：`Seat.write_gate`、`retire` close、测试辅助。
- `src/ra2yr_agent/prompts/tools/lifecycle.json`：同步工具描述/参数口径（如 timeout 说明）。
- `src/ra2yr_agent/prompts/mcp-instructions.md`：后台作业、超时转后台、`job_*`、`exclusive`、30 分钟上限、席位互斥、输出丢失/不重试语义。
- `src/ra2yr_agent/prompts/workspace/AGENTS.template.md`：长任务/后台脚本工作区约定（可选）。
- `docs/mcp/game-python.md`、`docs/mcp/README.md`（工具数/控制工具说明）、`docs/engine/ui/game-python-api.md`（`game.exclusive`、事件与超时/后台说明）、`docs/plugin/README.md`（预设工具与作业）、插件 `README.md`。
- 测试：`tests/test_seat_lease.py`（新）、`tests/test_game_python.py`（大改）、`tests/test_mcp_server.py`、`tests/test_command_receipts.py`、`tests/test_matches.py`、`tests/test_events.py`/`test_event_hub.py`（回归，必要时加 handler 契约测试）。

### DSH 插件

- 新增 `harness-plugins/dsh/dsh-ra2yr-agent/src/game-python.ts`。
- `package.json`：`./game-python` export、`@deepseek-ai/dsh-jobs` peerDependency（optional 元数据如现有模式）。
- `cordis.patch.yml`：预设插件行、`ra2yr-tools` 去掉 `game_python`。
- `README.md`：适配器工具、参数、作业语义、组合依赖。
- 测试：新增 `tests/game-python.test.mjs`；更新 `preset-composition.test.mjs`、`preset-messaging.test.mjs`（及其他因工具列表变化的测试）。

## 9. 实施顺序与检查点

1. **P0 租约与分类**
   - `seat_lease.py` + `Seat` 宿主 + 分类表；runner `_rpc` 接入（含 `exclusive`/`game.exclusive` RPC）；错误/回执；席位/生命周期清理钩子；单测。
   - 检查点：`tests/test_seat_lease.py` 通过；写-写互斥/读并发/重入/关闭/poison 通过；`test_game_python.py` 现有用例通过（同步工具不回归）。
2. **P1 MCP 异步执行**
   - worker output/ready/result 协议改造；runner 状态机/缓冲/start/read/cancel/current/看门狗/在途 RPC；同步 wrapper 适配；server/catalog 内部工具；生命周期清理。
   - 检查点：流式顺序/绝对 cursor/lost/终态 final drain/30 分钟（短值测试）/单活动 run/取消/worker 退出/换席停局关闭清理通过；`tests/test_game_python.py`、`tests/test_mcp_server.py` 通过。
3. **P2 DSH 适配器**
   - 适配器文件/预设/allowlist/包配置；轮询、gapBefore、前台 wait/promoted/abort/remove；cancel/teardown；测试与组合测试。
   - 检查点：插件测试通过（含前台/后台/promoted/abort/kill/通知/gapBefore/恢复）；`node build.mjs test --dsh-root ...` 与 typecheck 通过。
4. **P3 文档与真实对局验证**
   - 提示词/docs/README；真实对局手工验证；CI；清理临时环境。
   - 检查点：文档无过期 `timeout_s`/工具列表；真实对局验证通过；`CI_DIFF_BASE=main ./scripts/check-ci.sh` 通过（按实际基线调整）。

## 10. 测试矩阵与命令

### 10.1 Python 单元/集成（不启动游戏）

- `tests/test_seat_lease.py`：见 §4.6。
- `tests/test_game_python.py`：
  - 现有：读 API、docs、workspace、旧命名空间隐藏、notify、events.poll/mute、UI/命令/回执/reset/TTL/worker 重启/文件越界/座位并行与串行/工具调用。
  - 新增：start/read 幂等 cursor、空输出、sink 分块 stdout/stderr、lost、终态保留/过期、单活动 run、`run_active`、取消、硬超时（短值）、worker 崩溃/非 JSON 行/stderr 环、进程组清理、RPC 超时 + 在途写/poison、`exclusive=True/False`、`seat_busy` 回执、`game.exclusive` 重入/超时、只读 run 不持租约、TTL 不杀活动 run、reset 行为、同步 wrapper 兼容。
- `tests/test_mcp_server.py`：控制工具 schema/分派/错误/isError；生命周期清理；standalone gate。
- `tests/test_command_receipts.py`、`tests/test_matches.py`、`tests/test_events.py`、`tests/test_event_hub.py`：回归/新增。
- 命令：`python3 -m unittest discover -s tests -v`。

### 10.2 DSH 插件

- `tests/game-python.test.mjs`：见 §7.5。
- `tests/preset-composition.test.mjs`、`tests/preset-messaging.test.mjs`、`tests/tool-mask.test.mjs`、`tests/build-entry.test.mjs`（如包导出/构建变化）。
- 命令：`node build.mjs test --dsh-root /home/youthz/deepseek-harness`（按本机 checkout）；`node build.mjs typecheck --dsh-root ...`。

### 10.3 真实对局手工验证

1. 前台脚本 `time.sleep(3)` + print，`timeout_s=1` → 返回 promoted + job id；`job_output(wait=true)` 最终拿到输出；不 kill。
2. 后台脚本循环 print + `clock.wait_frames`；`job_output` 增量；`job_kill` 后 job killed，席位可再次启动；`job_list` 标签正确。
3. 脚本打印大量数据（超过缓冲）→ read 返回 lost，job_output 显示 `gapBefore`/丢失去向；不丢整个 job。
4. 后台写脚本被 `game.exclusive()` 保护；未来 handler/模拟 owner 竞争时得到 `seat_busy` 回执而非互相插入。
5. 30 分钟上限：用短 `max_runtime_s` 配置验证超时杀 worker、job failed、席位可复用。
6. 换席 `connect_seat`、`stop_match`、`match_ended`、MCP `close` 分别验证 run 被取消、job 结算、租约释放。
7. 只读脚本不持租约；同步 raw `game_python` 仍可用（无活动后台 run 时）。
8. 插件重载：轮询停止、远端 run 被取消、job 不悬挂。

## 11. 验收与收尾

- 仓库检查：`CI_DIFF_BASE=main ./scripts/check-ci.sh`（若以 `feat/event-runtime-python` 为基线，按实际 merge-base 调整）；`python3 -m unittest discover -s tests -v`；插件 typecheck/test。
- 文档链接/提示词同步；`docs/mcp/README.md` 工具数、`docs/plugin/README.md` 工具列表、插件 README 更新。
- 测试 HOME/临时配置/临时目录清理并记录；不提交凭据、不修改无关文件。
- 检查工作区原有改动（当前分支上的无关未提交改动，如 `.agents/plans/drafts/command-receipts.md`）不被混入；实施前按计划规则确认分支与基线。

## 12. 决策、风险与依赖

### 12.1 已确认决策

- 作业控制面复用 DSH `ctx.jobs`；MCP 只做 run 句柄。
- 写入租约：每席位 gate；`exclusive=True` 默认惰性持有；读不加锁；未来 handler 拿不到 gate 立即失败（不排队）；`game.exclusive()` 可等待。
- 前台 `timeout_s`：适配器默认 120s、上限 600s；超时转后台；原始同步 `game_python` 保持 30s/120s。
- 30 分钟硬上限（1800s）；所有终态/取消/换席/关服释放租约与作业。
- 轮询 250ms；输出有界，丢失只标记 `lossy`/`gapBefore`，不补偿；spill 后续独立计划。
- 后台作业不使用 MCP tasks/progress（DSH 客户端不支持）。

### 12.2 风险与处理

- **单活动 run 的观测盲区**：后台运行期间同席位不能启动第二个 `game_python`（包括只读观察）；模型可用后台脚本自身输出、已订阅事件通知、bash/文件/web。若需并发观察，属于后续“只读 worker 通道”计划。
- **在途 RPC 无法中断**：RPC 线程可能卡在端口；处理为杀 worker + 等待 + poison（§5.7），不释放 gate 造成互斥失效；poison 后要求重启对局/重新绑定。
- **协议 stdout 共享**：用户直接写 fd 1 会破坏协议；现有设计已如此，本计划不扩大风险；worker 被杀并报错。后续可改 socketpair/独立 fd。
- **DSH 版本耦合**：适配器仅用 `ctx.jobs`/`defineTool`/`ra2yrConnection`；在插件仓库内 typecheck/test，不改 DSH。
- **插件重载/连接断开**：job 可能 `failed`；MCP 子进程退出会杀 worker；`current` 可恢复 start 响应丢失，不能恢复进程已死状态。
- **计划冲突**：当前 `drafts/` 中 `command-receipts.md`、`event-runtime-python.md`、`game-python-background-jobs.md`、`ui-action-layer.md`（后者已随 Actions 退役而过时）等改同一批文件；本计划基于当前分支，若其他计划先合并需 rebase 并核对。
- **测试时间**：30 分钟/120s 超时用可注入短值/构造参数，不真等；不要修改全局常量影响其他测试。

### 12.3 依赖/前置

- 当前分支的 Actions 退役与事件账本已落地；若从 `main` 切出，需先确认这些改动是否已合并，否则合并/移植。
- 事件 handler 自由回调计划尚未实现；本计划只定义 gate 接口与契约，不实现 handler 调度或默认 handler。
- `tool-jobs` 已在预设挂载；`ctx.jobs`/controller 可用。`tool-bash` 作为行为对照，不修改 DSH 源码。

## 13. 附录

### A. worker 协议帧示例

```json
{"type":"ready","pid":12345,"python":"3.14.4"}
{"type":"output","run_id":"a1b2c3d4","seq":1,"stream":"stdout","text":"frame 120\n"}
{"type":"rpc","id":7,"method":"observe.units","params":{}}
{"ok":true,"result":{"units":[]}}
{"type":"result","run_id":"a1b2c3d4","ok":false,"exception":{"type":"ValueError","message":"bad","traceback":"..."}}
```

### B. 状态映射

| MCP run status | 含义 | DSH JobOutcome |
| --- | --- | --- |
| running | 仍在执行 | 保持 running |
| ok | 脚本正常结束 | completed, detail `ok` |
| error | 脚本异常/worker 崩溃/协议错误 | failed, detail 异常类型+消息/退出信息 |
| timeout | 30 分钟硬上限 | failed, detail `timeout: max runtime` |
| cancelled | 取消 | killed, detail 取消原因 |

### C. 关键代码入口（实施时先读）

- `src/ra2yr_agent/mcp/game_python.py`：`GamePythonRunner`（`__init__`、`_rpc`、`_dispatch`、`_normalize_write`、`_reset_ui`、`_start`、`_ensure`、`close`、`run`）。
- `src/ra2yr_agent/mcp/game_python_worker.py`：`Rpc`、`Game`、`main`、audit hook。
- `src/ra2yr_agent/mcp/game_python_spec.py`：`METHODS`/`method_table`/`stub_text`。
- `src/ra2yr_agent/mcp/server.py`：`MCPServer._game_python`、`_call_tool`/`_dispatch_tool`、`_drop_game_python`、`_connect_seat`、`_match_lifecycle`、`_notify_seat`、`close`、`run`。
- `src/ra2yr_agent/mcp/matches.py`：`Seat`、`MatchRegistry.claim/stop/retire`。
- `src/ra2yr_agent/mcp/events.py`：`EventHub`（未来 handler 契约）。
- `src/ra2yr_agent/mcp/command_receipts.py`、`errors.py`、`catalog.py`。
- `src/ra2yr_agent/engine_port/api.py`（`_reader_lock`/`_production_lock`/`ui_*`）、`game_api/api.py`（`GameAPI`/`sequence`）、`game_commands/core.py`。
- DSH：`packages/jobs/jobs/src/types.ts`（`JobSpec`/`JobHandle`/`JobHooks`/`JobOutputSource`）、`packages/jobs/jobs/src/view.ts`（`JobKindMap`）、`packages/jobs/jobs-local/src/index.ts`、`packages/jobs/tool-jobs/src/index.ts`、`packages/shell/tool-bash/src/{index,background,render}.ts`。
- 插件：`harness-plugins/dsh/dsh-ra2yr-agent/{cordis.patch.yml,src/connection.ts,src/tools.ts,src/tool-selection.ts,src/sections.ts,package.json,build.mjs}`。

### D. 测试基线

- 现有 `tests/test_game_python.py` 的断言直接调用 `runner.run(...)`、`server._game_python(...)`；改造后保留这些入口（run 作为同步 wrapper，`_game_python` 作为同步工具）或同步更新断言；不要删除覆盖现有行为（文件越界、reset、namespace、事件 poll/mute、回执字段、座位串行）的用例。
- 现有 `tests/test_mcp_server.py` 用 `_game` 调 `game_python`；同步工具保留后继续通过。
- 插件 `preset-messaging.test.mjs` 当前断言 `ra2yr-tools.tools == ['connect_seat','game_python']`；本计划改为 `['connect_seat']`，并新增断言适配器行/公开工具名。
- 所有测试不启动真实游戏；真实对局验证在 P3 单独执行并记录。
