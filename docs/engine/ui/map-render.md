# 地图图像渲染

`game.map.render` 把当前席位的实时地图或准备地图的预览输出为工作区 PNG。模型只需调用一次 API，再用 `read_image` 查看返回的相对路径；不需要逐格循环绘图，也不接触引擎端口、地址或图片编码细节。

渲染在 MCP 服务进程内完成，不在 `game_python` worker 内直接读图。服务端从同一份准备地图或同一帧 `EnginePort` 快照构造 `MapScene`，由样式转为少量 `PaintItem` 矩形，再交给通用 Pillow 画布输出。渲染器只认识格子、颜色、层号和视口，不读取地形、玩家或单位语义。

## 调用

```python
import json

# 当前对局中的地形、黑幕和可见对象；不需要逐格调用 observe.map_cells。
result = game.map.render(mode="live", cell_size=4, name="overview")
print(json.dumps(result))

# 绑定席位后、进入 in_game 前，读取准备地图的内嵌预览。
preview = game.map.render(mode="static")
print(json.dumps(preview))

# 用准备地图文本中已核实的起点和预置建筑生成独立的格网图。
overlay = game.map.render(
    mode="static", layers=["markers", "buildings"], cell_size=4)
print(json.dumps(overlay))
```

`mode` 默认是 `live`，要求当前对局已进入 `in_game`。`mode="static"` 只要求已绑定席位；它使用准备目录的 `spawnmap.ini`，不要求游戏进程正在运行或进入对局。`static` 有两种互不合并的输出：省略 `layers` 或使用 `["preview"]` 时提取内嵌预览；使用 `buildings`/`markers` 文本图层时按已验证的格坐标绘制矩形。

返回的 `path` 是工作区相对路径，例如 `visual/maps/match-.../overview.png`。

## 参数

| 参数 | 含义 |
| --- | --- |
| `mode` | `live` 或 `static`，默认 `live` |
| `layers` | 图层名列表；`live` 省略时使用 `terrain`、`shroud`、`buildings`、`units`。`static` 省略时使用预览；文本图层只允许 `buildings`、`markers` |
| `bounds` | 格网图的区域 `{x, y, width, height}` 或 `[x, y, width, height]`，单位为地图格；省略时取整张格网。区域必须完全落在地图内 |
| `cell_size` | 每格像素数，默认 4，范围 1–16；预览不使用该参数 |
| `colors` | 样式颜色覆盖；键见下文。预览不接受 |
| `items` | 自定义 `PaintItem` 列表；预览不接受 |
| `name` | 输出文件名（不含 `.png`），1–64 个 ASCII 字母、数字、`.`、`_`、`-`；不能含路径分隔符。省略时 `live` 为 `live`，`static` 预览为 `preview`，静态文本图层为 `static` |
| `background` | 格网图背景色，支持 `#RRGGBB`、`#RRGGBBAA` 或三/四通道整数序列；默认黑色。预览不接受 |

`static` 预览只处理内嵌预览，因此提供 `bounds`、`cell_size`、`colors`、`items` 或 `background` 会被拒绝；图片尺寸由 `[Preview] Size` 决定。`static` 文本图层接受格网参数，并支持 `layers=[]` 只绘制 `items`，但至少要有图层或自定义项。`preview` 不能和文本图层混用。

`layers` 可用的名字是 `terrain`、`shroud`、`buildings`、`units`、`markers`。静态文本模式只解析 `buildings` 和 `markers`；`live` 的 `markers` 图层目前没有标记来源，选择它是合法的但不会画出标记。

## 图层与颜色

默认 `live` 图层按固定优先级绘制：地形 0、黑幕 1、建筑 2、单位 3、标记 4。渲染器按 `layer` 升序绘制，同一层保持输入顺序。地形层跳过 `shrouded` 格；黑幕层只绘制黑幕格；对象层只绘制场景中 `visible=true` 的对象。建筑使用当前可见占地格，单位使用当前可见位置格。静态文本图层使用同一套颜色/层号：预置建筑按 `building.other` 绘制，起点按 `marker` 绘制。

`colors` 的键为：

- 地形：`clear`、`road`、`water`、`rock`、`wall`、`tiberium`、`beach`、`rough`、`ice`、`railroad`、`tunnel`、`weeds`、`unknown`；
- 黑幕：`shrouded`；
- 对象：`unit.self`、`unit.other`、`building.self`、`building.other`；
- 标记：`marker`。

颜色值是 `#RRGGBB`、`#RRGGBBAA` 或 3/4 个 0–255 整数。返回的 `legend` 只列出实际使用的键，值为 `{"color": "#rrggbb" 或 "#rrggbbaa", "layer": 整数}`。没有提供覆盖时使用内置高对比度配色。

自定义 `items` 的每一项是 `{"x": 格 x, "y": 格 y, "color": 颜色}`，可选 `width`、`height`（默认 1）和 `layer`（默认 10）。坐标是地图格左上角；自定义项与图层项一起按 `layer` 排序，通常位于默认图层之上。一次最多 1024 项。

## 输出与限制

- 每次输出写到 `<工作区>/visual/maps/<match_id>/<name>.png`；同名文件原子覆盖。每个 match 最多保留 32 张 PNG，达到上限后新文件名被拒绝，不会自动删除旧图片。
- 每张图片每边最多 2048 像素，总计最多 4,194,304 像素；PNG 最多 16 MiB。`live` 一次取景最多 1,048,576 格；更大范围需要传 `bounds`。
- 返回元数据包含 `schema`、`mode`、`layers`、`path`、像素 `width`/`height`、`map_sha256`、`map: {sha256, path}`。`live` 额外包含 `bounds`、`cell_size`、`frame` 和 `legend`；`static` 预览额外包含 `source: "preview"`；`static` 文本图层额外包含 `source: "text"`、`bounds`、`cell_size` 和 `legend`。
- 准备地图会按内容哈希复制到 `<工作区>/inputs/maps/<sha256>.map`，结果中的 `map.path` 是该文件的工作区相对路径。若该路径已有内容不同或为符号链接，操作失败而不覆盖。
- 服务端读取准备目录的 `spawnmap.ini` 时会与 `instance.json` 中的地图哈希核对；不一致时返回不可用错误，需要重新准备。

`live` 的一次取景来自服务端同一帧快照：地图格、可见单位、可见建筑及其帧号一起取出，隐藏对象不会进入 `MapScene`。`frame` 只表示该次渲染的帧，不跨图元变化；服务端不保留对象历史，某对象不在图中只代表当前不可见。

`static` 预览从 `[PreviewPack]` 读取工作区地图的内嵌预览：按块解压 LZO1X，将 BGR888 转为 RGB888 后写 PNG。没有可用预览、预览被隐藏或数据损坏时返回不可用错误；当前不读取外部同名 PNG。

`static` 文本图层读取已核实的格坐标：`[Waypoints]` 的 `Y * 1000 + X` 解码为起点格，`[Structures]` 的第 4、5 字段为预置建筑 `X`、`Y` 格。引擎格网边长为 `[Map] Size` 的宽加高（`W + H` 的方格）；文本模式只生成预置建筑和起点，不生成地形、黑幕或单位格，也不读取 `[IsoMapPack5]` 的全部瓦片。已在实机地图上核对起点与玩家单位位置、预置建筑与可见中立建筑位置一致。

参数、颜色、坐标、视口或自定义项不合法时，调用以 `RpcCallError` 的 `invalid_arguments` 返回。地图/预览/依赖缺失、准备地图与实例元数据不一致、输出限额或路径安全校验失败时返回不可用错误。渲染不会启动游戏、不会发送游戏操作，也不占用席位写入租约。

## 实现边界

- `map_render.model`：`MapScene`、`MapCell`、`MapObject`、`MapMarker`，只含坐标和语义字段。
- `map_render.paint` / `renderer` / `raster`：`PaintItem`、`View`、`PaintPlan`、`RenderResult` 和 Pillow 画布；不导入地图解析、玩家或引擎代码。
- `map_render.style`：默认样式把地形、黑幕和对象映射为矩形及图例；调用方也可传入自己的 `MapStyle`。
- `map_render.mapfile` / `preview` / `lzo`：只读地图文本解析、已核实的起点/预置建筑文本图层、PreviewPack 解压和预览提取。
- `map_render.live`：把 `EnginePort.get_map_render_snapshot` 的结果转换为 `MapScene`。
- `map_render.service`：API 参数校验、准备地图读取、固定输出目录、数量/体积限制和原子写入。

Pillow 是服务端依赖，写在 `pyproject.toml` 的 `project.dependencies` 中；运行 MCP 服务的 Python 环境需要安装 `Pillow>=11`。其他游戏运行、准备和 `game_python` 执行路径仍只依赖标准库。
