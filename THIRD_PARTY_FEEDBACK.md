# 利莉尔 Cut 0.3.23 · Windows x64 第三方核查回复

**两版共用。暂缓公开二进制。** 旧版 Official 和 Community 各有 184 个第三方原生文件，已分别逐个核验。新建的 SystemVC 内测包依赖系统运行库，保留 127 个第三方原生文件。两套数字并非源码归档数。源码树的 legal/ 对应包内 licenses/。本记录陈述工程核查结果，未取得发行主体的法律意见或额外商业许可。

## 1. 原机留存及交接

- 初次 127 份源码归档与旧包均保留。新清单 sources.json 共 135 份，新增 bwlame、4 个 MSYS2 源码包、NumPy、OpenBLAS、openblas-libs。第三方包标明 PARTIAL，不能当作已补齐的对应源码。
- 从原机 pip HTTP 缓存恢复 requirements-build.txt 中 21 个 wheel，与 PyPI 对应文件摘要一致。见 wheels-origin.json。缓存命中和字节匹配可以核对版本，不能单独证明历史安装过程。安装日志确认 PyAV 使用预编译 wheel。未发现开发机自行编译这三套 FFmpeg 的记录。
- Gyan 当初的下载 ZIP 未找到。已根据 WinGet 清单从上游重新取得原版并核验。原始 wheel、安装包和含本机路径的日志只在原机内存档，不作为公开发行附件。另附的核查证据包提供删去本机路径的清单、上游构建依据及补丁。版本更新须重新核验。

## 2. 分组件结果

| 组件与版本 | 来源及已核实证据 | 待解决事项 |
|---|---|---|
| PyAV 19.1.0 / FFmpeg 9.1 | [PyAV 19.1.0](https://pypi.org/project/av/19.1.0/#files) 的 Windows x64 wheel 与原两包的 27 个 av.libs DLL 逐字节一致。与 [pyav-ffmpeg 9.1-2](https://github.com/PyAV-Org/pyav-ffmpeg/releases/tag/9.1-2) 的 27 个 DLL 代码节逐项相同，11 个整文件相同。wheel 含 delvewheel 1.13.4 修复记录。参见 pyav-build.json、FFmpeg-dll.txt 和下文。| 复核编解码器组合分发及静态链接部分，不能仅凭 FFmpeg 自报 LGPL 判定。|
| Gyan FFmpeg 9.1 full | [WinGet 9.1](https://github.com/microsoft/winget-pkgs/tree/master/manifests/g/Gyan/FFmpeg/9.1) 对应 [上游 9.1 full ZIP](https://github.com/GyanD/codexffmpeg/releases/tag/9.1)。重取归档 SHA-256 与 WinGet 和发布记录相符，ffmpeg.exe、ffprobe.exe、LICENSE、README.txt 与本机完全相同。见 gyan-origin.json、gyan-libraries.csv。| 86 条参考来源不证明静态依赖齐备。缺供应方构建脚本、补丁、精确包修订、传递依赖及声明。以组织邮箱向构建方索取。若取不到，从锁定的完整输入重建，重新测试并更新指纹。|
| PySide6 / Shiboken / Qt 6.12.1 | 实测 QLibraryInfo 为 MSVC 2022、x64、Release、动态链接。Qt 的 FFmpeg 9.0.2 实测参数指向 zlib 1.3.1、MSVC 和共享库。Qt 6.12.1 的 mesa_llvmpipe.ps1 指定的 [Mesa 11.2.2 预编译包](https://download.qt.io/development_releases/prebuilt/llvmpipe/windows/) 已按脚本和镜像摘要验证。软件 OpenGL DLL 的 8 个 PE 节完全相同，整文件不同。见 upstream-comparison.json。| 需确认 wheel 实际下游补丁、完整配置、FFmpeg 与软件 OpenGL 可复建输入。保留 Qt 库、插件及[替换、调试权限](https://www.qt.io/development/open-source-lgpl-obligations)。|
| ONNX Runtime 1.24.4 / DirectML 1.15.4 | 来自 onnxruntime-directml wheel。与 [微软 NuGet](https://www.nuget.org/packages/Microsoft.AI.DirectML/1.15.4) 的 x64 Windows DLL 对比，6 个 PE 节完全相同，整文件不同。附 DirectML 独立条款和声明。| 两种包均包含此 DLL。核实其安装使用权第 1(a) 项、范围第 3 项与 GPLv3 组合分发的适用性。不可把 MIT 直接沿用到 DirectML。开发机系统版仅 1.8.0，未擅自移除或替换。|
| Microsoft VC / UCRT | 原包 57 项的路径、版本、哈希和出处见核查证据包 microsoft-57.csv。见下节。| 发行方未提供适用许可和 REDIST 依据。SystemVC 已排除 57 项。原包继续内部留存，未经核对不外发。|
| MSYS2 / MinGW-w64 | 对照 [MSYS2 预编译包](https://repo.msys2.org/mingw/mingw64/) 与 PyAV 的 9.1-2 构建，libgcc、libstdc++ 对应 GCC 16.2.0-7，winpthreads 为 14.0.0.r598.ge3d18511f-1，libiconv 为 1.19.1-1，zlib 为 1.4-2。五个 DLL 各节内容均相同，整文件不同。见 msys-complete.json 和 4 个附带 PKGBUILD 的 [源码包](https://repo.msys2.org/mingw/sources/)。| 节内容匹配不能替代完整构建证明。核对编译环境及 [GCC 运行库例外 3.1](https://gcc.gnu.org/onlinedocs/libstdc++/manual/license.html) 的适用条件。|
| NumPy 2.2.6 / OpenBLAS 0.3.29 | NumPy 的 ci_requirements.txt 固定 scipy-openblas64 0.3.29.0.0，实装 DLL 与该 [Windows wheel](https://pypi.org/project/scipy-openblas64/0.3.29.0.0/#files) 完全一致。附源码、Windows workflow、OpenBLAS、LAPACK 和 GCC 例外文本。| OpenBLAS 内嵌 Fortran/GCC 的精确构建工具链仍待确认。不能套用 PyAV 的 GCC 版号。|
| OpenCV 4.12.0.88 | 原车牌 XML 均与 OpenCV 4.12.0 对应文件相同，未见单独许可头。finishing.faces 只用正脸分类器。新便携包只保留该模型及其 Intel 声明，移除包括车牌在内的 16 个未用 XML。见 opencv-data.json。| 未推定车牌数据可自由再分发。今后启用其他模型前单独查证。|

## 3. 两个重点问题

**bwlame 已找回。** 原始地址返回 404。由 [PyFigures 固定提交](https://github.com/baigouy/PyFigures/commit/8bcf1eef63b4b6c99514d6714e7cfd0fdf54fc3f) 取得 4.1.0，SHA-256 为 `f07647a8db7cf511cb6a82e69483bc3c1ad87355995a74193801029c368cb45c`，与 9.1-2 的 scripts/pkg.py 相符。上游 README 声明 LGPL-2.1-or-later，已附版权、许可、Makefile 和源码。至此 pyav-vendor.json 的 18 项全部按哈希匹配。9.1-2 的 patches/ffmpeg.patch 改动 x264 和 x265 的配置分类，未改变它们的许可。应按 [FFmpeg 上游许可说明](https://ffmpeg.org/legal.html) 核实整体 GPL 路径。若无法确认现有组合的分发依据，保留两编码器并按标准 GPL 配置重建及完整交付，核验通过前不对外分发。

**没有微软再分发记录如何处理。** 优先使用 SystemVC 方案。44 个 UCRT/API 文件和 3 个 VC 文件来自原机其他工具路径，9 个 VC 文件来自 PySide6 和 Shiboken，1 个来自 NumPy。原机两次 PyInstaller 收集表和文件指纹均已核对。不能将这些文件的存在视作授权。SystemVC 不复制它们，也不内嵌运行库安装器。用户如需要可从[微软官网](https://learn.microsoft.com/zh-cn/cpp/windows/latest-supported-vc-redist/)单独安装最新版 x64 运行库。请在干净的 Windows 10/11 机器测试缺失提示及安装后启动。

若发行方要继续随包提供 VC 库，先对照 [Community 的组织使用条件](https://visualstudio.microsoft.com/zh-hans/vs/community/)，确认实际用途、适用的开发工具许可、对应 [2022](https://learn.microsoft.com/en-us/visualstudio/releases/2022/redistribution) 或 [2026 REDIST](https://learn.microsoft.com/en-us/visualstudio/releases/2026/redistribution) 以及 [UCRT 部署说明](https://learn.microsoft.com/en-us/cpp/windows/universal-crt-deployment)。由有权代表公司的人确认条款并留存版本、日期、来源及可分发文件清单。安装免费开发工具不自动补足旧文件来源。无需发送产品密钥或账号凭据。

## 4. 公开下载前

补齐上述证明或完成可追溯替代构建，检查完整声明和品牌条款。按实际新包更新代码、脚本、依赖源码、清单及校验值，做干净环境和动态库替换回归。按 [GPLv3 第 6 条](https://opensource.org/license/gpl-3-0) 等适用条件提供匹配源码。由项目方确认后方可发布。
