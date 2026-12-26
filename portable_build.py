"""Build the local Windows trial archive. No uploads or system changes."""

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from importlib import metadata
from pathlib import Path

from launch_ui import VERSION

ROOT = Path(__file__).resolve().parent
STAGE = ROOT / ".lab" / "portable-build"


def archive_path(edition, system_runtime=False):
    if edition not in ("Community", "Official"):
        raise ValueError(edition)
    flavor = "-SystemVC" if system_runtime else ""
    return ROOT / "dist" / f"LilierCut-{VERSION}-{edition}{flavor}-Windows-x64.zip"


ARCHIVE = archive_path("Community")
FACE_MODEL = Path("_internal/cv2/data/haarcascade_frontalface_default.xml")
VC_HELPER = Path("检查并安装依赖.cmd")


def keep_cascade(path):
    # finishing.faces reads just this detector. Do not distribute other wheel data.
    return not path.match("cv2/data/*.xml") or path == FACE_MODEL


# The editor uses PyAV/Qt and the CLI for media I/O. OpenCV is only used
# for image processing. Keep its separate video backend out of this package.
EXCLUDE = {
    "qt6virtualkeyboard.dll",
    "qtvirtualkeyboardplugin.dll",
    "opencv_videoio_ffmpeg4120_64.dll",
}
PACKAGES = (
    "av",
    "flatbuffers",
    "glcontext",
    "moderngl",
    "mpmath",
    "numpy",
    "onnxruntime-directml",
    "opencv-python-headless",
    "packaging",
    "psutil",
    "pyinstaller",
    "pyside6-essentials",
    "pyside6-addons",
    "shiboken6",
    "sympy",
)


def sha256(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def media_tools():
    tool = shutil.which("ffmpeg.exe")
    if not tool:
        raise RuntimeError("Install the Gyan 9.1 full build before packaging")
    folder = Path(tool).resolve().parent
    readme = (folder.parent / "README.txt").read_text("utf-8")
    if (
        "Version: 9.1-full_build-www.gyan.dev" not in readme
        or "74e4393595" not in readme
    ):
        raise ValueError("Review new FFmpeg build sources and notices before packaging")
    for name in ("ffmpeg", "ffprobe"):
        path = folder / (name + ".exe")
        version = subprocess.check_output([str(path), "-version"], encoding="utf-8")
        if not version.startswith(name + " version 9.1-full_build-www.gyan.dev "):
            raise ValueError("Mismatched tool " + name)
        if "--enable-nonfree" in version or "--enable-whisper" not in version:
            raise ValueError("Unexpected FFmpeg options")
    return folder


def notices(out, tools, app, edition):
    qt = metadata.version("pyside6-essentials")
    series = qt.rsplit(".", 1)[0]
    folder = out / "licenses"
    for name in (
        "LICENSE",
        "BRAND.md",
        "THIRD_PARTY_NOTICES.md",
        "THIRD_PARTY_FEEDBACK.md",
        "DISTRIBUTION.md",
    ):
        shutil.copyfile(ROOT / name, out / name)
    folder.mkdir()
    for pattern in ("COPYING.*", "*.txt", "*.json", "*.csv"):
        for item in (ROOT / "legal").glob(pattern):
            shutil.copyfile(item, folder / item.name)
    for name in ("LICENSE", "README.txt"):
        shutil.copyfile(tools.parent / name, folder / ("FFmpeg-" + name))
    shutil.copyfile(ROOT / "LICENSE", folder / "COPYING.GPLv3")
    config = subprocess.check_output(
        [tools / "ffmpeg.exe", "-buildconf"], stderr=subprocess.STDOUT
    )
    (folder / "FFmpeg-buildconf.txt").write_bytes(config)
    shutil.copyfile(Path(sys.base_prefix) / "LICENSE.txt", folder / "Python.txt")
    lines = [
        f"Lilier Cut {VERSION} · {edition} · Windows x64 · 本地候选包",
        "源码来自利莉尔文化传媒有限公司 · 作者：利莉尔Lilier",
        "GPL-3.0-only · 无担保。代码见 LICENSE，品牌和署名图见 BRAND.md。",
        "请完整解压后打开 LilierCut.exe。请保留两个命令行工具、_internal 和 licenses。",
        "无需安装 Python 或配置 PATH。语音转文字和人声分离模型按需下载，云端功能需另配服务。",
        "本次审查仍有缺项，未公开发布。详见 THIRD_PARTY_NOTICES.md 和 DISTRIBUTION.md。",
        "",
        "FFmpeg / ffprobe 9.1 full (Gyan), GPLv3, unmodified separate executables",
        "https://www.gyan.dev/ffmpeg/builds/",
        "https://github.com/FFmpeg/FFmpeg/commit/74e4393595",
        "See licenses/FFmpeg-README.txt for the upstream build details.",
        "Qt / PySide6 / Shiboken, LGPLv3, dynamically loaded from _internal.",
        f"https://download.qt.io/official_releases/qt/{series}/{qt}/single/",
        f"https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-{qt}-src/",
        "https://www.qt.io/development/open-source-lgpl-obligations",
        "https://ffmpeg.org/legal.html",
        "Partial source inventory: licenses/sources.json. See DISTRIBUTION.md for gaps.",
        "允许按适用许可替换对应动态库、重新链接及为调试这些修改而进行逆向工程。",
        "Replace compatible libraries in _internal with the editor closed. Keep the filenames.",
        "ONNX Runtime and OpenCV third-party notices are in _internal/onnxruntime and _internal/cv2.",
        f"Python {sys.version.split()[0]}  https://www.python.org/downloads/source/",
    ]
    for name in PACKAGES:
        dist = metadata.distribution(name)
        lines.append(
            f"{name} {dist.version}  https://pypi.org/project/{name}/{dist.version}/"
        )
        for item in dist.files or ():
            if (
                "/sboms/" in str(item)
                and item.name.endswith(".spdx.json")
                and "-tools-" not in item.name
            ):
                shutil.copyfile(dist.locate_file(item), folder / item.name)
            if ".dist-info/" in str(item) and re.match(
                r"^(license\b|copying|authors|notice)", item.name, re.IGNORECASE
            ):
                if item.name.startswith("LicenseRef-Qt-Commercial"):
                    continue
                shutil.copyfile(
                    dist.locate_file(item), folder / (name + "-" + item.name)
                )
    for source in ("av.libs", "PySide6"):
        import ctypes

        lib = ctypes.CDLL(str(next((app / "_internal" / source).glob("avutil-*.dll"))))
        for key in ("av_version_info", "avutil_license", "avutil_configuration"):
            fun = getattr(lib, key)
            fun.restype = ctypes.c_char_p
            lines.append(f"{source} FFmpeg {key}  {fun().decode()}")
    (out / "README.txt").write_text("\n".join(lines) + "\n", encoding="utf-8-sig")


def select_runtime(files, lock, system_runtime):
    if not system_runtime:
        return lock
    # Skip optional PyInstaller discoveries before matching hashes. Another
    # machine need not have the original developer's VC/UCRT files at all.
    omitted = {
        n.lower()
        for n, record in lock.items()
        if record["component"] == "Microsoft runtime"
    }
    if len(omitted) != 57:
        raise ValueError("Review runtime inventory")
    for path in list(files):
        if path.as_posix().lower() in omitted:
            del files[path]
    return {n: rec for n, rec in lock.items() if n.lower() not in omitted}


def validate_files(files, edition, system_runtime=False):
    assets = {
        "_internal/assets/credits/lilier.svg",
        "_internal/assets/launch/portrait.jpg",
    }
    if edition == "Official":
        assets.add("_internal/assets/launch/company.png")
    found = {
        p.as_posix()
        for p in files
        if "assets" in p.parts or p.name.lower() in ("portrait.jpg", "company.png")
    }
    if found != assets:
        raise ValueError(f"Unexpected artwork for {edition}: {found ^ assets}")
    for p in files:
        if p.suffix.lower() in (
            ".lilier",
            ".env",
            ".pem",
            ".key",
            ".log",
            ".ttc",
            ".ttf",
            ".otf",
            ".woff",
            ".woff2",
            ".onnx",
        ):
            raise ValueError(f"Unexpected private data, font or model: {p}")
    # Only enforce at packaging time. Never check or repair libraries on startup.
    lock = json.loads((ROOT / "legal/windows-x64.json").read_text("utf-8"))
    lock = select_runtime(files, lock, system_runtime)
    native = {
        p.as_posix(): sha256(path)
        for p, path in files.items()
        if p.suffix.lower() in (".dll", ".pyd", ".exe")
        and p.as_posix()
        not in {
            "LilierCut.exe",
            "_internal/lilier_frames.dll",
            "_internal/lilier_aex.dll",
        }
    }
    changes = sorted(
        n
        for n in native.keys() | lock.keys()
        if native.get(n) != lock.get(n, {}).get("sha256")
    )
    if changes:
        raise ValueError(f"Review native dependencies before packaging: {changes}")
    if FACE_MODEL not in files or not all(map(keep_cascade, files)):
        raise ValueError("Unexpected OpenCV classifier data")
    if (
        sha256(files[FACE_MODEL])
        != json.loads((ROOT / "legal/opencv-data.json").read_text("utf-8"))[
            FACE_MODEL.name
        ]["sha256"]
    ):
        raise ValueError("Review changed OpenCV face detector")
    return lock


def use_system_runtime(files, dest, lock):
    """Work on staged copies only, after the unmodified wheel hashes were checked."""
    from system_vc import use_system_msvcp

    helper = dest / VC_HELPER
    helper.write_text(
        (ROOT / "install_vc.cmd").read_text(encoding="utf-8-sig"),
        encoding="utf-8",
        newline="\r\n",
    )
    files[VC_HELPER] = helper
    manifest = dest / "licenses/windows-x64.json"
    for name in ("_core/_multiarray_umath", "fft/_pocketfft_umath"):
        rel = Path(f"_internal/numpy/{name}.cp313-win_amd64.pyd")
        source = files[rel]
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        use_system_msvcp(source, target)
        files[rel] = target
        record = lock[rel.as_posix()]
        record["wheel_sha256"] = record["sha256"]
        record["sha256"] = sha256(target)
    manifest.write_text(
        json.dumps(lock, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    readme = dest / "README.txt"
    prefix = (
        "SystemVC 测试版 · Windows 10/11 x64。此包不附带 VC/UCRT 运行库。\n"
        f"首次使用可双击「{VC_HELPER}」。已有运行库可直接双击 LilierCut.exe。\n"
        "检查在本地完成。需要安装时选择 Y，由 WinGet 打开微软安装程序。选 N 取消。\n"
        "没有 WinGet 或安装未完成时，可选择从微软官网下载并运行 x64 安装包。\n"
        "缺少 MSVCP140 或 VCRUNTIME140 等组件时，请从微软安装最新的 Visual C++ v14 x64 运行库。\n"
        "https://learn.microsoft.com/zh-cn/cpp/windows/latest-supported-vc-redist/\n"
        "NumPy 2.2.6 的 _multiarray_umath 和 _pocketfft_umath 改为链接系统 MSVCP140.dll。\n"
        "本包仍含 DirectML，第三方分发核验未完成。\n\n"
    )
    readme.write_text(prefix + readme.read_text("utf-8-sig"), encoding="utf-8-sig")


def build(edition="Community", system_runtime=False):
    target = archive_path(edition, system_runtime)
    tools = media_tools()
    app = STAGE / "dist/LilierCut"
    if not (app / "LilierCut.exe").is_file():
        raise FileNotFoundError(app)
    target.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=STAGE) as tmp:
        dest = Path(tmp) / "LilierCut"
        # Filter files while archiving. Don't remove anything from the source build.
        dest.mkdir()
        for name in ("ffmpeg.exe", "ffprobe.exe"):
            shutil.copyfile(tools / name, dest / name)
        notices(dest, tools, app, edition)
        files = {
            p.relative_to(app): p
            for p in app.rglob("*")
            if p.is_file()
            and p.name.lower() not in EXCLUDE
            and not p.match("onnxruntime/datasets/*.onnx")
            and keep_cascade(p.relative_to(app))
        }
        files.update({p.relative_to(dest): p for p in dest.rglob("*") if p.is_file()})
        lock = validate_files(files, edition, system_runtime)
        if system_runtime:
            use_system_runtime(files, dest, lock)
        archive = Path(tmp) / target.name
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=5) as z:
            hashes = []
            for rel, path in sorted(files.items()):
                z.write(path, "LilierCut/" + rel.as_posix())
                hashes.append(f"{sha256(path)}  {rel.as_posix()}\n")
            z.writestr("LilierCut/SHA256SUMS.txt", "".join(hashes))
        print(target.name, len(files), sha256(archive), flush=True)
        archive.replace(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "edition", choices=("Community", "Official"), nargs="?", default="Community"
    )
    parser.add_argument("--system-vc", action="store_true")
    args = parser.parse_args()
    build(args.edition, args.system_vc)
