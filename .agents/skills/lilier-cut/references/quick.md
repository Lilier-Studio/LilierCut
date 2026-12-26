# 零素材示例

在仓库根目录运行。示例方案 [example.json](example.json) 使用 [studio.lilierpack](studio.lilierpack) 的片名、转场声和滤镜。成片共 90 帧。

```powershell
$ref = '.agents/skills/lilier-cut/references'
./lilier.ps1 agent catalog --pack "$ref/studio.lilierpack"
./lilier.ps1 agent run --plan "$ref/example.json" --pack "$ref/studio.lilierpack"
./lilier.ps1 agent run --plan "$ref/example.json" --pack "$ref/studio.lilierpack" --out .lab/demo-new --preview 12 --render --height 720
```

已有工程的副本编辑在两次 run 上都加 --project。当计划需要素材时，两次使用相同顺序的 --asset。run 也接受 --plan - 从标准输入读 UTF-8。输出目录须新建，使用本地支持硬链接的文件系统。

## 创建和导入文字预设

查询 CLI 的 `result.title_presets` 或 MCP 的 `creative_catalog().title_presets`，将其中的 `example_pack` 单独写成新的 UTF-8 JSON 文件，后缀为 `.lilierpack`。也可复制 [titles.lilierpack](titles.lilierpack) 后改名和调参。使用目录中的 ID，保留整数帧。

- 样式取 `style`，按需同时给出 `size`（10–600）与 `color`（#RRGGBB）。
- 入场取 `motion` 中的 ID 写入 `entrance`，帧数填 `intro`。出场取 `exit` 中的 ID 写入 `exit`，帧数填 `outro`。两个方向各写一条，各为 1–600 帧。预设不会新增渲染算法。
- 名称不能重复，使用 1–48 个可打印字符。每包 1–64 条，最多 64 KiB。不可放入文字正文、路径或代码。

在 PowerShell 7 中校验示例包并在空工程预检。用新包时同步改路径和计划内的名称。

```powershell
$pack = '.agents/skills/lilier-cut/references/titles.lilierpack'
./lilier.ps1 agent catalog --pack $pack
'{"steps":[{"op":"layer","kind":"title","text":"夏日","track":0,"start":0,"length":90},{"op":"template","name":"暮金","i":0},{"op":"template","name":"轻盈入场","i":0},{"op":"template","name":"轻柔退场","i":0}]}' | ./lilier.ps1 agent run --plan - --pack $pack
```

离线 `--pack` 仅在本次调用生效。要把预设加入桌面，使用「效果 → 载入模板包」导入全部，或单选文字，在「文字」「入场动画」「出场动画」中的任一页点「导入预设」只导入该类。点击缩略图后可预演，应用才会改动片段。实时 Agent 不接收文件，需通过「效果 → 载入模板包」更新会话模板，然后重新查询目录和版本再预检。

## 八段对照样片

[showcase.json](showcase.json) 由 64 步生成 40 个片段。8 个标题对应 8 个滤镜名称，滤镜只作用于底色。下方标明入场动画、文字效果和合成音色。无需外部素材或模板包。

```powershell
$plan = '.agents/skills/lilier-cut/references/showcase.json'
./lilier.ps1 agent run --plan $plan
./lilier.ps1 agent run --plan $plan --out .lab/showcase-new --preview 74 --render --height 720
```

## 常用步骤

- 新文字层 `{"op":"layer","kind":"title","text":"初夏","track":1,"start":0,"length":90,"style":"plate","entrance":"slide","intro":18}`。已有文字层 `{"op":"layer_style","i":1,"style":"shadow","intro":18,"entrance":"fade"}`。不写 text 可保留原文。单行至多 200 字，size 为 10–600，color 为 #RRGGBB。
- 新音效 `{"op":"layer","kind":"sound","sound":"impact","pitch":-2,"track":2,"start":15,"length":20}`。length 控制合成长度，1–1200 帧。音量另用 set 的 gain，音高用 layer_style 的 pitch。音效不依赖外部文件。
- 单片段滤镜 `{"op":"look","i":0,"value":{"id":"teal","strength":70}}`，value 为 null 时移除。也可先建 adjustment 图层再对其设置 look。
- 套用包内模板 `{"op":"template","name":"夜色","i":0}`。文字和音效可省略 i，改给 start、track、length 创建新层。模板只提供样式，新建文字需 text。
- 不传 API Key，不上传媒体。已有工程若使用未授权的外部 DLL，合成可能失败。不能把授权字段、可执行命令、DLL 路径或任意 FFmpeg 字符串放入模板包。
