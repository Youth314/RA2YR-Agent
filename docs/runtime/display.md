# 窗口化与回退

本页说明实验目录的窗口化显示配置。首次准备或更新目录的通用步骤见[构建与准备游戏目录](build-and-prepare.md#准备游戏目录)。

窗口化使用固定版本 [cnc-ddraw v7.1.0.0](https://github.com/FunkyFr3sh/cnc-ddraw/releases/tag/v7.1.0.0)，不改动 spawner、游戏 hook 或 MCP 权限。下载 URL、归档和实际 DLL 的 SHA-256 固定在[显示部署模块](../../scripts/game_display.py)，部署清单记录实际来源与文件哈希；这些哈希是本项目核验下载后计算的指纹，不冒充上游签名。上游 MIT [许可](../../vendor/cnc-ddraw/LICENSE)随 DLL 复制到实验目录，仓库不提交发行二进制。准备脚本只读本地归档，不自动联网。

从仓库根目录获取固定归档（不使用 `latest`）：

```bash
mkdir -p build/downloads
curl --fail --location --output build/downloads/cnc-ddraw-v7.1.0.0.zip https://github.com/FunkyFr3sh/cnc-ddraw/releases/download/v7.1.0.0/cnc-ddraw.zip
```

从仓库根目录运行下面的只读命令，得到带当前绝对归档路径的 `display` 对象；将输出合并进本地准备配置，保留原有字段：

```bash
python3 - <<'PY'
import json
from pathlib import Path
print(json.dumps({"display": {"backend": "cnc-ddraw", "archive": str(Path("build/downloads/cnc-ddraw-v7.1.0.0.zip").resolve()), "width": 1280, "height": 720}}, indent=2))
PY
```

`width`/`height` 可省略，默认 1280×720，接受范围分别为 640–8192、480–8192，布尔值不算整数；尺寸是否能放入当前桌面仍需实机确认。`window_width`/`window_height`（320–8192，默认取 `width`/`height`）只决定窗口客户区大小，`windowed`、`border`、`resizable` 都是布尔值且默认 `true`，分别控制是否窗口化、是否带边框、是否允许调整窗口大小；渲染分辨率始终由 `width`/`height` 决定，因此可以「大窗口小渲染」或反之。已有目录停机后执行[更新命令](build-and-prepare.md#准备游戏目录)，新目录执行[普通准备命令](build-and-prepare.md#准备游戏目录)。只替换实验副本的 `ddraw.dll`；游戏内部仍走全屏 DirectDraw，禁止另外叠加 `-WIN`。生成配置的 `windowed`/`fullscreen` 按配置互斥写出（`windowed=false` 时写 `fullscreen=true`），`border` 和 `resizable` 均按配置写入；其余固定为 `renderer=auto`、`noactivateapp=true`，并为自定义 launcher 名显式设置 RA2 兼容预设，避免误依赖别的 exe 名对应的配置段。

尺寸指客户区，不含标题栏和边框；同时调整游戏的 `Video.ScreenWidth`、`Video.ScreenHeight`、`Video.AllowHiResModes`，不只是缩小渲染输出。游戏/用户改写其他 INI 项、注释、编码或格式不会被这些受管字段的校验当作整体哈希篡改，更新也保留其他设置。受管 Video 键被改写时则明确报错；应通过本地 `display` 配置调整尺寸，不能默默覆盖冲突。首次切入窗口化前的 Video 值记入清单，以便回退。

生成的 `[gamemd-spawn-ra2yrcpp]` 段写 `singlecpu=false`，放弃 cnc-ddraw 强制 CPU 0：每次启动使用哪颗核由运行时按席位分配并在启动后读回校验，见[游戏进程生命周期接口](game-process.md#cpu-亲和性)。spawner 仍会按 `RA2MD.INI` 的 `[Options] SingleProcAffinity`（默认开启）在启动早期把进程压到 CPU 0，运行时的复核点在其之后，最终掩码以读回值为准；不要手工改 `RA2MD.INI`，游戏退出会重写它。

cnc-ddraw 配置使用 `savesettings=0`，不在退出时回写窗口位置/尺寸；`ddraw.ini` 仍严格校验哈希，外部配置器或手工改动会阻止更新。窗口可移动，`Ctrl+Tab` 释放鼠标，`Alt+Enter` 可临时切换全屏，下次启动仍恢复声明的配置。不通过只读权限或启动时反复覆盖文件来掩盖配置冲突。不要设置 `CNC_DDRAW_CONFIG_FILE` 指向另一份配置，否则会绕开本项目的显示配置。

回退时把本地配置改为 `"display":{"backend":"source"}`（或移除 `display`），停机后再次更新：从安装目录复制原显示 DLL/配置，只恢复窗口化接管前的 Video 键，其余游戏/用户设置保留。之后 source 模式下用户改动 Video 键不会被重复回退重置；再次启用窗口化则以当时的 Video 设置建立新回退基线。旧的 cnc-ddraw INI/许可文件保留为清单内的不活动文件，不擅自删除；source DDrawCompat 不读取它们。旧配置从未启用窗口化时继续使用原有整文件校验逻辑。

实机验收需检查客户区尺寸、侧栏与点击坐标、切到浏览器后的帧推进及异步命令、最小化/恢复，以及建筑完成、单位损失、败北和退出事件。窗口化不等于联机支持，也不承诺修复“结算点继续后黑屏”；正常退出必须另外观察进程是否消失，不能只凭 `match_ended` 或强制终止判定通过。
