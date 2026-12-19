# game_python 工具

`game_python` 是 MCP 的系统元工具：模型提交 Python 代码或工作区脚本，由独立 worker 执行。暴露只读观察、UI 语义命令、UI 原语和帧等待。

## 参数

```json
{"code": "print(game.observe.units())"}
{"file": "scripts/observe.py"}
{"timeout_s": 30}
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
  "workspace": "/home/.../p1"
}
```

- `status`：`ok` 表示脚本执行完；`error` 表示脚本抛异常，`exception` 带 `type`、`message`、`traceback`；`timeout` 表示本次超时且该 run 的 worker 已被终止。
- `last_call_may_have_submitted`：超时或 worker 异常退出时为 true，表示最后一次调用可能已经提交，不要自动重试。
- 脚本内 RPC 调用失败抛 `RpcCallError`（`RuntimeError` 子类），异常带 `method`、`rpc_id`、`error_type`、`code`、`phase`、`may_have_submitted`、`retryable` 属性；运行级 `RpcTimeout` 的 `exception` 也带 `method`、`rpc_id`、`phase`、`may_have_submitted`、`retryable`。`may_have_submitted=true` 时不要自动重试。
- 工具自身无法执行时（未绑定席位、参数错误等）走 MCP 错误结果 `isError: true`，不会返回上面的 `status`。

## 工作区

DSH 会话的工作目录就是工作区：由人创建并长期保留，`AGENTS.md` 提供长期约定，`helpers/` 加入 `sys.path`。没有会话目录时回退到应用自有目录：

```text
$RA2YR_AGENT_HOME/state/game_python/seats/<seat>/
├── scripts/
├── lib/
├── inputs/maps/       # 按内容哈希复制的准备地图
└── visual/maps/       # 每次 match 的地图 PNG
```

`lib` 与 `helpers/` 在存在时都会加入 `sys.path`，脚本可以 `from your_module import ...`。`file` 是相对工作区的路径。`inputs/maps/<sha256>.map` 和 `visual/maps/<match_id>/` 由地图渲染按需创建；输出名、数量和体积受限制，详见[地图图像渲染](../engine/ui/map-render.md)。

## 运行句柄与后台作业

MCP 服务把一次脚本执行做成运行句柄：`game_python_start` 立即返回 `run_id` 与 `request_id`，`game_python_read` 按绝对 `cursor` 增量读取（`chunks[].seq/stream/text`、`next_cursor`、`eof`、`lost`），`game_python_cancel` 取消，`game_python_current` 列出活动运行或按 `request_id` 查找运行（含最近保留的终态）。每个 run 使用独立 worker；同一席位可并行多个运行，model 最多 4 个（超限 `run_limit`，不排队），回调最多 2 个；输出有界，被淘汰的旧块以 `lost=true` 标记，不补偿。

DSH 适配器（`dsh-ra2yr-agent/game-python`）把运行句柄接到 `ctx.jobs`，以原本的工具名 `mcp__ra2yr__game_python` 发布给模型：前台等待 `timeout_s`（默认 120，范围 1–600），到期转后台并返回 job id，`run_in_background=true` 立即返回；之后用 DSH 的 `job_output`/`job_kill`/`job_list` 收作业。默认 `exclusive=false`，写操作逐次获取席位写入租约；`game.exclusive()` 或 `exclusive=true` 用于跨调用的原子段。start 响应丢失时适配器用 `game_python_current(request_id=...)` 找回同一个 run 并继续读取。脚本有 30 分钟硬上限；所在席位的游戏进程停止或对局结束时，活动脚本会被取消（`status=cancelled`）。同步 `game_python` 工具保留给非 DSH 客户端。

## API

模型侧文档见 [game-python-api.md](../engine/ui/game-python-api.md)。运行时可用：

```python
game.capabilities()
game.match_info()
game.map.render(mode="live")
game.docs.read("map-render")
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

`game_python` 不要求先 `connect_seat` 或先开对局：`game.docs.*`、`game.capabilities()`、`game.events.*`、`game.callbacks.*` 与 `game.notify` 在无席位、无对局时也可用。事件订阅与回调注册应在 `connect_seat` 前完成：把注册语句保存在工作区脚本中，准备阶段用 `game_python(file=...)` 执行一次；注册只在当前 MCP 进程内按会话保存，MCP 重启或新会话后需要重跑脚本。绑定席位后、进入 `in_game` 前可调用 `game.match_info()` 读取本局准备信息，也可用 `game.map.render(mode="static")` 提取准备地图预览，或用 `layers=["buildings", "units", "markers"]` 绘制解析出的预置对象和起点；`rules` 可以按 cell/对象字段筛选并指定颜色与图层。其他 `game.*` 调用在没有绑定席位时返回明确错误，在对局未进入 `in_game` 时由引擎端口拒绝。

## 限制

- 每个 run 使用独立 worker，命名空间只在本次运行内有效；
- `observe`、`clock`、`events`、`callbacks`、`notify`、`commands`、`groups`、`ui`、`docs`、`map`；
- 文件访问限制在工作区；DSH 会话通过请求元数据提供工作目录时，`file` 与 `helpers/` 相对该目录解析；
- 文档通过 `game.docs.read` 只读读取，不写入工作区；
- 阻止 `subprocess`、`socket`、`ctypes` 等操作；
- 事件回调脚本在独立 worker 中运行，可用完整 `game` API；
- 不提供原始 EnginePort、地址或 proto。
