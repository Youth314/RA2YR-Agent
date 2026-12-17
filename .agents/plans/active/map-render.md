# Agent 地图图像渲染

> 所属分支：feat/map-render

## 概述

为模型提供受控的地图图像输出：地图解析结果和 `observe` 数据先归一化成同一 `MapScene`，再由通用 2D 像素渲染器输出 PNG。渲染器只绘制格子矩形，不理解地图语义；配色、图层和输出位置由外部样式与 API 决定。目标是不让模型逐格循环调用绘图原语，并保持渲染器可独立测试、可被对局前和实时观察共同使用。

## 计划步骤

1. 核心数据与渲染后端
   - 定义 `PaintItem`（格子左上角 `x/y`、格宽高 `width/height`、RGB/RGBA `color`、`layer`），`View`（格范围 `bounds`、`cell_size`、背景色）和 `RenderResult`（图片信息、范围、尺寸、`frame`、`map_sha256`、`legend`）。
   - 定义 `MapScene`：地图宽高、能力标记、cells、objects、markers，以及可选 `frame`/来源；所有坐标使用引擎格坐标。
   - `RasterCanvas` 封装 Pillow，提供批量矩形/格子填充、裁切、图层顺序、RGBA 合成和 PNG 编码；Pillow 类型不进入业务层，渲染器不依赖游戏或地图解析代码。
   - 第一版只支持格子/矩形，不做文字、图例绘制、折线、多边形和圆形；按 `layer` 升序、同层按输入顺序绘制，限制画布尺寸、图元数、坐标范围和颜色输入，并对同色连续格子做批量优化。
   - Pillow 作为服务端依赖写入 `pyproject.toml`；渲染只在 MCP 服务端进程运行，不进入 `game_python` worker。

2. 通用场景与外部样式
   - 定义 `MapStyle`/绘制计划：由外部决定 `land_type`、对象、可见性到颜色与图层的映射，生成 `PaintItem` 列表和图例元数据；渲染器不读取地块、玩家或单位语义。
   - 静态地图和 `observe` 各有一个适配器，把各自数据转换成同一个 `MapScene`；模型不需要自己遍历 cell 生成绘制项。
   - `observe` 适配器在一次渲染中读取同一帧的地图格、可见单位和建筑，遵守现有可见性规则；隐藏对象不得进入场景。图片可拆成多个语义图层/多次渲染，不要求把所有信息塞进一张图。

3. 静态地图与对局前图片
   - 将准备后的地图按内容哈希复制到工作区 `inputs/maps/<sha>.map`，返回相对路径与哈希；不复制包含端口等信息的运行配置。
   - 解析地图文本 section 为 `MapScene` 的 cells/objects/markers；起点和预置建筑坐标在与 `observe.map_cells`/实机核实前不得作为精确位置输出。
   - 提取内嵌 `PreviewPack` 生成预览 PNG，处理缺失或隐藏预览的降级；同名 sidecar PNG 仅作可选回退。LZO 解码方案先按最小自研解码器评估并核查许可证，必要时再确认可选依赖；不直接引入 CNCMaps/OpenCRS 等大依赖。
   - 首版不实现完整对局前瓦片地形渲染；预置地图的精确水陆分类以游戏内 `observe.map_cells` 为准，对局前只使用可验证的预览和文本图层。

4. 模型 API 与输出
   - 在 `game` 门面提供地图渲染入口（暂定 `game.map.render`）：`mode="live"` 使用当前引擎同一帧的可观察状态，`mode="static"` 使用准备地图；可指定图层、范围、格子大小、颜色覆盖或自定义 `PaintItem` 列表。
   - 服务端选择并写入固定工作区目录（暂定 `visual/maps/<match_id>/`），生成安全文件名并限制数量/大小；API 不接受任意输出路径，返回相对路径供模型用 `read_image` 查看。
   - 返回元数据含像素尺寸、`bounds`、`cell_size`、`frame`（仅 live）、`map_sha256` 和 `legend`；实时渲染由服务端取同一帧快照，模型不跨帧拼数据。
   - 同步更新 `game_python` API 文档、提示词/agent 更新日志和测试；示例图片由同一 API 按需生成，不提交具体私人地图图片。

## 检查点

- [x] Pillow 依赖和 `RasterCanvas` 测试通过
- [x] `PaintItem`/`View`/渲染器的坐标、裁切、图层、RGBA、限流和批量绘制测试通过
- [x] `observe` 适配器同一帧渲染通过，隐藏对象不泄露
- [ ] 静态地图工作区副本和文本适配器通过；坐标核实结果有记录
- [x] `PreviewPack` 的 LZO 方案确定并测试通过，或明确延后
- [ ] 固定输出目录、图片元数据与 `read_image` 路径联调通过
- [ ] 文档、提示词、全量 CI 和实机验证完成

## 预计改动范围

- `pyproject.toml`：新增 Pillow 服务端依赖
- `src/ra2yr_agent/map_render/`（暂定）：通用绘制项/场景、样式、渲染器、Pillow 后端、静态与 observe 适配器、预览提取
- `src/ra2yr_agent/mcp/game_python.py`、`game_python_spec.py`、`game_python_worker.py`、`server.py`：地图渲染 API 及其客户端门面、输出路径接线
- `scripts/prepare_game.py` / 实例元数据：地图工作区副本与路径；同步准备文档
- `src/ra2yr_agent/prompts/mcp-instructions.md`：模型使用说明
- `docs/engine/ui/game-python-api.md` 及新增地图渲染说明文档
- `tests/`：渲染器、场景适配器、API、输出安全与回归测试

## 验收

- 渲染器模块不依赖游戏、INI 或地图语义，只依赖通用绘制项和视图参数；地图文件和 `observe` 都能使用同一渲染流程。
- 同一实时快照的可见性、格坐标、帧号和图像元数据一致；模型不需要逐格调用绘图原语。
- 首版只包含格子/矩形，无文字和矢量图形；颜色与图层由外部决定，输出位置和保留由 API 控制。
- 新依赖只在服务端，输出尺寸/数量有界且不接受任意路径；相关文档同步，全量 CI 通过。
- 静态预览/叠加和实时渲染在受控夹具和可行范围内的实机验证通过，未验证范围明确列出；验收使用临时构建/测试 HOME，不提交私人地图，结束后清理临时产物。

## 其他

- 首版不包含文字标注、折线/多边形/圆形、2.5D/3D 视图、对局前完整瓦片地形渲染和地图编辑。
- 地图解析器和渲染器保持分离；渲染器只接收 `PaintItem`/`View`，不导入地图解析或引擎代码。
