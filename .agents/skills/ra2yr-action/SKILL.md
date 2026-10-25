---
name: ra2yr-action
description: 在 src/ra2yr_agent/actions/ 下编写或修改 Action。规定唯一允许改动的文件范围、必须参考的接口文档，以及越界时的处理方式。
---

# 编写 Action

## 强制规则

**只允许修改下面这个目录里的 Python 文件：**

```
src/ra2yr_agent/actions/
```

排除以下两个文件，它们不可修改：

| 禁止修改 | 原因 |
| --- | --- |
| `src/ra2yr_agent/actions/base.py` | `Action` 定义本身，改它等于改变所有 Action 的契约 |
| `src/ra2yr_agent/actions/__init__.py` | 注册表与模块装配，由维护者管理 |

目录内其余文件可改：`observe.py`、`build.py`、`orders.py`、`events.py`。

**除上述目录外，不得写入任何文件。** 包括 `src/ra2yr_agent/engine_port/`、`src/ra2yr_agent/mcp/`、`tests/`、`docs/`、`config/`、`scripts/`、`vendor/`、`harness-plugins/`。

**必须依据这些文档，不得凭记忆或推测：**

| 文档 | 用途 |
| --- | --- |
| [docs/actions/interfaces.md](../../../docs/actions/interfaces.md) | 可调用的 EnginePort 方法、参数与返回 |
| [docs/actions/conventions.md](../../../docs/actions/conventions.md) | 返回形态、枚举、对象 ID、错误类型、刷新语义 |
| [docs/actions/catalog.md](../../../docs/actions/catalog.md) | 现有 Action 的名称、形态与参数，避免重名与重复实现 |

文档里没有的接口就是不存在。需要接口文档未覆盖的能力时，停止修改并说明缺什么，不要绕到 `engine_port` 或 `mcp` 里自己接。

**越界时的处理：** 如果完成任务必须改动白名单外的文件，立即停下，说明需要改哪个文件、为什么，把决定交给维护者。不要先改再解释。

## 前置条件

- 在仓库根目录工作，Python 3.11 及以上。
- 不需要启动游戏：参数、schema、通知策略都能离线验证。

## Action 的形状

定义在 `src/ra2yr_agent/actions/base.py`，七个字段：

| 字段 | 用途 |
| --- | --- |
| `name` | 工具名或处理器名，全局唯一 |
| `description` | 给模型看的说明 |
| `input_schema` | JSON Schema，描述参数形状 |
| `invoke` | `invoke(port, arguments)`，工具实现 |
| `validate` | `validate(arguments)`，触达游戏前拒绝非法参数 |
| `events` | 关心的事件名，空表示不是处理器 |
| `on_event` | `on_event(port, event)`，收到事件时执行 |

`input_schema` 与 `invoke` 同时存在才是工具；`events` 与 `on_event` 同时存在才是事件处理器。处理器不进 `tools/list`。

## 能调用什么

以 [docs/actions/interfaces.md](../../../docs/actions/interfaces.md) 为准。要点：

- 所有方法都是关键字参数，返回可 JSON 序列化的字典。
- 对象 ID 只能来自 `query_units` 或 `query_buildings`，不要构造。
- 参数非法抛 `ValueError`；引擎拒绝或连接问题抛 `RA2YRCppError`，都不吞掉。
- 事件处理器不自己订阅，收到事件后挑字段调用 `notify_agent`。

## 最小示例

```python
from .base import Action, require

def _validate(arguments):
    require(isinstance(arguments.get("kind"), str), "kind must be a string")

ACTION = Action(
    name="count_own_units",
    description="Count the current player's units of one type.",
    input_schema={
        "type": "object",
        "properties": {"kind": {"type": "string"}},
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

事件处理器：

```python
def on_event(port, event):
    port.notify_agent(
        notice="unit_lost",
        data={"type_id": event.get("data", {}).get("type_id")},
        urgent=False,
        frame=event.get("frame"),
    )

ACTION = Action(name="unit_lost", description="...", events=("unit_lost",), on_event=on_event)
```

结果加入所在模块的 `ACTIONS` 元组。新建模块需要改 `__init__.py`，因此不在允许范围内——要新增模块请交给维护者。

## 验证

只读检查，不写文件：

```bash
python3 scripts/gen_action_docs.py --check
python3 -m unittest discover -s tests -v
```

人工确认：

- 新工具使 `tools/list` 条目加一；处理器不增加条目，调用返回 unknown tool。
- 非法参数在触达游戏前被拒绝。
- 名字与 [catalog.md](../../../docs/actions/catalog.md) 中已有 Action 不重复。

`catalog.md` 的重新生成、测试补充和配置示例更新由维护者完成；如果本次改动使其过期，在结论里提醒。

## 失败处理

| 现象 | 原因与处理 |
| --- | --- |
| `gen_action_docs.py --check` 报过期 | 改动影响目录，提醒维护者重新生成，不要自己写 `docs/` |
| 启动报 `unknown tool name(s)` | 配置写了不存在的名字；名字必须是 Action 名 |
| 调用报 unsupported argument | schema 的 `properties` 漏了该参数 |
| 调用返回 unknown tool | 这是处理器，或该名字被配置关闭 |
| 事件不触发 | 确认 `events` 声明正确，且游戏侧确实发布该事件名 |
| 需要新接口 | 停止，按上文「越界时的处理」上报 |
