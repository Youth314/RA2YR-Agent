# Actions

Action 是游戏操作工具的唯一入口：它自带名称、描述、参数 schema、校验和实现，MCP 服务据此发布游戏工具；只处理事件的 Action 不注册为工具，而是把游戏事实变成通知。游戏 Action 默认 `requires_game=true`：MCP 在席位没有运行中的游戏、或进程尚未 ready 时直接返回 `not_in_game`，不会先连接引擎再等超时；`list_actions`、`stop_action` 这类管理 Action 标记为 false，可在对局前使用。`connect_seat` 等生命周期工具不由 Action 定义，见 [MCP catalog](../../src/ra2yr_agent/mcp/catalog.py) 与 [lifecycle.json](../../src/ra2yr_agent/prompts/tools/lifecycle.json)。

## 这组文档

- [catalog.md](catalog.md)：当前内置 Action 的清单与参数，由 [生成脚本](../../scripts/gen_action_docs.py) 从代码产出，不要手工编辑。
- [interfaces.md](interfaces.md)：Action 可以调用的 EnginePort 接口，按能力分组。
- [conventions.md](conventions.md)：返回形态、枚举、对象 ID、错误类型与刷新语义。

## 加载与配置

内置 Action 只从包内目录加载：

- 包内目录：`src/ra2yr_agent/actions/default/`，按文件扫描，每个模块导出 `ACTION` 或 `ACTIONS`；
- `id` 全局唯一，工具名在工具之间唯一；事件处理器与工具共用同一套校验；
- Agent 工作区里的 Python 不参与 Action 加载；它由 `game_python` 在工作区内执行。

开关只有部署配置一层：

```json
{"default": true, "tools": {"order_units": false}}
```

- `$RA2YR_AGENT_HOME/config/actions.local.json`（或 `RA2YR_ACTIONS_CONFIG`）按 `id` 关闭内置 Action；写错 id 会让加载失败；
- 被关闭的工具不出现在 `tools/list`，直接调用返回「已被配置禁用」；事件处理器关闭后不再产生通知；
- 6 个生命周期工具（含 `connect_seat`）与 `game_python` 不是 Action，始终注册；对局管理类工具只由设置页调用。

修改文本后重新生成 [catalog.md](catalog.md)，不要手工编辑生成文件；可在仓库根目录运行 `python3 scripts/gen_action_docs.py --check` 检查目录是否同步。

## 新增或修改 Action

新增或修改内置 Action 时只动 `src/ra2yr_agent/actions/default/` 与对应的提示资源；所有工具参数统一按 schema 校验，再执行各自的领域校验；支持的 schema 子集见[校验器](../../src/ra2yr_agent/actions/validation.py)。

主仓内置 Action 改哪个文件、要补哪些测试和文档，见 [.agents/skills/ra2yr-action](../../.agents/skills/ra2yr-action/SKILL.md)。改动完成后重新生成 [catalog.md](catalog.md)，否则 CI 会失败。
