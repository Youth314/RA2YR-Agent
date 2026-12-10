# Release 验收与公开发布

> 所属分支：后续 release 分支

## 概述

已完成免构建 release、原生 Windows 适配与统一部署布局的代码合并。本计划跟踪尚未执行的 tag 构建、真实游戏准备、Windows 实机与公开发布验收。

## 计划步骤

1. 推送 `v*` tag 或手动触发 release workflow，核对 zip、`release-manifest.json`、`SHA256SUMS`、来源证明和 draft release。
2. 在 Windows 实机按[免构建部署](../../../docs/runtime/release.md)完成 `artifacts install`、`doctor --stage artifacts`、`doctor --stage prepare`、`prepare` 与 `verify --game`。
3. 按实际结果修正 release、输入契约、工作区与兼容性文档，补充缺失测试。
4. 公开发布前复核 YRpp 状态、release notes 和第三方通知，由维护者决定发布范围。

## 检查点

- [ ] tag 构建产出可复核的 zip、清单和来源证明
- [ ] Windows 实机完成 release 安装与 `verify --json`
- [ ] 真实游戏完成 `prepare` 和 `verify --game`
- [ ] 文档、兼容性矩阵与第三方通知同步
- [ ] release 发布范围与 YRpp 说明经维护者确认

## 预计改动范围

- 发布：`scripts/release.py`、`.github/workflows/release.yml`
- 运行时：`scripts/prepare_game.py`、`src/ra2yr_agent/runtime/`
- 文档：`docs/runtime/release.md`、`inputs.md`、`compatibility.md`
- 测试：release、prepare、Windows 平台相关测试

## 验收

- `CI_DIFF_BASE=main ./scripts/check-ci.sh` 通过。
- release workflow 的 tag 运行成功，产物哈希与来源证明可复核。
- Windows 实机完成部署并归档结果；`verify --game` 或只读观测通过。
- 公开 release 的说明、许可状态与第三方通知一致。

## 其他

- YRpp 授权仍未确认；公开仓库和二进制发布都需在说明中标注，并由维护者承担发布决定。
- 游戏本体、地图、spawner 与 Python 仍由使用者提供。
