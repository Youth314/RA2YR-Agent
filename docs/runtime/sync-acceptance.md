# 多人同步验收

## 适用场景

需要确认某条命令在两席位之间不产生模拟分歧时使用，例如建筑维修、生产或带目标的选择类命令。流程只读观察为主，写入命令仅由指定席位提交一次。前置条件是两席都已进入同一对局、服务端口可达，且目标对象状态已知。

## 步骤

1. 记录两席构建身份：两侧 `libra2yrcpp.dll` 的 `sha256` 必须一致，否则对照没有意义。结构化日志的 `build_id` 也应与之一致；准备完成后可先用 `python3 scripts/verify_match.py --config <配置>` 核对两席的地图、引擎与共享对局参数。
2. 确认基线一致：`python3 scripts/compare_seats.py --config <配置> --raw --cell <x,y> --duration 15`。输出 `mismatches=0` 且 `shared_frames>0` 才继续；`shared_frames=0` 只说明采样没碰上同一帧，不能当作一致。
3. 只由一个席位提交一次命令，例如维修：`python3 scripts/debug_game.py --config <配置> --seat <N> call set_building_repair --confirm --args '{"on":true}' --select '{"building_ids":{"kind":"buildings","query":{"type_name":"<类型>"}}}'`。写命令必须带 `--confirm`；目标由本进程重新查询后注入，不能使用旧池 ID。
4. 观察 30 秒以上，再次运行第 2 步的对照；期间不要重复提交同一命令。
5. 用[结构化日志](logging.md)核对跨层阶段：同一 `trace_id` 应同时出现在 Python 记录与引擎记录中，引擎应出现 `received → work_queued → dispatch → game_callback_end(ok) → completed → result_collected`。缺少某段或出现 `log_dropped` 时，只能说明证据不全，不能判定命令未执行。
6. 若怀疑不同步，保留两侧 `SYNC*.TXT` 并用 `python3 scripts/analyze_multiplayer_desync.py sync --left P1=<路径> --right P2=<路径>` 比较；两侧帧号相同才具备同帧对照意义。

## 判定规则

- `mismatches=0` 且共同帧足够，才可报告“同帧一致”；`shared_frames` 很小（例如个位数）时只能算弱证据。
- `submitted=true` 只表示游戏循环接受了命令；效果必须由后续观测（血量、维修位、资金）确认。
- 连接中断或回执未知时结果是未知，禁止自动重发；先重新读取状态再决定。
- 引擎阶段日志证明“命令走到哪一步”，不证明模拟结果正确；对象表一致也不等于分节 CRC 一致。
- SYNC 比较呈现差异，不推断唯一根因。分节 CRC 差异说明模拟状态不同，具体因果仍需代码对照或受控实验。

## 记录与清理

证据位置按[应用目录](storage.md)归档：日志在 `logs/<运行>/<席位>/<实例>/`，诊断包用 `python3 scripts/diagnose_game.py --collect` 生成，清理用 `python3 scripts/prune_logs.py`（默认只打印计划）。原始 SYNC 转储属于用户数据，分析只读，清理前须人工确认。
