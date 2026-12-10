# 外部输入与目录契约

本仓库和 release 只提供代码、构建产物与许可文本。游戏本体、地图、spawner 和 Windows Python 由使用者提供并显式指定；`setup.py` 不自动下载、不猜测 Steam 路径、不修改游戏安装目录。

## 外部输入

| 输入 | 提供方式 | 校验 |
| --- | --- | --- |
| 游戏本体 | 自行安装 Steam 版《红色警戒 2：尤里的复仇》 | `source_dir` 中存在 `gamemd.exe`、`BINKW32.DLL`、`Blowfish.dll`、`RA2MD.INI` 与 MIX 资源；版本和哈希尚未绑定 |
| 地图 | 自行取得并解包 | `map_file` 是含 `[Map]`、`[Basic]` 的纯 INI；`.mmx`、`.yro` 容器不能直接使用 |
| spawner | 从 CnCNet 发布页下载 `yr-patches.zip` | SHA-256 必须为 `a6d4a85cca7d5c56d864c5a36d9283214d66fb7b5e7ca47b0b65b2078a6bb95f` |
| Windows Python | 安装 Python 3.11 及以上，并安装 `iced_x86` | `windows_python` 可执行；`doctor --stage prepare` 会执行一次 `import iced_x86` |
| release 产物 | 下载本仓库 release，或本地构建 | `release-manifest.json`、`manifest.json` 与逐文件 SHA-256 |
| DSH（可选） | 单独安装 DSH checkout | 版本与 Host 兼容性按[部署指引](setup.md#5-可选-dsh-接入)核对 |

`map_file` 是本次部署实际使用的单个地图文件；可选的 `maps_dir` 只供设置页浏览和选择，`prepare` 不会从中自动挑地图。只填 `maps_dir` 而不填 `map_file` 会在 `doctor` 中失败。设置页只扫描 `maps_dir` 当前层的 `.map`，同名 `.png` 仅作预览；地图是外部输入，不随仓库或 release 分发，个人地图放在 `local/` 或部署根目录的 `inputs/maps/` 下。

仓库不包含上述游戏资源、spawner 归档、地图或 Windows Python。需要联网获取的工具和资源由使用者自行安装；`setup.py` 不执行 `sudo`，也不写 shell 启动文件。

## 目录角色

| 路径 | 角色 | 约束 |
| --- | --- | --- |
| `RA2YR_AGENT_HOME` | 应用配置、状态、日志、缓存与诊断 | 绝对路径，无符号链接；由 `init` 创建；不默认使用用户主目录 |
| `source_dir` | Steam 游戏安装 | 只读输入；准备脚本只读取和建立硬链接，不写入 |
| `target_dir` / `instances_root` | 实验游戏副本 | 可写；与 `source_dir` 位于同一文件系统/卷；不得与源、artifacts、HOME、仓库重叠；每个 agent 席位一个目录。`target_dir` 是一个精确目录；`instances_root` 是父目录，席位 `i` 固定使用 `<root>/inst-<i+1>` |
| `artifacts_dir` | release 安装目录或本地构建产物 | 含 `manifest.json` 和引擎文件；不得位于游戏源或目标内 |
| 仓库 checkout | 脚本、vendor、patch 工具 | 运行时只读；构建输出写入 `build/` |
| Agent 工作区 | 每个 Agent 的长期笔记与 helper | 由人创建，不属于应用 HOME；推荐放在部署根目录的 `agents/<name>`，见[对战工作区](workspace.md) |

`target_dir` 与 MIX 硬链接必须同卷：WSL 下通常意味着同一 `/mnt/<盘符>`，原生 Windows 下意味着同一盘符。跨卷时准备会在建立硬链接时失败，`doctor` 会提前报告。

## 推荐布局

把应用数据、release 产物、实例目录和外部输入放在同一个部署根目录下，路径更集中，也便于整体迁移或清理：

```text
D:\RA2YR\
  repo\          # 仓库 checkout，可选位置
  data\          # RA2YR_AGENT_HOME
  artifacts\     # release 安装目录
  instances\     # instances_root，prepare 创建 inst-1、inst-2……
  inputs\
    yr-patches.zip
    maps\
      example.map
  agents\
    player-a\    # DSH 会话工作目录
    player-b\
```

前提是部署根目录与游戏源位于同一盘符；如果游戏在 `C:`，把根目录放到 `C:`。仓库可以放在根目录内，但 `instances`、`data`、`artifacts` 必须与仓库、游戏源和彼此保持非嵌套关系。

对应配置：

```json
"instances_root": "D:/RA2YR/instances",
"spawner_archive": "D:/RA2YR/inputs/yr-patches.zip",
"map_file": "D:/RA2YR/inputs/maps/example.map",
"maps_dir": "D:/RA2YR/inputs/maps",
"artifacts_dir": "D:/RA2YR/artifacts"
```

HOME 使用 `D:/RA2YR/data`，安装 release 时指定 `--dest D:/RA2YR/artifacts`。`maps_dir` 只服务设置页浏览，`map_file` 仍是 `prepare` 的实际输入。

## 推荐顺序

```bash
python3 scripts/setup.py --home "$DATA_HOME" init \
  --source-dir "/mnt/d/Steam/steamapps/common/Command & Conquer Red Alert II" \
  --instances-root "/mnt/d/Games/ra2yr-instances" \
  --spawner-archive "$HOME/Downloads/yr-patches.zip" \
  --map-file "$HOME/Downloads/duel.map" \
  --windows-python "python.exe"

python3 scripts/setup.py --home "$DATA_HOME" artifacts install --archive "$HOME/Downloads/ra2yr-agent-0.1.0-win32.zip" --json
python3 scripts/setup.py --home "$DATA_HOME" doctor --stage prepare --json
python3 scripts/setup.py --home "$DATA_HOME" prepare
python3 scripts/setup.py --home "$DATA_HOME" verify --json
```

`init` 只校验路径形状，允许先建立配置、后补齐输入；`artifacts install` 校验 release 清单并更新 HOME 配置的 `artifacts_dir`；`doctor` 只读检查输入、哈希、目录重叠、同文件系统和 `iced_x86`；`prepare` 再做完整校验与部署。

## 失败处理

- `doctor` 返回非零或 `"ok": false` 时停止，按对应检查补齐输入或修正目录，不要跳过继续 `prepare`。
- `prepare` 失败会保留部分现场，不能当作已受管目录；选择新目标或按[准备说明](build-and-prepare.md#准备游戏目录)处理，不要盲目重试。
- 目录重叠、符号链接、跨文件系统或 release 哈希不符都属于拒绝条件；不要用复制、改哈希或改清单绕过。
- 日志、配置和诊断包可能含本机路径；分享前先检查。
