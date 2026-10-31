# Native 命令阶段日志

`RA2YR_AGENT_HOME` 非空且为当前平台原生绝对路径时，服务后台写入 `logs/<run>/<seat>/<instance>/engine.jsonl`。Windows DLL 以宽字符环境变量读取 Windows HOME；不转换 WSL 路径。未设置 HOME 不创建外部诊断日志；原有游戏就地日志保持原行为。HOME 的 `..`、`~` 路径组件、符号链接及 Windows reparse point 被拒绝，后台写入失败不影响命令执行。

`RA2YR_RUN_ID`、`RA2YR_SEAT`、`RA2YR_BUILD_ID` 分别指定运行、席位和真实构建标识；未指定时为本次生成的实例 ID、`default` 和 `unknown`。标识及可选 `core.Command.trace_id=5` 采用 `[A-Za-z0-9_.-]{1,96}`，排除 `.`、`..`。无效运行/席位标识关闭日志；无效构建标识输出 `unknown`，无效 trace 输出空串。实例 ID 由进程 ID 和本次服务启动的单调时间生成，避免同席多进程覆写。旧客户端无需提供 trace；`RunCommandAck.id/queue_id` 与日志 `command_id/queue_id` 对应。

默认写命令生命周期与错误；`GetGameState`、`GetSystemState`、`ReadValue`、`InspectConfiguration`、`GetValue`、`ListBuildable` 的成功请求只记录结果回收摘要。`RA2YR_DIAGNOSTIC_LOG=1` 额外记录 `dispatch`、`game_callback_begin/end` 及完整查询生命周期。事件包括 schema 1、UTC 毫秒墙钟、单调纳秒、运行/席位/进程/实例/构建/trace、component、phase、白名单命令名、可用 task/queue ID、游戏回调帧、固定 result/error_code；不接收参数或自由文本消息。未知命令名统一为 `unknown`，异常正文只保留原有响应/原有日志行为，不进入新诊断日志。

`received` 表示内部 task 已创建，`work_queued` 只在真实工作队列插入成功后记录，`game_callback_pending` 表示分派后仍待回调。`completed` 表示同步处理或游戏回调返回，`result_collected` 表示结果已从队列取出并组装回执，不证明网络送达。游戏回调仅覆盖统一 `get_gameloop_command` 边界；不推断具体游戏事件入队、联机同步或效果成功。回调可能先于工作线程下一次状态检查返回，阶段证据并非严格全序；过载时也可能缺段。

生产端使用 1024 条定长预分配缓冲，以 `atomic_flag` 单次 try 访问；满载或争用立即丢弃，累计计数。生产端无磁盘操作、堆分配、等待锁或唤醒磁盘线程。后台每 10 ms 消费有界批次，写入 schema 一致的 `log_dropped` 计数；每条最多 4 KiB。显式服务关闭在非游戏日志生产路径停止接收，最多等待后台排空 250 ms；超时保留进程期状态，不启动替代消费者。后台 IO 本身不保证实时完成。日志器没有静态线程析构器，DllMain detach 不启动停止/等待/flush；当前 Main 为进程期单例，游戏进程退出可能丢失尾部记录。未先完成显式服务关闭的独立 DLL unload 未验证，也不在此日志器支持范围。

每个实例最多保留 active 加 `.1/.2/.3` 共四个文件，每个最多 8 MiB，仅流自身轮转可替换最旧一代。后台每次写入通过 HOME `logs/.quota-lock` 的原子建目录获取非等待跨进程互斥，扫描所有普通日志文件计入 512 MiB 总配额，拒绝链接。锁忙则丢弃并统计；只有锁创建者释放自己创建的空锁目录。进程崩溃遗留锁时不擅自删除，应先确认所有写入进程已退出再人工处理。配额满、权限/IO 失败、危险路径或同实例目录已存在均停止该流，stderr 一次固定错误码告警，不删除其他运行的历史、不重试游戏命令。其他非协作写入器不受此互斥保护。

独立离线验证见 [native 测试](../../tests/native_engine_log/README.md)，不依赖 protobuf、游戏或网络。
