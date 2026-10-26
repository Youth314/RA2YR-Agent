# Actions

Action 是本项目面向模型的唯一入口：它自带名称、描述、参数 schema、校验和实现，MCP 服务据此发布工具；只处理事件的 Action 不注册为工具，而是把游戏事实变成通知。

## 这组文档

- [catalog.md](catalog.md)：当前全部 Action 的清单与参数，由 [生成脚本](../../scripts/gen_action_docs.py) 从代码产出，不要手工编辑。
- [interfaces.md](interfaces.md)：Action 可以调用的 EnginePort 接口，按能力分组。
- [conventions.md](conventions.md)：返回形态、枚举、对象 ID、错误类型与刷新语义。

## 配置开关

部署可以用一个 JSON 文件关闭指定的 Action。默认读取 `config/actions.local.json`；文件不存在时全部启用。环境变量 `RA2YR_ACTIONS_CONFIG` 可以指向另一个路径。

```json
{"default": true, "tools": {"order_units": false, "control_production": false}}
```

| 字段 | 含义 |
| --- | --- |
| `default` | 没有单独列出的 Action 是否启用，缺省为 `true` |
| `tools` | 名字到布尔值的映射，键必须是 Action 名 |

规则：

- 键名写错会让服务启动失败并报 `unknown tool name(s)`，不会静默忽略。
- 被关闭的工具不出现在 `tools/list`，直接调用返回「已被配置禁用」。
- 被关闭的事件处理器不再产生对应通知。
- 配置只作用于 Action。四个进程与连接工具（`start_game`、`get_game_status`、`connect_game`、`stop_game`）不是 Action，始终可用；把它们的名字写进配置会按未知名报错。

配置只能收窄：文件不能新增 Action，也不能改变被启用 Action 的语义。

## 模型文本的维护

模型可见文本与工具行为分开维护，以打包在 [prompts](../../src/ra2yr_agent/prompts/) 中的资源为文本来源：

| 内容 | 编辑位置 |
| --- | --- |
| MCP `initialize` 返回的全局 instructions | [mcp-instructions.md](../../src/ra2yr_agent/prompts/mcp-instructions.md) |
| 观测、生产、指令工具的 description | [observe.json](../../src/ra2yr_agent/prompts/tools/observe.json)、[build.json](../../src/ra2yr_agent/prompts/tools/build.json)、[orders.json](../../src/ra2yr_agent/prompts/tools/orders.json) |
| 四个进程与连接工具的 description | [lifecycle.json](../../src/ra2yr_agent/prompts/tools/lifecycle.json) |
| 参数 schema、类型、默认值、枚举、校验和实现 | [actions](../../src/ra2yr_agent/actions/) 与 [MCP catalog](../../src/ra2yr_agent/mcp/catalog.py) 中的 Python 定义 |
| 仅处理事件的 Action description | [events.py](../../src/ra2yr_agent/actions/events.py) 中的字面量，不进入工具描述资源 |

每个工具描述 JSON 都是工具名到非空字符串的对象，不包含 schema 或参数说明字段。新增、删除或重命名工具时，同步维护对应 JSON 条目与 Python 定义；参数约束仍只在 Python 中修改，不能通过文本资源改变调用行为。

[prompts 加载器](../../src/ra2yr_agent/prompts/__init__.py) 使用标准库 `importlib.resources` 读取资源并在进程内缓存，通过 `mcp_instructions()`、`tool_description(name)` 和 `validate_tool_descriptions(definitions)` 向服务提供文本与完整性校验。资源缺失、格式或文本无效、工具与描述映射不完整都会阻止服务启动，不回退到内嵌说明，也不静默忽略多余条目。

修改后重启 MCP 服务进程，并让客户端重新获取初始化信息与工具列表；没有文件热重载。使用已安装的分发包时，先重新构建并安装包含新资源的包，再重启服务。文本加载与校验不启动游戏，也不改变游戏启停、连接或事件激活时机。

[目录生成脚本](../../scripts/gen_action_docs.py) 读取最终组装的 Action 定义，包括从资源载入的工具 description 和 Python schema，不单独解析 JSON。修改 Action 说明后重新生成 [catalog.md](catalog.md)，不要手工编辑生成文件。[资源测试](../../tests/test_prompt_resources.py) 对完整工具定义与公共指令维护兼容性指纹；有意调整文本或 schema 时，核对实际输出后同步更新测试预期。可在仓库根目录运行 `python3 scripts/gen_action_docs.py --check` 检查目录是否同步，并按[开发检查](../development.md#检查)运行离线测试；这些检查不需要启动游戏。

## 新增或修改 Action

改哪个文件、要补哪些测试和文档，见 [.agents/skills/ra2yr-action](../../.agents/skills/ra2yr-action/SKILL.md)。改动完成后重新生成 [catalog.md](catalog.md)，否则 CI 会失败。
