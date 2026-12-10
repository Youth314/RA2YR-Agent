# 可见对象 diff / 对象身份 测试用例

测试目标：验证 C++ 可见对象 diff、随机公开 ID、UniqueID 内部解析、可见性门槛和命令回执。

## 前置

1. 重新准备游戏，部署当前 DLL（含 `ObjectDiff`、`visibility`、`unique_id`）。
2. 重启 DSH，新建 agent 会话，开一局双人/遭遇战。
3. 先跑一次基线：

```python
info = game.observe.game_info()
frame = game.clock.current_frame()
units = game.observe.units(owner="self",
    fields=["id", "type_name", "position", "health", "visible"])
print(info["frame"], frame, units)
```

预期：`frame` 与 `info["frame"]` 相差不超过 1；单位行有随机 `id`，不是 1、2、3 顺序号。

记录基线：

```python
base_frame = frame["frame"]
own = game.observe.units(owner="self",
    fields=["id", "type_name", "position", "health", "visible"])["units"]
print([(u["id"], u["type_name"], u["position"]["cell_x"], u["position"]["cell_y"]) for u in own])
```

## 用例

### D1 同帧重复读取不换 ID

```python
a = game.observe.units(owner="self", fields=["id", "health"])
b = game.observe.units(owner="self", fields=["id", "health"])
print(a["frame"], b["frame"])
print(sorted(u["id"] for u in a["units"]))
print(sorted(u["id"] for u in b["units"]))
```

预期：

- 两次 `id` 集合完全一致；
- `frame` 相同或只差 1；
- 不应出现每次查询都换一批 ID。

### D2 移动后 ID 稳定

选一个己方单位，移动到附近可通行格：

```python
u = game.observe.units(owner="self", fields=["id", "position"])["units"][0]
uid = u["id"]
x, y = u["position"]["cell_x"], u["position"]["cell_y"]
# 选一个相邻可通行格；若被占/不可走，换一个方向
game.commands.move([uid], (x + 1, y))
game.clock.wait_frames(20)
after = game.observe.units(id=uid, fields=["id", "position", "health"])
print(after)
```

预期：`id` 仍是 `uid`，位置发生变化；如果该格不可达，换方向重试，不要用“没动”判定 ID 失败。

### D3 受伤/任务变化后 ID 稳定

```python
uid = game.observe.units(owner="self", fields=["id"])["units"][0]["id"]
game.commands.stop([uid])
game.clock.wait_frames(10)
print(game.observe.units(id=uid, fields=["id", "mission", "health", "position"]))
```

预期：`id` 不变；`mission/health` 可以变化。

### D4 对象死亡/变卖后 ID 退休

选一个可牺牲的己方建筑或单位；建筑变卖更容易控制：

```python
b = game.observe.buildings(owner="self", fields=["id", "type_name"])["buildings"][0]
bid = b["id"]
print("before", bid)
game.commands.sell([bid])
game.clock.wait_frames(90)
print("after query", game.observe.buildings(id=bid, fields=["id", "visible"]))
print("all ids", [x["id"] for x in game.observe.buildings(owner="self")["buildings"]])
```

预期：

- 旧 `id` 不再出现在当前建筑列表；
- `observe.buildings(id=bid)` 为空（或 `visible=false` 历史行，取决于路径；当前 diff 路径应退休）；
- 用旧 ID 下命令应被拒绝：

```python
try:
    print(game.commands.repair([bid]))
except Exception as e:
    print("rejected", type(e).__name__, e)
```

### D5 进入黑雾后不能继续用旧 ID 下令

把一个单位移动到远处黑雾格（先用 `map_cells` 找 `shrouded=true` 的格）：

```python
u = game.observe.units(owner="self", fields=["id", "position"])["units"][0]
uid = u["id"]
x, y = u["position"]["cell_x"], u["position"]["cell_y"]
# 手动选一个远一点、可通行的格子
game.commands.move([uid], (x + 3, y + 3))
game.clock.wait_frames(60)
print("visible now", game.observe.units(id=uid, fields=["id", "visible"]))
try:
    print(game.commands.stop([uid]))
except Exception as e:
    print("expected rejection", type(e).__name__, e)
```

预期：

- 对象离开可见集合后，`observe.units(id=uid)` 不再返回；
- 新命令被拒绝（`not currently observed`）；
- 如果对象仍在视野内，换更远的格子重试。

### D6 建筑 footprint 部分可见

选一个多格建筑（矿厂/战车工厂），记录其 `position`，并读取 footprint 附近地图：

```python
b = game.observe.buildings(owner="self", fields=["id", "type_name", "position"])["buildings"][0]
print(b)
x, y = b["position"]["cell_x"], b["position"]["cell_y"]
print(game.observe.map_cells(x - 2, y - 2, width=5, height=5,
      fields=["shrouded", "visible", "passability"]))
```

预期：

- 建筑在任意 footprint 格可见时仍出现在 `observe.buildings`；
- 如果中心格被遮挡但边缘格可见，不应整座消失（需要实际遮挡场景；没有条件时记录“未验证”）。

### D7 路径多个对象目标 + Wait

需要至少两个可见敌方单位：

```python
enemies = game.observe.units(owner=1, fields=["id", "type_name", "position"])["units"]
print([(e["id"], e["type_name"]) for e in enemies[:2]])
own = game.observe.units(owner="self", fields=["id"])["units"][0]["id"]
if len(enemies) >= 2:
    print(game.commands.path([own], [
        {"target": enemies[0]["id"], "mode": "force_attack"},
        {"target": enemies[1]["id"], "mode": "force_attack"},
    ]))
```

预期：

- 不再报“object ids cannot be used after Wait”；
- 回执 `submitted=true`；
- 等待后观察两个目标是否被攻击/死亡；如果第一个目标在路径中途死亡，该步应失败并返回 `partial`，不应误点同地址新对象。

### D8 路径 force_move 碾压步兵

如果有敌方步兵和己方载具：

```python
inf = game.observe.units(owner=1, type_name="GI", fields=["id"])["units"]
veh = game.observe.units(owner="self", fields=["id", "position"])["units"][0]
if inf:
    print(game.commands.path([veh["id"]], [
        {"target": inf[0]["id"], "mode": "force_move"},
        {"cell": (veh["position"]["cell_x"], veh["position"]["cell_y"] + 2)},
    ]))
```

预期：路径不拒绝 `force_move` 对象目标；步兵应被碾压或至少收到对应命令。

### D9 元数据仍走全量刷新

```python
before = game.observe.player_state()["player"]["money"]
print(game.commands.produce("E1", 1))
game.clock.wait_frames(20)
after = game.observe.player_state()["player"]["money"]
print(before, after)
print(game.observe.production_status("E1"))
```

预期：资金/产线不是 diff 的陈旧缓存；`production_status` 反映当前/排队；资金变化与生产一致。

### D10 轻量帧号

```python
a = game.clock.current_frame()["frame"]
game.clock.wait_frames(10)
b = game.clock.current_frame()["frame"]
c = game.observe.game_info()["frame"]
print(a, b, c)
```

预期：`b >= a + 10`（允许暂停/慢帧时略少），`c` 与 `b` 相差不超过 1。

### D11 超武模式残留

先进入 repair/sell 模式，再尝试发射一个已充能超武（没有超武则记录跳过）：

```python
player = next(p for p in game.observe.game_info()["players"]
              if p.get("current_player"))
powers = player.get("superweapons", [])
ready = [p for p in powers if p.get("charged") and p["type"] not in (3, 4)]
game.ui.set_mode("sell", True)
try:
    if ready:
        print(game.commands.fire(ready[0]["type"], cell=(10, 10)))
    else:
        print("no single-stage charged superweapon; skipped")
except Exception as e:
    print("rejected", type(e).__name__, e)
finally:
    game.ui.set_mode("sell", False)
```

预期：不应出现 `fired:true` 但超武未消耗；应为 `fired:false/outcome:"rejected"` 或明确错误。

### D12 超时空 UI

充能后：

```python
print(game.commands.chronosphere((source_x, source_y), (target_x, target_y)))
```

预期：

- 使用 sidebar cameo 路径，不依赖 `launch_chronosphere`；
- `fired:true` 且源 Chronosphere `charged=false`；
- 单位实际传送；
- 源=目标、地图外、未充能应拒绝。

## 结果记录模板

```text
D1: pass/fail, frames=..., ids=...
D2: pass/fail, uid=..., from=..., to=...
D3: pass/fail, uid=...
D4: pass/fail, old_id=..., query_after=..., command_after=...
D5: pass/fail, uid=..., visible_after=..., rejection=...
D6: pass/fail/not_verified, building=..., footprint=...
D7: pass/fail, result=..., target states=...
D8: pass/fail/not_verified
D9: pass/fail, money before/after=..., production=...
D10: pass/fail, frames=...
D11: pass/fail/not_verified
D12: pass/fail/not_verified
```

任何失败请附完整回执、`observe` 返回和帧号。
