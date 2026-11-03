# 应用目录与写入边界

## 根目录

`RA2YR_AGENT_HOME` 指定应用持久数据根目录，必须为当前进程平台的绝对路径；不接受 `~`、`..` 或符号链接路径组件。解析路径不创建目录，写入功能按需创建子目录。不默认写入用户主目录。

| 子目录 | 职责 |
| --- | --- |
| `config/` | 用户运行配置和 Action 开关 |
| `state/` | 应用持久状态 |
| `logs/` | 运行日志 |
| `cache/` | 可重新生成的缓存 |
| `tmp/` | 受管临时文件 |
| `diagnostics/` | 诊断证据包 |
| `learning/` | 独立 Git 学习仓库，保存扩展 Action、知识和本地测试 |

目录约定不表示上述功能均已启用，也不授予自动清空整个根目录的权限。外部日志和状态写入功能须显式配置 HOME；构建与 interop scratch 在未配置 HOME 时使用仓库 `build/tmp/`，不使用隐式系统临时目录。

## 配置发现与迁移

首次使用可通过[统一部署入口](setup.md#1-初始化应用目录)显式创建上述子目录及配置模板；重复初始化保留已有文件。初始化、环境加载和旧配置导入是独立操作，不会因设置环境变量而自动迁移数据。学习目录的 Git、初始知识和开发链接需额外执行 `python3 scripts/setup.py init-learning`，边界见[学习工作区](../learning/README.md)。学习模块输出仍拒绝符号链接路径；只有显式开发参考链接允许读取主仓目标，不授予写主仓的权限。

游戏配置按显式命令行参数、`RA2YR_GAME_CONFIG`、HOME 下 `config/game-runtime.local.json` 的顺序选择；Action 配置可通过 `RA2YR_ACTIONS_CONFIG` 指定，否则读取 HOME 下 `config/actions.local.json`。未设置 HOME 时保留仓库 `config/` 的兼容读取路径。已设置 HOME 时不会因新位置缺少配置而悄悄回退旧默认文件。

迁移已有配置时，先选择绝对 HOME 路径，再手动复制已确认的配置文件到 `config/`；程序不自动搬移、删除旧文件。原显式配置路径可继续作为只读输入。部署目标、地图和归档路径仍按配置中的绝对路径解释，不相对 HOME 重定位。

## 写入盘点

| 写入来源 | 位置与边界 |
| --- | --- |
| 构建输出 | 默认仓库 `build/game-runtime/`；外部输出必须在 HOME 内 |
| vendor 完整性检查 | HOME 的 `tmp/` 或仓库 `build/tmp/` 下的独立临时目录，用后只清理本次创建的目录 |
| protobuf 补充绑定 | HOME 的 `cache/protobuf/` 或仓库 `build/protocol-cache/`；`RA2YR_PROTOCOL_PATH` 为只读输入 |
| Python Windows interop | 通过子进程环境设置临时目录，保持游戏 working directory 不变 |
| 游戏准备、更新 | 显式配置的游戏副本目录，保留部署所有权与覆盖检查 |
| 游戏自身输出 | 游戏目录内的引擎日志、崩溃报告、SYNC 和 loader 日志，属于就地写入例外 |
| 源码与文档生成 | 仓库内受版本控制目标，不搬进 HOME |

准备更新的同目录 `.updating` 文件保留原子替换语义，不挪到其他文件系统。受管应用写入不允许借符号链接绕过 HOME 或仓库边界；这不是防御恶意并发修改目录的操作系统沙箱。

## Windows 与 WSL

WSL 中的 Python 使用 POSIX HOME 路径，原生 Windows 进程使用 Windows 路径。启动 Windows 工具时，通过 `WSLENV` 的 `/p` 标记传递 HOME、`TMP` 和 `TEMP`，Linux 工具使用 `TMPDIR`。配置解析和环境构造有离线测试；实际 Windows 工具是否在所有内部路径遵循临时目录变量仍需授权后的平台抽查，不能仅凭环境设置断言没有额外写入。
