# UI 上下文捕获（UiCapture）

本文件定义 UI 上下文捕获的锚点、开关和验证方式。捕获只用于观察和重放输入，不作为执行入口；执行仍遵循[执行约定](conventions.md)。字段含义见[字段说明](capture-fields.md)，层级边界见[UI 输入层结构](ui-input-layers.md)。

## 目标

把玩家的一次点击记录成可复现的 L2 上下文：目标 cell/object、选中集、模式、修饰键和玩家。记录不包含 Action、Mission 或 Event。

## 锚点

| 地址 | 用途 |
| --- | --- |
| `0x4AE750` | 点击分发入口；`(target, cell, action)`，hook 覆盖 8 字节 |

`0x4AE750` 由 `0x4AB9B0`（`DisplayClass::LeftMouseButtonUp`）调用；它不读取鼠标或相机。`0x4AAE90` 是选择/取消选择路径，不是本捕获点。

## 开关

- 环境变量 `RA2YRCPP_UI_CAPTURE=1`，或
- 游戏目录存在标记文件 `ui-capture.on`。

默认关闭。标记文件在进程启动时读取一次，增删后需重启游戏。输出到 `ui-capture.jsonl`，追加写、逐行 flush。

## 记录格式

```json
{"t":418304859,"frame":5928,"kind":"click","seq":1,"caller":4898734,"cell":{"x":98,"y":135},"target":null,"player":1,"modes":{"repair":false,"sell":false,"power":false,"planning":false,"beacon":false,"super_index":-1,"unknown_11bc":0},"keys":{"ctrl":false,"alt":false,"shift":false,"force_fire":false,"force_move":false,"force_select":false},"selection":[1067254]}
```

- `caller=0x4ABFAE`：`0x4ABFA9` 调用 `0x4AE750` 的返回地址；
- `target=null`：地面点击；对象点击时为目标对象记录；
- `selection`：当前选中集；空集时游戏自己 no-op。

## 已验证

- 真实地面点击记录到正确 cell、选中集和模式；
- `UiClickCell` 对可见/远处/fog cell 均能驱动选中单位移动；
- 默认关闭时不影响游戏。

## 实时查看

```bash
python3 scripts/watch_ui_capture.py --path /mnt/d/Games/ra2yr-instances/inst-1/ui-capture.jsonl
```

默认只打印新记录；加 `--from-start` 会先打印已有内容。

## 当前限制

- 对象目标的真实点击还未采样；
- 尚未记录屏幕点和 `mark` 分段；
- 联机同步未验证。
