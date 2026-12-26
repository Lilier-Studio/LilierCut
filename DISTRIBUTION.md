# Windows x64 交付记录 · 0.3.23

**当前状态：本地验证。第三方对应源码仍有缺项，现有二进制包不作为可公开发布的交付件。** 开源代码的授权见 LICENSE 和 BRAND.md。原始核查对象为 LilierCut-0.3.23-Portable-Windows-x64.zip，SHA-256 为 9f89cd1229d13a1d813248c4e1e8247f612ad2a74bbe2788935c49396f898930。其校验表覆盖 828 个文件，含 187 个 EXE、PYD 和 DLL，其中 184 个第三方文件。常规包按 legal/windows-x64.json 比对 184 项。SystemVC 排除 57 个运行库文件并核对其余 127 项，详见下文。运行时没有哈希锁。源码目录 legal/ 对应便携包的 licenses/。

## 重建

Windows x64，CPython 3.13.2。在干净的 PowerShell 会话中，将 Gyan 9.1 full 原版的 bin 加入本次进程 PATH，保留其上一级的 README.txt、LICENSE。见 https://github.com/GyanD/codexffmpeg/releases/tag/9.1 。不要使用同名的 essentials 或其他版本。然后在源码根目录运行以下命令。

    python -m venv .venv
    ./.venv/Scripts/python.exe -m pip install -r requirements-build.txt
    ./lilier.ps1 native
    ./lilier.ps1 test
    ./lilier.ps1 portable -SystemVC
    ./.venv/Scripts/python.exe -X utf8 distribution_sources.py --fetch

native 调用 ziglang 0.13.0，原生源码及头文件位于 native/，编译参数在 lilier.ps1。portable 使用 PyInstaller 6.22.3 的 onedir 模式。源码、社区包及官方包均包含单独授权的 assets/launch/portrait.jpg，作为启动和鉴赏页面的默认插画。公司 Logo 在社区版中使用署名专用 SVG。仅官方构建额外需要 assets/launch/company.png，使用 ./lilier.ps1 portable -OfficialArtwork -SystemVC。打包时检查图片是否存在，运行时若插画缺失或损坏则使用折光图。build 是本地开发目录版，依赖系统 FFmpeg，不要将它当作便携交付件。

### 运行库选项

`./lilier.ps1 portable` 默认使用 SystemVC，原有 `-SystemVC` 参数继续兼容。完整解压后，已有兼容运行库的 Windows 10/11 x64 电脑可直接打开 LilierCut.exe。首次使用可双击「检查并安装依赖.cmd」，其源码为 install_vc.cmd。脚本不依赖 Python 或剪辑器。

- 本地检查 5 个 x64 VC DLL 的存在和文件版本。14.51 取自旧包所含 VC 的最高次版本，仅为更新建议，不是经实测的最低版本。只读参数 `--check` 不联网、不安装，退出码 0 表示通过，1 表示缺文件、版本偏低或未能确认，3 表示架构不支持。
- 由用户按 Y 发起 [WinGet 交互安装](https://learn.microsoft.com/zh-cn/windows/package-manager/winget/install)，限定源 winget 和包 Microsoft.VCRedist.2015+.x64。不自动接受协议。成功后复查，取消可按 N。若 WinGet 不可用或安装失败，可选择从[微软官网下载](https://learn.microsoft.com/zh-cn/cpp/windows/latest-supported-vc-redist/)并自行运行 Visual C++ v14 X64 安装包。按提示重启，再打开软件。不要从其他机器复制 DLL。未在缺少运行库的干净系统完成真实安装验证。

- 构建时从两个版本中排除 44 个 UCRT/API 集文件和 13 个 VC 文件，不携带微软运行库安装器。SystemVC 保留 DirectML，不能推定其组合授权已解决。
- 在校验原始 NumPy 2.2.6 模块后，system_vc.py 仅在临时目录将 _multiarray_umath 与 _pocketfft_umath 的私有 DLL 导入名改回 MSVCP140.dll。保留其 BSD 声明，原始和调整后的模块哈希分别见包内 licenses/windows-x64.json 的 wheel_sha256 与 sha256。未修改微软 DLL、虚拟环境或 Qt 加载方式。
- 仅供内部对照的旧打包方式是直接调用 portable_build.py 且不传 --system-vc。发行主体没有提供适用的再分发依据。不要公开上传旧包或借用其他工具目录中的微软 DLL。
- 如要在新机核对 wheel，可比对 legal/wheels-origin.json，重建时使用同一版本。运行库来源、135 份归档核查及仍需上游确认的部分见 THIRD_PARTY_FEEDBACK.md。

工具输出在 dist/。发行包名称含 Community 或 Official。SystemVC 测试命令为 ./.venv/Scripts/python.exe test_portable.py Community --system-vc，官方包将 Community 换为 Official。测试会在临时目录校验压缩包、清空外部工具搜索路径、运行导出、替换 Qt6Core.dll 测试副本并复测，还会检查缺少 ffprobe 的报错。变更 DLL 校验值的测试仅验证无哈希锁，不能保证任意 ABI 兼容。

distribution_sources.py --project-only 仅生成 LilierCut-0.3.23-Source.zip。无参数使用 .lab/distribution/upstream 的缓存，--fetch 只补下载缺失的固定版本，校验 SHA-256，不运行下载内容。另生成 LilierCut-0.3.23-ThirdParty-Sources-PARTIAL.zip，含 135 个上游归档、构建记录和校验清单。校验值用于复核本次字节，不能单独证明上游构建来源。升级需重新检查实际文件、PYZ 模块和库配置，逐项更新声明、源码和指纹。不同 Windows 和 Python 安装的运行库可能不同，不能直接沿用本次二进制核查结果。

## 源码与构建资料索引

|范围|实际取得的资料|仍需核对|
|---|---|---|
|Qt 6.12.1|9 个模块的官方源码，另有 pyside-setup（含 Shiboken）和 qt5-v6.12.1 的构建配置。模块使用 Qt 官方 SHA-256 复核。见各包 CMakeLists.txt、setup.py 与 coin/provisioning。|核实 wheel 的供应方补丁和具体构建环境。不要把 Qt 6.12.0 的说明当作本版 DLL 版本。|
|Qt FFmpeg|9.0.2、zlib 1.3.1，qt5-6.12.1/coin/provisioning/common/windows/install-ffmpeg-msvc.ps1 及 shared/ffmpeg_config_options.txt。|按 FFmpeg-dll.txt 的实际配置检查补丁和依赖，未重编验证。|
|PyAV|PyAV v19.1.0、pyav-ffmpeg 9.1-2、FFmpeg 9.1。归档内含 .github/workflows/build-ffmpeg.yml、scripts/pkg.py 和 patches/ffmpeg.patch。Windows 构建依赖按 pyav-vendor.json 的 18 项核对，18 项均已取得并校验。|原下载已失效。已从 PyFigures 固定提交找回 bwlame 4.1.0，哈希与上游脚本一致，见 sources.json 和 bwlame-LICENSE.txt。补丁把 x264/x265 从 GPL 列表移至 VERSION3 列表，未改变两库自身授权。需复核组合许可或使用可复建的合规构建。|
|Gyan FFmpeg|FFmpeg 提交 74e4393595cf2b5857f0da925c4e0dd74ea306e5、Gyan-README.txt、FFmpeg-buildconf.txt。gyan-libraries.csv 将 86 项外部库逐一关联到上游参考源码。x264 经合成帧实编码核为 r3223 0480cb0。|参考源码不等于完整对应源码。缺供应方构建脚本、补丁、包修订和部分静态传递依赖的版本，对照配置还需核实 GnuTLS、GMP、fontconfig、libxml2 等。libbs2b 仅取得 Debian 重打包版本。需要供应方精确构建树或自行从完整锁定源重建并回归。|
|运行库|CPython、PyInstaller、OpenSSL、libffi、Mesa、LLVM、GCC、MinGW-w64、libiconv 和两版 zlib 的参考源码。|已附 MSYS2 GCC 16.2.0-7、winpthreads r598、libiconv 1.19.1-1、zlib 1.4-2 的源码包与构建资料。历史候选 1a99f8514 仅留作参考。核对完整构建环境及 NumPy 内嵌运行库。|
|微软组件|DirectML 1.15.4 的微软 NuGet 许可及声明。包内 DLL 与 NuGet x64 DLL 的六个 PE 节内容相同，整文件签名区域不同。|确认 DirectML 与 GPL 程序的组合分发依据，核对发行方的 VC 运行库与 UCRT REDIST 权利。必要时将相应依赖改为系统提供或另选依赖并复测。|

## 发布前

核实所有静态、动态和内嵌依赖的原始声明及对应源码，补齐实际编译、安装、修改所需资料。不要只提供下载脚本或上游首页。按 [GPLv3 第 6 条](https://opensource.org/license/gpl-3-0) 和 [LGPLv3 第 4 条](https://opensource.org/license/lgpl-3-0) 在相同下载位置提供可免费取得的匹配源码，保留替换兼容库和调试修改的能力。核对品牌原件授权凭据和二进制发布范围。取得项目所有者确认后方可对外发布。以上脚本没有上传步骤。
