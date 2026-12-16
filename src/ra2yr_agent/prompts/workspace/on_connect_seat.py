"""on_connect_seat.py — 每次 connect_seat 成功后自动执行一次。

服务端在会话的 game_python worker 里以同步 run 执行本文件（10 秒超时）。
每次 connect_seat 绑定席位后都会执行（新会话、重绑、换席），所以它可以在
对局开始前写好，用来恢复/注册会话级的事件订阅，或做轻量的开局初始化。

- 订阅、静音属于会话，跨 connect_seat 保留；事件账本在绑定时清空，因此这里
  每次重新注册是幂等的（同名订阅覆盖）。
- 订阅带 wake=True 时，命中事件会以 game_event 通知唤醒模型。
- 也可以用 game.callbacks.register(name, file, ...) 注册工作区里的回调脚本；
  事件命中时服务端会在独立 worker 中运行它，脚本可用完整的 game API，触发
  事件在全局变量 event，回调名在 callback。
- 本文件是同步 run：保持短小。需要长时间运行的流程请等模型收到通知后再调用
  game_python。

事件名与字段见 game.docs.read("game-python-api") 的“事件与时钟”。
"""

# 工厂完成：建筑待放置 / 单位完工
game.events.subscribe("products", types=["building_ready_to_place", "unit_ready"],
                      wake=True)
# 己方损失与遭袭
game.events.subscribe("damage", types=["building_under_attack", "harvester_under_attack",
                                       "building_destroyed", "unit_lost"], wake=True)
# 超级武器
game.events.subscribe("superweapon", types=["superweapon_ready", "superweapon_launched",
                                            "superweapon_detected"], wake=True)
# 对局生命周期
game.events.subscribe("match", types=["match_started", "match_ended", "match_outcome"],
                      wake=True)
# 经济
game.events.subscribe("economy", types=["low_power", "insufficient_funds"], wake=True)
# 雷达通知（敌军察觉、建筑被渗透/占领/变卖、信标、超武探测等）
game.events.subscribe("radar", types=["radar_event"], wake=True)
# 玩家失败、单位晋升
game.events.subscribe("defeat", types=["player_defeated"], wake=True)
game.events.subscribe("promotion", types=["unit_promoted"], wake=True)
