# 席位事件时间线

每次 `connect_seat` 成功绑定席位后，MCP 服务在当前会话工作区写入一个按绑定周期划分的事件时间线：`events/<capture_id>.jsonl`。它保存该周期收到的原始游戏事件，供模型事后分析和本地调试；不记录命令、回执、状态快照、订阅命中、回调结果或 `game.notify` 通知。事件名与字段见[事件推送](../engine/events.md)。

## 覆盖范围

- 一次 `capture` 从一个会话成功 `connect_seat` 开始，到该绑定被替换、席位被回收或服务关闭结束。
- 同一 `capture` 内，游戏事件流断开后自动重连、`event_stream_gap`、`event_stream_resync_required` 和长时间没有事件都不换文件；这些记录继续按事件写入。
- 同一会话再次 `connect_seat`、其他会话接管席位、当前会话改绑其他席位、对局注册被清理或 MCP 服务关闭，会产生新的 `capture` 或关闭当前 `capture`。
- 单次对局的 `match_ended` 只结束该局的事实记录，不代表席位绑定结束；一个 `capture` 可以包含多次开局。服务端注册对局 ID 在文件头 `host_match_id`，事件载荷里的游戏进程局次编号仍保存在 `payload.data.match_id`（或对应事件的同名字段）。
- 连接前的事件、断线期间未被接收的事件不会补写；没有 `capture_end` 的文件按不完整处理。

## 文件与记录

文件由服务端按需创建并追加，目录和文件名由服务端生成。每条记录的 `schema_version` 为 `1`，一行一个 JSON 对象；事件写入后会刷新，可在对局进行中读取。

```json
{"schema_version":1,"kind":"capture","capture_id":"cap-20261220T133000Z-a1b2c3","started_at":"2026-12-20T13:30:00.123+00:00","started_mono_ns":123456789,"seat_index":0,"seat_id":"seat-a","seat_name":"player-a","session_id":"s1","host_match_id":"match-abc","process_id":1234,"max_bytes":67108864}
{"schema_version":1,"kind":"event","capture_id":"cap-20261220T133000Z-a1b2c3","seq":1,"wall_time":"2026-12-20T13:30:01.456+00:00","mono_ns":123999999,"payload":{"event":"match_started","frame":0,"data":{"match_id":1,"stage":"ingame"},"interrupt":false}}
{"schema_version":1,"kind":"capture_end","capture_id":"cap-20261220T133000Z-a1b2c3","seq":2,"wall_time":"2026-12-20T13:40:00.000+00:00","mono_ns":1230000000,"reason":"seat_taken_over","complete":true,"events":1,"dropped":0,"truncated":false}
```

`event` 记录的 `payload` 是原始事件信封（`event`、`frame`、`data`、`interrupt`），不做字段白名单或 4 KiB 截断。`seq` 从 1 开始按加入写入队列的顺序递增，文件头没有序号。`wall_time` 是服务端接收时间（UTC），`mono_ns` 只在同一服务进程内有比较意义；游戏 `frame` 保留在 `payload` 中。

`control` 记录用于文件级异常；例如达到单文件预算时写入 `control:"timeline_truncated"`、`reason:"max_bytes"`，之后不再写入事件，并在 `capture_end` 中标记 `truncated:true`、`complete:false`。`capture_end` 的 `reason` 是服务端结束原因，如 `rebound`、`seat_taken_over`、`match_ended`、`match_stopped`、`server_closed`；`events` 是实际写入的事件条数，`dropped` 是由于容量、队列或写入错误未写入的事件条数。`complete:true` 只说明该文件在写入侧没有已知丢失或截断，不表示事件流没有断线缺口；流缺口本身按 `event_stream_gap` / `event_stream_resync_required` 事件记录。

默认每个 `capture` 的事件预算为 64 MiB，可用 `RA2YR_EVENT_TIMELINE_MAX_BYTES` 在启动 MCP 服务前覆盖。达到上限后保留已有内容，并追加截断控制记录和结束记录；控制与结束记录可在事件预算外追加少量字节，不覆盖或删除旧记录。文件名中的 `capture_id` 和文件内 `seq` 用于关联；事件流断线后重新连接仍沿用同一 `capture_id`。时间线文件不会自动清理，由使用者在不需要时删除。

## 供模型使用

时间线供按需读取，不会自动加入模型上下文，也不触发订阅、唤醒或回调。它是对[事件订阅与账本](../engine/ui/game-python-api.md)的事后补充：订阅和账本用于实时响应，时间线用于对局中或结束后回看。模型可以在工作区用现有文件工具、bash 或 `game_python` 读取，不需要新工具。

建议先读文件头确认 `capture_id`、席位与 `host_match_id`，再按 `kind`、`payload.event`、`payload.frame` 或目标字段过滤，不要把整份文件直接读入上下文。文件末条为 `capture_end` 且 `complete:true` 才能按完整写入处理；没有 `capture_end` 或 `complete:false` 时，应把缺失部分视为未知。以下示例读取最近一个 capture 中的损失相关事件：

```python
import json
from pathlib import Path

files = sorted(Path("events").glob("*.jsonl"), key=lambda path: path.stat().st_mtime)
for line in files[-1].open(encoding="utf-8"):
    row = json.loads(line)
    if row.get("kind") == "event" and row["payload"].get("event") in {
            "unit_lost", "building_destroyed", "player_defeated"}:
        print(row["seq"], row["payload"]["frame"], row["payload"]["data"])
```

时间线只回答“服务端在这一绑定周期看到了哪些事件”，不回答命令是否生效、资源或单位最终状态，也不构成完整伤亡审计。没有会话工作区时不会创建时间线；目录创建或写入失败不会阻止 `connect_seat`、游戏事件投递或命令执行。时间线可能包含当前对局的地图、单位和玩家信息，不应作为仓库内容提交。
