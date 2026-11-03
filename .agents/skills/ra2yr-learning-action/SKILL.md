---
name: ra2yr-learning-action
description: 在共享 learning 工作区创建、修改和校验扩展 Action；只写学习仓库，不修改主项目。
---

# 开发学习扩展 Action

## 范围

只修改当前学习仓库中的 `actions/`、`actions.json` 和 `tests/`；知识内容按当前复盘任务整理。`dev/` 及本 skill 是主仓资料的链接，不是编辑目标；HOME 外层部署配置和主仓源码不在本任务范围内。编辑前与其他会话人工协调。

## 必须依据

先读 `dev/project/docs/actions/interfaces.md`、`dev/project/docs/actions/conventions.md` 和 `dev/project/src/ra2yr_agent/actions/base.py`。接口文档没有的能力不要自行构造，向维护者说明缺口。主仓接口变化后需重新校验本地扩展。

## 生成与实现

```bash
python3 -B dev/new_action.py --learning-root "$PWD" --name count_own_units --description "统计己方单位数量。"
```

参数语法由脚手架 `--help` 提供。生成独立 Python 模块并登记到 `actions.json`，已有文件或重名时应先检查，不覆盖。

模块导出 `ACTION` 或 `ACTIONS`，使用 `ra2yr_agent.actions.base.Action`。`invoke`、`validate` 和 `on_event` 必须为同步回调，不能用 `async def` 或生成器；当前调用链不会调度它们的延迟工作。工具需声明非空说明、对象型 JSON schema、每个顶层参数的说明及 `invoke(port, arguments)`；校验器支持的 schema 子集以主仓 `actions/validation.py` 为准。原始事件处理器使用 `events`、`on_event`，订阅由服务负责。

模块顶层只定义元数据和函数，不执行游戏操作；目录校验会导入包括禁用动作在内的已登记模块。实现快速派发并返回结构化结果；不睡眠轮询游戏目标，不跨对局存对象 ID，不自行维护后台线程。派发回执不等于游戏目标完成；未知提交不自动重试。并行调用受服务与 EnginePort 当前安全约束，不能共享 WebSocket 随意并发读写。扩展是受信任 Python 代码，路径和 schema 校验不是代码隔离。

## 验证

```bash
python3 -B dev/check_actions.py --learning-root "$PWD"
python3 -B dev/check_actions.py --learning-root "$PWD" --tests
```

本地测试通过 fake port 覆盖正常结果、非法输入和失败语义，不启动真实游戏。目录或代码变更后需明确安排 MCP 重启及客户端重新获取工具；校验通过不代表已激活。部署禁用仍不可调用，主持预设不因扩展获得玩家工具。
