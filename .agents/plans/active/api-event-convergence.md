# 事件收敛与命令回执
> 所属分支：`feat/event-runtime-python`

## 概述
删除命令层伪事件和旧经济状态事件，低电力/资金不足改接 `HouseClass::AI` 原生条件；按 [命令回执草案](../drafts/command-receipts.md) 落地统一回执、执行期超时与结构化错误，并清理命令体内的隐藏轮询和自动兜底。

## 计划步骤
1. 删除 Python `production_*`、`production_ui`、`unit_delivered` 及旧 `low_power/power_restored/funds_low/production_out_of_funds/production_funds_restored`。
2. 在 `HouseClass::AI` 的本地资金/工厂条件和低电力条件处接入 `insufficient_funds`、`low_power`，EVA 仅保留为 perception。
3. 新增回执模块与传输错误分型，统一 `submitted/executed/changed/reason/dropped/details`；移除公有 `outcome`。
4. 删除命令体内轮询、自动重试、自动清理和页签猜测；超时覆盖完整 RPC 执行期，错误返回结构化信息。
5. 更新 `game_python_spec`/文档/schema 和测试，清理删除事件的 Action、catalog、测试与引用。
6. 运行全量测试、C++ 构建和 CI，派 subagent 复审并修复问题。

## 检查点
- [x] 事件删除与原生经济源完成
- [x] 回执、超时、结构化错误完成
- [x] 隐藏轮询/自动兜底清理完成
- [x] 文档、测试、构建与 CI 通过
- [ ] subagent 复审并修复

## 预计改动范围
`vendor/ra2yrcpp/src/hooks_yr.*`、`vendor/ra2yrcpp/src/ra2yrcpp.cpp`、`src/ra2yr_agent/mcp/*`、`src/ra2yr_agent/actions/default/events.py`、`src/ra2yr_agent/engine/*`、`src/ra2yr_agent/game_api/*`、`tests/*`、`docs/*`、`vendor/ra2yrcpp/SOURCES.json`。

## 验收
全量 Python 测试、C++ 构建、`scripts/check-ci.sh` 通过；subagent 审查无未处理 P0/P1；事件源与文档一致，命令回执符合草案。

## 其他
goal `goal-cbdaae86-2300-4cd2-aba9-c9a54c568b84` 当前为 paused，模型无法 resume，需要用户恢复。
