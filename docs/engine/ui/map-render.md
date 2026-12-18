# 地图图像渲染

`game.map.render` 把当前席位的实时地图或准备地图输出为工作区 PNG。模型只需调用一次 API，再用 `read_image` 查看返回的相对路径；不需要逐格循环绘图，也不接触引擎端口、地址或图片编码细节。

服务端从同一份准备地图或同一帧 `EnginePort` 快照构造 `MapScene`，由样式/规则转为少量 `PaintItem` 矩形，再交给通用 Pillow 画布输出。渲染器只认识格子、颜色、层号和视口，不读取地形、玩家或单位语义。静态模式现在会解析普通 `.map`/`.yrm` 的 INI 外壳、`IsoMapPack5` 瓦片、Overlay、预置建筑/单位/步兵/飞行器、地形对象和起点。

## 调用

```python
import json

# 当前对局中的地形、黑幕和可见对象；不需要逐格调用 observe.map_cells。
result = game.map.render(mode="live", cell_size=4, name="overview")
print(json.dumps(result))

# 绑定席位后、进入 in_game 前，读取准备地图的内嵌预览。
preview = game.map.render(mode="static")
print(json.dumps(preview))

# 用准备地图的预置建筑和起点生成独立的格网图。
overlay = game.map.render(
    mode="static", layers=["markers", "buildings"], cell_size=4)
print(json.dumps(overlay))

# 按字段筛选 cell/对象并自行指定颜色和图层；不指定 layers 时是规则专用图。
filtered = game.map.render(
    mode="static", layers=[],
    rules=[
        {"source": "cells",
         "where": {"overlay_type_index": {"gte": 0}},
         "color": "#ffcc00", "layer": 1, "name": "overlay"},
        {"source": "buildings",
         "where": {"owner": "Neutral", "health": {"lt": 256}},
         "color": "#00ff00", "layer": 2, "name": "neutral-damaged"},
    ],
)
print(json.dumps(filtered))
```

`mode` 默认是 `live`，要求当前对局已进入 `in_game`。`mode="static"` 只要求已绑定席位；它使用准备目录的 `spawnmap.ini`，不要求游戏进程正在运行或进入对局。

- `static` 且未指定 `layers`、未指定 `rules`：提取内嵌预览。
- `static` 且显式 `layers=["preview"]`：提取内嵌预览，不能再叠加规则。
- `static` 且使用规则但未指定 `layers`：使用文本格网模式，只绘制规则。
- `static` 且指定 `buildings`、`units`、`markers` 等文本图层：绘制这些图层，并可叠加 `rules`。
- `static` 预览不接受 `bounds`、`cell_size`、`colors`、`items`、`background` 或 `rules`。

返回的 `path` 是工作区相对路径，例如 `visual/maps/match-.../overview.png`。

## 参数

| 参数 | 含义 |
| --- | --- |
| `mode` | `live` 或 `static`，默认 `live` |
| `layers` | 图层名列表；`live` 省略时使用 `terrain`、`shroud`、`buildings`、`units`。`static` 文本模式只允许 `buildings`、`units`、`markers`；`static` 省略且无规则时为预览 |
| `rules` | 字段筛选/自定义绘制规则列表，见下文；预览不接受。`live` 中叠加在所选或默认图层上；静态中必须使用文本格网模式 |
| `bounds` | 格网图的区域 `{x, y, width, height}` 或 `[x, y, width, height]`，单位为地图格；省略时取整张格网。区域必须完全落在地图内 |
| `cell_size` | 每格像素数，默认 4，范围 1–16；预览不使用该参数 |
| `colors` | 默认语义样式的颜色覆盖；键见下文。预览不接受；规则的 `color` 独立于它 |
| `items` | 自定义 `PaintItem` 列表；预览不接受 |
| `name` | 输出文件名（不含 `.png`），1–64 个 ASCII 字母、数字、`.`、`_`、`-`；不能含路径分隔符。省略时 `live` 为 `live`，`static` 预览为 `preview`，静态文本为 `static` |
| `background` | 格网图背景色，支持 `#RRGGBB`、`#RRGGBBAA` 或三/四通道整数序列；默认黑色。预览不接受 |

`layers=[]` 且没有 `items`/`rules` 会被拒绝。静态文本模式要求至少有一个图层、规则或绘制项。`live` 中 `rules` 是叠加项，若要只保留规则，传 `layers=[]`。

## 默认图层与颜色

默认 `live` 图层按固定优先级绘制：地形 0、黑幕 1、建筑 2、单位 3、标记 4。渲染器按 `layer` 升序绘制，同一层保持输入顺序。地形层跳过 `shrouded` 格；黑幕层只绘制黑幕格；对象层只绘制场景中 `visible=true` 的对象。建筑使用当前可见占地格，单位使用当前可见位置格。静态文本图层使用同一套颜色/层号：预置建筑按 `building.other` 绘制，预置单位按 `unit.other` 绘制，起点按 `marker` 绘制。

`colors` 的键为：

- 地形：`clear`、`road`、`water`、`rock`、`wall`、`tiberium`、`beach`、`rough`、`ice`、`railroad`、`tunnel`、`weeds`、`unknown`；
- 黑幕：`shrouded`；
- 对象：`unit.self`、`unit.other`、`building.self`、`building.other`；
- 标记：`marker`。

颜色值是 `#RRGGBB`、`#RRGGBBAA` 或 3/4 个 0–255 整数。返回的 `legend` 只列出实际使用的键，值为 `{"color": "#rrggbb" 或 "#rrggbbaa", "layer": 整数}`。没有提供覆盖时使用内置高对比度配色。

自定义 `items` 的每一项是 `{"x": 格 x, "y": 格 y, "color": 颜色}`，可选 `width`、`height`（默认 1）和 `layer`（默认 10）。坐标是地图格左上角；自定义项与图层项一起按 `layer` 排序，通常位于默认图层之上。一次最多 1024 项。

## 字段规则

`rules` 是规则列表，最多 64 条。每条规则：

```json
{
  "source": "cells",
  "where": {"height": {"gte": 2}, "visible": true},
  "color": "#ff0000",
  "layer": 7,
  "name": "high-ground",
  "footprint": "visible"
}
```

- `source` 可为 `cells`、`markers`、`objects`、`buildings`、`units`、`terrain`、`infantry`、`aircraft`（单数形式也接受）。`objects` 包含场景中的全部对象；`buildings`/`units`/`terrain` 按对象类别过滤；`infantry`/`aircraft` 按静态地图 section 过滤。
- `where` 省略或为空时匹配全部来源。字段路径用 `.` 分隔，例如 `health.current`、`overlay_type.name`。字段值支持嵌套对象和列表，列表索引写成分段数字。
- `where` 的每个字段值可以是直接相等值，也可以是运算符映射：

  - `eq`、`ne`、`lt`、`lte`、`gt`、`gte`；
  - `in`、`not_in`（操作数为列表）；
  - `contains`（字符串子串或容器成员）、`startswith`、`endswith`；
  - `exists`（布尔；字段存在即为 true，字段值为 null 仍算存在）。

  同一 `where` 的多个字段是 AND。用 `$all`、`$any`、`$not` 组合条件，例如
  `{"$any": [{"health": {"lt": 100}}, {"is_mine": false}]}`。字段缺失时，除 `exists: false` 外全部不匹配。
- `color` 必填；颜色写法与 `colors` 相同。
- `layer` 可选，默认 10，可为任意整数。规则与默认样式、`items` 一起按 `layer` 升序绘制。
- `name` 可选，是写入返回 `legend` 的键；省略时为 `rule-<序号>`。规则名重复或与默认 `legend` 键冲突时返回参数错误。
- `footprint` 只对对象来源有效：`visible`（默认，只画当前可见占地格）、`center`（只画对象中心格）、`all`（画完整 footprint）。`all` 可能包含当前黑幕下的 footprint 格，但隐藏对象本身仍不会进入场景。
- 规则只匹配已经进入场景的数据；`live` 始终只取当前可见对象，静态对象来自地图文件。规则不会让服务端重新查询引擎或读取黑幕下的隐藏对象。

### 字段来源

`live` 的 cell 字段来自 `observe.map_cells` 的字段名和白名单，但渲染器会按当前规则实际引用的字段自动投影；`x`、`y`、`shrouded`、`visible` 始终可用。`land_type` 保持观测接口的数值枚举，`overlay_type` 是带 `id`/`name` 的对象，`overlay_type_index` 是原始索引。可用的 cell 字段包括 `land_type`、`height`、`level`、`passability`、`overlay_data`、`overlay_type`、`overlay_type_index`、`tiberium_value`、`tiberium_multiplier`、`radiation_level`、`wall_owner_index`、`shrouded`、`visible`、`shroud_state`。

`live` 对象字段来自当前可见对象的公开观测字段，动作和坐标字段都保留，例如 `health.current`、`position.cell_x`、`is_mine`、`owner_house_id`。规则也会补充 `kind`、`id`、`type_name`、`x`、`y` 和 `center_x`/`center_y`。

静态 cell 字段来自地图文件：`tile_index`（原始 32 位）、`tile_index_low`/`tile_index_high`、`tile_sub_index`、`level`、`ice_growth`、`overlay_type_index`、`overlay_data`。静态对象包含 `section`、`owner`、`type_name`、`health` 以及各 section 的已知字段（例如建筑 `facing`、`powered_on`、`upgrades`，单位 `mission`、`veterancy`、`group`），原始逗号字段保存在 `raw_fields`。静态对象 `id` 是地图记录键（数字键时），不是游戏内的运行时对象 ID。

静态模式不把瓦片索引转换成地形语义颜色；静态格网图需要规则筛选，或使用已验证的语义图层（建筑、单位、起点）和预览。`live` 的默认地形颜色仍由当前引擎观测的 `land_type` 决定。

## 输出与限制

- 每次输出写到 `<工作区>/visual/maps/<match_id>/<name>.png`；同名文件原子覆盖。每个 match 最多保留 32 张 PNG，达到上限后新文件名被拒绝，不会自动删除旧图片。
- 每张图片每边最多 2048 像素，总计最多 4,194,304 像素；PNG 最多 16 MiB。`live` 一次取景最多 1,048,576 格；更大范围需要传 `bounds`。
- 返回元数据包含 `schema`、`mode`、`layers`、`path`、像素 `width`/`height`、`map_sha256`、`map: {sha256, path}`。`layers` 仍只报告默认语义图层名；规则的颜色和层号在 `legend` 中。`live` 额外包含 `bounds`、`cell_size`、`frame` 和 `legend`；`static` 预览额外包含 `source: "preview"`；`static` 文本额外包含 `source: "text"`、`bounds`、`cell_size` 和 `legend`。
- 准备地图会按内容哈希复制到 `<工作区>/inputs/maps/<sha256>.map`，结果中的 `map.path` 是该文件的工作区相对路径。若该路径已有内容不同或为符号链接，操作失败而不覆盖。
- 服务端读取准备目录的 `spawnmap.ini` 时会与 `instance.json` 中的地图哈希核对；不一致时返回不可用错误，需要重新准备。

`live` 的一次取景来自服务端同一帧快照：地图格、可见单位、可见建筑及其帧号一起取出，隐藏对象不会进入 `MapScene`。`frame` 只表示该次渲染的帧，不跨图元变化；服务端不保留对象历史，某对象不在图中只代表当前不可见。

`static` 预览从 `[PreviewPack]` 读取工作区地图的内嵌预览：按块解压 LZO1X，将 BGR888 转为 RGB888 后写 PNG。没有可用预览、预览被隐藏或数据损坏时返回不可用错误；当前不读取外部同名 PNG。

## 静态地图文件解析

普通 `.map`/`.yrm` 的外层是 Westwood INI 文本：

- `[Basic]`/`[Map]`：名称、`NewINIFormat`、玩家数、`Size`、`Theater`；引擎格网尺寸为 `Width + Height` 的方格。`[Header]` 的 `Width`/`Height` 仅在 `Size` 不可用时回退。
- `[IsoMapPack5]`：数字键按数值排序拼接、Base64 解码、Format5/LZO 分块解压，再解析 11 字节记录 `X:i16, Y:i16, TileIndex:u32, SubTile:u8, Level:u8, IceGrowth:u8`。记录数量因地图而异；恢复时接受可变记录数、最多 `((2*Width-1)*Height)` 条，以及可选的 4 字节零终止标记。记录坐标直接作为引擎格坐标；缺失的默认格不会凭空补上。
- `[OverlayPack]`/`[OverlayDataPack]`：Base64 后按 Format80/LCW 分块解压为 512×512 缓冲，cell 下标为 `X + 512*Y`。原版 `NewINIFormat=4` 的类型每格 1 字节、`255` 表示没有 overlay；代码也兼容 `NewINIFormat>=5` 的每格 2 字节类型扩展。`overlay_data` 保留每个 cell 的原始数据字节。
- `[Structures]`、`[Units]`、`[Infantry]`、`[Aircraft]`：按各 section 的逗号字段 schema 解析；第 4/5 字段（Variables 中的 X/Y）是预置对象格坐标。建筑、车辆、步兵、飞行器分别建为静态对象。
- `[Terrain]`：数字 cell key 解码为 `Y*1000+X`（旧格式 `NewINIFormat<4` 按 `Y*128+X`），值为地形对象 ID。
- `[Waypoints]`：同样解码坐标；`NumberStartingPoints` 决定起点标记，最多 8 个。
- `[Houses]`：编号到 House 名称；`[Triggers]`、`[Tags]`、`[AITriggerTypes]` 等其余节保留在无损 INI 文档中，当前不建立脚本语义。

解析采用有上限的分块解码和坐标校验。格式来自社区格式研究和成品实现的交叉核对，包括 [ModEnc² IsoMapPack5](https://modenc2.markjfox.net/IsoMapPack5)、[ModEnc² OverlayPack](https://modenc2.markjfox.net/OverlayPack)、[World-Altering Editor](https://github.com/CnCNet/WorldAlteringEditor)、[OpenRA RA2 地图导入器](https://github.com/OpenRA/ra2/blob/61e24e3c1d7b586aa55a86096d29e1559aa9b994/OpenRA.Mods.RA2/UtilityCommands/ImportRA2MapCommand.cs)、[EA FinalAlert 2 源码](https://github.com/electronicarts/CNC_TS_and_RA2_Mission_Editor) 和 [ra2ff](https://github.com/tcrs/ra2ff)。这些实现只在设计时参考，没有复制其代码或地图样本。

## 实现边界

- `map_render.ini`：保留 section/key 顺序、重复项和行号的 INI 读取。
- `map_render.packed` / `lzo`：Format5/LZO 与 Format80/LCW 有界解码。
- `map_render.document`：地图元数据、瓦片、Overlay 和预置对象模型。
- `map_render.model`：`MapScene`、`MapCell`、`MapObject`、`MapMarker`，含规则用的可选字段和 footprint 信息。
- `map_render.paint` / `renderer` / `raster`：`PaintItem`、`View`、`PaintPlan`、`RenderResult` 和 Pillow 画布；不导入地图解析、玩家或引擎代码。
- `map_render.style`：默认语义样式；调用方也可传入自己的 `MapStyle`。
- `map_render.rules`：声明式字段筛选、对象 footprint 模式、自由图层与图例。
- `map_render.live`：把 `EnginePort.get_map_render_snapshot` 的结果转换为 `MapScene`。
- `map_render.service`：API 参数校验、准备地图读取、固定输出目录、数量/体积限制和原子写入。

Pillow 是服务端依赖，写在 `pyproject.toml` 的 `project.dependencies` 中；运行 MCP 服务的 Python 环境需要安装 `Pillow>=11`。其他游戏运行、准备和 `game_python` 执行路径仍只依赖标准库。

当前不解析 `.mmx`/`.yro` 容器，也不把瓦片贴图资源绘制成完整地形画面；这些需要额外的容器和游戏资源支持。
