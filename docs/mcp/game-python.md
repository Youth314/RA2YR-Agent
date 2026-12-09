# game_python 工具

`game_python` 是 MCP 的系统元工具：模型提交 Python 代码或工作区脚本，由独立 worker 执行。暴露只读观察、非 UI 写命令、基础 UI 操作和帧等待。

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
- 超时会终止 worker，最后一次调用可能已提交；
- 不自动重试有副作用的调用；
- 本工具不是安全沙箱，只运行可信 agent 代码。

## 限制

- worker 按席位常驻，命名空间跨调用保留；
- `observe`、`clock`、`events`、`notify`、`commands`、`orders`、`production`、`groups`、`beacons`、`buildings`、`superweapon`、`ui`、`docs`；
- 文件访问限制在工作区；DSH 会话通过请求元数据提供工作目录时，`file` 与 `helpers/` 相对该目录解析；
- 文档通过 `game.docs.read` 只读读取，不写入工作区；
- 阻止 `subprocess`、`socket`、`ctypes` 等操作；
- `reset` 重启 worker 并清空命名空间；
- 超时/崩溃/TTL 后 worker 自动重启；
- 不提供原始 EnginePort、地址、proto 或 Action。
