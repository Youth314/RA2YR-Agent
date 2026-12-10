# Windows 免构建发布与原生运行

> 所属分支：feat/windows-release

## 概述

Windows 用户不装 WSL 构建工具也能部署：CI 交叉构建 Windows 产物并生成可校验 release，随后适配原生 Windows Python。先交付免构建安装，再扩展原生运行。

## 计划步骤

1. 发布工具：`release.py` 按白名单打包，生成清单、`SHA256SUMS` 与许可，校验哈希。
2. 输入契约：新增 `docs/runtime/inputs.md`，列明游戏、地图、spawner、Python 的获取、校验与目录角色。
3. 检查增强：`doctor --stage prepare` 校验输入、哈希、目录重叠、同文件系统与 `iced_x86`，缺失项给出提示。
4. 安装集成：`setup.py artifacts install|verify`、`doctor --stage artifacts`；安装更新 `artifacts_dir`。
5. CI 发布：tag 触发，ubuntu-24.04 构建 engine/ddraw、测试、打包、来源证明、draft release。
6. 原生运行时：`runtime/platform.py` 统一 PowerShell、路径与子进程环境；Windows 跳过 POSIX 权限假设，更新文档并实机验收。
7. 工作区整合：`setup.py workspace init --root ... --name ...`，统一 `agents/` 布局并补充 DSH 会话 cwd 说明。

## 检查点

- [ ] 现有产物打包后，临时 HOME 完成安装、`doctor --stage artifacts`、`prepare`、`verify`
- [x] 缺失游戏、地图或 spawner，以及目录重叠、跨文件系统时，`doctor` 拒绝并给出获取或修复提示
- [ ] tag 干跑产出 zip、清单与来源证明，draft release 可复核
- [ ] Windows runner 离线测试通过，平台路径单测覆盖
- [ ] 文档、兼容性与链接检查通过，Windows 实机部署归档结果
- [x] `workspace init` 的创建、更新与拒绝非法路径测试通过，统一布局文档完成

## 预计改动范围

- 运行时：`runtime/platform.py`、`process.py`、`paths.py`、`prepare_game.py`
- 发布：`release.py`、`setup.py`、`check_build_current.py`
- CI：`.github/workflows/release.yml`、`ci.yml`
- 测试：`test_release.py`、`test_platform.py`、`test_setup.py` 及受影响测试
- 文档：`README.md`、`docs/compatibility.md`、`docs/runtime/inputs.md`、`storage.md`、`workspace.md` 及相关部署页面

## 验收

- Linux：`python3 -m unittest discover -s tests`、`CI_DIFF_BASE=main ./scripts/check-ci.sh`、`python3 scripts/check_docs.py` 通过。
- 发布干跑：打包现有产物，临时 HOME 安装并执行 `doctor --stage artifacts`、`prepare`、`verify --json`。
- 输入契约：缺失游戏、地图或 spawner，以及目录重叠、跨文件系统时 `doctor` 拒绝并提示；release 包不含这些资源。
- Windows：`windows-latest` 离线测试通过；实机完成部署并归档。
- release 说明显著标注 YRpp 授权未确认；发布范围由维护者决定。

## 其他

- 前置：`feat/deployment-foundation` 已合并；从最新 main 切 `feat/windows-release`，先处理 `game-knowledge` 未提交改动。
- 外部输入由用户提供并显式指定：游戏本体、地图、spawner、Windows Python；release 不自动下载或打包这些内容。
- 目录角色固定：游戏源只读，目标与源同文件系统，artifacts 与 HOME 独立，重叠或路径不合法时 `prepare` 拒绝。
- YRpp 授权未确认，按维护者决定继续使用；发布说明须显著标注该状态。
- 打 tag、推送、发布与合并 PR 需另行明确同意。
- 原生 Windows 仍需 Git、Python 3.11+、`iced_x86` 与 PowerShell；运行时保持标准库。
