# 文档入口

本目录记录仓库当前事实，面向项目使用者和贡献者。项目目标与范围见 [项目 README](../README.md)。

## 先读这个

- [快速开始](runtime/quickstart.md)：当前 WSL＋Windows 源码部署的完整步骤与验收。
- [免构建 release 部署](runtime/release.md)：下载预构建产物后安装、校验与准备。
- [外部输入与目录契约](runtime/inputs.md)：游戏、地图、spawner、Python 与目录要求。
- [兼容性与支持范围](compatibility.md)：当前支持的平台、游戏、Python、地图和发布状态。
- [故障排查](runtime/troubleshooting.md)：首次部署的高频失败与证据收集。
- [整体架构](architecture.md)：仓库职责划分、子系统目录与运行时数据流。

## 子系统

- [actions/](actions/README.md)：内置 Action 清单（由代码生成）、可调用的接口、返回与错误约定、配置开关。
- [engine/](engine/README.md)：EnginePort 接入边界、连接与刷新语义、事件接收。
- [mcp/](mcp/README.md)：工具参考、传输约定与错误语义。
- [plugin/](plugin/README.md)：DSH 插件与接入方式。
- [runtime/](runtime/README.md)：运行环境入口；构建准备、显示配置、运行操作与进程生命周期分文说明。

## 协作与开发

- [贡献指南](../CONTRIBUTING.md)：问题反馈、分支、提交、PR 与合并流程。
- [开发说明](development.md)：开发条件、工作入口与可用检查。
- [文档指引](AGENTS.md)：Agent 编写和维护文档的规则。

未完成任务使用 [计划目录](../.agents/plans/)，可复用的 Agent 工作流程放在 [Skills](../.agents/skills/README.md)，不在本目录维护计划或工作日志。
