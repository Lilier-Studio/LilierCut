# 本地 Agent 控制与工程交换

## 当前时间轴 · 0.3.18

[实时连接与审批示例](.agents/skills/lilier-cut/references/live.md) 适用于尚未保存的工程。启用桌面连接后，Windows 命名管道在当前用户范围内接收请求，关闭窗口设置页仍保留连接。每次重新开启产生独立连接码。对话框、播放、拖动和导出期间不受理新的编辑计划。连接码是访问凭据，不要提交或记录。编辑前检查客户端是否会将摘要转发给第三方。

实时模式下 CLI 传 --live env。MCP 服务用 --live 替代文件名，连接码来自 LILIER_CONNECTION，追加 --edit 才允许发起修改。没有远程预览图片、导入路径、插件授权和导出权限。工程文件模式保留原先的独立会话。

## 单次命令与项目 Skill

在项目目录完成 `./lilier.ps1 setup` 后可直接调用。无需额外启动服务。支持 Skill 的客户端可读取 [.agents/skills/lilier-cut](.agents/skills/lilier-cut/SKILL.md)。未改动全局配置。命令格式、示例计划和模板包见 [快速参考](.agents/skills/lilier-cut/references/quick.md)。

```powershell
./lilier.ps1 agent catalog
./lilier.ps1 agent inspect --project demo.lilier
$ref = '.agents/skills/lilier-cut/references'
Get-Content "$ref/example.json" -Raw -Encoding utf8 | ./lilier.ps1 agent run --plan - --pack "$ref/studio.lilierpack"
```

catalog 返回可编排动作，inspect 是只读快照。run 在独立会话中验证所有步骤，不带 --out 仅预检。指定 --out 时在新目录生成结果，需支持硬链接。预检与输出是两次独立读取，若期间工程发生改变需要重新核对目标。需要持久会话和版本冲突检查时使用下方 MCP。文件模式七个工具覆盖 inspect_project、list_effects、creative_catalog、edit_transaction、history、preview_frame、request_output。

## 可选互通环境

MCP 与 OTIO 均为源码工具。桌面 EXE 不包含这些可选依赖。先准备 Python 3.13、FFmpeg 和 ffprobe。运行以下命令建立独立环境并测试。

```powershell
./lilier.ps1 setup
./lilier.ps1 interop
$python = (Resolve-Path .lab/interop-env/Scripts/python.exe).Path
```

## MCP 文件模式

把上述解释器作为可信本机客户端的 stdio 命令，参数依次为 `-X`、`utf8`、`lilier_mcp.py 的绝对路径`、`可信 .lilier 工程的绝对路径`。在项目目录中测试读取可用下列启动命令。进程会等待客户端通过标准输入发送请求。

```powershell
& $python -X utf8 ./lilier_mcp.py ./demo.lilier
```

默认只查询时间轴摘要、效果参数与模板目录。进程按启动时的工程文件创建独立会话，无法看到桌面尚未保存的修改。选择本机客户端时也需确认它对工具返回值的处理方式。服务不主动连接外部模型。若对接云端 Agent，客户端可能转发工程摘要或已授权的图像。

| 可选启动参数 | 授权范围 |
|---|---|
| --pack 路径 | 可重复，预载数据模板包。只加载受支持的类型和参数 |
| --edit | 允许内存编辑、撤销和重做。退出丢弃会话更改 |
| --asset 路径 | 可重复，预先授权的导入源从 0 编号。编辑步骤仅接受 asset 编号 |
| --preview | 允许把指定帧的 PNG 返回给客户端，默认关闭 |
| --output-dir 目录 | 仅在指定的现有目录生成新工程副本或 MP4，每次须人工确认。要求文件系统支持同卷硬链接，重名拒绝 |

先调用 inspect_project 查询 revision、轨道和片段索引，再调用 list_effects 查看注册表、creative_catalog 查看可用动作与模板。edit_transaction 每次 1–64 步，默认 dry_run 为 true。各步按上一步产生的新索引执行。下例在第 10 帧分割首段，再把两段预合成，要求首段跨过第 10 帧。

```json
{"revision":0,"steps":[{"op":"split","i":0,"frame":10},{"op":"nest","indices":[0,1]}],"dry_run":true}
```

核对后以同一 revision 传入 dry_run=false 提交。失败不会写入部分操作。history 接收 revision 和 redo 布尔值，按整个事务回退或前进。preview_frame 接收 revision 和 frame。request_output 接收 revision 和 kind，取值 lilier 或 mp4。原工程文件内容变化时需重新开启会话。日志写到系统临时目录，路径在标准错误中打印，记录操作名称和会话版本，不含素材内容和步骤参数。Python 调用见 agent_api.py 的 Session 与 test_interop.py。

## OpenTimelineIO

```powershell
& $python ./otio_exchange.py demo.lilier cuts.otio
& $python ./otio_exchange.py cuts.otio restored.lilier --asset ./source.mp4
```

输入输出文件只能新建，不会覆盖已有目标。导出会包含引用素材的本机绝对 file URI，外发前检查隐私。导入时用 --asset 明确列出每个本机文件，路径需与引用一致。同一工程内统一使用 24、25、30、48、50、60 或 120 fps。验证范围为非负整数帧、平面轨道、切点、源入点与空隙。外部软件中的混合轨、音画关系和图片解释可能不同。导出在控制台和 OTIO 元数据 LilierCut.losses 中记录主要损失。图层与特殊时间映射用等长空隙代替，片尾空隙导回后不会延长工程。保留原 .lilier 文件。未验证其他剪辑器往返或 FCP XML。

本机使用 [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) 和 [OpenTimelineIO](https://github.com/AcademySoftwareFoundation/OpenTimelineIO)，版本见 requirements-interop.txt。
