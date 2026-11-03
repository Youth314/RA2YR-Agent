# 配置链路

一个配置值从声明到游戏生效要经过多层。修改字段，或排查“设置页显示旧范围”“准备拒绝某个值”这类问题时，按本文逐层核对，避免只改一处。

## 分层

| 层 | 位置 | 职责 |
| --- | --- | --- |
| 声明 | `src/ra2yr_agent/spawn_schema.py` | spawn 字段、默认值、范围与槽位词汇的唯一事实源；`scripts/prepare_game.py` 的 `spawn_settings` 读取同一张表 |
| 生成 | `scripts/gen_spawn_fields.py` → `harness-plugins/dsh/dsh-ra2yr-agent/src/spawn-fields.generated.ts` | 把声明渲染成插件使用的 TypeScript；生成物提交进仓库 |
| 插件 | `src/config-validate.ts`、`src/config-surface.ts`、`src/client/index.tsx` | 设置页滑块、保存校验与状态展示都读取生成的字段表 |
| 构建 | `harness-plugins/dsh/dsh-ra2yr-agent/lib/` | `npm run build` 产出；`lib/` 提交，profile 以 `link:` 方式加载 |
| 权威校验与渲染 | `scripts/prepare_game.py`、`scripts/game_display.py` | 校验配置并生成 `spawn.ini`、`ddraw.ini` 与 `RA2MD.INI` 的显示字段 |
| 消费 | 游戏与 spawner | spawner 读取 `spawn.ini`；游戏读取显示配置 |
| 运行时 | `~/.dsh/profiles/<profile>/package.json` | `link:` 指向仓库插件目录，**当前 checkout 的分支决定插件行为** |

## 配置文件

| 文件 | 写入方 | 说明 |
| --- | --- | --- |
| `config/game-runtime.local.json` 或 HOME 下的同名文件 | 设置页或手工编辑 | 本机配置，被 Git 忽略；选择顺序为显式 `--config`、`RA2YR_GAME_CONFIG`、HOME、仓库默认 |
| 各实例目录的 `game-runtime-manifest.json` | `prepare_game.py`（状态值来自设置页的 `--prepare-state`） | 记录产物、来源指纹与工具链；也记录该目录最近一次准备消费的输入指纹与分段摘要，设置页据它判断跳过准备与更新范围；`--update` 依赖它 |

## 修改 spawn 字段的检查清单

1. 改 `src/ra2yr_agent/spawn_schema.py`；默认值与范围只在这里声明。
2. 运行 `python3 scripts/gen_spawn_fields.py`，提交生成文件。
3. 更新 `docs/runtime/build-and-prepare.md` 的字段表。
4. 更新 Python 测试（范围与渲染）和插件测试 `tests/config-save.test.mjs` 的期望值。
5. 在 `harness-plugins/dsh/dsh-ra2yr-agent` 运行 `npm run build`，提交 `lib/`。
6. 重启 DSH Host；仅刷新页面不会重新加载 Node 侧插件。
7. 保存配置后重新准备；已准备的目录用 `--update` 重写 `spawn.ini`。

## 常见症状

| 漏掉的层 | 症状 |
| --- | --- |
| 未重新生成 TypeScript | `tests/test_spawn_fields.py` 失败；设置页仍是旧范围 |
| 未重建 `lib/` | 准备脚本已接受新值，但设置页保存被旧校验拒绝 |
| 未更新插件测试 | 插件 `npm test` 失败 |
| 当前 checkout 不是对应功能分支 | `link:` 加载的插件是旧代码，重启 Host 也一样 |
| 配置文件指向旧构建 | 准备报构建产物与 vendor 源不符；用 `scripts/check_build_current.py` 检查 |
| 准备中途失败后再次更新 | 报 `Modified since preparation`：上次部署已替换部分产物但未写清单。删除报错的文件让 `--update` 重建，或整目录重新准备 |
| 未更新文档 | 字段表与实现不一致 |

## 其他配置

- 显示：`config.display` → `game_display.py` → `ddraw.ini`（窗口化时还接管 `RA2MD.INI` 的 Video 字段；未窗口化时该文件由游戏自己维护）。
- Action 开关：`config/actions.local.json` → `src/ra2yr_agent/mcp/config.py`。
- 路径与日志：`RA2YR_AGENT_HOME` 与各子目录见[应用目录](storage.md)。

## 相关文档

- [构建与准备游戏目录](build-and-prepare.md)
- [插件说明](../plugin/README.md)
- [开发检查](../development.md#检查)
