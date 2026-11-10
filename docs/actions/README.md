# Actions

Action 是游戏操作工具的唯一入口：它自带名称、描述、参数 schema、校验和实现，MCP 服务据此发布游戏工具；只处理事件的 Action 不注册为工具，而是把游戏事实变成通知。`connect_seat` 等生命周期工具不由 Action 定义，见 [MCP catalog](../../src/ra2yr_agent/mcp/catalog.py) 与 [lifecycle.json](../../src/ra2yr_agent/prompts/tools/lifecycle.json)。

## 这组文档

- [catalog.md](catalog.md)：当前内置 Action 的清单与参数，由 [生成脚本](../../scripts/gen_action_docs.py) 从代码产出，不要手工编辑。
- [interfaces.md](interfaces.md)：Action 可以调用的 EnginePort 接口，按能力分组。
- [conventions.md](conventions.md)：返回形态、枚举、对象 ID、错误类型与刷新语义。

## 加载与配置

内置 Action 与扩展 Action 走同一个文件加载器：

- 包内默认：`src/ra2yr_agent/actions/default/`；
- 应用 HOME：`<home>/actions/default/**/*.py`（框架管理，`sync_actions` 整体替换）与 `<home>/actions/extensions/**/*.py`（用户维护）；
- 未设置 `RA2YR_AGENT_HOME` 时只加载包内默认；设置后 HOME 是唯一来源，`default` 缺失时用 `sync_actions` 播种，不回退包内副本；
- 每个 `.py` 导出 `ACTION` 或 `ACTIONS`，递归扫描、按相对路径排序，不写 pyc；
- `id` 全局唯一（含禁用项）；工具名只在启用的工具之间唯一，禁用项允许重名。

开关分两层：

```json
{"default": true, "tools": {"order_units": false}}
```

- `<home>/actions/actions.json` 按 `id` 控制已加载的 Action，缺省启用；写错 id 会让加载失败；
- `$RA2YR_AGENT_HOME/config/actions.local.json`（或 `RA2YR_ACTIONS_CONFIG`）继续作为部署开关，只能在上面的结果上继续收窄；
- 被关闭的工具不出现在 `tools/list`，直接调用返回「已被配置禁用」；事件处理器关闭后不再产生通知；
- 7 个生命周期工具不是 Action，始终注册。

模块路径、导入错误、schema 或重名问题会在构建目录时失败，不发布半套工具。修改后由主持调用 `reload_actions` 刷新目录，服务端发送 `notifications/tools/list_changed`；Python 代码变更仍需重启 MCP。

## 模型文本的维护

内置工具的模型可见文本与工具行为分开维护，以打包在 [prompts](../../src/ra2yr_agent/prompts/) 中的资源为文本来源：

| 内容 | 编辑位置 |
| --- | --- |
| MCP `initialize` 返回的全局 instructions | [mcp-instructions.md](../../src/ra2yr_agent/prompts/mcp-instructions.md) |
| 观测、生产、指令工具的总体与参数说明 | [observe.json](../../src/ra2yr_agent/prompts/tools/observe.json)、[build.json](../../src/ra2yr_agent/prompts/tools/build.json)、[orders.json](../../src/ra2yr_agent/prompts/tools/orders.json) |
| 11 个生命周期工具的总体与参数说明 | [lifecycle.json](../../src/ra2yr_agent/prompts/tools/lifecycle.json) |
| 参数结构、类型、范围、默认值、枚举、必填项、校验和实现 | [actions](../../src/ra2yr_agent/actions/) 与 [MCP catalog](../../src/ra2yr_agent/mcp/catalog.py) 中的 Python 定义 |
| 仅处理事件的 Action description | [events.py](../../src/ra2yr_agent/actions/events.py) 中的字面量，不进入工具描述资源 |

每个工具描述 JSON 都以工具名为键，每项只包含 `description` 和 `parameters`。`description` 是非空中文总体说明，介绍用途、跨参数关系、关键前置条件和结果保证，不介绍内部实现。`parameters` 是参数名到非空中文说明的对象，介绍含义、单位、特殊值和动作选项；不要重复 schema 已表达的类型、范围、默认值或必填性。参数说明必须与输入 schema 的顶层属性完整对应，无参数工具使用空对象。

[prompts 加载器](../../src/ra2yr_agent/prompts/__init__.py) 使用标准库 `importlib.resources` 读取资源并在进程内缓存。`mcp_instructions()` 读取公共指令，`tool_description(name)` 读取总体说明，`tool_input_schema(name, schema)` 复制 Python schema 并把参数说明放入对应属性的 `description`，不改变其余约束。新增、删除或重命名工具及参数时，同步维护 JSON 与 Python 定义；参数结构和行为只能在 Python 中修改，文本资源不能增加参数或改变约束。

`validate_tool_prompts(definitions)` 在部署开关筛选之前核对全部内置工具及其参数说明；学习扩展由加载器独立核对模块内的说明和 schema，不加入包内资源的完整映射。资源缺失、格式或文本无效、工具名或参数名映射缺失及多余条目、最终定义与资源文本不一致，都会阻止服务启动，不回退到内嵌说明。

修改后重启 MCP 服务进程，并让客户端重新获取初始化信息与工具列表；没有文件热重载。使用已安装的分发包时，先重新构建并安装包含新资源的包，再重启服务。文本加载与校验不启动游戏，也不改变游戏启停、连接或事件激活时机。

[目录生成脚本](../../scripts/gen_action_docs.py) 读取最终组装的 Action 定义，展示总体说明及参数的类型、必填性、默认值和说明，不单独解析 JSON。修改文本后重新生成 [catalog.md](catalog.md)，不要手工编辑生成文件。[资源测试](../../tests/test_prompt_resources.py) 对完整工具定义、去除说明后的参数约束和公共指令维护兼容性指纹；有意调整文本时，核对实际输出后更新文本预期，不应同时改变约束指纹。可在仓库根目录运行 `python3 scripts/gen_action_docs.py --check` 检查目录是否同步，并按[开发检查](../development.md#检查)运行离线测试；这些检查不需要启动游戏。

## 新增或修改 Action

学习仓库中的扩展使用[独立脚手架与验证入口](../learning/README.md#创建和验证扩展)，不修改内置目录或包内提示资源。所有工具参数统一按 schema 校验，再执行各自的领域校验；支持的 schema 子集见[校验器](../../src/ra2yr_agent/actions/validation.py)。

主仓内置 Action 改哪个文件、要补哪些测试和文档，见 [.agents/skills/ra2yr-action](../../.agents/skills/ra2yr-action/SKILL.md)。改动完成后重新生成 [catalog.md](catalog.md)，否则 CI 会失败。
