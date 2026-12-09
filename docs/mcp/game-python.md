# game_python 工具

`game_python` 是 MCP 的系统元工具：模型提交 Python 代码或工作区脚本，由独立 worker 执行。P3 暴露只读观察、非 UI 写命令、基础 UI 操作和帧等待；不开放 UI Wait。

## 参数

```json
{"code": "print(game.observe.units())"}
{"file": "scripts/observe.py"}
{"timeout_s": 30, "reset": false}
```

`code` 与 `file` 二选一；`file` 必须是工作区相对路径。

## 工作区

```text
$RA2YR_AGENT_HOME/state/game_python/seats/<seat>/
├── scripts/
├── lib/
└── docs/
```

`lib` 会加入 `sys.path`，脚本可以 `from helper import ...`。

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
- `observe`、`clock`、`events`、`notify`、`orders`、`production`、`groups`、`beacons`、`buildings`、`superweapon`、`ui`、`docs`；
- 文件访问限制在工作区；DSH 会话通过请求元数据提供工作目录时，`file` 与 `helpers/` 相对该目录解析；
- 文档通过 `game.docs.read` 只读读取，不写入工作区；
- 阻止 `subprocess`、`socket`、`ctypes` 等操作；
- `reset` 重启 worker 并清空命名空间；
- 超时/崩溃/TTL 后 worker 自动重启；
- 不提供原始 EnginePort、地址、proto 或 Action。
