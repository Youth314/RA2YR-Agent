# UI 上下文捕获（UiCapture）

本文件定义 UI 上下文捕获的 schema、锚点和验证方式。捕获只用于观察和测绘，不作为执行入口；执行仍遵循[执行约定](conventions.md)。

## 目标

把玩家的一次键鼠操作记录成一条可复现的上下文：输入、区域、Action/命令、目标、选中集、模式、引擎结果。用这些记录把能力清单里的 `CAP`/`ACT` 对应到具体上下文组合。

## 锚点

| 锚点 | 用途 |
| --- | --- |
| `DecideAction` 返回 | 点击被判定成哪个 Action |
| `CellClickedAction` / `ObjectClickedAction` 入口 | Action、cell、目标对象、调用点 |
| `CommandClass::Execute` | 命令名、WWKey、选中集 |
| `EventClass` 入队 | 引擎最终生成的事件，仅作结果对照 |

首版只覆盖 F2 与 S/X/D；F3/F4 后续扩展。`ProcessClickCoords` 可选，默认不记，避免鼠标移动噪音。

## 记录格式

JSON Lines，一行一条：

```json
{"seq":12,"frame":12345,"kind":"action","input":{"button":"left","modifiers":["ctrl"]},"region":"tactical","action":"Attack","target":{"kind":"object","id":42},"cell":null,"selection":[17,23],"mode":{"sell":false,"repair":false,"planning":false},"command":null,"result":[{"event":"MEGAMISSION","mission":"Attack"}],"caller":"0x4D8105"}
```

字段：

- `seq`：单调递增；
- `frame`：游戏帧；
- `kind`：`action` / `command` / `mark` / `result`；
- `input`：按键或鼠标按钮、修饰键；
- `region`：`tactical` / `sidebar` / `minimap` / `other`；
- `action`：Action 名（点击类）；
- `command`：命令名（键盘类）；
- `target`：`object` / `cell` / `none`；
- `selection`：对象 ID 列表（不是地址）；
- `mode`：当前 UI 模式；
- `result`：引擎生成的事件摘要；
- `caller`：调用点地址，仅用于定位代码。

## 分段

首版用 `mark` 记录分段：调试命令或保留键写入 `{"kind":"mark","label":"move"}`。在标记不可用前，按“一次操作、间隔数秒”的方式分段。

## 开关

- 环境变量 `RA2YRCPP_UI_CAPTURE=1` 才启用；默认关闭。
- 输出到 `RA2YRCPP_UI_CAPTURE_PATH`，默认 `ui-capture.jsonl`。
- 文件追加写、逐行 flush；不在游戏循环里做阻塞 IO。

## 验证

1. 默认关闭时与未注入版本行为一致。
2. 已知移动/停止各操作一次，日志出现对应 `action`/`command` 和 `result`。
3. 真人点击 vs 合成调用记录一致（字段按该能力要求对比）。
4. 连续操作不造成明显卡顿；文件大小有上限或轮转。

## 非目标

- 不记录全量原始输入；
- 不把捕获日志当作执行入口；
- 不用 `ClickMission`/`ClickEvent` 反推执行路径，只把它们作为引擎结果证据。
