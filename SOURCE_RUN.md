# 利莉尔 Cut · Windows x64 源码启动版

解压到本机可写的短路径，双击 **启动利莉尔.cmd**。建议准备 4 GB 可用空间。首次配置需要网络。命令窗口显示来源与进度，按 Y 才开始相应安装，按 N 放弃。编辑器不会修改系统 PATH。请从可信的发布渠道获取并校验 ZIP。

- 缺少 VC++ v14 x64 或 Python 3.13 x64 时，按提示使用 WinGet 交互安装。没有 WinGet 可从[微软](https://learn.microsoft.com/zh-cn/cpp/windows/latest-supported-vc-redist/)和 [Python 官网](https://www.python.org/downloads/windows/)安装，安装时保留 pip 和 py 启动器。重启后重新双击。
- 基础环境只装在当前目录的 `.runtime`。从 PyPI 直接取得 requirements-source.txt 锁定的 Windows wheel 并核对 SHA-256。包括 Qt、PyAV、NumPy、OpenCV、CPU 版 ONNX Runtime 和 Zig 编译器。用 Zig 在本机从 native/ 编译两个自有处理模块至 build/native/。
- 复用与锁定的 Gyan 9.1 full 完全匹配的 FFmpeg 和 ffprobe。找不到时从 [Gyan 发行页](https://github.com/GyanD/codexffmpeg/releases/tag/9.1)下载原包，校验归档、程序与声明。资料见 legal/gyan-origin.json。普通启动不自动升级组件。
- 首次配置完成会询问是否用 GPU 加速 AI 抠像。**使用 CPU** 可跳过显卡检查及额外下载。**启用 GPU** 先检测 DirectX 12，必要时从 [PyPI](https://pypi.org/project/onnxruntime-directml/1.24.4/) 取得独立的约 24 MB 运行包，核对 SHA-256 后运行小型推理验证。请先阅读 legal/DirectML-LICENSE.txt 与第三方声明。失败可重试或选择 CPU。取消不保存本次选择。
- 设置保存在 .runtime/ai-device.txt。关闭编辑器，双击 **AI 加速设置.cmd** 可重选并启动。已选择 GPU 时下次只做本地复检，缺少组件时不会静默重新下载。改回 CPU 后保留缓存但不加载 DirectML。此项不控制视频编解码，不下载显卡驱动或 AI 模型。具体模型的显存和算子支持另计。
- 如下载失败请检查网络和剩余空间，重新启动。环境损坏或换机请在新目录重新解压原始 ZIP。个人环境不能随软件转发，尤其不要打包 .runtime、build、模型、缓存或个人配置。

本包提供源代码、项目资源与配置脚本，不包含 Python、第三方运行库、编译器或预编译应用程序。旧版便携 EXE 的审计记录保留用于追溯。上游许可分别适用，改变交付方式不能自动证明所有组合均已取得授权。公开前仍需审查代码及资源授权和实际组合使用条件。
