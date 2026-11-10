---
name: ra2yr-learning-action
description: 在共享 learning 工作区创建、修改和校验扩展 Action；只写 HOME 的 learning/actions，不修改主项目。
---

# 开发学习扩展 Action

## 范围

只修改 `<home>/learning/actions/`（`default/` 除外）、`<home>/learning/actions.json` 和本地测试；Action 只有登记在 `actions.json` 的 `modules` 中才会被加载，未登记文件可作 helper；知识内容按当前维护任务整理。`dev/` 与主项目资料是只读链接，HOME 外层部署配置和主仓源码不在本任务范围内。编辑前与其他会话人工协调。

## 必须依据

先读 `dev/project/docs/actions/interfaces.md`、`dev/project/docs/actions/conventions.md` 和 `dev/project/src/ra2yr_agent/actions/base.py`。接口文档没有的能力不要自行构造，向维护者说明缺口。主仓接口变化后重新校验本地扩展。

## 生成与实现

```bash
python3 -B dev/new_action.py --learning-root "$PWD" --name count_own_units --description "统计己方单位数量。"
```

脚手架在 `<home>/learning/actions/` 生成一个同步 `invoke` 模块，把入口写进 `<home>/learning/actions.json` 的 `modules`，并把对应 id 写进 `tools`（默认禁用）。参数语法见 `--help`；已有文件或重名时先检查，不覆盖。

模块导出 `ACTION` 或 `ACTIONS`，使用 `ra2yr_agent.actions.base.Action`：

- 同步工具：`invoke(port, arguments)`，快速派发并返回结构化结果；
- 异步实现：`async def run(ctx, trigger)`，用于组合、等帧、后台循环；`run` 必须是 `async def`；
- 事件处理器：`events` + `on_event(port, event)`，订阅由服务负责；
- 后台工具：`background=True`，调用立即返回实例；默认单例，`multi_instance=True` 才允许并存；
- 模型可见文本直接写在模块里：`description` 和每个顶层参数的 `description`，不需要主仓 prompt JSON。

游戏 Action 默认 `requires_game=true`，由 MCP 在未进对局时直接返回 `not_in_game`；纯管理类 Action 才设为 `false`。模块顶层只定义元数据和函数，不执行游戏操作。不要自行订阅事件、开线程或跨对局保存对象 ID；需要等帧用 `ctx.wait_frames()`/`ctx.frames()`，写命令用 `await ctx.command(...)`，Action 之间用 `ctx.actions`。Action 的游戏逻辑只能调用 EnginePort 公开方法和字段；标准库可用于算法。禁止下载或安装依赖、访问网络、读写工作目录外文件、修改文件权限、启动子进程或系统命令、修改系统或环境设置，以及绕过 EnginePort 直接访问引擎或游戏内存。Action 与知识都来自对战经验：先和对战 agent 讨论、核对证据，再把结论落盘；编写 Action 只依据工作目录内资料和 `dev/` 链接，不读取工作目录外的实现或文档。任何仓库修改前先告知用户要改哪些文件，得到同意后再动手。扩展是受信任 Python 代码，不是安全沙箱。

## 启用与热更新

`<home>/learning/actions.json` 的 `modules` 是入口清单；只有清单里的 `.py` 会被加载。入口按普通包 `actions.<name>` 导入，helper 和未登记文件不会执行。写完并测试后把对应 id 设为 `true`。由主持调用 `reload_actions` 刷新目录与 `tools/list`；不需要重启 MCP。运行中的实例继续使用旧代码。

## 验证

```bash
python3 -B dev/check_actions.py --learning-root "$PWD"
python3 -B dev/check_actions.py --learning-root "$PWD" --tests
```

本地测试通过 fake port 覆盖正常结果、非法输入和失败语义，不启动真实游戏。扩展不需要主仓描述资源；每个顶层参数仍需中文说明。部署禁用仍不可调用，主持预设不因扩展获得玩家工具。
