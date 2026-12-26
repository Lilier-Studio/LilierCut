# Lilier Cut 0.3.23 · Windows x64 第三方声明

本项目的 GPL-3.0-only 仅覆盖原创部分。以下代码及资源的版权归原作者和贡献者。感谢各项目。具体声明以附带原文为准。SystemVC 包未附带下表所列 VC/UCRT 文件，使用系统运行库，保留 DirectML。源码树的 legal/ 对应便携包的 licenses/。本清单针对这次打包，未完成的核对项见 [交付记录](DISTRIBUTION.md)。

## 如何查找

- SHA256SUMS.txt 列出便携包实装文件。windows-x64.json 按路径和 SHA-256 标识第三方 EXE、DLL 及 PYD。Python 内嵌模块另据构建目录 PYZ-00.toc 核查。
- upstream-notices.txt 按源码归档名收录版权、许可、作者、Qt 归属清单与编解码器头文件声明。含构建工具、可选组件及上游子模块，不能据此推断它们全部进入程序。Qt wheel 的原始 SPDX 文件同理。
- GPLv3 原文见 LICENSE。licenses/ 另含 COPYING.GPLv2、COPYING.GPLv3、COPYING.LGPLv2.1、COPYING.LGPLv3。Python 包所附许可和作者文件按包名加前缀保存。三套 FFmpeg 各自独立，不能混用许可或源码。

## 图形界面和媒体

|实装范围|来源及适用条款|
|---|---|
|PySide6 Essentials、Addons、Shiboken 6.12.1|The Qt Company Ltd. 及贡献者。使用 LGPL-3.0-only 选项。Qt 6.12.1 和绑定都以独立动态库或扩展加载。|
|Qt6Core、Gui、Network、OpenGL、Widgets、Test、Qml、QmlMeta、QmlModels、QmlWorkerScript、Quick、Svg、Multimedia、MultimediaWidgets、平台/样式/网络/TLS/图像/多媒体插件及翻译|[Qt 开源许可](https://www.qt.io/development/open-source-lgpl-obligations)。随附 Qt 模块使用 LGPLv3 选项，库内第三方代码按各自条款。未随便携包交付 Qt Virtual Keyboard。opengl32sw.dll 的 8 个 PE 节与 Qt 构建脚本指定的 Mesa 11.2.2 软件光栅器均相符，内含 LLVM 3.6.2，见 Mesa docs/COPYING、license.html 及 LLVM LICENSE.TXT。|
|ffmpeg.exe、ffprobe.exe|Copyright © FFmpeg developers 及外部库作者。[Gyan 9.1 full](https://www.gyan.dev/ffmpeg/builds/) 标注 GPL v3，独立命令行程序，未修改。静态构建启用 GPL 和 version3。见 FFmpeg-LICENSE、FFmpeg-README.txt、FFmpeg-buildconf.txt 和 gyan-libraries.csv。|
|_internal/PySide6 内的 avcodec、avformat、avutil、swresample、swscale|[Qt Multimedia 的 FFmpeg](https://doc.qt.io/qt-6/qtmultimedia-attribution-ffmpeg.html)，本次 DLL 自报 9.0.2、LGPL-2.1-or-later，使用 MSVC 和 zlib 1.3.1。|
|PyAV 19.1.0 和 _internal/av.libs|PyAV 作者，BSD-3-Clause。另附 FFmpeg 9.1，avutil 自报 LGPL-3.0-or-later。该字符串未涵盖 x264 和 x265 等单独许可的库。请同时阅读 FFmpeg-dll.txt 和交付记录。|
|x264、x265|VideoLAN / x264 开发者、MulticoreWare 及贡献者。随附源码头声明 GPL-2.0-or-later，另有商业许可途径。本项目不声明持有商业授权。|
|PyAV 其余依赖|dav1d、SVT-AV1、libvpx、WebP / SharpYUV、Opus、libvmaf、oneVPL、HarfBuzz、FreeType、libunibreak、libass 等按各自的 BSD、MIT、ISC、FTL 或其他随附文本。PyAV 编码依赖 bwlame 4.1.0 按 LGPL-2.1-or-later 提供，见 bwlame-copyright.txt 和 bwlame-LICENSE.txt。FriBidi、GNU libiconv 和 LAME 系列含 LGPL 代码。zlib DLL 自报 1.4。libgcc、libstdc++ 见 GCC-exception-3.1.txt 和 GPLv3，winpthreads 见 COPYING。|
|编解码专利|第三方版权许可不代表获得所有地区所需的编解码专利授权。参阅 [FFmpeg 法律说明](https://ffmpeg.org/legal.html)。|

使用者可在适用许可允许的范围内修改、重新链接或替换兼容库，包括为调试这些修改而进行逆向工程。关闭程序，备份 _internal，按原文件名和目录放回兼容的 Windows x64 DLL、PYD 和配套插件。Qt 库及插件位于 _internal/PySide6，绑定还涉及 _internal/shiboken6。保持架构、接口、导出符号和依赖一致。重启后可用 LilierCut.exe --self-test 验证。启动时不校验发行哈希，不联网恢复库。

## Python、计算与系统组件

|组件|版权及许可|
|---|---|
|CPython 3.13.2|Python Software Foundation 及历史权利人，见 Python.txt。含标准库自带的第三方声明。OpenSSL 3.0.15 为 Apache-2.0，libffi 3.4.4 为 MIT 类许可。|
|PyInstaller 6.22.3|PyInstaller Development Team 等，GPL-2.0-or-later 及引导程序例外，见 pyinstaller-COPYING.txt。|
|NumPy 2.2.6|NumPy Developers，BSD-3-Clause。含 OpenBLAS 0.3.29，详见 OpenBLAS-LICENSE.txt 与 numpy-LICENSE.txt。SystemVC 版另将两个 NumPy 扩展的 MSVCP140 依赖改为系统名称，见 DISTRIBUTION.md。|
|OpenCV Python headless 4.12.0.88|Python 封装为 MIT，OpenCV 为 Apache-2.0，详见 _internal/cv2/LICENSE.txt 和 LICENSE-3RD-PARTY.txt。见 OpenCV-Apache-2.0.txt。新便携包中仅保留 haarcascade_frontalface_default.xml 和内附 Intel 声明，另见 opencv-face-notice.txt。不含其余 16 个分类器和该 wheel 的视频 FFmpeg 后端。|
|ONNX Runtime DirectML 1.24.4|Microsoft Corporation，ONNX Runtime 为 MIT，见 _internal/onnxruntime/LICENSE 和 ThirdPartyNotices.txt。|
|DirectML.dll 1.15.4|Microsoft 专有组件。见 [Microsoft.AI.DirectML](https://www.nuget.org/packages/Microsoft.AI.DirectML/1.15.4) 的 DirectML-LICENSE.txt 和 DirectML-ThirdPartyNotices.txt。仅在其授权范围内随 Windows 应用使用，不能套用 ONNX Runtime 的 MIT。|
|MSVCP140、VCRUNTIME140 系列、UCRT、api-ms-win-*|Microsoft Corporation，按适用的 Microsoft 开发工具或运行库条款处理。需按[实际授权及 REDIST 清单](https://learn.microsoft.com/en-us/cpp/windows/determining-which-dlls-to-redistribute)核对分发权。|
|ModernGL 5.12.0、glcontext 3.3.0|MIT，见 moderngl-LICENSE、glcontext-LICENSE。|
|FlatBuffers 26.12.11、packaging 26.4|Apache-2.0，packaging 另提供 BSD-2-Clause 选项。|
|psutil 7.2.2、SymPy 1.14.0、mpmath 1.3.0|BSD 系列，各自版权和条件见同名许可文件。|

## 字体、模型和美术

界面按字族名请求本机字体，包括 Alibaba PuHuiTi 3.0、Noto Sans SC、HarmonyOS Sans SC、Microsoft YaHei UI、Yu Gothic UI、Segoe UI Variable Display、Cascadia Mono、Consolas 等。部分文字渲染从 Windows 字体目录读取。当前 ZIP 不分发字体文件，未以“免费商用”为由授予嵌入或再分发字体的权利。文字在不同设备上可能回退。外部模型、用户插件、个人素材和可选 MCP / OTIO 环境未随本包提供。品牌、公司标识和插画见 [BRAND.md](BRAND.md)。
