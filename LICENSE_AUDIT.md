# 候选依赖登记

GitHub API 的 SPDX 只是仓库级线索，可能忽略例外、多许可证和子目录。日期为 pushed_at 的 UTC 日期，不能证明持续维护。构建入口来自目录，未逐一编译。Git 记录含浅克隆和稀疏克隆。许可证文本按对应提交保存在本地 .lab 仓库中。未经复核不得打包这些依赖。

来源|提交|推送日|API 标记|本地声明或首行|构建线索
---|---|---|---|---|---
[kdenlive](https://github.com/KDE/kdenlive)|[73011b53](https://github.com/KDE/kdenlive/tree/73011b53d89e770ae5f9b9d0bcee968e587038e6)|2026-12-17|GPL-3.0|COPYING, LICENSES GNU GENERAL PUBLIC LICENSE|CMakeLists.txt
[shotcut](https://github.com/mltframework/shotcut)|[1700e07f](https://github.com/mltframework/shotcut/tree/1700e07fa46e48b9c2b7cd14488d5c578b281ac5)|2026-12-17|GPL-3.0|COPYING GNU GENERAL PUBLIC LICENSE|CMakeLists.txt
[openshot-qt](https://github.com/OpenShot/openshot-qt)|[9c047ff7](https://github.com/OpenShot/openshot-qt/tree/9c047ff78b0f269928a23d492f7808d7b92aaa2c)|2026-12-12|NOASSERTION|COPYING GNU GENERAL PUBLIC LICENSE|setup.py
[OpenCut](https://github.com/OpenCut-app/OpenCut)|[e6680107](https://github.com/OpenCut-app/OpenCut/tree/e668010778568641babef2cc40be4703ae6916d6)|2026-09-24|MIT|LICENSE Copyright 2026 OpenCut|Cargo.toml
[CutVoke](https://github.com/frankShan001/CutVoke)|[9eb386a2](https://github.com/frankShan001/CutVoke/tree/9eb386a22c106f0e29fe1c49561ef391fe7c230a)|2026-12-16|MIT|LICENSE MIT License|pyproject.toml, setup.py
[WeftCut](https://github.com/WeftCut/WeftCut)|[6fa39ee9](https://github.com/WeftCut/WeftCut/tree/6fa39ee90e3da253f13b7cb4a1f50ed81c246cae)|2026-12-17|MIT|LICENSE MIT License|package.json
[velorn](https://github.com/VelornLabs/velorn)|[3a4f6da6](https://github.com/VelornLabs/velorn/tree/3a4f6da6a6f0ed0cc4c272402cc4510099576e20)|2026-12-08|GPL-3.0|LICENSE GNU GENERAL PUBLIC LICENSE|package.json
[Natron](https://github.com/NatronGitHub/Natron)|[a1dd91a6](https://github.com/NatronGitHub/Natron/tree/a1dd91a65eaf6dbf47b64b736753a9d8540cc9db)|2026-12-16|GPL-2.0|LICENSE.txt, LICENSE_SHORT.txt GNU GENERAL PUBLIC LICENSE|CMakeLists.txt
[mlt](https://github.com/mltframework/mlt)|[92f16614](https://github.com/mltframework/mlt/tree/92f16614a63204d499bbcde6264ea3f7699f2d0a)|2026-12-17|LGPL-2.1|COPYING GNU LESSER GENERAL PUBLIC LICENSE|CMakeLists.txt
[libopenshot](https://github.com/OpenShot/libopenshot)|[714dac60](https://github.com/OpenShot/libopenshot/tree/714dac60dd02a1c384867b5c0675753f717b6c67)|2026-12-10|LGPL-3.0|COPYING GNU LESSER GENERAL PUBLIC LICENSE|CMakeLists.txt
[gstreamer](https://github.com/GStreamer/gstreamer)|[30c5327e](https://github.com/GStreamer/gstreamer/tree/30c5327e32191a120cedb67c647af4f1d517e201)|2026-12-16|NOASSERTION|LICENSE GNU LESSER GENERAL PUBLIC LICENSE|meson.build
[FFmpeg](https://github.com/FFmpeg/FFmpeg)|[a969c0ca](https://github.com/FFmpeg/FFmpeg/tree/a969c0ca8ab42e99afa652baf1b724a241893a39)|2026-12-16|NOASSERTION|COPYING.GPLv2, COPYING.GPLv3, COPYING.LGPLv2.1, COPYING.LGPLv3, LICENSE.md GNU GENERAL PUBLIC LICENSE|configure, Makefile
[frei0r](https://github.com/dyne/frei0r)|[ae295702](https://github.com/dyne/frei0r/tree/ae2957025c235481fe251ed7e4c1414d180bbfa0)|2026-12-13|GPL-2.0|COPYING GNU GENERAL PUBLIC LICENSE|CMakeLists.txt
[openfx](https://github.com/AcademySoftwareFoundation/openfx)|[51de5a7e](https://github.com/AcademySoftwareFoundation/openfx/tree/51de5a7e26d2e1c47c14fa28785a5216158d2199)|2026-12-16|BSD-3-Clause|LICENSE.md BSD 3-Clause License|CMakeLists.txt, pyproject.toml
[openfx-misc](https://github.com/NatronGitHub/openfx-misc)|[6eda0519](https://github.com/NatronGitHub/openfx-misc/tree/6eda051958e9eb1a18ee8a5f96514a2c52df5754)|2026-12-16|GPL-2.0|LICENSE GNU GENERAL PUBLIC LICENSE|CMakeLists.txt
[openfx-arena](https://github.com/NatronGitHub/openfx-arena)|[de908650](https://github.com/NatronGitHub/openfx-arena/tree/de90865046a21e38a6b2f4aa3cfdcc345fe1290e)|2026-12-16|GPL-2.0|COPYING, LICENSE GNU GENERAL PUBLIC LICENSE|CMakeLists.txt
[openfx-gmic](https://github.com/NatronGitHub/openfx-gmic)|[c578200e](https://github.com/NatronGitHub/openfx-gmic/tree/c578200eed3954c37864937384a54e3f2b2e5030)|2026-12-16|NOASSERTION|COPYING This project is 'dual-licensed', you have to choose one of the tw|CMakeLists.txt
[movit](https://github.com/ddennedy/movit)|[e1124694](https://github.com/ddennedy/movit/tree/e1124694c81717d1c158ffb54567624b4ab7c00c)|2026-01-10|GPL-2.0|COPYING GNU GENERAL PUBLIC LICENSE|configure.ac
[libass](https://github.com/libass/libass)|[e8d515ae](https://github.com/libass/libass/tree/e8d515ae1b7021fa2c888daec730b7a90bd6f276)|2026-12-14|ISC|COPYING ISC License|configure.ac, Makefile.am, meson.build
[OpenTimelineIO](https://github.com/AcademySoftwareFoundation/OpenTimelineIO)|[fc952d17](https://github.com/AcademySoftwareFoundation/OpenTimelineIO/tree/fc952d1749909d79824249453f9e65fa505562af)|2026-12-15|Apache-2.0|LICENSE.txt Apache License|CMakeLists.txt, Makefile, pyproject.toml, setup.py
[OpenColorIO](https://github.com/AcademySoftwareFoundation/OpenColorIO)|[056325d8](https://github.com/AcademySoftwareFoundation/OpenColorIO/tree/056325d88424627381572baa039c297ec9411de3)|2026-12-11|BSD-3-Clause|LICENSE Copyright Contributors to the OpenColorIO Project.|CMakeLists.txt, pyproject.toml, setup.py
[whisper.cpp](https://github.com/ggml-org/whisper.cpp)|[c331e9ca](https://github.com/ggml-org/whisper.cpp/tree/c331e9ca30b539cb5104150cabd654b6d6cd011c)|2026-12-11|MIT|LICENSE MIT License|CMakeLists.txt, Makefile
[mpv](https://github.com/mpv-player/mpv)|[af46702b](https://github.com/mpv-player/mpv/tree/af46702b0501c33c3affee36bd0b2ea871528b83)|2026-12-16|NOASSERTION|LICENSE.GPL, LICENSE.LGPL GNU GENERAL PUBLIC LICENSE|meson.build, pyproject.toml
[mpv-examples](https://github.com/mpv-player/mpv-examples)|[e0d1a84c](https://github.com/mpv-player/mpv-examples/tree/e0d1a84c99e8c469b58fde31a1541401acfb0eb2)|2024-06-07|待查|需按文件确认|见子项目
[vlc](https://github.com/videolan/vlc)|[7eda1c15](https://github.com/videolan/vlc/tree/7eda1c152d70b1959f5ecdb1f99a9f0995493d2d)|2026-12-16|GPL-2.0|COPYING, COPYING.LIB GNU GENERAL PUBLIC LICENSE|bootstrap, Cargo.toml, configure.ac, Makefile.am, meson.build

运行时使用 Python 3.13、PySide6 6.12.1、Qt Multimedia 自带库及外部 Gyan FFmpeg 9.1 full。构建用 PyInstaller，测试用 psutil。需逐项检查 Qt 模块、插件、FFmpeg 编译选项、x264、编码专利与地区要求。分进程调用本身不能确定许可兼容性。Shotcut 包只作实验，MLT COPYING 为 LGPL 2.1，CMake 默认允许 GPL 组件，OpenFX 模块 YML 标 GPLv2。Natron 和编辑器代码未移植。不得推断 VLC 整仓与 libVLC 文件许可相同。本项目现采用 GPL-3.0-only，详见 [品牌与署名](BRAND.md)。本表仅为研发候选项，实际交付见 [第三方声明](THIRD_PARTY_NOTICES.md) 与 [交付记录](DISTRIBUTION.md)。

对外分发前建立成品 SBOM，保留版权及许可、构建配置、对应源码和替换库说明，并复核素材授权。当前目录版仅供本机测试。
0.2 额外使用 PyAV 19.1.0，本地 wheel 的 METADATA 声明 BSD-3-Clause。项目源为 https://github.com/PyAV-Org/PyAV 。其 av.libs 自带 FFmpeg DLL，需按实际编译选项独立复核，不能沿用 Python 包许可证。PyInstaller 6.22.3 打包，产物仅供本机使用。

## 0.3.14 独立源码工具

本机按 requirements-interop.txt 安装在 .lab/interop-env。读取安装包元数据得到以下声明，尚未审计全部传递依赖和分发义务。桌面目录版未集成这些可选工具，不改变工程的许可证选择。

- [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) 1.26.0，MIT。
- [OpenTimelineIO](https://github.com/AcademySoftwareFoundation/OpenTimelineIO) 0.18.1，Apache 2.0 License。
- [Pydantic](https://github.com/pydantic/pydantic) 2.12.5 和 [pydantic-settings](https://github.com/pydantic/pydantic-settings) 2.12.0，MIT。

## 0.3.15 本地插件测试范围

本机使用此前取得的 Shotcut 测试目录下 lib/frei0r-1/invert0r.dll 和 brightness.dll，经系统 FFmpeg 的 frei0r 滤镜加载。验证 DLL 不复制到源码、安装目录或制品中。运行时选择文件只会临时保存到当前进程的测试目录。尚未审查对外分发第三方滤镜和 FFmpeg 构建的许可条件。
