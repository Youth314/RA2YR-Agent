# 开发说明

仓库尚无应用代码、依赖配置或应用测试命令。GitHub Actions 基础工作流运行计划收尾和 PR 差异空白检查，详情见 [贡献指南](../CONTRIBUTING.md#合并条件)。

## 工作入口

- [贡献指南](../CONTRIBUTING.md)：分支、提交、PR 与合并流程。
- [根 Agent 指引](../AGENTS.md)：Agent 工作规则、计划入口与操作授权。
- [文档指引](AGENTS.md)：文档编写与验证要求。

## 检查

- CI 检查：从仓库根目录执行 `CI_DIFF_BASE=main ./scripts/check-ci.sh`，要求目标分支已存在于本地。
- 本地未提交和已暂存差异：分别执行 `git diff --check` 与 `git diff --cached --check`。

当前尚无应用代码或应用测试。
