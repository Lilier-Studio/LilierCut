# 内置效果接口与外部插件

## 0.3.18 · 有序 frei0r 滤镜链

每段可安排 1–8 个实例，按界面从上到下执行。列表上移、下移、旁路、修改参数和移除均先暂存，合成预览通过后一次应用。旁路不执行 DLL，工程仍保留参数。重开工程请逐个选择尚未授权的摘要并点「重新授权」，或者将缺失实例旁路或移除。移除最后一项需点击应用。摘要相同的实例复用本次会话的授权。

- 一项启用时保留旧版对象。多项或含旁路时 `frei0r` 为数组，每项只含 sha256、params、enabled。工程含此数组时选择 v14，含子序列的工程同样检查。
- 摘要按授权过的文件匹配。载入状态与参数分别验证。未授权的启用项会阻止合成，错误信息给出序号。全链预览窗口保留 8 秒超时。授权对整个应用进程有效，取消编辑不会撤回授权。
- CLI 与 MCP 只报告片段索引和各实例启用状态。实时计划不提供设置或授权插件的命令。桌面预览仍执行当前工程中已获准的启用项。仅支持 Windows x64 的独立单输入 frei0r 实现，不支持 Adobe、OFX、VST，也没有 OS 级沙箱。

## 0.3.17 · 可移植模板包

参照 [studio.lilierpack](.agents/skills/lilier-cut/references/studio.lilierpack) 编写 UTF-8 JSON。顶层只接受 version 为整数 1 和 templates 对象。文件至多 64 KiB，可含 1–64 个具名模板，名称 1–48 个可打印字符。每项必须有 kind 和该行列出的全部参数。通过 `./lilier.ps1 agent catalog --pack 文件.lilierpack` 校验并列出目录。

| kind | 参数 | 用途 |
|---|---|---|
| title | style | 文字样式，可同时给出 size 与 color；兼容旧包同时附带 entrance 与 intro |
| title | entrance、intro | 入场动画 ID 与整数帧数 |
| title | exit、outro | 出场动画 ID 与整数帧数 |
| sound | sound、pitch | 保留片段位置和时长 |
| look | id、strength | 覆盖目标的模板滤镜，保留原有调色与效果 |

文字示例见 [titles.lilierpack](.agents/skills/lilier-cut/references/titles.lilierpack)。Agent 目录的 title_presets 提供制作与导入步骤。字号为 10–600，颜色为 #RRGGBB，动画为 1–600 帧。只允许已有渲染器的参数，不接收脚本、外部路径、DLL 和自定义滤镜表达式。「效果 → 载入模板包」更新会话列表并将文字预设分类加入本机库。单页导入仅加入该类本机库，不切换会话列表。CLI 与离线 MCP 可重复指定 --pack，跨包同名会拒绝。模板套用时展开为普通参数，分发工程无需附包。

## 0.3.15 · frei0r 单输入滤镜

1. 效果菜单「frei0r 滤镜」用于选中且未锁定的单个画面片段。静态扫描与 FrameHost 自检保持独立。扫描结果不会启动原生代码。
2. 在本机选择单个可信 Windows x64 DLL，界面显示实际路径和 SHA-256，默认取消。仅做文件头与接口名称初筛，无法判断文件是否安全。用户明确同意后再次核对内容，复制到临时目录并使用仅含摘要的模块名，授予本程序进程生命周期内的运行许可。撤销片段操作或取消该次编辑不会撤回授权，关闭程序后需重新授权。
3. 工程只存 `frei0r: {sha256, params}`。摘要用于匹配，不能提供授权。params 为 0–32 个有限数值，每项 0–1。不接收工程提供的 DLL 路径、滤镜表达式或任意字符串参数。未授权或文件发生变化时拒绝合成，允许移除效果。无插件时不修改搜索路径。
4. FFmpeg 子进程按当前会话的 FREI0R_PATH 读取滤镜，运行于内置效果之后、调色和遮罩之前。预览窗口使用实际片段帧，8 秒无结果会停止该次预览。只有预览成功才允许应用。普通回放和导出沿用各自的取消机制。0.3.15 每片段一个外部滤镜，0.3.18 起参阅上方链式规则。仅支持独立的单输入滤镜，不提供生成器、多输入混合、依赖目录或跨帧状态恢复。
5. 子进程与主窗口分离，仍以当前用户权限执行，**没有操作系统安全沙箱**。用户需信任 DLL 与 FFmpeg。插件不会随程序包分发。MCP 和工程 JSON 均不能启动授权。可用 `core.edit(d, "frei0r", i, value=None)` 移除。
6. 本机使用已安装测试副本中的 Shotcut 自带 Invert0r 处理合成画面并导出，另测 brightness 的数值参数调用。仅限本次测试的二进制和 FFmpeg 构建。未验证其他宿主标准。


`effects.py` 的 BUILTINS 统一注册反色、黑白、柔焦、增亮。Effect 定义稳定 ID、旧工程名称、受信任的 FFmpeg 模板和可选整数参数。IntParameter 提供键名、标签、上下界、默认值及单位。「效果控制」按描述生成滑杆、数值框及重置按钮，预览和导出共用渲染函数。内置效果不依赖外部 DLL。

旧工程的 fx 名称列表和顺序保留。可选的 fx_params 只保存非默认值。示例：

```python
d = edit(d, "set", fx=["柔焦"])
d = edit(d, "effect_param", key="ffmpeg.gblur.sigma", value=12)
```

反色与黑白各用独立的 `mix`（0–100，默认 100），增亮使用 `amount`（0–100，默认 12）。静态参数中这三个百分比为 0 时跳过对应滤镜。柔焦 `sigma` 是当前渲染分辨率下的高斯标准差，范围 1–20 px，默认 5 px。移除效果清除对应参数，整组效果粘贴携带参数。参数改变会更新缓存键。旧版程序无法识别新参数，可能按默认强度渲染。名称列表不支持参数动画或同名效果分别调节。

## 0.3.6 内置效果实例

上述名称列表和 `fx_params` 仍是旧工程及单例快捷编辑的兼容接口。读取旧工程不改写数据。首次使用实例操作时，只将目标片段的 `fx` 转为有序对象列表，移除该片段的 `fx_params`。旧列表中的重复效果按原顺序各自继承同一旧参数。每片段只有一种权威格式。存在实例时 `pack` 保存为 `{version: 4, tracks, clips}`，即使只有五轨；0.3.5 不能读取，GUI 首次升级旧工程时要求另存副本。CLI 与直接调用 `save` 需自行指定新路径。没有实例时继续使用原列表或版本 3。

实例形如 `{"id":"legacy-0","type":"ffmpeg.gblur","version":1,"enabled":true,"params":{"sigma":12}}`。实例 ID 仅在片段内唯一，以片段和 ID 共同寻址；复制、分割、粘贴深复制整个列表。原有名称只用于旧格式映射和显示。版本、类型、参数、开关均严格校验，不允许工程提供滤镜模板。禁用的效果保留数据但不参与直放判断、缓存摘要、相邻镜头滤镜比较或合成。顶部加号用于首次添加，放大镜可搜索并重复添加。行首复选框负责开关，行尾垃圾桶负责删除。

```python
d = edit(d, "effect_add", type_id="ffmpeg.gblur")
uid = d[0]["fx"][-1]["id"]
d = edit(d, "effect_param", instance=uid, key="sigma", value=12)
d = edit(d, "effect_move", instance=uid, index=0)  # 目标位置从 0 开始
d = edit(d, "effect_enable", instance=uid, enabled=False)
d = edit(d, "effect_reset", instance=uid)  # 只重置参数
d = edit(d, "effect_remove", instance=uid)
```

## 0.3.9 转场与静态插件检查

视频转场是双输入操作，不能写入 `fx`。`edit(doc, "transition", indices=[0,1], kind="dissolve", frames=15, align="center")` 添加或替换，`kind="remove"` 移除。类型和对齐见 transitions.KINDS、ALIGN。右片 `transition_in` 与左片 `transition_out.id` 相同。存在转场时 pack 优先写版本 5，旧程序不能读取。没有转场才继续使用上述版本 4 或旧格式。

`inside=True` 限制转场使用片段内的画面；编辑入口、GUI 和 AI 默认采用这一模式。显式指定 `inside=False` 可使用源文件余量。`plugin_probe` 是只读检查工作进程，不执行插件，不能提供实际宿主服务。适用范围、协议分流、测试边界和后续路线见 PREMIERE_HOST.md。

## 0.3.10 批量转场与宿主试验

`edit(doc, "transition", indices=[0,1,2], kind="push_left", frames=15, ease="smooth")` 按切点顺序处理。单个切点默认替换，多个切点默认只补空位，`replace=True` 显式覆盖。移除只处理所选范围内部的转场。新增推移、闪色与非线性进度需要工程版本 6；旧式线性转场不添加 ease 字段。

FrameHost 在源码版启动固定的 crossfade_worker.py。协议 v1 用标准流传输：4 字节大端无符号 JSON 头长，最多 2048 字节 UTF-8 JSON，之后是固定长度像素。先 describe，再按递增序号 render，每次最多一个在途请求，超时 5 秒停止。输入两路紧密排列的预乘 RGBA8，宽高各 1–4096，像素数上限 1920×1080，stride=4×宽；输出同尺寸单帧。按 0 到 length−1 的整数位置和 reverse 布尔参数进行测试叠化。该上限不是实时性能承诺。宿主仅允许固定的 lilier.test.crossfade，未对用户模块开放。运行时与静态扫描分开，扫描发现的文件不能送入该进程。

## 未来外部接口

计划描述结构示例（尚未接到运行时）。

```json
{"id":"ffmpeg.gblur","name":"高斯模糊","category":"blur","author":"FFmpeg contributors","license":"verify build","version":"1","parameters":[{"id":"sigma","type":"float","min":0,"max":20,"step":0.1,"default":5,"keyframes":false}],"cpu":true,"gpu":false,"input":"RGBA","output":"RGBA","alpha":"test-required","lookbehind":0,"lookahead":0,"preview":true,"export":true}
```

适配器须先核对插件清单、二进制哈希、许可证、ABI、位深及 Alpha，再在独立进程做超时和异常测试。崩溃隔离后保留原参数并明确提示。未验证的不展示。资源 manifest 另需下载地址、作者、版本、缩略图和兼容版本。


## 工程格式 10 · 内置效果动画

四种内置效果的整数参数按实例建立通道。通道由 effects.channel(row, parameter) 生成，绑定效果类型、参数和实例 ID，不依赖列表位置。沿用片段 keys、curves、intervals 与 key_offset。旧名称列表在首次编辑动画时转为实例。关闭实例保留动画，渲染视图删除关闭的通道并同步重编号有效通道。只将程序生成的层号和序号用于 FFmpeg 目标名。

预览、导出与转场按窗口起始帧求初值，再按单调区间搜索整数变化帧。FFmpeg sendcmd 在相邻帧时间戳之间切换参数，柔焦同步设置水平与垂直标准差。重排、拆分、定格、整组粘贴和撤销均保留参数归属。参数的动画编辑使用 core.edit 的 key、unkey、curve、interval 等操作。

## 0.3.14 本地效果预设

.lilierfx 是 version=1 的 JSON，含受支持的效果实例列表 fx，以及可选的 keys、curves、intervals。只接受效果通道。时间为相对入点的整数帧。加载上限 1 MiB。追加时为每个实例重新分配 ID，保留启停、顺序、参数与动画。导入只使用内置注册表。
