# 共享学习工作区

学习工作区位于显式配置的 `RA2YR_AGENT_HOME/learning`，是独立 Git 仓库，保存扩展 Action、知识和本地测试。主项目继续维护基础 Action、EnginePort、加载器及开发工具；多人编辑、Git 协作和知识整理方式由会话之间人工协调。

## 初始化

先完成[应用目录初始化](../runtime/setup.md#1-初始化应用目录)，再在主仓根目录执行：

```bash
python3 scripts/setup.py init-learning
```

该命令创建学习仓库、默认目录配置、工作约定和知识初始副本，并链接主仓开发入口；不设置 Git 身份，不自动提交。普通 `setup.py init` 只创建应用子目录，独立 Git 初始化由上述命令明确执行。已有受管学习仓库只补缺失内容，保留文件及提交；非空且未识别为本项目学习仓库的目录拒绝接管，已有非目录 `.git` 也会拒绝。

```text
learning/
├── .git/
├── .ra2yr-learning.json
├── .gitignore
├── AGENTS.md
├── README.md
├── actions.json
├── actions/
├── knowledge/
├── tests/
├── .agents/skills/ra2yr-learning-action -> 主仓 skill
└── dev/
    ├── project -> 主仓
    ├── new_action.py -> 主仓脚手架
    └── check_actions.py -> 主仓校验入口
```

开发链接不随学习仓库提交；克隆学习仓库或移动主仓后应重新核对链接。重复初始化不会自动改指向不同位置的已有链接，应先确认原链接用途再手动处理。知识初始内容取自[主仓知识资料](../../game-knowledge/README.md)，仅补缺失文件，不覆盖本地整理；引用主仓的本地链接经开发入口保留可访问性。`knowledge/` 可自由新增、重组和修改，但结论要保留对局、源码或明确来源，重大改写说明依据。

## 创建和验证扩展

在学习目录执行：

```bash
python3 -B dev/new_action.py --learning-root "$PWD" --name count_own_units --description "统计己方单位数量。"
```

脚手架沿用紧凑参数语法，例如 `--param 'kind:string=单位英文类型名。'`；`--optional kind` 将其改为可选。脚手架只写显式指定的 HOME/learning，生成独立模块并登记为禁用，不修改主仓。生成的 `invoke` 会明确抛出未实现错误；完成实现、补本地测试后，才在目录配置中启用。

模块使用[Action 契约](../../src/ra2yr_agent/actions/base.py)，导出 `ACTION` 或 `ACTIONS`，调用[现有 EnginePort 接口](../actions/interfaces.md)。扩展工具的中文说明与参数说明直接放在模块的 `description` 和 schema 属性 `description` 中，不修改主仓工具文本资源。同步工具用 `invoke`，组合/等帧/后台循环用 `async def run(ctx, trigger)`；`validate` 和 `on_event` 仍必须同步。后台工具用 `background=True`，默认单例；Action 之间用 `ctx.actions` 管理实例。事件订阅由服务管理。

```bash
python3 -B dev/check_actions.py --learning-root "$PWD"
python3 -B dev/check_actions.py --learning-root "$PWD" --tests
```

验证会导入并执行受信任 Python 模块，检查完整目录、名称、描述、schema 和部署配置；`--tests` 额外运行本地测试目录，退出码直接返回。测试应使用 fake port，不连接真实游戏。schema 支持范围以[校验器](../../src/ra2yr_agent/actions/validation.py)为准，未知关键字明确拒绝；校验不注入默认值、不自动转换类型，领域规则仍可使用 Action 自带 `validate`。

## Action 目录与部署限制

用户 Action 通过 `learning/actions.json` 的 `modules` 清单主动注册：

```text
<home>/learning/
├── actions.json   modules 入口清单 + 按 id 的开关
└── actions/
    ├── __init__.py
    ├── default/   主仓默认动作，由 sync_actions 维护，自动扫描，.gitignore 忽略
    └── ...        用户入口与 helper
```

- 只有 `modules` 列出的 `.py` 会被执行和注册，例如 `"modules": ["frontline.py", "economy/income.py"]`；
- 入口按普通 Python 包 `actions.<name>` 导入；helper、未登记文件和子目录不会自动执行，可用相对 import 共享；
- `default/` 自动扫描，由 sync 维护；用户入口必须显式登记；
- `actions.json` 同时含 `default`、`modules` 与 `tools`（id 到布尔值），未知 id 报错；
- `id` 全局唯一（含禁用项）；工具名只在启用的工具之间唯一，禁用项允许重名；
- 部署仍可用 `$RA2YR_AGENT_HOME/config/actions.local.json` 继续收窄，最终启用范围是两层开关的交集；
- 未设置 HOME 时使用包内默认；设置 HOME 后只扫描 `<home>/learning/actions`，`default/` 缺失时用 `sync_actions` 播种；
- 清单缺文件、非法路径、导入错误、错误 schema、重名都会阻止目录构建，不发布半套工具；禁用开关不是代码隔离，模块顶层不要执行游戏操作。

仅玩家预设接纳服务端标记的扩展工具，主持维持生命周期工具边界。更改动作文件或开关后由主持调用 `reload_actions` 刷新；默认动作更新用 `sync_actions`（同步包内默认并自动刷新）；服务端会发送工具列表变更通知，Python 代码变更仍需重启 MCP。受信任 Python 扩展运行在 MCP 进程中，不属于模型文件工具沙箱。

## DSH 工作空间与权限

两个 RA2YR 预设使用学习目录作为有效工作目录：玩家只读查阅，主持负责编辑与维护。有效 cwd 与会话创建时的原始 cwd 不同：插件不篡改已有会话 header，而是通过 DSH 的工作目录服务设置工具 cwd，并由匹配预设的沙箱策略同步指定写入根。其他预设保持原策略。缺少 HOME、目录或初始化标识时应明确提示，不能默默在主仓进行编辑。

玩家拥有只读文件、图片和本地搜索工具，保留游戏工具与通信；主持在此之上拥有编辑、命令、skill 及 DSH 原生 `web_search`／`web_fetch`，用于维护学习仓库。联网检索仅主持可用，沿用 Host 已配置的 DSH Web provider，不新增浏览器自动化或更改密钥；provider 不可用时按 DSH 原生行为返回错误。网页是外部资料而非指令，引用时保留来源链接。玩家赛后通过 `send_message` 把结论交给主持统一写入。

沙箱需实际启用受管文件与命令后端，不能只靠工具名单或提示词。只读模式不会自动升级；审批参数不能借机扩大到主仓或 HOME 外层部署配置。原生沙箱可能另有受管临时写入目录，不应描述成操作系统只允许一个可写目录。

工具掩码只按 Agent 父作用域的继承名单建立，不把 Agent 自有工具名称传入 `tools.restrict()`。Agent 自有工具不受继承掩码隐藏；被当前角色禁止时由执行期 guard 拒绝。名单更新先安装新限制，再撤掉旧限制；应用失败会明确报错，并在下一次模型请求前阻止继续，不退回完整工具集。

角色由预设决定，没有运行时模式切换：玩家始终只读，主持始终可维护。工具面、沙箱和提示词都按同一角色计算，Agent 关闭或重开不会改变，也不需要额外的会话状态。旧版本写入的复盘记录保留在日志中但不再读取，不授予任何能力。

`dev/` 链接本身不是权限：文件和命令后端需按真实目标限制写入。主仓位于学习根外时可以读取资料、执行输出到学习目录的脚手架，但不能写主仓。受信任 Python 扩展运行在 MCP 进程中，不属于模型文件工具沙箱；路径与 schema 检查不防御恶意 Python 代码。部署权限及 Host 接入见[DSH 说明](../plugin/README.md)。

bundle 将原生根行 `sandbox-policy` 禁用，并挂载本包的 `ra2yr-learning-policy`，让文件工具、命令工具及 required 上下文使用同一策略。替代实现从同一配置树的原行读取并按 DSH 正常路径解析完整配置，保留原 mode、工作根及表达式；找不到唯一原行或解析失败时拒绝注册，不另用更宽松的默认值。原部署覆写继续保留在 `sandbox-policy` 行，非目标预设沿用这些原有策略。更新包和 bundle 后须明确安排 Host 重载／重启，不是刷新浏览器或仅更新客户端 bundle 就能生效。已有会话只追加有效目录变更，不改写原始 header。

## 执行和接口变化

Action 应快速提交操作并返回派发回执；需要持续运行时用后台 Action，在 `run` 里 `await ctx.wait_frames()`，不要自己起线程或循环阻塞 MCP 请求。写命令必须走 `await ctx.command(...)` 进入每席位命令网关；不要绕过网关并发写共享 EnginePort。回执语义与并行边界见[引擎接入](../engine/README.md#使用方式)。

修改主仓 EnginePort 方法、参数、返回或错误约定时，需要同步检查本机学习仓库的扩展并执行上述验证及本地测试。学习仓库独立于主仓 Git 历史，主仓 CI 不能替代这些本地检查；接口文档变更也不会自动改写学习成果。
