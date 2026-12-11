# 部署故障排查

先运行 `python3 scripts/setup.py --home "$DATA_HOME" doctor --stage <build|prepare|artifacts> --json`（下文用 `DATA_HOME` 表示实际应用目录），保留完整输出；它只读检查，不会启动游戏或修改目录。需要提交问题时，再附上 `python3 scripts/diagnose_game.py --collect` 生成的诊断包，并先检查其中的本机路径。

## DSH 启动卡在 `ra2yr-connection`

- 现象：`dsh` 打印 host 日志提示和 inspector 后不再出现 `dsh web: http://127.0.0.1:3080/...`，3080 已监听但进程不占 CPU。
- 检查 MCP 子进程是否真正启动：`pgrep -af run_mcp.py`。手动在仓库根目录执行 `python3 scripts/run_mcp.py`，应等待 stdin 而不是报找不到文件。
- 当前插件会从链接包所在仓库解析 `cwd`，也可以用 `RA2YR_AGENT_ROOT` 覆盖。若仍看到找不到 `scripts/run_mcp.py`，确认插件是本地 `link:` 安装，或显式设置该变量。
- 初次握手默认 15 秒超时；超时后 Host 应启动并记录无法连接，而不是永久挂起。旧版本没有该超时，需要更新插件并重建 bundle。
- `ra2yr host logging unavailable` 可能来自 `~/.ra2yr-agent/logs/.quota-lock` 崩溃残留。确认没有 DSH 进程在写日志后，删除该空目录；不要在 Host 运行期间删除。
- 日志总量有 512 MiB 上限；历史 run 占满时手工归档或清理 `~/.ra2yr-agent/logs/`，不要删除正在使用的当前 run。

## WSL 连不上 Windows 游戏

- 现象：`verify --game` 或 MCP 状态查询报连接被拒绝，但 Windows 上游戏进程仍在。
- 确认 WSL 网络模式能把 `127.0.0.1` 转发到 Windows（例如 mirrored networking）；默认 NAT 模式通常不能从 WSL 访问 Windows 的回环地址。
- 同时检查游戏服务端口是否与配置一致、端口是否被其他进程占用。连接被拒绝不等于游戏进程已退出。

## prepare 报 `iced_x86` 缺失

- 现象：`ModuleNotFoundError: No module named 'iced_x86'`。
- loader patch 由配置中的 Windows Python 执行；在该解释器中安装 `iced_x86`，不要装到 WSL 的 Python。
- 用 `--windows-python` 指定实际解释器路径；含空格的路径保留原样，由 PowerShell 处理。

## release 安装或校验失败

- 现象：`release manifest`、`SHA256SUMS` 或某个文件哈希不符。
- 重新下载完整 zip，不要手工改文件名或清单；`artifacts install` 发现目标已有不同文件时会拒绝覆盖。
- 用 `python3 scripts/setup.py --home "$DATA_HOME" artifacts verify --json` 定位具体文件；仍失败时核对 release 页面和来源证明。
- 安装后游戏配置仍指向旧路径时，检查 `artifacts_dir`；`artifacts install` 默认更新 HOME 配置，可用 `--config` 明确指定。

## doctor 报目录重叠或跨卷

- `doctor --stage prepare` 会检查目标与游戏源、artifacts、HOME、仓库是否重叠，并比较源和目标所在文件系统。
- 目标必须与游戏源同卷以支持 MIX 硬链接；不要用复制目录绕过，修改变量或重新选择 `target_dir`／`instances_root`。
- 符号链接路径会被拒绝；改用实际目录。

## spawner 哈希不匹配

- 现象：`Spawner archive does not match the approved fingerprint`。
- 上游 `latest` 归档可能变化；取得与固定 SHA-256 匹配的归档，或由维护者审查后更新固定身份。
- 不要跳过校验，也不要把不匹配的文件改名为 `yr-patches.zip`。

## 地图无法使用

- 现象：`map_file must be an extracted plain INI map`。
- `.mmx`／`.yro` 是容器；先解包出包含 `[Map]` 和 `[Basic]` 的纯 INI 文件。
- 地图必须包含实际存在的出生点；`start` 越界会在准备阶段被拒绝。

## 硬链接失败或跨文件系统

- 现象：`EXDEV`、`Invalid cross-device link`，或 prepare 在资源复制阶段失败。
- 游戏源和目标必须位于同一文件系统；把 `target_dir` 放到与 Steam 安装相同的盘。
- 不要选择与游戏安装或输入路径重叠的目标。

## 游戏正在运行

- 现象：`Game is running from ...; close it before preparing`。
- 先正常退出该目录启动的游戏，再执行 `prepare --update`；准备脚本不会自动关闭游戏。
- 进程路径无法确认时也会拒绝部署，这是有意的 fail-closed 行为。

## protoc 版本或构建失败

- `doctor --stage build` 会核对 `libprotoc 3.21.12`；其他版本不能用于当前 vendor 的 protobuf。
- 构建日志在 `build/game-runtime/logs/`；首次 CMake 配置可能因 GoogleTest 下载失败，保留日志后重试或按[构建说明](build-and-prepare.md#构建)处理。
- 不要为了让构建通过而修改 vendor 源码；维护补丁必须登记在来源清单。

## PowerShell 或 wslpath 不可用

- 准备阶段需要 Windows PowerShell 和 WSL interop。确认 `/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe` 存在，且 `wslpath` 可执行。
- 从 WSL 启动 Windows 程序时不要用 `cmd /c start`；沿用 `run_game.py` 和 setup 的进程管理入口。

## 路径、长路径与杀毒软件

- 避免 OneDrive 同步目录和过长的中文/空格路径；目标目录应使用短且本机的路径。
- 修改版 launcher 和 DLL 注入可能被杀毒软件误报；不要自动关闭防护或添加排除项，先核对来源和哈希，再人工处理。

## MCP 工具消失或连接失败

- 修改服务源码后需要重启 MCP 子进程，客户端才会重新发现工具。
- 先跑 `verify --json` 确认握手；再看 stderr 和 `diagnose_game.py` 输出。
- 不要把调试信息写到 stdout；stdio 的 stdout 只允许 JSON-RPC。

## DSH 插件路径错误

- 插件的 [cordis.patch.yml](../../harness-plugins/dsh/dsh-ra2yr-agent/cordis.patch.yml) 使用绝对路径；把仓库移到别处或换解释器后，需要同步 profile 中的 `command`、`cwd`。
- 插件安装不会自动重启已运行的 Host；按[DSH 接入](../plugin/README.md)确认激活和工具可见性。

## 需要更多证据

```bash
python3 scripts/diagnose_game.py --collect
python3 scripts/run_game.py status
```

诊断包包含日志和配置摘要，提交前先清理私人路径和凭据。
