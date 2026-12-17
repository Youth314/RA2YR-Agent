# 游戏事件 Hook 实现边界

本页面向维护者，记录游戏侧事件 hook 的安装位置、签名字节和寄存器约定；这些细节针对受检自加载游戏程序 SHA-256 `ca9f00105bbb014a41154e201e40d536fcba905f6b65e3f5b804129260ba5a61`，不构成任意版本兼容保证。事件的公开语义、载荷和覆盖范围见[通用事件推送](events.md)。实现入口见 [ra2yrcpp.cpp](../../vendor/ra2yrcpp/src/ra2yrcpp.cpp) 与 [hooks_yr.cpp](../../vendor/ra2yrcpp/src/hooks_yr.cpp)。

## 安装原则

事件 hook 由本项目自加载安装器显式注册，而不是作为可被外部 Syringe 无条件安装的 `.syhks00` 项。安装器先读取目标位置并核对签名字节；不匹配或读取失败时跳过相应事件源并记录告警，不影响其余 hook 和通信服务。

回调调用 YRpp 的内联方法时必须走 `ra2/abi.hpp` 的生成 stub，例如 `HouseClass::IsAlliedWith` 使用 `House_IsAlliedWith`。`JMP_THIS` 内联体会重写调用方栈帧；编译器把它内联进无帧指针的函数时，`mov esp, ebp` 会改用当时的游戏寄存器（如 hook 点上的建筑指针）作为栈指针并破坏后续执行。

遭袭、建筑摧毁、超武、单位损失和败北 hook 需要操作系统启用 SSE/FXSAVE 支持；不满足时安装器跳过相应事件源。工厂完成 hook 独立检查 SSE/FXSAVE。新 hook 的 trampoline 按各自要求保存并恢复浮点、向量、通用寄存器和 flags，避免回调改变原游戏执行状态。

## 经济条件事件

低电力与资金不足位于 `HouseClass::AI` 的原生 EVA 条件附近；`insufficient_funds` 在原生 `Available_Money`/工厂检查前重算条件，并在低资金期间只发一次边沿，资金恢复或工厂数归零后重新武装。两个 hook 都不调用 `PlayEVA`/`VoxClass`。

## 工厂产物完成

工厂完成 hook 位于 `0x4C9C34`：在进度达到 54、挂起并停止计时、结清尾款后，执行该处的七字节指令 `C7 46 60 00 00 00 00`（`mov dword ptr [esi+0x60], 0`），随后继续到 `0x4C9C3B`。

hook 在原指令执行后从 `ESI` 取工厂，筛选当前玩家、非空且归属一致的产物，按产物类别决定事件名与 `line`，复制源帧号和字段后入队。专用 trampoline 恢复 x87/MMX、XMM、MXCSR、通用寄存器和 flags，避免事件封装代码改变原游戏执行状态；原有 hook 的默认路径不变。该位置只覆盖正常工厂完成分支，不覆盖通过 `SetObject` 或读档恢复的产物；`0x4CA1A0` 会清空完成产品并复位进度，也不是进入待放置状态的转换点。本事件不钩取该函数、EVA 播报或雷达提醒。

## 遭袭与建筑损失

以下签名按 hook 安装入口核对；长度是安装器实际比较和复制的字节数。

| 事件 | 入口 | 签名字节 | 回调使用的寄存器 |
| --- | --- | --- | --- |
| `building_under_attack` | `0x4F93E0` | `83 EC 0C 56 8B 74 24 14`（8 字节） | `ESI` 为建筑、`ECX` 为 House |
| `harvester_under_attack` | `0x7384DC` | `8B 06 8D 4C 24 38`（6 字节） | `ESI` 为单位；入口位于原生矿车与归属检查之后 |
| `building_destroyed` | `0x441F60` | `83 EC 40 53 55 8B D9`（7 字节） | `ECX` 为建筑 |

安装器在这些签名不匹配或 SSE/FXSAVE 不可用时跳过整组遭袭 hook。`building_destroyed` 的回调还通过血量和本机归属检查区分摧毁与出售、占领。

## 技能就绪

`superweapon_ready` hook 位于 `0x6CBDD7`，签名字节为 `8B 80 B4 00 00 00`（6 字节，`mov eax,[eax+0xB4]`）。它在引擎完成本机玩家判断后、按类型派发播报前执行；回调以 `ESI` 读取 `SuperClass`，以 `EAX` 读取类型序号。

需要实机确认的前提：原生播报代码位于 `UseChargeDrain == 0` 的分支。如果运行中的规则把某个技能设成充能持续消耗型，该技能不会经过该播报路径，也就不会产生就绪事件。

## 技能发射

`superweapon_launched` hook 位于 `0x6CC390`（`SuperClass::Launch`），签名字节为 `81 EC D4 01 00 00`（6 字节，`sub esp,0x1d4`）。`ECX` 是 `SuperClass`；该入口位于具体类型的效果分发之前。


## P0 EVA 源事件 hook

以下安装点已接入 P0；地址和签名字节来自受检反汇编，安装器仍会在运行时逐点读取比对。安装失败时只跳过对应事件源。

| 事件 | 入口 | 签名字节 | 回调使用的寄存器 |
| --- | --- | --- | --- |
| `insufficient_funds` | `0x4F8B74` | `8B 96 88 53 00 00`（6 字节） | `ESI` 为本地 House、`EAX` 为 Available_Money；入口在原生资金检查之后 |
| `low_power` | `0x4F8D02` | `39 2D 40 F0 A8 00`（6 字节） | `ESI` 为本地 House；入口在原生低电力一次性门控 |
| `building_infiltrated` | `0x457234` | `84 C0 74 04 88 5C 24 13`（8 字节） | `EBP` 为建筑、`EDI` 为渗透者 House；入口在 `CreateRadarEvent(9)` 接受之后 |
| `building_captured` | `0x4483FB` | `8B 86 20 05 00 00`（6 字节） | `ESI` 为建筑、`EBX` 为新主；`[ESI+0x21c]` 为旧主 |
| `superweapon_detected` | `0x4468AD` | `8B 8D 1C 02 00 00`（6 字节） | `EBP` 为建筑；仅当 `BuildingTypeClass::SuperWeapon` 为六种 HUD 超武之一（0/1/2/3/7/9）时发布 |
| `building_sold` | `0x449CDB` | `6A FF 83 CA FF B9 30 90 81 00`（10 字节） | `EBP` 为建筑；位于本地完成出售分支 |
| `unit_promoted_veteran` | `0x6FA0C1` | `6A FF 83 CA FF B9 38 31 84 00`（10 字节） | `ESI` 为 Techno |
| `unit_promoted_elite` | `0x6FA12F` | 同上（10 字节） | `ESI` 为 Techno |

`match_outcome` 复用 `GameLoopBegin` 的每帧状态采样，不新增安装点。`superweapon_launched` 在 `0x6CC390` 入口过滤 `SuperWeaponType::ChronoSphere`（3）；Type 4 `ChronoWarp` 仍发布。

`building_infiltrated` 的 `effect` 按建筑类型推导：电厂 `power`、矿厂/精炼厂 `cash`、雷达 `radar`、兵营/工厂/实验室 `tech`、带 `SuperWeapon=` 的建筑 `superweapon`；未知类型保持 `unknown`。该事件在雷达接受之后发布，不记录失败尝试。

## 单位损失

`unit_lost` hook 位于 `0x4D98F8`，签名字节为 `51 B9 07 00 00 00`（6 字节，`push ecx; mov ecx,7`），回调从 `ESI` 读取单位。后续 `0x4D98FE` 调用 `RadarEventClass::Create`，成功分支引用 `EVA_UnitLost`。类型判定复用 ABI 的 `WhatAmI` 槽 11，再读取相应具体类的 Type；类型名称有界复制。损失仍走专用 hook，不依赖全局雷达入口；全局雷达入口另行发布 `radar_event`，两者不互相替代。

## 雷达事件

`radar_event` hook 位于 `0x65FA70`（`RadarEventClass::Create`），签名字节为 `55 8B EC 83 E4 F8 83 EC 0C 53 56 57`（12 字节：`push ebp; mov ebp,esp; and esp,-8; sub esp,0xC; push ebx; push esi; push edi`）。`ECX` 是 `RadarEventType`，`CellStruct` 参数在 `[EBP+8]`；入口的 `and esp,-8` 会破坏 ESP，所以不能用 `ESP` 取参数。回调按枚举白名单只发布 5/8/9/10/11/12/13/14/15/16，其余类型由专用事件覆盖或仅由地图触发器产生。

安装器在签名不匹配或 SSE/FXSAVE 不可用时跳过该 hook 并记录错误，雷达事件随之停用，不影响其他 hook。原生 `Create` 在 hook 之后才做同类型/距离去重，Python 解码层再按 8 帧/3 格窗口合并连续重复；读档路径直接构造雷达记录、不经过 `Create`，因此不会补报。

## 玩家失败

`player_defeated` hook 位于 `0x4FC0C2`，签名字节为 `C6 86 F5 01 00 00 01`（7 字节，`mov byte ptr [esi+0x1F5],1`）。原指令执行后，回调验证 House 数组索引与指针一致、`Defeated=true` 且处于当前对局，再按局次和 House 编号去重。Win/Lose 函数入口已有 spawner 跳转补丁，本 hook 不覆盖这些入口。

损失与败北 hook 同遭袭 hook 一样，由自加载安装器在严格校验原指令后注册；签名不匹配或 SSE/FXSAVE 不可用时跳过并记录错误。回调捕获异常，不跨游戏栈抛出，也不等待网络。

## 对局生命周期

生命周期事件复用现有 hook：`UpdateLoadProgress`（`0x643C62`）、`GameLoopBegin`（`0x55DE4F`）和 `ExitGameLoop`（`0x72DFB0`），并为这些入口启用完整浮点状态保存。

场景退出时通信服务保留；命令通道停止接单，已接受但未执行的命令以明确取消错误结束。下局重建场景存储、类型缓存和败北去重状态，首个快照完成后才重新接单，不把上一局命令带入新场景。录制在已有快照写完后结束 gzip 成员，下局以追加成员方式继续，不截断已有录制。

强杀、崩溃、未经过原生生命周期入口或断线期间错过的转换无法保证通知；断连不能伪造成对局结束。纯 C++ 状态机离线测试覆盖重复回调、加载取消、无进度的开始和同进程连续局次，实际游戏覆盖仍需运行验收。

## 崩溃取证日志

DLL 在游戏工作目录追加写入 `ra2yrcpp-trace.log`，每行立即 flush，用于在进程被硬杀或崩溃后仍能读到最后一个回调。写入的内容：

- `hook <name> <指针>`：各事件 hook 回调入口，指针取自该 hook 约定的寄存器；
- `cmd.begin` / `cmd.end` / `cmd.error <frame>`：游戏线程上的命令执行区间，便于定位“命令执行中崩溃”；
- `frame <n>`：`GameLoopBegin` 每 60 帧一条心跳，用于把崩溃帧夹在相邻两条之间；
- `match.prepare` / `match.exit`：场景重建与退出。

该文件只用于取证，不是事件流的一部分；事件仍以 `events.poll` 的账本为准。日志是纯顺序追加，多线程共享同一个 `FILE*`，由 CRT 串行化，不参与命令时序。
