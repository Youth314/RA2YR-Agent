# 共享学习仓库

本仓库包含扩展 Action、知识和本地测试。先阅读 [工作约定](AGENTS.md)，开发扩展时使用 `ra2yr-learning-action` skill；[主项目资料](dev/project/docs/actions/README.md)和脚手架由初始化命令链接，不随本仓库提交。

## 新建扩展

```bash
python3 -B dev/new_action.py --learning-root "$PWD" --name count_own_units --description "统计己方单位数量。"
```

在生成的模块中实现 `invoke(port, arguments)`，只调用已提供的 EnginePort 接口。脚手架生成未实现函数并默认将新动作登记为禁用；完成实现和本地测试后，再将目录配置中的对应开关设为 `true`。

## 校验与测试

```bash
python3 -B dev/check_actions.py --learning-root "$PWD"
python3 -B dev/check_actions.py --learning-root "$PWD" --tests
```

`actions.json` 的 `modules` 显式列出模块相对路径；每个模块导出 `ACTION` 或 `ACTIONS`。`default` 和 `tools` 控制扩展默认可见性，外层部署配置仍可进一步禁用。修改后需明确安排 MCP 重启及客户端重新发现，不会自动热加载。

## Git

初始化只创建独立仓库，不自动提交或配置身份。确认内容后手动暂存明确选定的文件并提交。多人编辑、分支和合并由会话之间人工协调。
