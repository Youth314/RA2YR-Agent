# UI 动作层

本目录记录 UI 动作层的执行边界、能力清单和验证结果。

- [执行约定](conventions.md)：只传 Action + 上下文，由引擎决定 mission/event；`ClickMission`/`ClickEvent` 只用于观察，不作为执行入口。
- [game_python API](game-python-api.md)：模型侧 `game` 命名空间的观察、命令、事件与时钟接口，以及错误语义。
- [地图图像渲染](map-render.md)：`game.map.render` 的实时/静态输出、字段筛选规则、静态地图解析、可见性和工作区文件限制。
- [事件机制测试用例](event-mechanism-tests.md)：账本、订阅、原生事件源、perception 与回执的实机验收步骤。
- [功能流程](process.md)：G0 能力清单 → G1 边界 → G2 proto → G3 C++ → G4 验证 → G5 API → G6 actions → G7 清理。
- [上下文捕获](capture.md)：UiCapture 的 schema、锚点、分段与验证方式。
- [捕获字段](capture-fields.md)：每条记录各字段的含义、来源和当前可靠性。
- [UI Context 字段](ui-context.md)：纯 UI Context 的完整字段集合。
- [UI 输入层结构](ui-input-layers.md)：玩家输入经过的层级、推荐边界和记录/重放策略。
- [L2 决策读取](decide-action-reads.md)：`DecideAction` 实际读取的参数、全局和对象字段。
- [UI 调用形态](call-forms.md)：按游戏入口归类的形态，以及能力清单到形态的映射。
- [UI 调用字段](ui-call-schema.md)：`UiCall` 字段的用途、原因与目标。
- [能力清单](capabilities.md)：`CAP-*` / `ACT-*` 两级，含手册依据与实测状态。
- [验证记录](verification.md)：已确认的 UI 动作、调用方式、依据与限制。
- [边界记录](boundaries.md)：每个能力实际调用的引擎入口、输入输出与 no-go。

新增或修改 UI 动作前先读[执行约定](conventions.md)；不确定的入口用静态/动态验证确认，不靠猜测。
