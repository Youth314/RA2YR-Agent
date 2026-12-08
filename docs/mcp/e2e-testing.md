# 端到端测试

端到端测试用真实 MCP stdio 进程驱动一局游戏，覆盖传输、对局生命周期、席位绑定与 `game_python` 执行链路。它不经过 DSH 预设，因此不会因为预设有意收窄工具面而改变被测对象。

## 协议 harness

`scripts/e2e_match.py` 启动 `scripts/run_mcp.py`，按行发送 JSON-RPC，并只调用服务实际发布的工具。

```bash
# 只握手并列工具，不启动游戏
python3 scripts/e2e_match.py --dry-run

# 注册、启动、连接 0 号席位，运行默认场景
python3 scripts/e2e_match.py --config config/game-runtime.local.json

# 复用已经在跑的对局
python3 scripts/e2e_match.py --config config/game-runtime.local.json --no-start

# 场景结束后结束对局
python3 scripts/e2e_match.py --config config/game-runtime.local.json --stop
```

参数：

| 参数 | 作用 |
| --- | --- |
| `--dry-run` | 只做 `initialize`、`tools/list`，要求 `game_python` 与生命周期工具存在 |
| `--no-start` | 不调用 `start_match`，直接连接已在运行的对局 |
| `--stop` | 场景结束后调用 `stop_match`，成功或失败都会执行 |
| `--seat` | 驱动的席位编号，默认 0 |
| `--scenario` | 提交给 `game_python` 的场景文件 |
| `--timeout` | 单次请求超时，默认 90 秒 |
| `--start-timeout` | `start_match` 超时，默认 600 秒 |
| `--ready-timeout` | 等待席位进入对局的超时，默认 240 秒 |

成功时打印场景摘要与 `PASS e2e scenario`，退出码 0；失败时把服务端错误、场景异常或超时写到 stderr，退出码 1。启动了对局但没有传 `--stop` 时，脚本在退出前提示对局仍在运行。

## 场景契约

场景文件被当作 `game_python` 的 `code` 提交，因此可以直接使用 `game`：

- 只能调用 [game_python API](../engine/ui/game-python-api.md) 中的 `game` 方法；
- 用 `print` 输出一个 JSON 对象作为摘要；
- 失败时抛出异常（或用非零状态退出），harness 将其视为失败；
- 默认场景 [basic_match.py](../../scripts/e2e/basic_match.py) 要求席位已进入对局，选择第一个可移动的己方单位，向东移动两格，并按帧轮询到观测格子发生变化；单位速度与游戏速度无关。

## 测试预设

`harness-plugins/dsh/dsh-ra2yr-agent/cordis.patch.yml` 的 `ra2yr-test` 预设只发布 `game_python`、`connect_seat`、`get_seat_keys`、`list_matches`、`register_match`、`start_match`、`stop_match`，不发布 Action 工具。它用于让测试 Agent 在 DSH 里自由编写脚本，而玩家预设的工具清单不影响测试用例。

预设改动在 DSH 重新加载配置后生效。

## 限制

- 场景依赖真实游戏和已准备的席位目录；`--dry-run` 不验证游戏侧行为。
- 对局会占用真实游戏进程和显示窗口，运行前确认没有正在使用的对局。
- `start_match` 会按配置启动全部席位，耗时取决于机器。
