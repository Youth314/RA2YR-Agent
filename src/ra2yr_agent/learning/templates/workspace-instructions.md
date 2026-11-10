# 共享学习工作区

本目录保存扩展 Action、知识和本地测试，以独立 Git 仓库管理。玩家会话只读查阅；编辑、命令与提交由主持会话统一完成，其他会话需要变更时先向主持说明。Git 操作仅作用于本目录，提交由主持明确安排。

## 目录

- `actions/`：受信任的 Python 扩展，使用主项目 Action 契约与 EnginePort 接口；同步 `invoke` 或异步 `run`，除 `default/` 外任意子目录都会被加载。
- `actions.json`：`default` 与按 `id` 的工具开关；外层部署开关可以进一步禁用。
- `knowledge/`：知识文本，可用文件阅读、搜索工具按需查阅。
- `tests/`：本地离线测试，不连接真实游戏。
- `dev/`：主项目开发资料和脚手架的链接入口，不属于本工作区的编辑目标。

## 开发与验证

开发扩展前使用 `ra2yr-learning-action` skill。脚手架执行 `python3 -B dev/new_action.py --learning-root "$PWD"`，查看 `--help` 补充动作名称、说明和参数。校验执行 `python3 -B dev/check_actions.py --learning-root "$PWD"`，测试执行 `python3 -B dev/check_actions.py --learning-root "$PWD" --tests`。脚本和资料链接需要宿主允许只读访问主项目，写入范围应限制在本工作区。

扩展是 Python 代码，不是安全沙箱；只加载明确认可的代码。Action 快速派发并返回回执，不循环等待游戏目标完成，不跨对局保存对象 ID。并行调用仍受现有 MCP／EnginePort 的安全边界约束。

Action 与知识都来自对战经验：先和对战 agent 讨论、核对证据，再把结论写进 `knowledge/`、把验证过的流程写进 `actions/`，不凭推测落盘。编写 Action 只依据工作目录内资料和 `dev/` 链接，不读取工作目录外的实现或文档。

玩家会话只读查阅；主持会话负责编辑、校验与提交。修改代码或配置后由主持调用 `reload_actions` 刷新工具列表，不需要重启 MCP；运行中的实例继续使用旧代码。加载或测试失败时先修正错误，不将部分工具视为已生效。个人部署配置和席位钥匙不写入本仓库。
