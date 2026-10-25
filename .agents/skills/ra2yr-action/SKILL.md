---
name: ra2yr-action
description: 编写或修改 RA2YR 的 Action——模型工具或事件处理器。给出可调用接口的入口、返回值与错误约定，以及收录进本仓库时的改动范围。
---

# 编写 Action

## 适用条件

- 给模型暴露一个新的游戏操作，或调整既有工具的参数与返回。
- 新增事件处理器，或改变某类事件的通知策略。
- 修改既有 Action 的校验、描述或通知字段。

不适用于：改动 EnginePort 的读写能力、修改进程与连接工具、新增 C++ 事件源。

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

接口清单、参数与返回见 [docs/actions/interfaces.md](../../../docs/actions/interfaces.md)；返回形态、枚举、对象 ID 与错误类型见 [docs/actions/conventions.md](../../../docs/actions/conventions.md)。

要点：

- 所有方法都是关键字参数，返回可 JSON 序列化的字典。
- 对象 ID 只能来自 `query_units` 或 `query_buildings`，不要构造。
- 参数非法抛 `ValueError`；引擎拒绝或连接问题抛 `RA2YRCppError`，都不吞掉。
- 事件处理器不自己订阅，收到事件后自己挑字段调用 `notify_agent`。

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

## 收录进本仓库时

只在向本仓库提交时需要；在别的工程里用这份 skill 时可以忽略。

| 位置 | 动作 |
| --- | --- |
| `src/ra2yr_agent/actions/<模块>.py` | 新增或修改 Action |
| `src/ra2yr_agent/actions/__init__.py` | 仅在新建模块时拼接 `ACTIONS` |
| `tests/` | 参数校验、目录可见性、配置禁用、事件到通知的映射 |
| `docs/actions/catalog.md` | 运行 `python3 scripts/gen_action_docs.py` 重新生成 |
| `config/actions.example.json` | 新增可配置 Action 时补一行示例 |
| `docs/actions/interfaces.md` | 仅当 Action 需要暴露新的调用方式时补充 |

不要改 `mcp/server.py` 的工具清单，也不要让 Action 自己订阅事件。

## 验证

```bash
python3 scripts/gen_action_docs.py
python3 -m unittest discover -s tests -v
CI_DIFF_BASE=main ./scripts/check-ci.sh
```

人工确认：

- 新工具使 `tools/list` 条目加一；处理器不增加条目，调用返回 unknown tool。
- 非法参数在触达游戏前被拒绝。
- 在配置里关闭该名字后，工具消失或通知停止。

## 失败处理

| 现象 | 原因与处理 |
| --- | --- |
| 启动报 `unknown tool name(s)` | 配置写了不存在的名字；名字必须是 Action 名 |
| 调用报 unsupported argument | schema 的 `properties` 漏了该参数 |
| 调用返回 unknown tool | 这是处理器，或该名字被配置关闭 |
| CI 报 catalog 过期 | 运行 `python3 scripts/gen_action_docs.py` 后重跑 |
| 事件不触发 | 确认 `events` 声明正确，且游戏侧确实发布该事件名 |
