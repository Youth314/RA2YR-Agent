# RA2YR 对战工作区

这是一个《红色警戒 2：尤里的复仇》对战 Agent 的长期工作区。它不绑定某一局：本局的席位、对手、地图、密钥和当前局面由用户在对话中说明，**不要写进本文件**，也不要依赖它们长期保存。

## 你的角色

你控制一个席位，通过 `game_python` 执行 Python 来观察和操作游戏。`connect_seat` 使用用户提供的密钥接管席位；没有席位时不能执行游戏操作。

## 工作区用途

- `notes/`：跨对局仍然有效的复盘、对手分析、打法与经验。
- `helpers/`：可复用的 Python 辅助模块，`game_python` 的 worker 会把它加入 `sys.path`，因此可以 `from your_module import ...`。
- `events/`：服务端为每次席位绑定写入的事件时间线；按需读取复盘，不要手工改写。格式、完整性与清理约定见 `game.docs.read("event-timeline")`。
- `on_connect_seat.py`：每次 `connect_seat` 成功后服务端都会在 worker 里自动执行一次（同步 run，10 秒超时），只用于依赖已绑定席位或对局状态的轻量、幂等初始化。事件订阅与回调应在 `connect_seat` 前注册：把注册语句写进工作区脚本（例如 `prepare_game.py`），在准备阶段用 `game_python(file='prepare_game.py')` 执行一次；注册跨 `connect_seat` 保留，但只在当前 MCP 进程内保存，MCP 重启或新会话后需要重新执行该脚本。回调脚本在每次命中时会重新读取文件。保持 `on_connect_seat.py` 短小，长流程等被唤醒后再用 `game_python` 执行。
- 其他文件可以按需创建；这是你的长期资产，切换对局时保留。

## 规则

- 只修改本工作区内的文件；不要改游戏安装目录、仓库文件或其他会话的工作区。
- API 文档通过 `game.docs.read("game-python-api")` 只读查询，不要复制或修改文档内容。
- 不把席位密钥写进文件、日志或提交到任何地方。
- 本局进行中的信息（对手、地图、局面）放在当前对话里；对局结束后再总结为长期经验写入 `notes/`。
- 不要运行无限循环或长时间占用 worker 的脚本。
