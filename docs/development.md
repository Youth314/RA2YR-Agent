# 开发说明

仓库提供游戏侧构建、准备脚本及标准库离线测试，运行条件见[游戏侧运行环境](runtime/README.md)。GitHub Actions 工作流运行计划格式与收尾、vendor 完整性、离线测试和 PR 差异空白检查，详情见[贡献指南](../CONTRIBUTING.md#合并条件)。

## 工作入口

- [贡献指南](../CONTRIBUTING.md)：分支、提交、PR 与合并流程。
- [根 Agent 指引](../AGENTS.md)：Agent 工作规则、计划入口与操作授权。
- [文档指引](AGENTS.md)：文档编写与验证要求。
- [模型文本的维护](actions/README.md#模型文本的维护)：MCP instructions、工具 description 的编辑位置、生效方式与校验。

## 第三方源码

构建使用仓库内的 vendor 快照，不要求递归初始化 submodule。来源、许可边界与构建联网条件见[游戏侧运行环境组成与来源](runtime/build-and-prepare.md#组成与来源)及[构建说明](runtime/build-and-prepare.md#构建)。

## 检查

- 计划格式检查：执行 `python3 scripts/check_plan_format.py`，检查 `drafts/` 与 `active/` 下的 Markdown 计划。
- CI 检查：从仓库根目录执行 `CI_DIFF_BASE=main ./scripts/check-ci.sh`，要求目标分支已存在于本地。
- 本地未提交和已暂存差异：分别执行 `git diff --check` 与 `git diff --cached --check`。

离线脚本测试从仓库根目录执行 `python3 -m unittest discover -s tests -v`，使用 Python 3.11 及以上版本，不启动游戏。生命周期与命令队列回归测试在检测到 `c++` 编译器时编译并运行标准 C++17 测试（含退出/入队并发）；缺少编译器时明确跳过该项，其余测试仍运行。
