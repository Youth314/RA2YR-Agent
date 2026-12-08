# game_python API

`game_python` 在隔离 worker 中执行 Python。P1 只暴露只读观察与帧等待，不发送 UI 写操作。

## API
- `observe.units(**filters) -> list[dict]`：查询单位；filters 与 EnginePort.query_units 一致
- `observe.buildings(**filters) -> list[dict]`：查询建筑；filters 与 EnginePort.query_buildings 一致
- `observe.game_info() -> dict`：读取对局阶段与信息
- `observe.player_state() -> dict`：读取当前玩家状态
- `clock.wait_frames(count, timeout=None) -> dict`：等待游戏帧推进，不发送游戏操作
- `capabilities() -> list[dict]`：返回本工具暴露的方法表

## 规则

- `code` 与 `file` 二选一；
- `file` 是工作区相对路径；
- P1 每次调用使用新 worker，命名空间不跨调用保留；
- 不提供原始 EnginePort、地址、proto 或 Action。
