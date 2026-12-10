# 第三方代码与许可状态

本仓库自有部分使用根目录 [MIT 许可证](LICENSE)。`vendor/` 下的第三方代码各自遵循其许可；本文件只记录当前状态，不改变或替代那些许可。

## 来源清单

固定提交、逐文件哈希、本地维护修改和组件许可见：

- [ra2yrcpp 来源清单](vendor/ra2yrcpp/SOURCES.json)
- [cnc-ddraw 来源清单](vendor/cnc-ddraw/SOURCES.json)

## 需要特别注意

| 组件 | 许可状态 | 说明 |
| --- | --- | --- |
| ra2yrcpp | GPL-3.0 | 引擎 DLL、CLI 与 addscn 的源码基线 |
| ra2yrproto | GPL-3.0 | 协议定义与 Python 绑定 |
| YRpp | 未找到许可文件 | 来源清单标记 `not-found` / `unverified`；再分发授权未确认 |
| cnc-ddraw | MIT | 显示 DLL 源码，含本项目一处维护补丁 |
| protobuf、asio、fmt、websocketpp、xbyak、argparse、benchmark、googletest | 各自许可证 | 见来源清单 |

YRpp 是从游戏类型和地址定义派生的上游快照，没有声明许可证文件。本仓库按维护者决定将其作为固定构建输入保留，但这份说明不构成许可授予，也不表示再分发已经获得授权。公开仓库或发布二进制前，使用者仍需自行评估并承担相应风险。

## 发布产物

`release` 包由 [scripts/release.py](scripts/release.py) 生成，包含引擎/显示产物、构建清单、`SHA256SUMS` 和该包的第三方通知；游戏本体、地图、spawner 归档和 Python 不随 release 分发。发布说明会显著标注 YRpp 的未确认状态。
