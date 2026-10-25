# RA2YR-Agent
## 项目总览
一个能通过 MCP 连接并操作本地 RA2YR 游戏进程的 Agent。

## 设计与技术方案

### 设计目标
Harness 通过 MCP 服务与本地游戏进程交互，MCP 服务端主要提供以下两个能力：游戏相关 tools、游戏事件通知，其余能力交给 Harness 接线（比如如何挂载tools，如何唤醒模型），并提供一个基于 Deepseek-Harness（dsh）的完整示例。

### 项目构成
* MCP 服务器：MCP 服务定义及基础设施，包括底层与游戏交互的引擎

* dsh 插件：一个 dsh 插件作为完整的 Harness 接入本 MCP 的示例

### 技术栈
底层使用 ra2yrcpp 与游戏交互，并随时完善其内容，同时设计构建基础设施，如游戏本体检查和准备，dll 注入等；

使用 python 与 ra2yrcpp 的 websocket 通信，封装其原始信息并定义一个 MCP 服务器。

### 总体架构
游戏进程 -> 引擎层 -> MCP 服务器 -> Harness 插件 -> LLM

## MVP 定义

首版支持 Steam 版本的 RA2YR（1.001）游戏资源，使用仓库内的 [ra2yrcpp 源码快照](vendor/ra2yrcpp/)。构建、来源与许可边界见[游戏侧运行环境](docs/runtime/README.md)。根 MIT 许可仅适用于本项目自有部分，不覆盖第三方源码；

MCP 服务端提供以下几种 tools：
* 获取当前游戏状态
* 建造并放置建筑
* 生产单位
* 控制单位移动
* 控制单位攻击

以及以下事件通知：
* 建筑完成待放置
* 己方单位损失
* 玩家失败
* 对局生命周期事件

dsh 插件与 MCP 服务端完全解耦，MCP 服务端可以独立运行；

一套比较完备且被持久化在仓库内的开发-测试-验收流程；

一套比较完备的文档系统，包括接口设计文档、子系统介绍、流程图、架构图、代码和 Git 规范、使用说明、README.md等。

一套 AI Agents 开发测试规范，如 AGENTS.md，.agents/，skills等

一套基础的 CI 流程规范
