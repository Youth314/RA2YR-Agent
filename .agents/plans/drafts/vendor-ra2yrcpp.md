# ra2yrcpp Vendor 迁移
> 所属分支：`chore/vendor-ra2yrcpp`

## 概述

将 ra2yrcpp 及全部递归依赖的固定源码快照纳入 `vendor/ra2yrcpp/`，统一管理后续修改、构建与提交。

## 计划步骤

1. 以官方提交 `ee215f5a01f709c52b1fe4dd333d16cbe5d5f146` 为基线，核对全部组件的来源、固定提交和许可证。
2. 将主库和递归依赖导入 `vendor/ra2yrcpp/`，保留目录结构与许可证，记录来源清单及原始源码指纹，处理嵌套 Git 元数据和忽略规则。
3. 移除 `third_party/ra2yrcpp/` 的 gitlink 和对应子模块配置，使用普通 Git 文件管理 vendor 源码。
4. 调整构建、游戏准备及产物清单，使用来源记录、本仓库版本和实际源码指纹识别构建输入。
5. 适配检查流程，核验原始快照完整性，对项目维护的修改保留差异检查；重新构建 DLL、CLI 和 loader 工具，运行离线测试。
6. 更新文档及运行基线计划的依赖关系，完成迁移提交，经确认后合回 `chore/game-runtime`。

## 检查点

- [x] 确认源码范围、来源和许可记录（YRpp 标记授权未核实，按确认用途先本地开发）。
- [x] 完成源码快照导入及 submodule 转换。
- [x] 完成构建、版本记录和检查适配。
- [x] 构建与离线测试通过。
- [ ] 完成文档和迁移提交。

## 预计改动范围

| 文件/目录 | 用途 |
|---|---|
| `vendor/ra2yrcpp/` | 主库、协议与递归依赖源码 |
| `vendor/ra2yrcpp/SOURCES.json` | 组件来源、固定提交、许可证位置及原始源码指纹 |
| `.gitmodules`、`.gitignore`、`third_party/ra2yrcpp/` | 移除原子模块引用并调整忽略规则 |
| [构建入口](../../../scripts/build_engine.py)、[准备入口](../../../scripts/prepare_game.py) | 调整路径、源码识别和产物验证 |
| `tests/`、[CI 检查入口](../../../scripts/check-ci.sh) | 导入完整性及相关回归检查 |
| `docs/`、[README](../../../README.md) | 更新依赖管理和构建说明 |
| [运行基线计划](../drafts/game-runtime.md) | 更新 vendor 路径及 CLI 修复依赖 |

## 验收

- 普通克隆即可取得纳入范围的源码，原子模块引用清理完整。
- 导入内容与固定基线一致，来源、依赖版本和许可证可追溯。
- DLL、CLI 和 loader 工具构建成功，产物清单能够识别实际源码。
- 离线测试、本地 CI、差异和文档检查通过。
- 迁移形成独立提交，CLI 原有初始化缺陷保持可复现。

## 其他

- 源码快照约 5337 个文件、62.6 MiB，构建工具链和 CMake 额外下载项分别记录来源与版本。
- 顺序为 vendor 迁移、CLI 修复、游戏运行基线验收；CLI 修复在本仓库的 `fix/ra2yrcpp-cli` 分支单独实施。
- 每个主题分支从更新后的 `chore/game-runtime` 创建，完成后合回该整合分支；最终由整合分支向 main 提交一个 PR。
- 最终合并按现有规范默认 squash；保留阶段提交的 merge commit 方式另行确认。
- 原 fork 保留作为参考和上游交流渠道；合并与推送逐次确认。
