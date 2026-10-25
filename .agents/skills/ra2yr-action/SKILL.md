---
name: ra2yr-action
description: 在 src/ra2yr_agent/actions/ 下编写或修改 Action。规定可改动的文件白名单、禁止改动的上游接口、必须参考的文档，以及越界时的处理方式。
---

# 编写 Action

## 允许改动

```
src/ra2yr_agent/actions/     # 除 base.py 外的所有文件，含 __init__.py
tests/                       # 补充或调整测试
config/actions.example.json  # 配置示例
config/actions.local.json    # 本地启用开关（个人文件，内容不进 Git）
docs/actions/catalog.md      # 只允许由生成脚本写入
```

`base.py` 定义 `Action` 契约，改它会改变所有 Action 的行为，不在白名单内。

允许执行：

```bash
python3 scripts/gen_action_docs.py     # 重新生成 catalog.md
python3 -m unittest discover -s tests -v
CI_DIFF_BASE=main ./scripts/check-ci.sh
```

## 禁止改动

| 路径 | 原因 |
| --- | --- |
| `src/ra2yr_agent/engine_port/` | 上游接口：Action 只能调用，不能修改 |
| `src/ra2yr_agent/engine/` | 上游接口与实现 |
| `src/ra2yr_agent/mcp/` | 工具注册与传输层，由 catalog 自动生成 |
| `scripts/` | 构建、准备、生成脚本 |
| `vendor/`、`harness-plugins/` | 第三方快照与插件，与本任务无关 |
| `docs/` 下除 `actions/catalog.md` 以外的文件 | 手写文档由维护者维护 |
| `src/ra2yr_agent/actions/base.py` | Action 契约本身 |

**不得修改上游接口。** Action 只能用 `docs/actions/interfaces.md` 里已经存在的 EnginePort 方法；缺少所需能力时，停下并说明缺什么，不要自己去 `engine_port/` 或 `engine/` 里加方法，也不要绕到 `mcp/` 里接。

**越界时的处理：** 如果完成任务必须改动白名单外的文件，立即停下，说明需要改哪个文件、为什么，把决定交给维护者。不要先改再解释。

## 必须依据

| 文档 | 用途 |
| --- | --- |
| [docs/actions/interfaces.md](../../../docs/actions/interfaces.md) | 可调用的 EnginePort 方法、参数与返回 |
| [docs/actions/conventions.md](../../../docs/actions/conventions.md) | 返回形态、枚举、对象 ID、错误类型、刷新语义 |
| [docs/actions/catalog.md](../../../docs/actions/catalog.md) | 现有 Action 的名称、形态与参数，避免重名与重复实现 |

文档里没有的接口就是不存在。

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

结果加入所在模块的 `ACTIONS` 元组。新建模块时，在 `src/ra2yr_agent/actions/__init__.py` 里 import 并拼进 `ACTIONS`。

## 配置开关

新增 Action 自动可配置，不需要改解析逻辑。想在示例里展示开关，可加到 `config/actions.example.json`；本地启用状态写在 `config/actions.local.json`，该文件不进 Git。规则见 [docs/actions/README.md](../../../docs/actions/README.md#配置开关)。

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
- `catalog.md` 已重新生成，内容与代码一致。

## 失败处理

| 现象 | 原因与处理 |
| --- | --- |
| CI 报 catalog 过期 | 运行 `python3 scripts/gen_action_docs.py` 后重跑 |
| 启动报 `unknown tool name(s)` | 配置写了不存在的名字；名字必须是 Action 名 |
| 调用报 unsupported argument | schema 的 `properties` 漏了该参数 |
| 调用返回 unknown tool | 这是处理器，或该名字被配置关闭 |
| 事件不触发 | 确认 `events` 声明正确，且游戏侧确实发布该事件名 |
| 需要新接口 | 停止，按上文「越界时的处理」上报 |
