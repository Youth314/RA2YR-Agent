# 文档入口

本目录记录仓库当前事实，面向项目使用者和贡献者。项目目标与范围见 [项目 README](../README.md)。

## 阅读入口

- [贡献指南](../CONTRIBUTING.md)：问题反馈、分支、提交、PR 与合并流程。
- [开发说明](development.md)：当前开发条件、工作入口与可用检查。
- [游戏侧运行环境](game-runtime.md)：vendor 源码与许可边界、固定引擎构建、独立游戏副本和文件来源。
- [EnginePort 游戏接口](interfaces/engineport.md)：Python Action API、生产、放置与单位命令及可见性限制。
- [MCP 工具参考](interfaces/mcp-tools.md)：Action 提供的工具、参数、返回、错误语义与启用配置。
- [通用事件推送](interfaces/events.md)：C++ 发布入口、独立事件流、缓存上限及断连恢复边界。
- [游戏进程生命周期接口](interfaces/game-process.md)：启动、状态查询与关闭工具的语义和限制。
- [DSH MCP 接入](dsh-mcp.md)：可选配置、现有 profile 接入、工具发现与实机验证。
- [文档指引](AGENTS.md)：Agent 编写和维护文档的规则。

未完成任务使用 [计划目录](../.agents/plans/)，可复用的 Agent 工作流程放在 [Skills](../.agents/skills/README.md)，不在本目录维护计划或工作日志。
