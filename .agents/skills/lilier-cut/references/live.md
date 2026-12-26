# 在当前 Lilier Cut 窗口中编辑

用于 Windows 上的 Lilier Cut 0.3.18 及以上版本。需要编辑器和本机项目环境。没有授权过的实时连接时，只能使用独立文件模式。保持代码和素材在本机。

## 建立连接

1. 用户在要编辑的窗口打开「编辑 → 本机 Agent 连接…」，点「开启连接」，复制本次连接码，关闭对话框。每个窗口独立，开启并不等于已有客户端接入。
2. 将连接码交给受信任的本机进程。不要写进工程、脚本、对话、共享配置或日志。PowerShell 7 可在本机终端执行下列命令，按提示粘贴连接码。环境变量仅在本进程和继承环境的子进程中可见。使用后清除，回到编辑菜单断开。

```powershell
$env:LILIER_CONNECTION = Read-Host -MaskInput '本机连接码'
$state = ./lilier.ps1 agent inspect --live env | ConvertFrom-Json
if (-not $state.ok) { throw $state.error }
$rev = $state.result.revision
$state.result | Select-Object playhead, fps, selection, locked, duration
```

3. 若上下文已提供配置好的 MCP，直接调用 inspect_project。不要读取用户剪贴板寻找连接码。环境变量不可用时可在受信任进程内直接调用 live_client.request(code, "inspect")。请勿主动尝试其他窗口。

## 示例 · 为单选画面预检滤镜

下列代码在窗口内选中一个未锁定的画面片段后执行。inspect 返回的 selection 和 locked 均为从 0 开始的数组。GUI 摘要里的片段和 T 轨号从 1 开始。每次分割后按新索引定位。

```powershell
$s = $state.result
if ($s.selection.Count -ne 1) { throw '请先单选一个片段，再执行 inspect' }
$i = $s.selection[0]
$c = $s.clips[$i]
if ($s.locked -contains $c.track -or $c.kind -in 'audio','sound') { throw '需要未锁定的画面' }
$plan = @{ steps = @(@{ op = 'look'; i = $i; value = @{ id = 'teal'; strength = 60 } }) } | ConvertTo-Json -Depth 6
$trial = $plan | ./lilier.ps1 agent run --live env --revision $rev --plan - | ConvertFrom-Json
if (-not $trial.ok) { throw $trial.error }
if (-not $trial.result.changed) { throw '没有改动' }
```

确认计划符合用户要求后，将同一份计划送到当前窗口。下列命令会等待窗口确认，最多约两分钟。用户可以按住看原画面、切换原始参数、逐帧核对，按 Esc 拒绝。

```powershell
$receipt = $plan | ./lilier.ps1 agent run --live env --revision $rev --plan - --apply | ConvertFrom-Json
if (-not $receipt.ok) { throw $receipt.error }
$receipt.result
```

若用户要求撤回，且没有后续手动编辑，可使用以下命令。用户也可以直接在桌面按 Ctrl+Z。

```powershell
./lilier.ps1 agent undo --live env --revision $receipt.result.revision --apply
Remove-Item Env:LILIER_CONNECTION
```

## 可调用范围

- `./lilier.ps1 agent catalog --live env` 返回 45 个操作、参数范围、已载入的数据模板。计划最多 64 步。没有实时 add、add_track、remove_track。不接受 --asset、--pack、--project、--out、--render 和 --preview。模板通过桌面「效果 → 载入模板包」加入。
- 只回传工程结构，不回传画面、路径、文字图层正文或字幕原文。预览图只展示在编辑器中。原生 DLL 不接受远程授权。工程已授权的滤镜照常参与本机预览。
- 选择、锁定、播放头、模板包或工程变化后重新查询。播放、导出、弹窗或拖动进行中时暂不受理。过期、拒绝、超时或失联时不要自动重试，先核对实时状态。显式切换工程、退出程序或断开会使旧连接码失效。
- 提交只修改内存时间轴，沿用编辑器自动恢复机制。文件副本、外部素材导入与成片输出使用 [文件接口](quick.md)，需要先另存当前工程才能读取窗口内修改。

## MCP 客户端

本机 stdio 客户端启动项目内 .lab/interop-env/Scripts/python.exe，参数为 -X、utf8、lilier_mcp.py 的绝对路径、--live。通过客户端的进程环境提供 LILIER_CONNECTION。默认仅 inspect_project、creative_catalog。追加 --edit 开放 edit_transaction 和 undo_last_agent_edit。调用超时时间应大于 120 秒。请求未明确成功时先检查当前窗口。
