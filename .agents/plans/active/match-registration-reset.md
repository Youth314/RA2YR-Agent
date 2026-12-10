# 对局注册重置与主持时代遗留清理

> 所属分支：待定（实施前新建非 main 开发分支，例如 `feat/match-reset`）

## 概述

单预设重构后，对局注册、启动、停止与钥匙分发由设置页里的人类负责，Agent 只保留 `connect_seat` 与 `game_python`。现有面板在注册过一场对局后不再提供重新注册或丢弃入口，重新准备、状态异常或换过目录池时只能启动旧注册，无法回到干净状态。本计划在设置页增加一次“重置注册”：停止并清理现有注册，重新读取配置注册并生成新钥匙；同时清理主持预设时代残留在 Agent 提示、测试与文档里的工具指路和措辞。重置复用现有生命周期调用，不新增 MCP 工具。

## 计划步骤

1. 重置路由与任务：`src/match-view.ts` 的 job kind 增加 `reset`；`src/match-surface.ts` 的 `MATCH_METHODS` 增加 `ra2yr-match/reset`，实现 `resetReply` / `resetOutcome`。任务内先 `list_matches`，逐场调用 `stop_match`，全部确认停止后再调用 `register_match`。
2. 失败语义：任一场对局未能确认停止时继续尝试其余对局，但不调用 `register_match`；job 以失败结束，消息带上未停止的席位原因。任一停止失败都不产生新注册。
3. 重置范围：清理当前 `list_matches` 中的全部对局，用于一并清掉换目录池或改席位数后遗留的旧对局；确认框说明会结束游戏并作废全部钥匙。
4. 面板：`src/client/match-panel.tsx` 增加“重置注册”按钮与确认框，运行中也显示（先停止再注册）；执行期间沿用 `actionsLocked`；job 标签与起始文案补 `reset`。
5. 状态刷新：job 从 running 落定后补一次 `load()`，修复注册、停止或重置完成后面板仍显示旧 matches、继续读取旧对局钥匙的竞态。
6. 遗留文案：`src/ra2yr_agent/mcp/server.py` 的 `seat_unknown`、`seat_taken_over`、`match_ended`、`not_in_game` 提示改为面向“用户/设置页”，`_require_game_for_action` 的 action 改为 `wait_for_start`；`src/ra2yr_agent/mcp/errors.py` 的 `stop_and_notify_host`、`request_assignment` 改为面向用户的稳定 action。
7. 测试：更新 `tests/test_mcp_server.py`、`tests/test_action_boundary.py` 的 action 与文案断言；在 `tests/match-surface.test.mjs` 覆盖重置调用顺序、失败中止、无对局、busy 与 no_config。
8. 文档与注释：统一生命周期工具数为 6，区分“发布给 Agent 的 `connect_seat`”与“设置页调用的 5 个管理工具”；删除主持预设、`send_message`、11/7 个工具等旧描述；补面板重置行为；修正 `src/tools.ts` 中 host preset 注释。

## 检查点

- [x] `ra2yr-match/reset` 路由与 job 单测通过
- [x] 面板按钮、确认框与 job 落定刷新通过类型检查与构建
- [x] 主持时代 action code、Agent 提示与相关测试更新完成
- [x] 生命周期工具数量与文档措辞一致
- [ ] 手工重置场景验收通过

## 预计改动范围

- 插件：`src/match-view.ts`、`src/match-surface.ts`、`src/client/match-panel.tsx`、`src/tools.ts`、`lib/`、`tests/match-surface.test.mjs`
- Python：`src/ra2yr_agent/mcp/server.py`、`src/ra2yr_agent/mcp/errors.py`、`tests/test_mcp_server.py`、`tests/test_action_boundary.py`
- 文档：`docs/runtime/game-process.md`、`docs/mcp/README.md`、`docs/architecture.md`、`docs/actions/README.md`、`docs/plugin/README.md`

## 验收

1. 注册后重新准备（改端口、地图或席位数），点重置：旧对局消失，得到新 `match_id` 与新席位钥匙，旧钥匙 `connect_seat` 失败，面板自动显示新对局。
2. 运行中重置：确认后游戏被关闭或终止，随后完成新注册；job 文案可读。
3. 换过 `instances_root` 或席位数后重置：旧幽灵对局被清理，仅保留按当前配置注册的对局。
4. 模拟某席位无法确认停止：job 失败、不产生新注册，面板显示原因与未停止席位。
5. 未注册时只显示“注册对局”；重置按钮只在已有对局时出现。
6. 玩家 Agent 在未注册、未开局、席位被接管或对局结束时只收到指向用户与设置页的提示，不再出现 `register_match`、`start_match` 或主持。
7. 验证命令：插件 `node build.mjs typecheck|build|test --dsh-root <DSH checkout>`；相关 Python 离线用例；`python3 scripts/check_docs.py`；`git diff --check`。

## 其他

- 后续独立计划：为设置页提供 host-only 控制通道后，再把 `register_match`、`start_match`、`stop_match`、`list_matches`、`get_seat_keys` 移出 MCP 工具面；本次保留为过渡控制通道，e2e 脚本与设置页仍依赖它们。
- 实施前检查工作区：当前 `main` 上已有与本次无关的 `game-knowledge/README.md` 修改和 `game-knowledge/official/` 未跟踪文件，需先切开发分支并隔离这些改动。
