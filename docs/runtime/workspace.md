# 对战工作区

每个对战 Agent 可以有一个由人类创建的长期工作区。初始内容不属于某一局；席位、对手、密钥和当前局面只存在于对话或运行时状态中。`game.map.render` 会按需在 `inputs/maps/` 和 `visual/maps/` 生成当前对局的地图副本与图片，复制、打包或分享工作区前应把这些文件按对局数据检查或清理。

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

## 地图渲染文件

`game.map.render` 会在工作区按需创建两个目录，它们不属于初始化模板：

- `inputs/maps/<sha256>.map`：准备目录 `spawnmap.ini` 的内容寻址副本，路径中的哈希是地图文件的 SHA-256。已有同名文件内容不一致时渲染拒绝覆盖。
- `visual/maps/<match_id>/<name>.png`：地图图片；每个 match 最多 32 张，同名覆盖，不自动清理旧文件。输出目录名和文件名均由 API 校验，不接受任意路径。

这些文件可能含当前对局的地图和局面信息，不应提交到仓库；不再需要时由使用者按所属对局清理。API 与限制见[地图图像渲染](../engine/ui/map-render.md)。

## 事件时间线

`connect_seat` 成功后，MCP 服务会在工作区按需创建 `events/`，并为该席位绑定周期写入 `events/<capture_id>.jsonl`。文件由服务端维护，供模型按需读取和本地调试；重绑、席位接管、对局清理或服务关闭时结束当前 capture，不自动清理旧文件。记录格式、完整性标记、容量上限与读取方式见[事件时间线](../mcp/event-timeline.md)。

时间线可能包含当前对局的地图和局面信息，不应提交到仓库；复制或分享工作区前应按对局数据检查或清理。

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
