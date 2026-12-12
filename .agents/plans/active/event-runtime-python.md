# Python 事件账本与通知控制
> 所属分支：feat/event-runtime-python

## 概述
先把 Python 侧事件机制做成通用底座：记录已收到的事件，允许按游标轮询、选择是否唤醒，并能静音默认通知。C++ 新事件与 EVA/雷达采集另行评审，不进入本计划。

## 计划步骤
1. 通用事件记录：每席位单调 id、frame、name、data、来源。
2. 每席位有界账本：保留最近事件，支持 `events.poll(after_id, limit, types, where)`。
3. 订阅增加 `wake`：`wake=False` 只入库不通知；`events.poll` 永不唤醒。
4. 最小通知控制：`events.mute(name, on=True)` 静音默认 Action notice；查询静音集合。
5. game_python 暴露 poll/mute/unmute；补事件账本与静音测试。
6. 同步 API 文档；不改变 Action/事件语义。

## 检查点
- [ ] 账本按席位隔离，id 单调，容量有界
- [ ] poll 不唤醒，游标过滤正确
- [ ] wake=False 不入通知，但可 poll
- [ ] 默认 Action notice 可静音/恢复
- [ ] 测试与文档通过

## 预计改动范围
- `src/ra2yr_agent/mcp/events.py`：账本、策略、静音
- `src/ra2yr_agent/mcp/server.py`：通知过滤、poll/mute 路由
- `src/ra2yr_agent/mcp/game_python*.py`：worker 方法与 RPC
- `tests/`：账本、poll、wake、静音
- `docs/engine/ui/game-python-api.md`：API 与语义

## 验收
离线单测覆盖隔离、游标、容量、wake、静音；现有事件 Action 行为不变；`CI_DIFF_BASE=origin/main ./scripts/check-ci.sh` 通过；不涉及 DLL 或游戏内验证。

## 其他
C++ 新事件、EVA/雷达采集、handler worker 与默认 Action 迁移不在本计划。
