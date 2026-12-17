# 免构建 release 部署

release 提供交叉编译好的 Windows 引擎与显示产物，适合不想安装 CMake、MinGW 和 protoc 的使用者。游戏、地图、spawner 与 Windows Python 仍需自行准备，边界见[外部输入与目录契约](inputs.md)。下文用 `DATA_HOME` 表示 `init` 时选择的绝对应用目录。

## 前置条件

| 项目 | 要求 |
| --- | --- |
| 仓库 | 普通 clone；运行脚本和 vendor patch 工具来自 checkout |
| release | 与当前 main 对应的 `ra2yr-agent-<版本>-win32.zip` |
| Python | WSL 中 Python 3.11 及以上；原生 Windows 运行时仍在验收中；使用地图渲染时，运行 MCP 的 Python 环境需安装 `Pillow>=11` |
| 游戏输入 | 按[外部输入](inputs.md#外部输入)准备游戏目录、地图、spawner 与 Windows Python |

## 安装

先按[快速开始](quickstart.md)完成 `init`，或复用已有 HOME。将 release 放到本机后执行：

```bash
python3 scripts/setup.py --home "$DATA_HOME" artifacts install \
  --archive "$HOME/Downloads/ra2yr-agent-0.1.0-win32.zip" --json
```

默认安装到 `$DATA_HOME/artifacts`，并把 HOME 游戏配置的 `artifacts_dir` 更新到该目录；`--dest` 可指定其他绝对目录，`--no-config` 跳过配置更新。目标已有不同文件时拒绝覆盖，相同内容重复安装为无操作。

安装与校验分两步确认：

```bash
python3 scripts/setup.py --home "$DATA_HOME" artifacts verify --json
python3 scripts/setup.py --home "$DATA_HOME" doctor --stage artifacts --json
```

`artifacts verify` 校验 `release-manifest.json`、`SHA256SUMS` 和每个文件；`doctor --stage artifacts` 在 HOME 配置上下文中检查同一目录。`ok` 为 false 时不要继续准备。

## 准备与验收

```bash
python3 scripts/setup.py --home "$DATA_HOME" doctor --stage prepare --json
python3 scripts/setup.py --home "$DATA_HOME" prepare
python3 scripts/setup.py --home "$DATA_HOME" verify --json
```

`doctor --stage prepare` 会检查外部输入、release 哈希、目录重叠、同文件系统与 `iced_x86`。准备完成后 `verify --json` 只验证 MCP 握手与工具发现，不启动游戏；游戏实机观测见[运行操作](operations.md)。

## 校验来源

release 页面同时提供 zip 和构建来源证明。下载后可以核对 `SHA256SUMS` 与 `release-manifest.json`；需要证明 zip 由本仓库的 GitHub Actions 构建时，使用 GitHub CLI：

```bash
gh attestation verify ra2yr-agent-0.1.0-win32.zip --repo Youth314/RA2YR-Agent
```

离线校验只证明文件与清单一致，不证明清单本身来自维护者；需要更强信任时同时核对 release 页面和来源证明。

## 许可状态

release 中的 `libra2yrcpp.dll` 等文件由 GPL-3.0 的 ra2yrcpp 与未声明许可的 YRpp 源码构建。`THIRD-PARTY-NOTICES.md` 记录该状态；YRpp 再分发授权仍未确认，发布范围由维护者决定。
