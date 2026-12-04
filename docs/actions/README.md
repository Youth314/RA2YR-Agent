# Actions

Action 是游戏操作工具的唯一入口：它自带名称、描述、参数 schema、校验和实现，MCP 服务据此发布游戏工具；只处理事件的 Action 不注册为工具，而是把游戏事实变成通知。游戏 Action 默认 `requires_game=true`：MCP 在席位没有运行中的游戏、或进程尚未 ready 时直接返回 `not_in_game`，不会先连接引擎再等超时；`list_actions`、`stop_action` 这类管理 Action 标记为 false，可在对局前使用。`connect_seat` 等生命周期工具不由 Action 定义，见 [MCP catalog](../../src/ra2yr_agent/mcp/catalog.py) 与 [lifecycle.json](../../src/ra2yr_agent/prompts/tools/lifecycle.json)。

## 这组文档

- [catalog.md](catalog.md)：当前内置 Action 的清单与参数，由 [生成脚本](../../scripts/gen_action_docs.py) 从代码产出，不要手工编辑。
- [interfaces.md](interfaces.md)：Action 可以调用的 EnginePort 接口，按能力分组。
- [conventions.md](conventions.md)：返回形态、枚举、对象 ID、错误类型与刷新语义。

## 加载与配置

内置 Action 与扩展 Action 走同一个文件加载器：

- 包内默认：`src/ra2yr_agent/actions/default/`；
- 应用 HOME：`<home>/learning/actions/default/**/*.py`（框架管理，主持的 `sync_actions` 工具整体替换，自动扫描）与 `<home>/learning/actions.json` 的 `modules` 清单（用户维护）；
- 未设置 `RA2YR_AGENT_HOME` 时只加载包内默认；设置后 HOME 是唯一来源，`default` 缺失时用 `sync_actions` 播种，不回退包内副本；
- 用户入口按普通 Python 包 `actions.<name>` 导入，只有 `modules` 里的文件会被执行和注册；helper、实验文件和未登记子目录不会自动加载，可用相对 import 共享；
- 默认与入口模块都导出 `ACTION` 或 `ACTIONS`；`id` 全局唯一（含禁用项），工具名只在启用的工具之间唯一，禁用项允许重名。

开关分两层：

```json
{"default": true, "modules": ["frontline.py", "economy/income.py"],
 "tools": {"order_units": false}}
```

- `<home>/learning/actions.json` 按 `id` 控制已加载的 Action，缺省启用；写错 id 会让加载失败；
- `$RA2YR_AGENT_HOME/config/actions.local.json`（或 `RA2YR_ACTIONS_CONFIG`）继续作为部署开关，只能在上面的结果上继续收窄；
- 被关闭的工具不出现在 `tools/list`，直接调用返回「已被配置禁用」；事件处理器关闭后不再产生通知；
- 7 个生命周期工具不是 Action，始终注册。

清单缺失文件、非法路径、导入错误、schema 或重名问题会在构建目录时失败，不发布半套工具；未登记文件不会被导入。修改后由主持调用 `reload_actions` 刷新目录，服务端发送 `notifications/tools/list_changed`；Python 代码变更仍需重启 MCP。

## Action 管理

每个席位的 `EnginePort.actions` 指向该席位的 Action 宿主；没有运行时（调试 CLI、纯 EnginePort 测试）时为 `None`。Action 里用 `ctx.actions`，它以当前实例为父实例：

```python
instances = ctx.actions.list(include_finished=False)
info = ctx.actions.start("scout", {"area": "north"})   # 立即返回实例
ctx.actions.stop(info["instance"])                      # 级联取消子实例
ctx.actions.get(info["instance"])
```

实例含 `instance`、`action_id`、触发来源、父实例、状态（`pending`/`running`/`cancelling`/`succeeded`/`failed`/`cancelled`）、开始/结束帧、结果摘要或错误。每次派发都会创建实例；同步 Action 返回结果，`background` Action 的工具调用立即返回 `{instance, state}`。后台 Action 默认单例，`multi_instance=true` 才允许并存；已结束实例每席位保留最近 32 个。

模型侧只有两个薄封装：`list_actions` 与 `stop_action`。启动不需要额外工具——调用某个 Action 本身即启动。热更新只替换目录与新派发，运行中的实例继续用旧代码。

## 模型文本的维护

内置游戏 Action 的总体说明和参数说明直接写在 [actions/default](../../src/ra2yr_agent/actions/default/) 的 Python 定义里：`description` 是整体说明，`input_schema` 每个参数写中文 `description`。新增或修改扩展时同样把文本放在模块内，不依赖包内 JSON。

| 内容 | 编辑位置 |
| --- | --- |
| MCP `initialize` 返回的全局 instructions | [mcp-instructions.md](../../src/ra2yr_agent/prompts/mcp-instructions.md) |
| 7 个生命周期工具的总体与参数说明 | [lifecycle.json](../../src/ra2yr_agent/prompts/tools/lifecycle.json) |
| 游戏 Action 的说明、参数说明、schema 与实现 | [actions/default](../../src/ra2yr_agent/actions/default/) |
| 仅处理事件的 Action description | [actions/default/events.py](../../src/ra2yr_agent/actions/default/events.py) 中的字面量，不进入工具描述 |

`prompts/tools/` 中保留的游戏工具 JSON 只是兼容校验镜像；加载器不再从它们取模型文本，扩展也不需要提供。`tool_description()`/`tool_input_schema()` 仍用于生命周期工具，读取 `lifecycle.json` 并缓存。

修改 Action 文件或开关后，由主持调用 `reload_actions`；服务端重建目录、发送 `notifications/tools/list_changed`，插件重新注册工具。运行中的实例继续使用旧代码；核心 Python 代码变更仍需重启 MCP。默认动作更新用 `sync_actions`：它把包内默认原子同步到 HOME 的 `default/`，保留用户入口与开关，并自动刷新目录。

修改文本后重新生成 [catalog.md](catalog.md)，不要手工编辑生成文件；可在仓库根目录运行 `python3 scripts/gen_action_docs.py --check` 检查目录是否同步。

## 新增或修改 Action

学习仓库中的扩展使用[独立脚手架与验证入口](../learning/README.md#创建和验证扩展)，不修改内置目录或包内提示资源。所有工具参数统一按 schema 校验，再执行各自的领域校验；支持的 schema 子集见[校验器](../../src/ra2yr_agent/actions/validation.py)。

主仓内置 Action 改哪个文件、要补哪些测试和文档，见 [.agents/skills/ra2yr-action](../../.agents/skills/ra2yr-action/SKILL.md)。改动完成后重新生成 [catalog.md](catalog.md)，否则 CI 会失败。
