# 结构化日志与证据采集

## 开启与位置

设置 `RA2YR_AGENT_HOME` 后，Python 接入层和宿主按需创建结构化日志；未设置时不隐式写用户目录。C++ 结构化日志需要包含此能力的引擎构建，旧 DLL 不会因 Python 升级而获得该能力。目录及迁移约定见[应用目录](storage.md)。

```bash
export RA2YR_AGENT_HOME="$PWD/build/agent-home"
export RA2YR_RUN_ID="local-debug"
export RA2YR_SEAT="p1"
python3 scripts/diagnose_game.py
```

这些命令只选择目录并读取已有证据，不启动游戏或连接游戏端口。日志在 `logs/<运行>/<席位>/<进程实例>/` 下按 `python.jsonl`、`host.jsonl`、`engine.jsonl` 分开，进程实例子目录避免重连或多进程共写同一流。`RA2YR_RUN_ID`、`RA2YR_SEAT`、`RA2YR_INSTANCE_ID` 和 `RA2YR_BUILD_ID` 用于显式关联；缺少构建身份时记录 unknown，不据此声称是哪版 DLL。标识不接受路径分隔符、冒号、单独的 `.` 或 `..`。

## 内容与关联

事件 `schema_version=1` 包含 UTC 墙钟、进程单调时间、运行/席位/进程/构建/请求标识、组件和阶段。单调时钟只用于同一进程内计算耗时，不用于比较不同进程的绝对时间。Python 接入层和 DSH 宿主默认记录每次 MCP 工具调用的开始与结束（含只读查询，Python 侧开始时带 `read_only` 标记），并记录连接异常和进程退出；宿主可设 `RA2YR_HOST_LOG_QUERIES=errors` 只记录失败的只读调用。C++ 引擎默认记录写命令生命周期与错误，`RA2YR_DIAGNOSTIC_LOG=1` 额外记录派发、游戏回调等详细阶段。参数、完整快照、聊天、钥匙及异常正文不进入结构化日志。

宿主通过 MCP `_meta.ra2yr_trace_id` 向 Python 传请求标识；Python 再向支持 `Command.trace_id` 的引擎传递。旧协议绑定仍可用，但只能通过 ACK 中的 queue/command ID 桥接，ACK 丢失时不能声称已完成跨层关联。阶段含义以实际边界为准：命令排入工作队列不等于游戏网络事件入队，收到命令回执不等于游戏效果完成。宿主 SDK 不提供的 MCP 子进程退出码记为未知，不读取其私有进程对象；受直接管理的准备子进程可记录实际退出码和信号。

## 容量与故障

默认每流 8 MiB、最多 4 个轮转文件，缓冲最多 1024 条，单条最多 4 KiB；日志总配额 512 MiB。只轮转该流自身文件，不自动删除历史运行或诊断包。

Python 与引擎流只追加自己的文件、互不加锁，崩溃、卡住或退出不会阻塞其他写入者。TS 宿主实例之间通过 `logs/.quota-lock` 目录单边互斥，Python 不参与该锁：锁已存在时 TS 宿主丢弃当前批次并计数，不等待也不清理别人的锁；进程中途退出可能留下该锁并让后续 TS 批次持续丢弃，需在确认没有写入进程后手工删除，Python 写入不受影响。全局配额是**软限制**：Python 流在首次写入和每次轮转后无锁扫描一次目录树，TS 宿主在锁内扫描；超过 512 MiB 就停止写入并记一次告警；并发下可能小幅超出，历史文件不会被自动删除。扫描带时间与条目预算（约 0.2 秒、2000 项），预算用尽时跳过本次全局判断继续写入，避免慢速共享文件系统把证据挡在配额检查后面。写入线程保持一个追加句柄并按事件刷新，不逐条重开文件，否则在 drvfs 等路径上单条事件可能耗时数百毫秒，进程退出时会丢掉尾部。

Python 可通过 `RA2YR_LOG_MAX_BYTES`、`RA2YR_LOG_FILES`、`RA2YR_LOG_QUEUE_SIZE`、`RA2YR_LOG_TOTAL_BYTES` 调整限制；其他组件支持范围以各自说明为准，不假设所有组件动态读取相同阈值。运行日志写入失败、队列满或配额耗尽只增加丢失/错误计数并以固定 stderr 摘要告警，不改变、重试游戏命令。显式 flush/导出会报告不完整或失败。MCP stdout 始终保留为协议通道。异常终止可能丢失最后一批缓冲事件，日志不能替代崩溃转储。

清理必须显式执行，默认只打印计划：

```bash
python3 scripts/prune_logs.py --older-than-days 14
python3 scripts/prune_logs.py --older-than-days 14 --confirm
```

清理按运行目录内最新文件的修改时间判断是否超过阈值；只删除匹配的结构化日志文件（`python/host/engine.jsonl*`），非日志文件不动，目录仅在为空时删除。符号链接、诊断包、游戏目录和其他文件不会被删除。

## 合并与时间线

各进程的分文件在分析时合并，不要求写入顺序：

```bash
python3 scripts/merge_logs.py --summary
python3 scripts/merge_logs.py --trace <trace_id>
```

合并按 `wall_time` 排序、按 `trace_id` 归组，输出 JSONL 或计数摘要；只读取 HOME 下的结构化日志，忽略链接和未知文件，不修改原始证据。

## 只读诊断和归档

```bash
python3 scripts/diagnose_game.py
python3 scripts/diagnose_game.py --collect
python3 scripts/analyze_multiplayer_desync.py --help
```

默认诊断只读取已有日志及配置指定游戏目录的构建哈希、崩溃报告存在性、SYNC 文件名，不探测网络，也不把 PID 或旧日志当作进程存活证据。只有显式 `--probe` 才按配置做游戏状态查询；`--timeout` 限制每席查询，最多八席，不会启动或停止游戏。

`--collect` 在 HOME 的 `diagnostics/` 下创建唯一证据目录，保存筛选后的结构化日志及清单、哈希、逐项错误；不覆盖原始证据，不复制完整配置或聊天。单文件上限 16 MiB、复制总量 64 MiB、最多 64 个文件；缺失、超限或读取失败保留部分结果并返回非零退出码。默认不带原始游戏日志；显式 `--include-raw` 才纳入游戏日志、崩溃和 SYNC 文本，这些内容不保证脱敏，分享前必须人工核查。诊断包和历史日志需自行决定保留或清理。
