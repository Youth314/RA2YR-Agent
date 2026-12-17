# 快速开始：WSL＋Windows 源码部署

本教程对应源码构建路径：WSL 中运行 Python 和构建工具，Windows 中运行游戏、PowerShell 和 loader patch 使用的 Python。不想安装构建工具时改用[免构建 release 部署](release.md)；外部输入与目录要求见[外部输入与目录契约](inputs.md)。原生 Windows 运行仍在验收中，见[兼容性矩阵](../compatibility.md)。

## 前置条件

| 项目 | 要求 |
| --- | --- |
| 游戏 | Windows 上合法安装 Steam《红色警戒 2：尤里的复仇》；确认 `gamemd.exe`、`BINKW32.DLL`、`Blowfish.dll`、`RA2MD.INI` 和 MIX 资源存在 |
| WSL | WSL2 与 Windows interop；网络模式能把 WSL 的 `127.0.0.1` 转发到 Windows |
| Python | WSL 中 Python 3.11 及以上；MCP 与准备脚本主体使用标准库，地图渲染需要运行 MCP 的 Python 环境安装 `Pillow>=11` |
| 构建工具 | Git、CMake、make、protoc **3.21.12**、MinGW i686 工具链、目标 zlib 和 MinGW runtime；安装方式见[部署指引](setup.md#输入与依赖) |
| Windows Python | 可从 WSL 调用；安装 `iced_x86`，用于运行上游 loader patch 工具 |
| spawner | `yr-patches.zip`；SHA-256 必须为 `a6d4a85cca7d5c56d864c5a36d9283214d66fb7b5e7ca47b0b65b2078a6bb95f` |
| 地图 | 含 `[Map]` 和 `[Basic]` 的已解包纯 INI 地图 |

不要使用 `.mmx`／`.yro` 容器作为 `map_file`，也不要在 prepare 期间让游戏运行。缺少的工具先按 `doctor` 输出逐项修复，不要跳过检查继续构建。

## 1. 初始化

在仓库根目录执行；路径按本机修改。`--target-dir` 必须与游戏源位于同一文件系统，以便准备阶段建立硬链接：

```bash
DATA_HOME="$HOME/ra2yr-agent-data"

python3 scripts/setup.py --home "$DATA_HOME" init \
  --source-dir "/mnt/d/Steam/steamapps/common/Command & Conquer Red Alert II" \
  --target-dir "/mnt/d/Games/ra2yr-instance" \
  --spawner-archive "$HOME/Downloads/yr-patches.zip" \
  --map-file "$HOME/Downloads/duel.map" \
  --windows-python "python.exe"
```

预期：输出 `created .../game-runtime.local.json`；配置已写入上述路径。后续命令沿用同一 shell 中的 `DATA_HOME`。需要多席位时改用 `--instances-root <目录池根路径>`，并阅读[同机多实例](build-and-prepare.md#同机多实例)。

## 2. 检查构建环境

```bash
python3 scripts/setup.py --home "$DATA_HOME" doctor --stage build
```

预期：所有行以 `PASS:` 开头。出现 `MISSING:` 时按提示安装，或回到[部署指引](setup.md#输入与依赖)核对工具版本；`protoc` 必须是 `libprotoc 3.21.12`。

## 3. 构建

```bash
python3 scripts/setup.py --home "$DATA_HOME" build --component engine --jobs 4
python3 scripts/setup.py --home "$DATA_HOME" build --component ddraw --jobs 4
```

预期：两条命令最后输出 `Build complete:`，产物在 `build/game-runtime/artifacts/`。首次 CMake 配置可能下载固定提交的 GoogleTest；网络失败时保留日志并按[构建说明](build-and-prepare.md#构建)处理。

## 4. 检查并准备游戏目录

```bash
python3 scripts/setup.py --home "$DATA_HOME" doctor --stage prepare
python3 scripts/setup.py --home "$DATA_HOME" prepare
```

预期：`doctor` 全部 `PASS`；`prepare` 输出 `Progress: <阶段>=succeeded`，目标目录出现 `gamemd-spawn-ra2yrcpp.exe`、`libra2yrcpp.dll` 和 `game-runtime-manifest.json`。准备失败会保留部分现场，不要直接把它当作已受管目录；选择新目标或按[准备说明](build-and-prepare.md#准备游戏目录)处理。

## 5. 验收

离线验收不需要启动游戏：

```bash
python3 scripts/setup.py --home "$DATA_HOME" verify --json
```

预期：JSON 中 `"ok": true`，且 `mcp-dry-run` 为 `true`。然后启动游戏并做一次只读观测：

```bash
python3 scripts/setup.py --home "$DATA_HOME" run -- python3 scripts/run_game.py start
python3 scripts/setup.py --home "$DATA_HOME" verify --game --json
```

预期：`run_game.py start` 等待服务端口后返回；`verify --game` 的 `game-read` 为 `true`。游戏未进入对局时观测可能失败，先确认画面和对局阶段，再重试。

## 6. 接入 Agent

MCP 服务从仓库根目录启动：

```bash
python3 scripts/setup.py --home "$DATA_HOME" run -- python3 scripts/run_mcp.py
```

使用 `game.map.render` 前，运行 MCP 服务的 Python 环境需要安装 `Pillow>=11`（依赖声明在仓库根目录 `pyproject.toml`）；没有 Pillow 时其他功能仍可用，地图渲染会返回不可用错误。

该进程通过 stdio 与 MCP 客户端通信，不要在前面加会向 stdout 打印提示的 shell 包装。DSH 接入、profile 安装和工具可见性验收见[DSH 插件](../plugin/README.md)。

## Agent 执行提示

- 所有阶段优先显式传 `--home`，不要依赖父 shell 中可能过期的变量。
- 用 `doctor --json`、`verify --json`，按退出码和 `ok` 判断，不要解析人类可读行；`doctor --stage prepare` 会实际执行一次 Windows Python 的 `import iced_x86`。
- 任一阶段失败就停止并保留输出；不要自动重试 `prepare`，也不要在失败后复用部分目录。
- 不要在 `prepare` 期间启动或关闭游戏；不要让目标目录与游戏安装目录重叠，目标与源必须位于同一文件系统。
- 失败时收集 `python3 scripts/diagnose_game.py --collect` 生成的诊断包，并先检查其中的本机路径。

更多排错见[故障排查](troubleshooting.md)。
