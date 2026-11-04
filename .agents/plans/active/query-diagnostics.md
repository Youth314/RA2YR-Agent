# 查询诊断与错误信息修复
> 所属分支：`fix/query-diagnostics`

## 概述
处理本地备忘中第一批可独立验证的小问题：错误信息回显实际输入、批量指令计数、跨类 id 提示、非主持席位文案，以及读工具帧号与时效口径。

## 计划步骤
1. owner 方案 A：`validation.py` 的 `_check_type`、`oneOf`、`anyOf` 失配错误附 `got <JSON 类型> <值>`（过长值截断）；`prompts/tools/observe.json` 的 `owner` 说明注明整数写成数字；补 `"0"`、整数、`"self"`、`null` 测试。
2. B3：`_order_units` 在 `group` 展开后计算 `requested`；补 `group` 与 `unit_ids` 两条路径测试。
3. B4：`object_pool._query` 遇到 id 存在但 kind 不符时报错，提示改用 `query_units`/`query_buildings`；补两个方向测试。
4. C1：`server._seat_port`/`_legacy_manager` 按调用方身份改写提示：未注册时请主持注册；席位已结束时提示等待主持或用户重开，并引导 `list_matches`；补 host/非 host 测试。
5. C2：`list_buildable`、`place_query` 返回值补 `frame`；在 `docs/engine/events.md` 与相关提示词写明“每次调用是独立快照，跨调用不保证同帧，非紧急事件帧可能落后”。

## 检查点
- [ ] owner 错误含实际值与类型，合法取值通过
- [ ] group 路径 `requested` 正确
- [ ] 跨类 id 报错并指出正确工具
- [ ] 非主持与结束席位文案可用
- [ ] 读工具 `frame` 齐全，文档口径同步

## 预计改动范围
| 位置 | 内容 |
| --- | --- |
| `actions/validation.py`、`prompts/tools/observe.json` | owner 回显与说明 |
| `engine_port/api.py`、`engine/object_pool.py` | requested、跨类 id、frame |
| `mcp/server.py` | 身份相关文案 |
| `docs/engine/events.md`、`tests/` | 帧语义说明与回归测试 |

## 验收
1. `owner: "0"` 报错含 `got string "0"`；整数、`"self"`、`null` 正常。
2. `order_units` 走 `group` 时 `requested` 等于展开后的数量。
3. 用建筑 id 查 `query_units` 报错并提示 `query_buildings`，反向同理。
4. 非主持席位看不到“先调用 get_current_match”这类 host-only 引导；结束席位提示 `list_matches` 与等待重开。
5. `list_buildable`、`place_query` 返回含 `frame`；文档写明跨调用帧语义。
6. 离线测试与 `CI_DIFF_BASE=main ./scripts/check-ci.sh` 通过。

## 其他
- B2（HOME `frontline.py` 的 `max_attempts`）与 C3（事件对象 id）不在本批；attack 语义待实机确认。
