# Agent Skills

Skills 保存可复用的 Agent 工作流程，例如能力调查、游戏验收或发布检查。产品行为和接口定义放入 [项目文档](../../docs/README.md)。

## 添加条件

在流程有明确输入、可重复步骤和可观察的完成条件时添加 Skill。不要为了填满目录，将尚未验证的流程写成规范，也不要为一次性任务建立 Skill。

每个 Skill 使用独立目录，入口为 `SKILL.md`；入口包含名称、描述、适用条件、前置条件、操作步骤、验证方法和失败处理。名称与描述放在 YAML frontmatter 的 `name` 和 `description` 字段中，便于支持该格式的 Harness 发现。

脚本和模板只有在流程确实需要时才加入。入口链接所用文件，并说明外部依赖与执行影响；不得内置凭据或静默修改用户环境。

## 现有 Skills

| Skill | 用途 |
| --- | --- |
| [ra2yr-action](ra2yr-action/SKILL.md) | 编写或修改主仓内置 Action：可调用接口入口、返回值与错误约定、收录范围 |
| [ra2yr-learning-action](ra2yr-learning-action/SKILL.md) | 在独立学习工作区生成、实现和验证扩展 Action，只写学习仓库 |

## 使用范围

目录中的文件供兼容的 Harness 或 Agent 加载；仅创建文件并不保证任何 Harness 会自动发现它。接入示例落地时，记录实际加载方式与版本限制。

对战 Agent 的工作区不在本仓库：仓库根有面向项目开发的 [AGENTS.md](../../AGENTS.md)，把它注入对局会话会混入无关规范。需要复用时，把 `.agents/skills/` 链接进那个工作区，而不是把工作区设在本仓库。
