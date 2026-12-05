# UI 上下文捕获（UiCapture）

本文件定义 UI 上下文捕获的 schema、锚点和验证方式。捕获只用于观察和测绘，不作为执行入口；执行仍遵循[执行约定](conventions.md)。字段含义见[字段说明](capture-fields.md)，层级边界见[UI 输入层结构](ui-input-layers.md)。

## 目标

把玩家的一次键鼠操作记录成可复现的上下文：输入、Action/命令、目标、选中集、模式和引擎结果。用这些记录把能力清单里的 `CAP`/`ACT` 对应到具体上下文组合。

## 锚点

| 地址 | 用途 |
| --- | --- |
| `0x4D7DCC` | Action 分派点，记录 Action、对象、辅助寄存器 |
| `0x6FFBE0` | `ClickMission` 结果，记录 mission、target、cell |
| `0x6FFE00` | `ClickEvent` 结果，记录 event |

`0x4D7DCC` 的 hook 覆盖 6 字节（`lea` + `cmp`）；小于 6 字节会破坏相邻指令。

## 开关

- 环境变量 `RA2YRCPP_UI_CAPTURE=1`，或
- 游戏目录存在标记文件 `ui-capture.on`。

默认关闭。标记文件在进程启动时读取一次，增删后需重启游戏。输出到 `ui-capture.jsonl`，追加写、逐行 flush。

## 记录格式

```json
{"t":325503625,"kind":"action","action":1,"object":345375008,"aux":14731656}
{"t":325503625,"kind":"mission","object":345375008,"mission":2,"target":0,"cell":329563824,"nearest":329563824,"caller":5079607}
{"t":325504437,"kind":"event","object":345375008,"event":6,"caller":7540465}
```

字段：

- `t`：`GetTickCount` 毫秒；
- `kind`：`action` / `mission` / `event`；
- `action`：Action 值（点击类）；
- `mission` / `event`：引擎内部结果；
- `object`：被操作对象指针；
- `aux` / `target` / `cell` / `nearest`：目标相关指针；
- `caller`：内部调用点，仅用于定位代码。

## 已验证

- 合成移动记录到 `mission=2`；
- 真实移动记录到 `action=1` 和 `mission=2`；
- S 记录到 `event=6`（IDLE）；
- 默认关闭时不影响游戏；`0x4D7DCC` 的 hook 尺寸修正后无崩溃。

## 实时查看

```bash
python3 scripts/watch_ui_capture.py --path /mnt/d/Games/ra2yr-instances/inst-1/ui-capture.jsonl
```

默认只打印新记录；加 `--from-start` 会先打印已有内容。每条记录会解码成 `ACTION` / `MISSION` / `EVENT` 一行，便于操作时即时对照。

## 当前限制

- 还没有记录选中集和 UI 模式；
- 还没有 `mark` 分段记录；
- 捕获的是引擎内部结果，执行层仍只传 Action + 上下文，不调用这些内部函数。

## 下一步

1. 增加选中集与模式快照；
2. 增加 `mark` 记录；
3. 按能力清单分组捕获，填充边界记录。
