# 开发说明

仓库提供游戏侧构建、准备脚本及离线测试；地图渲染使用 Pillow，运行条件见[游戏侧运行环境](runtime/README.md)。GitHub Actions 工作流运行计划收尾、vendor 完整性、文档链接、离线测试和 PR 差异空白检查，详情见[贡献指南](../CONTRIBUTING.md#合并条件)。

## 工作入口

- [贡献指南](../CONTRIBUTING.md)：分支、提交、PR 与合并流程。
- [根 Agent 指引](../AGENTS.md)：Agent 工作规则、计划入口与操作授权。
- [文档指引](AGENTS.md)：文档编写与验证要求。

## 第三方源码

构建使用仓库内的 vendor 快照，不要求递归初始化 submodule。来源、许可边界与构建联网条件见[游戏侧运行环境组成与来源](runtime/build-and-prepare.md#组成与来源)及[构建说明](runtime/build-and-prepare.md#构建)。

## 检查

- CI 检查：从仓库根目录执行 `CI_DIFF_BASE=main ./scripts/check-ci.sh`，要求目标分支已存在于本地。
- 本地未提交和已暂存差异：分别执行 `git diff --check` 与 `git diff --cached --check`。
- 文档链接与锚点：执行 `python3 scripts/check_docs.py`。
- 默认构建新鲜度：执行 `python3 scripts/check_build_current.py`；没有 `build/game-runtime` 时跳过，产物与当前 vendor 源码不一致时提示重建。
- 部署预检与验收：`python3 scripts/setup.py doctor --stage build --json`、`python3 scripts/setup.py doctor --stage prepare --json` 与 `python3 scripts/setup.py verify --json`。
- release 包：`python3 scripts/release.py package` 生成 zip，`python3 scripts/release.py verify --archive <zip>` 校验；安装后用 `doctor --stage artifacts --json` 验收。

离线脚本测试使用 Python 3.11 及以上版本，不启动游戏。运行前需在测试所用 Python 环境安装 `pyproject.toml` 声明的依赖 `Pillow>=11`（例如在虚拟环境或允许包安装的环境中执行 `python3 -m pip install -e .`），再从仓库根目录执行 `python3 -m unittest discover -s tests -v`。生命周期与命令队列回归测试在检测到 `c++` 编译器时编译并运行标准 C++17 测试（含退出/入队并发）；缺少编译器时明确跳过该项，其余测试仍运行。

端到端测试启动真实对局与游戏进程，见[端到端测试](mcp/e2e-testing.md)；`python3 scripts/e2e_match.py --dry-run` 只验证 MCP 握手与工具清单，不启动游戏。

## 验收环境清理与归档

验收或实验结束后先归档证据，再清理临时产物。提交和 PR 不包含本地配置、构建产物或临时状态。

- 保留：`build/game-runtime/`（唯一的规范构建）、`build/downloads/`、`build/protocol-cache/`。
- 删除：`--build-dir` 创建的临时构建、测试实例目录、测试 HOME、测试配置、一次性日志。
- 归档：本机 `local/` 不入库；`local/resources/` 存仍被配置引用的输入，`local/evidence/` 按日期保存压缩证据、README 与 `SHA256SUMS`，`local/README.md` 维护索引。
- 清理前确认没有游戏进程或端口占用；证据校验通过后再删原件。
