# 对战工作区

每个对战 Agent 可以有一个由人类创建的长期工作区。它不属于某一局：席位、对手、地图、密钥和当前局面只存在于对话或运行时状态中，不写进工作区，因此目录可以直接复制、打包或迁移。

## 初始化

在仓库 checkout 中执行；`--root` 使用绝对路径，工作区会创建为 `<root>/<name>`：

```bash
python3 scripts/setup.py workspace init \
  --root "/mnt/d/RA2YR/agents" --name player-a --json
```

原生 Windows 使用 `python scripts\setup.py workspace init --root 'D:\RA2YR\agents' --name player-a --json`。脚本只接受空目录（或已初始化的目录），创建 `AGENTS.md`、`notes/`、`helpers/`、`on_connect_seat.py` 和 `.ra2yr-workspace.json`。`--update` 只刷新标记中的模板版本，不覆盖 Agent 自己改过的 `AGENTS.md` 和 `on_connect_seat.py`。

也可以直接使用[工作区初始化脚本](../../scripts/new_workspace.py)；`setup.py workspace init` 是统一的部署入口，行为相同。

## 推荐位置

把工作区放在统一部署根目录的 `agents/` 下，与 `data/`、`artifacts/`、`instances/`、`inputs/` 同级：

```text
D:\RA2YR\
  data\
  artifacts\
  instances\
  inputs\
  agents\
    player-a\
    player-b\
```

工作区不要放进仓库、游戏安装目录或 `instances` 的游戏副本；它是 DSH 会话的独立工作目录。

## 结构与用途

- `AGENTS.md`：长期有效的背景、工作方式与规则；初始化时从包内模板生成。
- `notes/`：跨对局有效的复盘、对手分析与打法。
- `helpers/`：`game_python` 的 worker 会把它加入 `sys.path`，脚本可以 `from your_module import ...`。
- `on_connect_seat.py`：每次 `connect_seat` 成功后由服务端自动执行一次的入口文件（同步 run，10 秒超时；模板只保留说明）。只用于依赖已绑定席位或对局状态的轻量、幂等初始化；事件订阅与回调应在 `connect_seat` 前用工作区脚本注册并执行。服务端按会话工作区查找该文件，结果在 `connect_seat` 响应的 `on_connect_seat` 字段。
- `.ra2yr-workspace.json`：初始化标记与模板版本，不包含路径或对局信息。

## 与 DSH、game_python 的关系

创建玩家会话时，把该会话的工作目录设为对应工作区，例如 `D:\RA2YR\agents\player-a`。`AGENTS.md` 由 `agent-instructions` 读取；`game_python` 通过请求元数据中的会话工作目录使用同一目录，因此 `file` 路径和 `helpers/` 都相对它解析。API 文档通过 `game.docs.read("game-python-api")` 只读查询，不需要也不应该复制到工作区。

如果没有给 `game_python` 提供会话工作目录，它会退回到应用 HOME 下的 `state/game_python/seats/seat-N`；那是内部临时目录，不是这里的长期工作区。

工作区内的文件由 Agent 自己维护；仓库、游戏安装目录、应用 HOME 和 `instances/` 游戏副本不在可写范围内。席位密钥只通过对话交接，不写入文件。
