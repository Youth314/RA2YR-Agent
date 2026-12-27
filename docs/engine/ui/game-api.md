# GameAPI 薄操作层

`GameAPI` 是新增 UI 操作 proto 的 Python 薄封装，只负责提交操作和返回回执，不观察游戏效果。

## 接口

```python
GameAPI(commands, identity, max_wait_frames=10)

select(*object_ids) -> Receipt
click(cell, object_id=None) -> Receipt
set_mode(mode, on) -> Receipt
sequence(*operations) -> SequenceReceipt
path_loop(cell) -> Receipt
waypoint_state() -> dict
```

操作类型：`SetSelection`、`SetMode`、`SetModifiers`、`Click`、`PathLoop`、`Wait`。

`object_id` 在派发前经 `identity.resolve_address` 解析；`cell` 使用 `(x, y)`。序列失败抛 `StepFailed`，对象失效抛 `IdentityExpired`，提交未知抛 `SubmittedUnknown`。第一版 `Wait` 限制为 1–10 帧、单序列总等待不超过 60 帧；Wait 之后禁止使用 object_id，只允许 cell 操作。

`SequenceReceipt` 的 `last_action` 是最后一次点击在决策点选中的 Action；没有点击时为 None。

`SequenceReceipt` 的 `changed`、`reason` 与 `details` 用于命令层在派发前拒绝时携带已确定的变更结果、稳定原因和附加字段；路径点预检使用 `changed=False`、`reason="waypoint_limit"` 与 `details={"waypoint_check": ...}`。`waypoint_state()` 读取原生规划路径状态及可继续添加路径点的检查结果，供语义层预检，不修改游戏状态。

## 实现

- `select/set_mode/path_loop` 构造单步 `UiSequence`；
- `click` 也编译成单步 `UiSequence`，确保走 C++ 序列队列；
- `sequence` 构造 `UiSequence`，同一实例内用锁串行 UI 写命令；
- `waypoint_state` 读取本地 House 的规划路径槽、当前路径点数和原生加点检查；
- 不刷新状态、不等待效果、不自动重试。

## 测试

`tests/test_game_api.py` 用 fake commands/identity 验证操作顺序、ID 解析、wait 限制、步骤失败和 ID 失效。
