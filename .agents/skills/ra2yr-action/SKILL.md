---
name: ra2yr-action
description: 在主仓 src/ra2yr_agent/actions/default/ 编写或修改 Action。规定可改动的文件白名单、Action 契约与验证方式。
---

# 编写 Action

## 允许改动

| 路径 | 说明 |
| --- | --- |
| `src/ra2yr_agent/actions/default/` | 内置 Action 文件；递归扫描，导出 `ACTION` 或 `ACTIONS`，不需要改 `__init__.py` |
| `tests/` | 补充或调整测试 |
| `docs/actions/catalog.md` | 由 `scripts/gen_action_docs.py` 生成，不手工编辑 |

扩展不要写进主仓：用户 Action 放在 `<home>/learning/actions/`（`default/` 除外）。`base.py`、加载器、MCP server 与 EnginePort 不在白名单内；确实需要改时先说明。

允许执行：

```bash
python3 scripts/gen_action_docs.py
python3 -m unittest discover -s tests -v
CI_DIFF_BASE=main ./scripts/check-ci.sh
```

## 必须依据

| 文档 | 用途 |
| --- | --- |
| [docs/actions/interfaces.md](../../../docs/actions/interfaces.md) | EnginePort 方法、参数、返回与 `EnginePort.actions` |
| [docs/actions/conventions.md](../../../docs/actions/conventions.md) | 返回形态、对象 ID、错误码、刷新与门禁 |
| [docs/actions/catalog.md](../../../docs/actions/catalog.md) | 现有 Action 名称与参数 |
| [docs/actions/README.md](../../../docs/actions/README.md) | 加载、开关、热更新与文本维护 |

接口文档没有的能力就是不存在。

Action 的游戏逻辑只能调用 EnginePort 公开的方法和字段；标准库可用于计算、解析和数据结构。禁止下载或安装依赖、访问网络、读写工作目录外文件、修改文件权限、启动子进程或系统命令、修改系统或环境设置，以及绕过 EnginePort 直接访问引擎或游戏内存。需要新能力时报告缺口，不自行扩展。修改仓库前列出要改的文件并告知用户。

## Action 契约

`src/ra2yr_agent/actions/base.py` 的 `Action` 字段：

| 字段 | 用途 |
| --- | --- |
| `name` | 工具名或事件处理器名 |
| `id` | 稳定身份；默认等于 `name`；开关和实例显示用它 |
| `description` | 给模型看的整体说明 |
| `input_schema` | 工具参数 JSON Schema；每个顶层参数写中文 `description` |
| `invoke` | 同步工具：`invoke(port, arguments)`，只做快速派发 |
| `run` | 异步实现：`async def run(ctx, trigger)`，用于组合、等帧、后台任务 |
| `validate` | 触达游戏前的领域校验 |
| `events` | 订阅的事件名；空表示不是事件处理器 |
| `on_event` | 同步事件处理器：`on_event(port, event)` |
| `background` | 工具被调用时立即返回实例，不等待 `run` 结束 |
| `multi_instance` | 允许同一后台 Action 并存多个实例；默认单例 |
| `requires_game` | 默认 `true`；管理类 Action（如 `list_actions`/`stop_action`）设为 `false`，否则 MCP 在未进对局时直接返回 `not_in_game` |
| `provides` / `requires` | Action 之间的服务声明（预留给组合使用） |

- `input_schema` 与 `invoke`/`run` 同时存在才是工具；`events` 与 `on_event`/`run` 同时存在才是事件处理器。
- `invoke`、`validate`、`on_event` 必须同步；`run` 必须是 `async def`。
- 一个 Action 只能有 `invoke` 或 `run`，不能同时有。

## 能调用什么

以 [docs/actions/interfaces.md](../../../docs/actions/interfaces.md) 为准。要点：

- `ctx.world` / `ctx.port` 是当前席位的 EnginePort；`ctx.wait_frames(n)`、`ctx.frames()` 消费游戏帧。
- 写命令走 `await ctx.command(lambda: ...)`，它经每席位命令网关串行下发并带 origin。
- `ctx.actions.list/get/start/stop` 管理本席位实例；`EnginePort.actions` 是同一宿主。
- 对象 ID 只能来自 `query_units`/`query_buildings`；跨 `await` 不要假设目标还可用。
- 边界错误用 `ActionError`（见 conventions），不要吞掉。

## 示例：同步工具

```python
from ra2yr_agent.actions.base import Action

def _validate(arguments):
    if not isinstance(arguments.get("kind"), str):
        raise ValueError("kind must be a string")

ACTION = Action(
    name="count_own_units",
    description="统计本机玩家指定类型的单位数量。",
    input_schema={
        "type": "object",
        "properties": {"kind": {"type": "string", "description": "单位英文类型名。"}},
        "required": ["kind"],
        "additionalProperties": False,
    },
    invoke=lambda port, arguments: {
        "kind": arguments["kind"],
        "count": len(port.query_units(owner="self", type_name=arguments["kind"])["units"]),
    },
    validate=_validate,
)
```

## 示例：异步后台 Action

```python
import asyncio
from ra2yr_agent.actions.base import Action

async def run(ctx, trigger):
    while True:
        units = ctx.world.query_units(owner="self")["units"]
        if not units:
            await ctx.wait_frames(30)
            continue
        await ctx.command(lambda: ctx.world.order_units(
            unit_ids=[units[0]["id"]], action="guard"))
        await ctx.wait_frames(60)

ACTION = Action(
    name="guard_loop",
    description="每 60 帧让第一支己方单位原地警戒；停止用 stop_action。",
    input_schema={"type": "object", "properties": {}, "additionalProperties": False},
    run=run,
    background=True,
)
```

模型调用 `guard_loop` 会立即返回实例；`list_actions` 查看，`stop_action` 停止。后台 Action 默认单例。

## 文本与加载

- 模型可见文本直接写在 Action 文件：`description` 和每个顶层参数的 `description`；不要新增 `prompts/tools/*.json`（生命周期工具除外）。
- 主仓内置文件放在 `src/ra2yr_agent/actions/default/`；HOME 内置副本在 `<home>/learning/actions/default/`，由 `sync_actions` 维护。
- 开关在 `<home>/learning/actions.json`，按 `id`；部署 `config/actions.local.json` 只能继续收窄。
- 修改文件后由主持调用 `reload_actions`；运行中的实例保留旧代码，新派发使用新目录。核心 Python 变更仍需重启 MCP。
- `sync_actions` 只替换 `default/`，`extensions/` 与 `actions.json` 保留。

## 验证

```bash
python3 scripts/gen_action_docs.py
python3 -m unittest discover -s tests -v
```

人工确认：

- 新工具使 `tools/list` 加一；事件处理器不增加条目。
- 工具描述和每个顶层参数都有中文说明；schema 约束与实现一致。
- 非法参数在触达游戏前被拒绝；边界错误码符合 conventions。
- 配置关闭后工具消失；`reload_actions` 后新工具出现。
- `catalog.md` 已重新生成。

## 失败处理

| 现象 | 原因 |
| --- | --- |
| 启动报加载失败 | 导出缺失、schema 不合法、id 冲突、异步 `run` 写成了同步 |
| 工具列表没有 | 文件不在 default/extensions、开关关闭、导入失败 |
| 调用返回 `invalid_arguments` | schema/validate 拒绝，检查参数 |
| 调用返回 `command_failed` | 引擎拒绝或提交未知，不要盲目重试整批 |
| 事件不触发 | `events` 名称不对，或游戏侧未发布 |
