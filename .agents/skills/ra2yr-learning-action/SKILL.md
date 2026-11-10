---
name: ra2yr-learning-action
description: 在共享 learning 工作区创建、修改和校验扩展 Action；只写 HOME 的 learning/actions，不修改主项目。
---

# 开发学习扩展 Action

## 范围

只修改 `<home>/learning/actions/`（`default/` 除外）、`<home>/learning/actions.json` 和本地测试；知识内容按当前维护任务整理。`dev/` 与主项目资料是只读链接，HOME 外层部署配置和主仓源码不在本任务范围内。编辑前与其他会话人工协调。

## 必须依据

先读 `dev/project/docs/actions/interfaces.md`、`dev/project/docs/actions/conventions.md` 和 `dev/project/src/ra2yr_agent/actions/base.py`。接口文档没有的能力不要自行构造，向维护者说明缺口。主仓接口变化后重新校验本地扩展。

## 生成与实现

```bash
python3 -B dev/new_action.py --learning-root "$PWD" --name count_own_units --description "统计己方单位数量。"
```

脚手架在 `<home>/learning/actions/` 生成一个同步 `invoke` 模块，并把对应 id 写进 `<home>/learning/actions.json` 的 `tools`（默认禁用）。参数语法见 `--help`；已有文件或重名时先检查，不覆盖。

模块导出 `ACTION` 或 `ACTIONS`，使用 `ra2yr_agent.actions.base.Action`：

- 同步工具：`invoke(port, arguments)`，快速派发并返回结构化结果；
- 异步实现：`async def run(ctx, trigger)`，用于组合、等帧、后台循环；`run` 必须是 `async def`；
- 事件处理器：`events` + `on_event(port, event)`，订阅由服务负责；
- 后台工具：`background=True`，调用立即返回实例；默认单例，`multi_instance=True` 才允许并存；
- 模型可见文本直接写在模块里：`description` 和每个顶层参数的 `description`，不需要主仓 prompt JSON。

模块顶层只定义元数据和函数，不执行游戏操作。不要自行订阅事件、开线程或跨对局保存对象 ID；需要等帧用 `ctx.wait_frames()`/`ctx.frames()`，写命令用 `await ctx.command(...)`，Action 之间用 `ctx.actions`。Action 与知识都来自对战经验：先和对战 agent 讨论、核对证据，再把结论落盘；编写 Action 只依据工作目录内资料和 `dev/` 链接，不读取工作目录外的实现或文档。扩展是受信任 Python 代码，不是安全沙箱。

## 启用与热更新

`<home>/learning/actions.json` 只含 `default` 与按 `id` 的 `tools` 开关，不再有 `modules`。写完并测试后把对应 id 设为 `true`。由主持调用 `reload_actions` 刷新目录与 `tools/list`；不需要重启 MCP。运行中的实例继续使用旧代码。

## 验证

```bash
python3 -B dev/check_actions.py --learning-root "$PWD"
python3 -B dev/check_actions.py --learning-root "$PWD" --tests
```

本地测试通过 fake port 覆盖正常结果、非法输入和失败语义，不启动真实游戏。扩展不需要主仓描述资源；每个顶层参数仍需中文说明。部署禁用仍不可调用，主持预设不因扩展获得玩家工具。
