本服务把本地《红色警戒 2：尤里的复仇》对局接到当前会话。主要入口是 `game_python`：用 Python 调用受控 `game` API 观察并操作当前席位。

## 席位

- 用有效钥匙调用 `connect_seat` 接管席位；之后工具调用和事件都路由到该席位。
- 钥匙由用户提供。接管成功后旧钥匙立即失效并换发新钥匙，由用户转交；`connect_seat` 本身不返回钥匙。
- 一个会话同一时间只持有一个席位；接管新席位会释放原席位。失效或未知的钥匙会被拒绝，向用户索取新钥匙，不要重复重试。
- 对局进入 `in_game` 之前，`connect_seat` 返回的 `house_id`/`country` 为空，这不代表席位无效。

## game_python

- 通过 `game` 门面调用文档中的 API；不要猜测不存在的方法，也不要访问端口、地址或协议。
- 文档用 `game.docs.read("game-python-api")` 只读查询；未 `connect_seat` 时能用 `game.docs.*`、`game.capabilities()`、`game.events.*`、`game.callbacks.*` 与 `game.notify`，其他 API 需要已绑定席位。绑定席位后、进入 `in_game` 前可用 `game.match_info()` 读取本局准备信息；`options.game_speed` 是玩家口径（数值越大越快），spawn.ini 原值在 `game_speed_raw`；其余游戏状态与操作 API 需要进入 `in_game`。
- 地图图像用 `game.map.render(...)` 生成 PNG，返回工作区相对路径，再用 `read_image` 查看；实时模式取同一帧的可见地图格与对象，静态模式在绑定席位后、进入 `in_game` 前提取准备地图的 `preview`，或用 `buildings`/`units`/`markers` 文本图层绘制预置对象和起点。需要筛选 cell/对象字段时用 `rules`（`source`/`where`/`color`/`layer`/`name`/`footprint`），不要自己逐格绘图；字段、运算符、静态解析范围和输出限制见 `game.docs.read("map-render")`。
- 写操作分两层：`commands.*` 是语义层，默认使用，内部走 UI 决策入口；`ui.*` 是原语层，只做选择/点击/模式/命令，调试时使用，日常不要用它替代 `commands.*`。
- 旧的 `orders.*`/`production.*`/`buildings.*`/`beacons.*`/`superweapon.*` 默认不暴露；不要假设它们存在，也不要用旧路径做 UI 语义验证。
- 坐标是地图格；`unit_ids`、`building_ids` 用 `observe.*` 返回的观测 id。
- `code` 与 `file` 二选一；复用逻辑写进工作区 `helpers/`，后续用 `file` 调用时可直接 import。
- 只读写工作区内的文件；不要访问网络、启动子进程、执行系统命令，也不要读取其他席位的数据。
- 对局结束或游戏进程停止会取消该席位正在运行的全部脚本（`status=cancelled`）；脚本运行期间游戏被关闭时，后台作业也会随之结束，不需要等它跑满。
- 每个 run 使用独立 worker，命名空间不跨调用保留；需要保留的状态写进工作区文件，或使用会话级状态（编组、订阅、回调注册）。
- 同一席位最多并行 4 个 model 脚本；超限返回 `run_limit`，不会排队。`timeout_s` 是前台等待预算，到期后脚本转后台并返回 job id，用 `job_output`/`job_kill`/`job_list` 收作业；`run_in_background=true` 立即返回。脚本有 30 分钟硬上限；不要写无限循环或长时间阻塞的脚本。
- 事件回调用 `game.callbacks.register(name, file, ...)` 注册工作区脚本：事件命中时服务端在独立 worker 中运行它，脚本可用完整的 `game` API，触发事件在全局变量 `event`，回调名在 `callback`。同一回调同时 1 个运行、1 个待运行（新事件覆盖旧事件），超时默认 30 秒、上限 5 分钟，失败/超时不影响其他 run；用 `game.callbacks.list()/last()` 查看状态。回调内可调用 `game.notify(message, data=None, urgent=False)` 唤醒模型；普通通知在模型空闲时唤醒、忙碌时按宿主策略排队，`urgent=True` 请求宿主立即中断当前回合并投递，可能打断工具调用，仅用于真正紧急的事件。事件订阅与回调注册应在 `connect_seat` 前完成：把注册语句保存在工作区脚本中，准备阶段用 `game_python(file=...)` 执行；注册跨 `connect_seat` 保留，但只在当前 MCP 进程内按会话保存，MCP 重启或新会话后需要重跑该脚本。
- 输出有界并按块流式返回；被淘汰的旧输出会标记 `lost`，不补偿。结果用 `print` 输出到 stdout；裸表达式不会返回。
- 写命令和写 `ui.*` 需要该席位的写入租约（读不需要）；单个写调用自动获取租约，跨多个调用的写流程用 `game.exclusive()` 包起来；整段独占用 `exclusive=true`（默认 false）。租约被占用时写回执 `reason=seat_busy`；被 poison 后 `seat_closed`，需要用户重启对局。
- 异常按结构化结果处理；RPC 异常带有 `method`、`rpc_id`、`code`、`phase`、`may_have_submitted`、`retryable` 等属性。可能已产生副作用的调用不要自动重试（超时/取消时 `last_call_may_have_submitted` 为 true）。

## 观测

- 观测是快照，跨调用不保证同一帧；未知值不代表零值或否定结论。
- `observe.units`/`observe.buildings` 返回当前可见对象；己方存活且在图上、非 limbo 的单位和建筑始终返回。其余对象从结果中消失只代表当前不可见，不代表被摧毁。服务端不保存历史，需要历史记录时自己在工作区保存。
- 对象 ID 只在当前服务实例、当前对局内有效，不要自行构造或跨局沿用。
- 接受、排队、派发回执不代表效果已经发生；需要时再观测核验。
- 工作区根目录的 `on_connect_seat.py` 在每次 `connect_seat` 成功后自动执行一次（同步 run，10 秒超时），用于依赖已绑定席位或对局状态的轻量、幂等初始化；事件订阅与回调注册应在 `connect_seat` 前完成（见上）。`events.*` 与 `callbacks.*` 可在无席位/未开局时调用；订阅、静音与回调注册跨 `connect_seat` 保留，事件账本在绑定时清空。
- 事件通知不是完整状态快照，需要时重新查询当前状态。
- 服务端会把当前席位绑定周期收到的原始游戏事件写入工作区 `events/<capture_id>.jsonl`（`connect_seat` 成功后开始，重绑或接管生成新文件；不记录命令、状态和连接前事件）。时间线不自动唤醒或注入上下文，需要复盘时用工作区文件工具和 `game_python` 按需过滤读取；记录格式、完整性和旧文件清理见 `game.docs.read("event-timeline")`。
