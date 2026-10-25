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

## 新增或修改 Action

改哪个文件、要补哪些测试和文档，见 [.agents/skills/ra2yr-action](../../.agents/skills/ra2yr-action/SKILL.md)。改动完成后重新生成 [catalog.md](catalog.md)，否则 CI 会失败。
