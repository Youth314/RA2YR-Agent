---
name: ra2yr-action
description: 在 src/ra2yr_agent/actions/ 下编写或修改 Action。规定可改动的文件白名单与必须参考的文档。
---

# 编写 Action

## 允许改动

| 路径 | 说明 |
| --- | --- |
| `src/ra2yr_agent/actions/` | 新增或修改 Action，含 `__init__.py` 的注册；`base.py` 除外，它定义 Action 契约 |
| `src/ra2yr_agent/prompts/tools/*.json` | 同步维护工具总体说明与参数说明；不包含全局 instructions 或资源加载器 |
| `tests/` | 补充或调整测试 |
| `config/actions.example.json` | 配置示例 |
| `config/actions.local.json` | 本地启用开关，个人文件，不进 Git |
| `docs/actions/catalog.md` | 由生成脚本写入，不手工编辑 |

白名单之外的文件不修改。完成任务确实需要改动别处时，停下说明文件和原因，交给维护者决定，不先改再解释。

允许执行：

```bash
python3 scripts/gen_action_docs.py     # 重新生成 catalog.md
python3 -m unittest discover -s tests -v
CI_DIFF_BASE=main ./scripts/check-ci.sh
```

## 必须依据

| 文档 | 用途 |
| --- | --- |
| [docs/actions/interfaces.md](../../../docs/actions/interfaces.md) | 可调用的 EnginePort 方法、参数与返回 |
| [docs/actions/conventions.md](../../../docs/actions/conventions.md) | 返回形态、枚举、对象 ID、错误类型、刷新语义 |
| [docs/actions/catalog.md](../../../docs/actions/catalog.md) | 现有 Action 的名称、形态与参数，避免重名与重复实现 |
| [模型文本的维护](../../../docs/actions/README.md#模型文本的维护) | 文本来源、资源格式、重启生效与完整性校验 |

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
from ra2yr_agent.prompts import tool_description, tool_input_schema

from .base import Action, require

def _validate(arguments):
    require(isinstance(arguments.get("kind"), str), "kind must be a string")

ACTION = Action(
    name="count_own_units",
    description=tool_description("count_own_units"),
    input_schema=tool_input_schema("count_own_units", {
        "type": "object",
        "properties": {"kind": {"type": "string"}},
        "required": ["kind"],
        "additionalProperties": False,
    }),
    invoke=lambda port, arguments: {
        "kind": arguments["kind"],
        "count": len(port.query_units(owner="self", type_name=arguments["kind"])["units"]),
    },
    validate=_validate,
)
```

同时在 [observe.json](../../../src/ra2yr_agent/prompts/tools/observe.json) 对象中加入对应条目：

```json
{
  "count_own_units": {
    "description": "统计本机玩家指定类型的单位数量。",
    "parameters": {
      "kind": "要统计的单位英文类型名。"
    }
  }
}
```

总体说明只介绍用途、跨参数关系与结果语义；参数说明介绍含义、单位和特殊值，不重复类型、默认值或必填性。`tool_input_schema` 将参数说明合并到输入 schema 的对应属性，不改变约束。新增、删除或重命名工具及参数时，JSON 条目与 Python 定义必须同步；每个顶层参数都需要说明，无参数工具使用 `"parameters": {}`。仅处理事件的 Action 保留字面量 description，不添加工具描述条目。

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
- 工具总体说明、参数说明与可调用定义完整对应；补充或调整离线测试，确认缺失、无效或多余条目不会被静默接受。只改文字时，去除 description 后的 schema 约束必须保持不变。
- `catalog.md` 已从最终组装的 Action 定义重新生成，内容与资源文本和 Python schema 一致。

## 失败处理

| 现象 | 原因与处理 |
| --- | --- |
| CI 报 catalog 过期 | 运行 `python3 scripts/gen_action_docs.py` 后重跑 |
| 启动报 `unknown tool name(s)` | 配置写了不存在的名字；名字必须是 Action 名 |
| 调用报 unsupported argument | schema 的 `properties` 漏了该参数 |
| 调用返回 unknown tool | 这是处理器，或该名字被配置关闭 |
| 事件不触发 | 确认 `events` 声明正确，且游戏侧确实发布该事件名 |
| 需要新接口 | 停下说明缺什么，由维护者决定是否扩展上游接口 |
