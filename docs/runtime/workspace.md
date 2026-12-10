# 对战工作区

每个对战 Agent 可以有一个由人类创建的长期工作区。它不属于某一局：席位、对手、地图、密钥和当前局面只存在于对话或运行时状态中，不写进工作区，因此目录可以直接复制、打包或迁移。

## 初始化

```bash
python3 scripts/new_workspace.py ~/ra2yr-agents/player-a
```

脚本只接受空目录（或已初始化的目录），创建 `AGENTS.md`、`notes/`、`helpers/` 和 `.ra2yr-workspace.json`。`--update` 只刷新标记中的模板版本，不覆盖 Agent 自己改过的 `AGENTS.md`。

## 结构与用途

- `AGENTS.md`：长期有效的背景、工作方式与规则；初始化时从包内模板生成。
- `notes/`：跨对局有效的复盘、对手分析与打法。
- `helpers/`：`game_python` 的 worker 会把它加入 `sys.path`，脚本可以 `from your_module import ...`。
- `.ra2yr-workspace.json`：初始化标记与模板版本，不包含路径或对局信息。

## 与 DSH、game_python 的关系

把工作区作为 DSH 会话的工作目录后，`AGENTS.md` 由 `agent-instructions` 读取；`game_python` 通过请求元数据中的会话工作目录使用同一目录，因此 `file` 路径和 `helpers/` 都相对它解析。API 文档通过 `game.docs.read("game-python-api")` 只读查询，不需要也不应该复制到工作区。

工作区内的文件由 Agent 自己维护；仓库、游戏安装目录和其他会话的工作区不在可写范围内。席位密钥只通过对话交接，不写入文件。
