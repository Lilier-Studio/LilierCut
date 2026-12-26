import json, subprocess
from pathlib import Path
from datetime import datetime

lines = [
    """# 候选依赖登记

GitHub API 的 SPDX 只是仓库级线索，可能忽略例外、多许可证和子目录。日期为 pushed_at 的 UTC 日期，不能证明持续维护。构建入口来自目录，未逐一编译。Git 记录含浅克隆和稀疏克隆。许可证文本按对应提交保存在本地 .lab 仓库中。未经复核不得打包这些依赖。

来源|提交|推送日|API 标记|本地声明或首行|构建线索
---|---|---|---|---|---"""
]
for u in Path("repos.txt").read_text().splitlines():
    n = u.split("/")[-1]
    j = json.loads(Path(".lab/" + n + ".json").read_text(encoding="utf8"))
    for prefix in ["part-", "retry-", ""]:
        p = Path(".lab") / (prefix + n)
        if (p / ".git").exists():
            rev = subprocess.run(
                ["git", "-C", str(p), "rev-parse", "--verify", "HEAD"],
                capture_output=True,
                text=True,
            )
            if rev.returncode == 0:
                break
    sha = rev.stdout.strip()
    docs = [x for x in p.iterdir() if x.name.lower().startswith(("license", "copying"))]
    lic = ", ".join(x.name for x in docs)
    if docs and docs[0].is_file():
        lic += " " + docs[0].read_text(
            encoding="utf8", errors="ignore"
        ).strip().splitlines()[0][:65].replace("|", "/")
    build = ", ".join(
        x.name
        for x in p.iterdir()
        if x.name
        in [
            "CMakeLists.txt",
            "configure",
            "configure.ac",
            "meson.build",
            "Makefile",
            "Makefile.am",
            "Cargo.toml",
            "pyproject.toml",
            "package.json",
            "setup.py",
            "bootstrap",
        ]
    )
    lines.append(
        f"[{n}]({u})|[{sha[:8]}]({u}/tree/{sha})|{j['pushed_at'][:10]}|{(j['license'] or {}).get('spdx_id', '待查')}|{lic or '需按文件确认'}|{build or '见子项目'}"
    )
lines.append("""
运行时使用 Python 3.13、PySide6 6.12.1、Qt Multimedia 自带库及外部 Gyan FFmpeg 9.1 full。构建用 PyInstaller，测试用 psutil。需逐项检查 Qt 模块、插件、FFmpeg 编译选项、x264、编码专利与地区要求。分进程调用本身不能确定许可兼容性。Shotcut 包只作实验，MLT COPYING 为 LGPL 2.1，CMake 默认允许 GPL 组件，OpenFX 模块 YML 标 GPLv2。Natron 和编辑器代码未移植。不得推断 VLC 整仓与 libVLC 文件许可相同。根项目暂不指定许可证。

对外分发前建立成品 SBOM，保留版权及许可、构建配置、对应源码和替换库说明，并复核素材授权。当前目录版仅供本机测试。""")
Path("LICENSE_AUDIT.md").write_text("\n".join(lines), encoding="utf8")
