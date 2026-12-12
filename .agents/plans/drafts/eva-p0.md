# EVA P0 源事件与 Python 接线
> 所属分支：feat/event-runtime-python

## 概述
按 `docs/engine/eva-sources.md` 的 canonical 原则，实现 P0 源事件并在 Python 侧接入事件目录、perception、通知与测试。EVA 不作为事实源；不 hook VoxClass。

## 计划步骤
1. Python 事件目录：P0 事件的字段、canonical EVA perception、未知事件回退。
2. Python 接线：事件解码/通知、既有事件复用、`superweapon_launched` 只接 type 4。
3. C++ P0 源：`unit_delivered`、`match_outcome`、`funds_low`、`building_captured`、`building_infiltrated`、`superweapon_detected`、`building_sold`、`unit_promoted`；UI 生产事件在 Python/UI 层接。
4. 安装器逐点校验签名；构建 DLL。
5. 测试：假事件目录/通知、C++ 合同测试、全量 CI、文档同步。
6. 计划收尾，向用户说明实机未验证项。

## 检查点
- [x] P0 事件目录和 perception 测试通过
- [x] 既有事件保留原语义，EVA 只附加 perception
- [x] 超时空 type 3 不再发布 launch，type 4 发布
- [x] 新 C++ hook 有签名校验，构建通过
- [x] Python/C++ 测试与 CI 通过
- [x] 文档与计划同步

## 预计改动范围
- `src/ra2yr_agent/mcp/events.py`、`engine/ra2yrcpp/events.py`、`actions/default/events.py`
- `vendor/ra2yrcpp/src/hooks_yr.*`、`ra2yrcpp.cpp`、安装器/测试
- `docs/engine/eva-sources.md`、`docs/engine/events.md`
- `tests/`

## 验收
P0 源事件按源触发，EVA 仅作为 perception；type 3 不产生 launch；既有事件语义不变；构建与 CI 通过；实机未验证项明确列出。

## 其他
P1/P2 事件、触发器 EVA、语音 hook 不在本计划。
`building_infiltrated` P0 只记录 effect=unknown；效果分支、真人侧栏点击和实机验证留待后续。
