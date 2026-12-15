# game_python 并发 run 与事件回调
> 所属分支：feat/game-python-concurrency

## 概述
当前每席位一个常驻 worker、同时最多一个 run，事件只有订阅通知。本计划让每个 run 使用独立 worker（不保留跨 run 命名空间）并允许并行，事件命中时由服务端在 worker 里执行模型注册的回调脚本。

## 现状与约束
- `GamePythonRunner` 每 client 一个常驻 worker 与单活动 run，命名空间跨 run 保留；`idle_ttl_s`、`reset` 依赖常驻。
- DSH 适配器默认 `exclusive=true`（整 run 持席位写租约）；`SeatWriteGate` 与 `game.exclusive()` 已就位。
- `EnginePort` 的投影/缓存没有统一并发锁；`clock.wait_frames` 用条件等待。
- `EventHub` 只有订阅通知；`on_connect_seat.py` 已在每次 `connect_seat` 后自动执行。

## 计划步骤
1. 每 run 一个 worker：删除常驻 worker、跨 run 命名空间、`idle_ttl_s` 与 `reset`；每次 start 启动新进程（含进程组），run 终止/取消/超时/崩溃即回收；`RunRecord` 按 run_id 管理，终态保留策略不变。
2. 并发准入：run 分 model（`game_python_start` 与同步 `game_python`）和 callback 两类；每席位 model 并发 4、callback 并发 2（可配置常量）；超限 model 返回 `run_limit`，不排队；callback 每回调 1 运行 + 1 待运行（latest-wins），每席位待运行上限 8，超限丢弃并计数。
3. 工具面：移除 `run_active`、`reset`；`game_python_current` 返回活动 run 列表，支持按 `request_id` 查找（供适配器恢复）；同步 `game_python` 与 `game_python_start` 都支持并发。
4. `EnginePort` 并发：投影/缓存（对象池、类型表、地图、工厂、玩家状态、game_info）加锁；`wait_frames` 的条件等待不持状态锁；命令/UI 入口按游戏服务并发能力决定是否加串行锁；`SeatWriteGate` 串行跨 run 写；适配器默认 `exclusive=false`，`game.exclusive()` 圈定跨 RPC 原子段。
5. 事件回调：新增 `game.callbacks.register(name, file, types=None, where=None, cooldown_frames=0, timeout_s=30)`、`unregister`、`list`、`last`；回调脚本是工作区文件，运行时提供 `event` 字典与 `callback` 名；默认超时 30 秒、硬上限 5 分钟；可用完整 `game` API（写走席位写租约）并可 `game.notify`；状态、错误、丢弃计数可见；注册为会话级、跨绑定保留。
6. 生命周期：`connect_seat`/换席/停局/`match_ended`/`close()` 取消该席位全部 run 并回收 worker；`_on_seat_status` 取消全部活动 run；订阅、静音、回调注册保留，账本清空。
7. 适配器：DSH 适配器去掉 `run_active` 与 `reset`，支持多 job；`game_python_current`/`request_id` 的启动丢失恢复逻辑；插件测试与 README 更新，重建 `lib/`。
8. 文档、提示词、测试、实机验证。

## 检查点
- [ ] 每 run 独立 worker；并发 run 与 `run_limit` 测试通过
- [ ] `EnginePort` 并发锁与 `wait_frames` 不阻塞测试通过
- [ ] 回调注册/触发/合并/丢弃/超时/可见性测试通过；`on_connect_seat.py` 可注册回调
- [ ] DSH 适配器多 job、`run_limit`、current/request_id 恢复测试通过
- [ ] 全量测试与 check-ci 通过（active 计划门禁除外）
- [ ] 实机验证：并发后台与交互、回调唤醒、超时隔离

## 预计改动范围
`src/ra2yr_agent/mcp/game_python.py`、`game_python_worker.py`、`server.py`、`events.py`、`src/ra2yr_agent/engine_port/api.py`、`harness-plugins/dsh/dsh-ra2yr-agent/src/game-python.ts` 与重建的 `lib/`、`tests/`、`docs/`、提示词。

## 验收
单元测试与 CI 通过；实机中后台 run 与交互调用可并行、超限返回 `run_limit`；事件命中时回调脚本在独立 worker 中执行，失败/超时不影响其他 run，回调可 `game.notify` 唤醒模型；取消/停局/关闭清理全部 run。

## 其他
- 依赖 `game-python-background-jobs` 与 `game-seat-monitor` 的收尾；新分支从当前栈顶切出。
- 并发上限与回调超时为常量/配置，默认值可调。
