# 共享学习仓库

本仓库包含扩展 Action、知识和本地测试；Action 固化为可复用操作，知识保存经对局验证的规则与观察。先阅读 [工作约定](AGENTS.md)，开发扩展时使用 `ra2yr-learning-action` skill；[主项目资料](dev/project/docs/actions/README.md)和脚手架由初始化命令链接，不随本仓库提交。

## 新建扩展

```bash
python3 -B dev/new_action.py --learning-root "$PWD" --name count_own_units --description "统计己方单位数量。"
```

在生成的模块中实现 `invoke(port, arguments)`；游戏逻辑只能调用已提供的 EnginePort 接口，标准库可用于算法。需要组合、等帧或持续运行时，可改成 `async def run(ctx, trigger)`，后台工具加 `background=True`。脚手架会登记入口并默认将新动作设为禁用；完成实现和本地测试后，再把 `actions.json` 中对应 id 的开关设为 `true`。

## 校验与测试

```bash
python3 -B dev/check_actions.py --learning-root "$PWD"
python3 -B dev/check_actions.py --learning-root "$PWD" --tests
```

`actions.json` 的 `modules` 是唯一入口清单；只有清单里的 `.py` 会被加载和注册，helper、实验文件和未登记子目录不会执行。入口按普通 Python 包 `actions.<name>` 导入，可拆文件、分子目录，也可用相对 import 共享 helper。`default` 与 `tools` 控制默认可见性和按 id 的开关；外层部署配置仍可进一步禁用。修改后由主持调用 `reload_actions` 刷新目录与工具列表，不需要重启 MCP；运行中的实例继续使用旧代码。

## 经验回流

对战 agent 在对局中积累判断、失败模式和参数，赛后把结论、证据和适用条件交给主持；主持与它们讨论、核对后，把可复用内容写进 `knowledge/`，把验证过的流程写进 `actions/`。不凭推测落盘。

## Git

初始化只创建独立仓库，不自动提交或配置身份。确认内容后手动暂存明确选定的文件并提交。多人编辑、分支和合并由会话之间人工协调。
