# 地图完整解析与字段筛选

> 所属分支：feat/map-render

## 概述

在首版地图渲染基础上，补齐普通 RA2/YR `.map` 地图的结构化解析，并把渲染从固定语义图层扩展为基于字段的声明式规则，使调用方能够筛选 cell、建筑、单位和预置对象，并自主决定颜色与图层。解析和渲染继续分离；渲染器仍只接收绘制项，不读取游戏或地图语义。

## 计划步骤

1. 无损 INI 与压缩段
   - 建立保留 section/key 顺序、重复项、行号和编码选择的 INI 读取层；兼容 UTF-8、GB18030 和 Latin-1。
   - 把现有 PreviewPack 的 Format5/LZO 读取抽成通用分块解码；实现有长度上限和边界检查的 Format80/LCW 解码，用于 `[OverlayPack]` 与 `[OverlayDataPack]`。
2. 地图结构层
   - 解析 `[Map]`、`[Basic]`、`[Header]`、`[Houses]` 和 `[Waypoints]`；按 `(2*Width-1)*Height` 校验并解析 `[IsoMapPack5]` 的 11 字节记录，保留 tile 原始 32 位索引以及 subtile、level、ice growth。
   - 解析 Overlay 类型与数据、`[Structures]`、`[Units]`、`[Infantry]`、`[Aircraft]`、`[Terrain]` 和触发器/队伍等未知节；已知节结构化，未知内容无损保留。
   - 用本地真实地图和实机观测交叉核对坐标、overlay 和预置对象；把样本限制在测试夹具中，不提交私人地图。
3. 场景字段与核验
   - 扩展 `MapCell`、`MapObject` 的可选字段投影；live 快照按字段白名单返回 cell 和可见对象的全部允许字段，静态解析结果提供地图文件字段。
   - 静态场景可包含 tile、overlay、起点、预置建筑/单位/步兵/飞行器/地形对象；保留已有格网大小、坐标和可见性规则。
4. 声明式规则渲染
   - 为 `game.map.render` 增加规则列表：`source`（cells/buildings/units/...）、字段路径、比较/集合/范围条件、颜色、layer 和图例键；在服务端同帧快照或静态文档上筛选并生成 `PaintItem`。
   - layer 在规则中可自由指定，默认图层保留兼容；支持 `all`/`visible`/`center` footprint、bounds 裁切和对象级条件，隐藏对象不进入规则集。
   - 支持字段投影和命名预设的基础，不在首轮加入矿物或建筑命名视图。
5. 验证与文档
   - 增加合成压缩段、真实地图交叉核对、字段筛选、footprint、图层顺序、未知节往返和安全性测试。
   - 同步 `game_python` API、提示词、地图渲染文档和计划进度；在真实现地地图与本机游戏观测中核对关键字段和输出，再跑全量 CI 并移除 active 计划。

## 检查点

- [ ] 无损 INI 与 Format5/LZO、Format80/LCW 解码通过
- [ ] IsoMapPack5、Overlay、预置对象和 Terrain 解析通过真实地图核对
- [ ] live/static 场景字段投影与隐藏信息边界测试通过
- [ ] 声明式规则、字段筛选、自由 layer 和 footprint 模式测试通过
- [ ] API、文档、提示词和全量 CI 通过

## 预计改动范围

- `src/ra2yr_agent/map_render/`：INI、压缩解码、地图文档、场景字段、规则样式和服务扩展
- `src/ra2yr_agent/engine_port/api.py`：同帧字段投影与对象 footprint
- `src/ra2yr_agent/mcp/`：`game.map.render` 参数与 worker 门面
- `docs/`、`src/ra2yr_agent/prompts/`：API、提示词和格式限制说明
- `tests/`：压缩段、地图解析、字段筛选、规则和安全回归测试

## 验收

- 普通 `.map` 的地形、overlay、预置对象和文本节可以被解析为带字段的对象；未知节不丢失。
- live 与 static 都能按 cell/对象字段筛选并绘制矩形，规则可指定颜色和 layer；建筑 footprint 来自引擎或静态占格规则，隐藏对象不泄露。
- 真实地图样本与实机观测的坐标/overlay/预置对象结论一致；全量 CI 通过；不提交私人地图或游戏资源。

## 其他

- 首轮只处理已解包的 `.map`/`.yrm` 文本地图；`.mmx`/`.yro` 容器和瓦片贴图渲染不在本轮。
- 静态瓦片保留原始 tile 索引与等级字段；地形语义到颜色的映射仍由外部样式决定，不依赖游戏 MIX 资产。
