---
name: lilier-cut
description: 使用 Lilier Cut 的本机实时窗口、Agent 命令或 MCP 处理 .lilier 工程、剪辑指令、文字动效、音效、滤镜与模板包，预演并输出可编辑副本。适合用户要求操作未保存时间轴、预演修改、撤回最近一次 Agent 编辑或使用本仓库的任务。
---

从本文件所在目录向上三级到项目根目录，使用 PowerShell 7。通过 `./lilier.ps1 agent catalog` 读取本机支持的 ID、数值范围与操作示例。成功响应为单个 JSON，检查 ok 与退出码。

## 当前窗口

用户指定当前打开的时间轴时先读 [实时连接](references/live.md)。使用已授权的 MCP 或 `./lilier.ps1 agent inspect --live env`。只在 inspect 返回 live=true 后操作当前窗口。按实际 selection、locked、playhead 和 revision 构造计划，先 dry_run，预检通过后用相同版本送审。用户拒绝或窗口变化应停止该次提交。保护连接码。未连接时不能把磁盘旧版本当成当前窗口。

## 制作文字预设

先查 `agent catalog` 或 MCP `creative_catalog` 的 `title_presets`。按 [文字预设示例](references/titles.lilierpack) 编写新包，保留原包。执行 `./lilier.ps1 agent catalog --pack <新包.lilierpack>` 校验。按 [操作参考](references/quick.md) 区分单页导入、桌面整包载入和离线会话加载。不要直接写用户预设库。

## 工程文件

- 已有工程先用 `./lilier.ps1 agent inspect --project <工程>` 核实 fps、时长、轨号与片段次序。新工程省略 --project。没有文件名的摘要按索引定位，不能凭名字猜测素材。
- 新素材用重复的 `--asset <路径>` 按顺序显式授权，计划内用 `{"op":"add","asset":0,"track":0}`。可用 `--pack <路径>` 加载用户指定的纯数据模板包。工程、素材和输出路径不写入步骤。
- 计划是 UTF-8 JSON 对象，唯一顶层字段 steps，1–64 步。片段 i、轨道 track 和时间从 0 开始，单位为工程整数帧，结束帧排他。先在空工程设置帧率。分割会改变后续索引。使用 `run --plan <文件>` 预检，省略 --out 时不写结果。
- 需要交付时以相同参数加 `--out <新目录>` 写 project.lilier。按需加 `--preview 15` 或 `--render --height 720`。只使用授权素材，不覆盖原工程。预览帧应位于工程内，动画可选入场中段；成片用 ffprobe 确认帧数、流和时长。
- 已连接 MCP 时，使用 inspect_project、creative_catalog、edit_transaction（先 dry_run，再按当前 revision 提交）、preview_frame、history、request_output。MCP 会话不加载原生插件，输出需要本地用户确认。

示例和参数见 [操作参考](references/quick.md)。更多底层动作见项目根目录的 skills/video-editing/references/API.md。桌面云端规划器的 clip 从 1 开始，勿与本接口 i 混用。
