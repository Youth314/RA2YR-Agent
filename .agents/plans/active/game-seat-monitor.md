# 席位进程监视器
> 所属分支：feat/game-seat-monitor

## 概述
游戏进程状态目前由面板、runner、事件流和工具调用分别查询或感知；直接关闭游戏进程时，活动 `game_python` 跑到脚本结束才退出。改为由 `MatchRegistry` 持有单一监视器轮询各席位进程并推送状态转换，其他模块只读它或订阅它。

## 计划步骤
1. 新增 `SeatMonitor`：后台线程按固定间隔查询各席位 `manager.status()`，缓存状态与起始时间；状态变化时调用订阅者；提供 `start_seat`/`stop_seat`/`refresh`/`forget` 控制入口。
2. `MatchRegistry` 持有监视器：`start`/`stop` 的座位启停、`has_running_instances`、`_inspect`、`list_status` 改走监视器；`create` 启动线程，`retire` 遗忘席位，`close` 停止线程。
3. 服务端订阅监视器：运行中的席位转为停止时取消该席位活动 run（移除 runner 内的 `seat_alive` 轮询）；`_seat_engine_ready` 读监视器；面板 `list_matches` 仍读最新状态。
4. 更新测试、相关文档与提示词。

## 检查点
- [x] 监视器单测：状态转换、订阅、关闭、线程退出、错误状态
- [x] registry/server 接入测试通过，面板状态与活动 run 取消一致
- [x] 实机复测：关闭游戏后后台 run 在约 1 秒内取消
- [x] 离线测试与 check-ci 通过（active 计划门禁除外）

## 预计改动范围
`src/ra2yr_agent/mcp/monitor.py`（新）、`matches.py`、`server.py`、`game_python.py`、`tests/`、`docs/`。

## 验收
单元测试与 CI 通过；真实对局中关闭游戏进程后活动 `game_python` 立即取消、作业结算，面板显示已停止；`MatchRegistry.close()` 后监视器线程退出。

## 其他
