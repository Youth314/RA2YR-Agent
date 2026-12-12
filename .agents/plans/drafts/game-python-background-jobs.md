# game_python 后台作业与席位写入租约
> 所属分支：`feat/game-python-jobs`（实施前从 `main` 切出）

## 概述
让 `game_python` 与 DSH bash 一致：后台运行、前台等待超时转后台、增量输出、`job_output`/`job_kill`/`job_list` 与完成通知；用每席位写入租约隔离脚本、Action 与旧事件路径的 UI 写入。控制面复用 DSH `ctx.jobs`，MCP 只增加 run 句柄（start/read/cancel），不实现第二套 job。

关键决策：
- DSH 作业：`kind=game_python`、非空 `label`、`owner=exec.agent.id`、`toolCall`、`outputLimitBytes`；`run(job)` 同步返回 hooks；插件声明 `JobKindMap`。
- 闸门：`Seat` 持有 `SeatWriteGate`；写 RPC 与声明 `writes` 的 Action 获取；读不进；Action 拿不到闸门立即 `seat_busy`；锁序 gate → `_production_lock` → `_reader_lock`。
- 租约：`exclusive=True`（默认）首次写惰性持有到 run 结束；`exclusive=False` 仅单 RPC；`game.exclusive(timeout)` 块租约；只保证写-写互斥，不保证读一致。
- 输出：worker 只发 `output` 帧，result 不再带 stdout/stderr；父进程有界缓冲 + 绝对 offset 读；溢出 `lossy` 并映射 DSH `gapBefore`；不做补偿。
- 生命周期：30 分钟硬上限由 MCP 监督线程计时；start 幂等；cancel 幂等；换席/停局/关服/插件卸载统一取消并释放。
- 非目标：事件 handler 自由回调、spill、MCP tasks、只读 worker 并发通道。

## 计划步骤

1. P0 写入租约与分类
   - 新增 `src/ra2yr_agent/seat_lease.py`：`SeatWriteGate`（owner/depth/generation/closed、短等待、`release_all`、等待时不持其他锁）；单测覆盖重入/超时/异常/关闭。
   - 宿主放 `Seat`（`matches.py`），传给 `EnginePort`/`ActionRuntime`/`GamePythonRunner`；明确 `connect_seat`、`stop_match`、`match_ended`、`MCPServer.close()`、TTL、`reset` 的释放顺序与 closed 语义。
   - 在 `game_python_spec.py` 建唯一写方法表（`commands.*`、`orders.*`、`production.*`、`buildings.*`、`beacons.*`、`superweapon.*`、`ui` 写方法、`debug.*`；读方法排除），供 `_rpc`、文档、测试共用。
   - `Action` 增加 `writes` 元数据（默认 True，保守）；`observe.py`/`events.py` 标 False；`ActionRuntime._invoke` 只对写 Action 获取闸门；`ActionContext.call/start` 通过 contextvar 继承 owner；`start()` 对模型后台调用做非阻塞预检，立即返回 `seat_busy`。
   - `catalog.install()` 的旧事件直连路径同样按 `writes` 接入闸门或明确排除只读 Action。
   - `GamePythonRunner._rpc` 在写方法前获取；`exclusive=True` 首次写后持有到 run 结束；新增内部 `seat.acquire`/`seat.release` 与 `game.exclusive(timeout)`。
   - 关闭/换席顺序：gate 先置 closed 并拒绝新 owner；旧 owner 用 generation/token 校验；在途 `_rpc`/sync Action 先取消或有界等待，再释放 gate；无法中断时随 seat 关闭，旧 gate 不交给新持有者。
   - 新增结构化错误：`seat_busy`、`seat_closed`、`run_active`、`run_unknown`、`run_cancelled`、`worker_exited`；worker RPC 错误保留 code，不转成字符串。
2. P1 MCP 异步执行
   - worker 协议：新增 `output` 帧（stream/seq/chunk 上限/`ensure_ascii`），最终 result 去掉 stdout/stderr；父进程按行顺序消费，读到 result 后先 drain 再标记终态。
   - 协议健壮性：非 JSON 行容错、单行/chunk 上限、init ack/启动超时、worker stderr 环形缓冲、`start_new_session=True` + `killpg`。
   - `GamePythonRunner` 拆成 start/监督线程/`read(run_id, offset, max_bytes)`/cancel/current；绝对 offset、幂等读；单席位单活动 run；终态记录保留窗口；`reset` 仅在无活动 run 时允许。
   - 同步 `game_python` 兼容层 = start + wait；有活动 run 返回 `run_active`；超时语义保持现有 120s 上限并杀 worker。
   - 内部工具 `game_python_start`（含幂等键）/`game_python_read`/`game_python_cancel`/`game_python_current`；保留同步 `game_python`；catalog schema 与返回结构。
   - start 幂等键 + `game_python_current` 恢复；cancel 幂等；cancel-before-id 由适配器记录并在拿到 id 后立即取消；teardown/断连时 `done` 有界 settle，不留下占席 run。
   - 30 分钟硬上限由 MCP 监督线程计时（注入 monotonic clock 便于测试）；到点 kill worker、run `failed`（detail 说明超时）、释放租约。
   - 生命周期覆盖：`stop_match`/`match_ended` 关闭该场所有 runner（现状只关 Action runtime）；`MCPServer.close()` 先关闸门拒绝新写，再取消 runner/action，再关 router（有界等待）。
3. P2 DSH 适配器
   - 在预设 `plugins` 内新增 `dsh-ra2yr-agent/game-python`（不要放 profile root），位于 `tool-jobs` 之后；`ra2yr-tools` 的 allowlist 显式排除原始 `game_python`，避免同名重复注册与工具代换回滚。
   - 声明 `JobKindMap.game_python`；`ctx.jobs.start` 提供完整 `JobSpec`；无 `ctx.jobs`/controller 时明确报错。
   - `defineTool` 注册 `mcp__ra2yr__game_python`，参数 `code`/`file`/`timeout_s`/`reset`/`run_in_background`/`description`/`exclusive`；默认 `timeout_s=120`、上限 600。
   - 250ms 轮询 `game_python_read(offset)` + `job.append`；`lossy` 时下一次 append 带 `gapBefore`；`eof` 前做最后一次读取再 resolve `done`；终态异常写入 `JobOutcome.result`。
   - 前台：`registry.wait(id, timeout, owner, exec.signal)`；abort 时 kill→wait→remove；超时做一次消费读后返回 promoted；正常结束 `remove`；遵循 `awaited` 语义。
   - `cancel()` 同步触发 `game_python_cancel`；`ctx.effect` 清理轮询并取消活动 run；插件重载/连接断开时 `done` 有界失败，不泄漏 run。
   - 包配置：`package.json` 新增 `./game-python` export、`@deepseek-ai/dsh-jobs` peer dep；`sections.ts` 如新增 prompt section 需加入保留列表。
4. P3 文档与验证
   - 更新 `prompts/tools/lifecycle.json`、`prompts/mcp-instructions.md`、workspace 模板、`docs/mcp/game-python.md`、`docs/engine/ui/game-python-api.md`、`docs/plugin/README.md`、插件 README。
   - 统一三层 `timeout_s` 口径：原始 MCP 工具 1–120/30；适配器 1–600/120；run 硬上限 1800s。
   - 补测试矩阵、真实对局手工验证、CI 与临时环境清理。

## 检查点
- [ ] P0：`SeatWriteGate` 单测通过；写 RPC/Action/`catalog.install` 三类接入完成；只读 Action 不被阻塞；换席/停局/关闭/超时释放通过。
- [ ] P1：`tests/test_game_python.py` 及新增 runner/协议测试通过；流式顺序、绝对 offset、`lossy`、final drain、30 分钟注入时钟、单 run 约束通过。
- [ ] P2：适配器假 registry 测试通过；前台/超时 promoted/abort/kill/remove/通知/gapBefore 通过；`node build.mjs test` 与 typecheck 通过。
- [ ] P3：提示词与文档无过期 `timeout_s`/工具名；`CI_DIFF_BASE=main ./scripts/check-ci.sh` 通过；真实对局手工验证通过。

## 预计改动范围
- 新增 `src/ra2yr_agent/seat_lease.py`、`harness-plugins/dsh/dsh-ra2yr-agent/src/game-python.ts`。
- `src/ra2yr_agent/mcp/{game_python.py,game_python_worker.py,server.py,catalog.py,game_python_spec.py,matches.py}`、`src/ra2yr_agent/actions/{base.py,runtime.py}`、`src/ra2yr_agent/actions/default/{observe.py,events.py,build.py,orders.py,manage.py}`、`src/ra2yr_agent/engine_port/api.py`。
- DSH 插件 `cordis.patch.yml`、`package.json`、`build.mjs`/`sections.ts`（如需要）、插件 README。
- 提示词与文档；`tests/test_game_python.py`、新增并发/适配器测试、相关 Action 测试。

## 验收
- 单测：`python3 -m unittest discover -s tests -v`（至少新增的 gate/runner/action/adapter 用例）；`SeatWriteGate` 重入/跨线程/嵌套 Action/关闭竞态；写-写互斥、读并发、`game.exclusive` 跨 RPC。
- 插件：`node build.mjs test` + typecheck；假 registry 下 start/owner/label、前台 wait/promoted/abort、`job_output/kill/list`、完成通知、owner teardown。
- 真实对局：后台等待脚本、`job_kill`、前台超时 promoted、只读脚本并发、写脚本 `seat_busy`、30 分钟上限（用短上限配置验证）。
- 仓库检查：`CI_DIFF_BASE=main ./scripts/check-ci.sh`；文档链接与提示词同步；测试 HOME/配置/临时文件清理并记录。

## 其他
- 与 `ui-action-layer` 的 M2（SessionRouter/worker 生命周期）和 `place-preview-query`、`command-clean-state` 改同一批文件；本计划基于当前 `main`，若这些计划先合并则 P0/P1 需 rebase 并核对接口。
- 当前 `main` 有无关改动（`game-knowledge/README.md`、`game-knowledge/official/`）；实施前按计划规则切分支并确认处理方式。
- 后续独立计划：事件 handler 自由回调、spill 文件、MCP tasks、只读 worker 并发通道。
