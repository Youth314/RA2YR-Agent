# 首次部署与初始化

当前完整部署路径为 **WSL＋Windows**：Python、构建工具及可选 DSH 在 WSL 中运行，游戏、PowerShell 和用于 patch 的 Python 在 Windows 中运行。支持范围与未验收组合见[兼容性矩阵](../compatibility.md)；首次部署优先按[快速开始](quickstart.md)走通主路径。不想安装构建工具时，改用[免构建 release 部署](release.md)；外部输入与目录要求见[外部输入与目录契约](inputs.md)。

## 输入与依赖

| 输入 | 获取及要求 |
| --- | --- |
| 项目源码 | 普通 Git clone 已包含 vendor 快照，无需初始化 submodule；MCP、准备与运行脚本主体使用标准库，要求 Python 3.11 以上；地图渲染需要运行 MCP 的 Python 环境安装 `Pillow>=11`；loader patch 使用 Windows Python，需要 `iced_x86` |
| 游戏本体 | 请自行安装 Steam 游戏，并确认 `gamemd.exe`、`BINKW32.DLL`、`Blowfish.dll`、`RA2MD.INI` 和 MIX 资源；文件存在只说明输入初步齐全，不证明发行版兼容 |
| WSL 构建工具 | Git、CMake、make、原生 protoc **3.21.12**、MinGW i686 的 gcc/g++/ar/objdump/windres、目标 zlib 头文件和静态库、MinGW runtime；目标 protobuf 从 vendor 构建 |
| Windows 互操作 | WSL interop、`wslpath`、Windows PowerShell、可从 WSL 调用的 Windows Python（安装 `iced_x86`）；WSL 下使用默认系统盘 PowerShell 路径，原生 Windows 从 PATH 查找 |
| WSL 网络 | 能把 WSL 的 `127.0.0.1` 转发到 Windows 游戏服务，例如 mirrored networking；默认 NAT 模式通常不可达 |
| spawner | [CnCNet yr-patches 归档](https://github.com/CnCNet/yr-patches/releases/download/latest/yr-patches.zip)，本地保存为 ZIP；下文说明固定哈希 |
| 地图 | 需自行准备包含 `[Map]` 和 `[Basic]` 的已解包纯 INI 地图；`.mmx`／`.yro` 容器不能直接使用 |
| DSH（可选） | 单独安装的 DSH 及其依赖、Node.js 和 pnpm；插件 `engines.dsh` 只放行 `>=0.3.0-rc.4 <0.3.0-rc.5`，需核对精确版本／commit，不能将依赖声明中的 `*` 或该范围理解为其他版本的兼容承诺 |

请自行安装所需工具，可使用系统包管理器；setup 不自动执行 sudo、下载游戏或修改 shell 启动文件。安装包名随发行版变化，应按上表核对实际命令和版本；`doctor --stage build` 会报告缺失命令、protoc 版本及目标库。引擎 CMake 首次配置仍会获取固定提交的[独立 GoogleTest](https://github.com/google/googletest/archive/03597a01ee50ed33e9dfd640b249b4be3799d395.zip)，因此 vendor 完整不等于完全离线构建。

spawner 的认可 SHA-256 为 `a6d4a85cca7d5c56d864c5a36d9283214d66fb7b5e7ca47b0b65b2078a6bb95f`，以[准备入口](../../scripts/prepare_game.py)的校验为准。上面的 URL 使用浮动 `latest`：若下载内容不匹配，应取得对应归档或经过维护者审查更新固定身份，不能跳过校验。文档没有承诺该历史归档始终可从 latest 下载。

### 补丁与分发边界

ra2yrcpp 和 cnc-ddraw 的维护补丁分别记录在[引擎来源清单](../../vendor/ra2yrcpp/SOURCES.json)和[显示来源清单](../../vendor/cnc-ddraw/SOURCES.json)，构建直接使用修改后的 vendor 源码；无需额外手工套用本机补丁。准备使用的 patch 脚本和数据也取自 vendor，部署记录保留输入身份；运行该工具的 Windows Python 需要安装 `iced_x86`。构建会复制系统 `libwinpthread.a` 后仅修改副本，不要求改系统库。可运行 `python3 scripts/vendor_sources.py` 核对仓库源码；它不能证明其他 checkout 或系统环境没有本机修改。来源及许可统一见[组成与来源](build-and-prepare.md#组成与来源)，尤其 YRpp 授权仍未确认，预构建 release 的说明必须标注该状态，且不得据此分发游戏本体。

## 1. 初始化应用目录

在 WSL 中进入项目根目录，选择一个持久、绝对、无符号链接的目录。下面的路径仅为示例，请按需选择；程序没有默认位置：

```bash
python3 scripts/setup.py --home "$HOME/ra2yr-agent-data" init
```

该命令创建 `config/`、`state/`、`logs/`、`cache/`、`tmp/`、`diagnostics/`，以及部署配置文件。游戏配置采用目录池形态，产物目录指向当前 checkout，Windows Python 默认填写 `python.exe`；`source_dir`、`instances_root`、`spawner_archive` 和 `map_file` 留空，必须填写后才能准备游戏。配置字段见[准备游戏目录](build-and-prepare.md#准备游戏目录)。

也可以在 `init` 时直接传 `--source-dir`、`--target-dir` 或 `--instances-root`、`--spawner-archive`、`--map-file`、`--maps-dir`、`--artifacts-dir`、`--windows-python`，避免手工编辑 JSON；两种目录形态互斥。`--json` 输出 created/preserved 列表，便于 agent 读取。

初始化可以重复执行，已有配置原样保留，既不自动升级也不覆盖；更改 checkout 后需要自行核对产物路径。目录解析不创建数据，`init` 才执行创建；磁盘故障等失败可能留下已创建内容，修复原因后重试即可，脚本不会自动删除已有目录。目录与写入约束见[应用目录说明](storage.md)。

### 迁移已有配置

迁移必须显式指定输入并确认，源文件不变，目标已存在时拒绝替换。请在新 HOME 的首次初始化时使用：

```bash
python3 scripts/setup.py --home "$HOME/ra2yr-agent-data" init \
  --import-config config/game-runtime.local.json --confirm-import
```

只有实际存在的输入才传对应选项；未导入的配置生成默认模板。导入前校验配置基本结构，游戏输入文件、完整对局约束和部署所有权仍由准备阶段校验。已初始化目录若需替换配置，请先备份，再手动处理，setup 不提供强制覆盖选项。

## 2. 加载环境与检查

初始化不会改变父 shell 或运行中的 Host。可明确执行输出的 POSIX shell exports；Windows 或 agent 可用 `--format powershell`、`--format json`：

```bash
eval "$(python3 scripts/setup.py --home "$HOME/ra2yr-agent-data" env)"
python3 scripts/setup.py --home "$HOME/ra2yr-agent-data" doctor --stage build
```

`env` 输出 `RA2YR_AGENT_HOME`、指向该 HOME 的游戏配置路径、当前 checkout 的 `RA2YR_AGENT_ROOT` 和当前 Python 的 `RA2YR_PYTHON`。它不固化运行、席位或请求标识。setup 各阶段及 `run` 同样固定这些值，避免旧配置覆盖变量让不同入口读到不同文件；直接调用其他脚本时则遵循原有配置优先级。

也可以始终显式传 `--home`，不用 eval；该选项放在子命令之前。`doctor` 是只读的初步检查，不创建 HOME、不安装依赖、不连接或启动游戏；`check` 保留为兼容别名。检查失败返回非零，按缺失项修复后重试；检查通过不替代准备入口的内容哈希、目录所有权和 Windows 实际互操作校验。`doctor --json` 输出 `ok`、`stage` 和逐项检查，便于 agent 判断。`windows_python` 使用 Windows 绝对路径时，检查会通过 `wslpath -u` 转换后核对文件是否存在，配置原值不变；`doctor --stage prepare` 还会执行一次 `import iced_x86`，但不会运行 patch 工具或启动游戏。

## 3. 构建与准备

```bash
python3 scripts/setup.py --home "$HOME/ra2yr-agent-data" build --component engine --jobs 4
python3 scripts/setup.py --home "$HOME/ra2yr-agent-data" build --component ddraw --jobs 4
python3 scripts/setup.py --home "$HOME/ra2yr-agent-data" doctor --stage prepare
python3 scripts/setup.py --home "$HOME/ra2yr-agent-data" prepare
```

使用预构建产物时，跳过两条 `build`，改为安装 release 并以 `--stage artifacts` 验收：

```bash
python3 scripts/setup.py --home "$HOME/ra2yr-agent-data" artifacts install \
  --archive "$HOME/Downloads/ra2yr-agent-0.1.0-win32.zip" --json
python3 scripts/setup.py --home "$HOME/ra2yr-agent-data" doctor --stage artifacts --json
```

请先补齐 HOME 中的游戏配置。构建和准备明确执行时才写产物或游戏副本，不会启动游戏。引擎规范产物在仓库构建目录，`RA2YR_AGENT_HOME` 不自动迁移构建或游戏目录；cnc-ddraw 为默认显示方案，选择 source 显示方案时还需安装目录中的相应显示文件。MIX 硬链接要求游戏源与目标在同一文件系统，修改链接资源会影响源安装；不要选择与输入重叠的目标。

安装 release 时，`artifacts install` 默认写入 HOME 的 `artifacts/` 并更新游戏配置的 `artifacts_dir`；`--dest`、`--config`、`--no-config` 控制目标与配置写入。

已配置的引擎构建目录用 `build --component engine --reuse` 增量更新；cnc-ddraw 现有入口要求新构建目录，重建方法见[构建说明](build-and-prepare.md#构建)。setup 不自动删除旧产物。准备新目录失败会保留部分现场，不能直接视为已受管目录；选择新目标或检查后明确处理残留，详见[准备说明](build-and-prepare.md#准备游戏目录)。已受管副本使用：

```bash
python3 scripts/setup.py --home "$HOME/ra2yr-agent-data" prepare --update
```

局部更新可追加 `--only`，但必须同时指定 `--update`；字段与限制沿用准备入口。启动游戏不属于 setup 自动流程，后续操作见[运行操作](operations.md)或[DSH 接入](../plugin/README.md)。

## 4. 验收

准备完成后先做离线验收，不启动游戏；使用 release 时先执行 `doctor --stage artifacts --json`：

```bash
python3 scripts/setup.py --home "$HOME/ra2yr-agent-data" verify --json
```

`verify` 启动临时 MCP 子进程，验证 stdio 握手和工具清单；`ok` 为 true 表示这一层通过。需要验证游戏读取时，先按[运行操作](operations.md)启动游戏，再执行 `verify --game --json`，或直接运行 `python3 scripts/smoke_observation.py`。

## 5. 可选 DSH 接入

### 兼容基线

插件 `package.json` 的 `engines.dsh` 声明 `>=0.3.0-rc.4 <0.3.0-rc.5`，只放行本次验收的 `0.3.0-rc.4` 预发行版本；该范围不是其他版本的兼容承诺，也无法表达同版本号下不同的 checkout commit。部署时应记录 DSH 精确 commit、未提交修改及 Node／pnpm 版本，针对该组合执行插件构建、类型检查与测试，再验收 Host 中的 bundle 激活、设置页及工具／提示词边界。仅能打开 DSH 页面，或通过离线 MCP 握手，不代表整个组合已验收。插件和游戏实机验收见[DSH 验证说明](../plugin/README.md#验证)。

已验证的构建／离线测试组合为 DSH `0.3.0-rc.4`、commit `9e7a0955611d0ce6ad198b8b750cbb90ee1d120b`（无已跟踪源码修改）、Node.js `24.24.0`、pnpm `11.28.5`：插件三套类型检查、构建与 191 个 Node 测试通过。该记录不是实际 Host、GUI 或游戏兼容验收，也不是最低版本承诺；其他组合需重新检查。

将所选 DSH checkout 的绝对路径设置到仅当前 shell 使用的变量，先在该 checkout 按 DSH 自身说明安装依赖并构建其类型声明。下面的命令会从该目录使用构建工具，不联网安装、不修改它的源码或 node_modules：

```bash
python3 scripts/setup.py doctor --stage dsh
python3 scripts/setup.py plugin --dsh-root "$DSH_ROOT"
```

请将 `DSH_ROOT` 设置为所选 DSH checkout 的绝对路径，setup 不推断本机其他 checkout 为兼容基线。插件构建入口同时支持类型检查和测试，具体命令见[插件开发说明](../../harness-plugins/dsh/dsh-ra2yr-agent/README.md)。

为每个 Agent 初始化长期工作区；DSH 玩家会话的工作目录选对应目录：

```bash
python3 scripts/setup.py workspace init \
  --root "$HOME/ra2yr-agents" --name player-a --json
```

工作区不要放在仓库、游戏安装目录或实例目录内；完整约定见[对战工作区](workspace.md)。

安装 bundle 必须显式指定实际 profile：

```bash
python3 scripts/setup.py plugin --dsh-root "$DSH_ROOT" --install --profile web
```

安装会修改该 profile 的依赖，启用配置 HMR 的 Host 可能当场激活 bundle；不要用它试探一个正在使用的 Host。它不会替你重启 Host，给旧进程补环境，或启动替代 Web 服务。给新 Host 加载上述环境后，按其正常方式启动；若需改变已运行 Host 的环境或重载插件，请明确安排重启或重载。

## 统一执行其他命令

不修改 shell 环境时，可以用 `run` 给子进程注入同一组变量，并在本 checkout 作为工作目录执行：

```bash
python3 scripts/setup.py --home "$HOME/ra2yr-agent-data" run -- python3 scripts/diagnose_game.py
```

命令以 argv 直接执行，不经过额外 shell，子进程退出码传回调用者。运行 DSH 等任意命令时同样适用；执行前请确认命令行为、端口占用及已有进程的处理方式。
