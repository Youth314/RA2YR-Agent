# game_python 工具

`game_python` 是 MCP 的系统元工具：模型提交 Python 代码或工作区脚本，由独立 worker 执行。暴露只读观察、UI 语义命令、UI 原语和帧等待。

## 参数

```json
{"code": "print(game.observe.units())"}
{"file": "scripts/observe.py"}
{"timeout_s": 30, "reset": false}
```

`code` 与 `file` 二选一；`file` 必须是工作区相对路径。

## 返回

脚本通过 `print` 把结果写到 stdout；裸表达式不会返回。工具结果是：

```json
{
  "status": "ok",
  "stdout": "{\"frame\":123,\"units\":[...]}",
  "stderr": "",
  "exception": null,
  "last_call_may_have_submitted": false,
  "workspace": "/home/.../p1",
  "reset": false
}
```

- `status`：`ok` 表示脚本执行完；`error` 表示脚本抛异常，`exception` 带 `type`、`message`、`traceback`；`timeout` 表示本次超时且 worker 已重启。
- `last_call_may_have_submitted`：超时或 worker 异常退出时为 true，表示最后一次调用可能已经提交，不要自动重试。
- 工具自身无法执行时（未绑定席位、参数错误等）走 MCP 错误结果 `isError: true`，不会返回上面的 `status`。

## 工作区

DSH 会话的工作目录就是工作区：由人创建并长期保留，`AGENTS.md` 提供长期约定，`helpers/` 加入 `sys.path`。没有会话目录时回退到应用自有目录：

```text
$RA2YR_AGENT_HOME/state/game_python/seats/<seat>/
├── scripts/
└── lib/
```

`lib` 与 `helpers/` 在存在时都会加入 `sys.path`，脚本可以 `from your_module import ...`。`file` 是相对工作区的路径。

## 运行句柄与后台作业

MCP 服务把一次脚本执行做成运行句柄：`game_python_start` 立即返回 `run_id`，`game_python_read` 按绝对 `cursor` 增量读取（`chunks[].seq/stream/text`、`next_cursor`、`eof`、`lost`），`game_python_cancel` 取消，`game_python_current` 查询活动或最近终态。一个席位同时只有一个活动运行（否则 `run_active`）；输出有界，被淘汰的旧块以 `lost=true` 标记，不补偿。

DSH 适配器（`dsh-ra2yr-agent/game-python`）把运行句柄接到 `ctx.jobs`，以原本的工具名 `mcp__ra2yr__game_python` 发布给模型：前台等待 `timeout_s`（默认 120，范围 1–600），到期转后台并返回 job id，`run_in_background=true` 立即返回；之后用 DSH 的 `job_output`/`job_kill`/`job_list` 收作业。脚本有 30 分钟硬上限；所在席位的游戏进程停止或对局结束时，活动脚本会被取消（`status=cancelled`）。同步 `game_python` 工具保留给非 DSH 客户端。

## API

模型侧文档见 [game-python-api.md](../engine/ui/game-python-api.md)。运行时可用：

```python
game.capabilities()
```

## 提示词约束

- 只调用文档中的 `game` API；
- 优先用 `file` + 工作区封装；
- 不访问网络、子进程、系统命令或其他席位；
- 不写无限循环/高资源脚本；
- `timeout_s` 只是前台等待预算：到期后脚本转后台，可被杀；30 分钟硬上限；最后一次调用可能已提交；
- 不自动重试有副作用的调用；
- 本工具不是安全沙箱，只运行可信 agent 代码。

## 无席位时

`game_python` 不要求先 `connect_seat` 或先开对局：`game.docs.*` 与 `game.capabilities()` 在无席位、无对局时也可用（文档是本地只读文件）。其他 `game.*` 调用在没有绑定席位时返回明确错误，在对局未进入 `in_game` 时由引擎端口拒绝。

## 限制

- worker 按席位常驻，命名空间跨调用保留；
- `observe`、`clock`、`events`、`notify`、`commands`、`groups`、`ui`、`docs`；
- 文件访问限制在工作区；DSH 会话通过请求元数据提供工作目录时，`file` 与 `helpers/` 相对该目录解析；
- 文档通过 `game.docs.read` 只读读取，不写入工作区；
- 阻止 `subprocess`、`socket`、`ctypes` 等操作；
- `reset` 重启 worker 并清空命名空间；
- 超时/崩溃/TTL 后 worker 自动重启；
- 不提供原始 EnginePort、地址或 proto。
