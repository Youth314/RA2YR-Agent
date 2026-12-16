"""on_connect_seat.py — 每次 connect_seat 成功后自动执行一次。

服务端在会话的 game_python worker 里以同步 run 执行本文件（10 秒超时）。
只用于依赖已绑定席位或对局状态的轻量、幂等初始化。事件订阅与回调注册应在
connect_seat 前完成：把注册语句保存在工作区脚本中，准备阶段用
game_python(file=...) 执行。注册跨 connect_seat 保留，但只在当前 MCP 进程内
保存，MCP 重启或新会话后需要重新执行注册脚本。

事件名与字段见 game.docs.read("game-python-api") 的“事件与时钟”。
"""
