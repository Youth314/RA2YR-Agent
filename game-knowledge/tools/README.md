# 本地规则目录工具

[`rules_catalog.py`](rules_catalog.py) 从指定的 YR 本地 `rulesmd.ini` 读取对象列表和属性，并输出包含 `type_id`、`type_name` 及常用规则字段的 Markdown 目录。它不联网、不修改输入规则文件，也不生成中文名或别名。

先查看参数：

```bash
python3 game-knowledge/tools/rules_catalog.py --help
```

使用时将目标 YR 安装目录内的 `rulesmd.ini` 路径作为位置参数传入；省略 `-o` 时输出到终端，指定 `-o` 时写入该路径。若输出文件已存在会被覆盖，运行前应选择新路径或确认可覆盖。

生成结果仅代表该 YR 输入文件登记的类型与字段，不代表特定地图/模式中的可建造性，也不自动解决投影层英文名规范化、国家限制、隐藏对象、硬编码行为或游戏版本差异。填充 [`buildings.md`](../entities/buildings.md) 的 `type_id` 前，必须确认输入文件与目标 Action 运行规则匹配。
