"""Source edition bootstrap. Standard library only until isolated setup is ready."""

import hashlib
import json
import os
import shutil
import subprocess as sp
import sys
import tempfile
import urllib.request
import venv
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENV = ROOT / ".runtime"
PY = ENV / "Scripts/python.exe"
LOCK = ROOT / "requirements-source.txt"
GYAN = ROOT / "legal/gyan-origin.json"
MARK = ENV / "ready.json"
NATIVE = ROOT / "build/native"


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def fetch(info, path, progress):
    h = hashlib.sha256()
    with (
        urllib.request.urlopen(info["url"], timeout=30) as response,
        path.open("xb") as out,
    ):
        if not response.geturl().startswith("https://"):
            raise ValueError("上游未使用 HTTPS")
        while block := response.read(512 * 1024):
            h.update(block)
            out.write(block)
            progress(out.tell())
    if h.hexdigest() != info["sha256"]:
        raise ValueError("SHA-256 校验失败，已停止安装。请确认网络后重试。")


def find_tools(info):
    existing = shutil.which("ffmpeg.exe")
    for folder in [ENV / "media/bin", Path(existing).parent if existing else None]:
        if folder and all(
            (folder / name).is_file()
            and digest(folder / name) == info["contents"]["bin/" + name]
            for name in ("ffmpeg.exe", "ffprobe.exe")
        ):
            return folder
    return None


def install_media(info):
    with tempfile.TemporaryDirectory(dir=ENV) as tmp:
        path = Path(tmp) / "gyan.zip"
        fetch(
            info,
            path,
            lambda n: print(
                f"\r下载 FFmpeg 9.1 full  {n / 1048576:.1f} MB", end="", flush=True
            ),
        )
        print()
        with zipfile.ZipFile(path) as package:
            for name, expected in info["contents"].items():
                (entry,) = [n for n in package.namelist() if n.endswith("/" + name)]
                staged = Path(tmp) / name
                staged.parent.mkdir(exist_ok=True)
                with package.open(entry) as src, staged.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
                if digest(staged) != expected:
                    raise ValueError("FFmpeg 文件校验失败")
                target = ENV / "media" / name
                target.parent.mkdir(parents=True, exist_ok=True)
                staged.replace(target)
    return ENV / "media/bin"


def compile_native():
    compiler = ENV / "Lib/site-packages/ziglang/zig.exe"
    NATIVE.mkdir(parents=True, exist_ok=True)
    env = dict(
        os.environ,
        ZIG_LOCAL_CACHE_DIR=str(ENV / "zig-local"),
        ZIG_GLOBAL_CACHE_DIR=str(ENV / "zig-global"),
    )
    for name in ("frames", "aex"):
        print(f"正在本机编译 {name} …", flush=True)
        sp.run(
            [
                compiler,
                "cc",
                "-target",
                "x86_64-windows-gnu",
                "-shared",
                "-fno-exceptions",
                "-fno-rtti",
                "-O2",
                "-g0",
                "-lbcrypt",
                f"native/{name}.cpp",
                "-o",
                NATIVE / f"lilier_{name}.dll",
            ],
            env=env,
            cwd=ROOT,
            check=True,
        )


def fingerprint():
    files = [
        LOCK,
        GYAN,
        *sorted((ROOT / "native").glob("*.cpp")),
        *sorted((ROOT / "native").glob("*.h")),
    ]
    return [digest(p) for p in files]


def prepare():
    if sys.version_info[:2] != (3, 13) or sys.maxsize < 2**32:
        raise RuntimeError("请安装 CPython 3.13 x64 后重试。")
    info = json.loads(GYAN.read_bytes())
    hashes = fingerprint()
    try:
        state = json.loads(MARK.read_bytes())
        if (
            state["inputs"] == hashes
            and PY.is_file()
            and all(
                (NATIVE / f"lilier_{name}.dll").is_file() for name in ("aex", "frames")
            )
            and all(
                (Path(state["media"]) / name).is_file()
                for name in ("ffmpeg.exe", "ffprobe.exe")
            )
        ):
            return
    except (OSError, KeyError, TypeError, ValueError):
        pass
    media = find_tools(info)
    print(
        "利莉尔 Cut  /  首次配置或修复\n将从 PyPI 获取 Qt、PyAV、CPU 推理库及构建工具，存到当前目录的 .runtime。"
    )
    print(
        "复用本机匹配的 FFmpeg 9.1。"
        if media
        else "还将从 Gyan 的 GitHub 发行页获取 FFmpeg 9.1 full。"
    )
    print(
        "基础环境不下载 DirectML、驱动或 AI 模型。请预留约 4 GB，详见 SOURCE_RUN.md。"
    )
    if input("是否继续？ [Y] 继续  [N] 退出  ").strip().lower() != "y":
        raise SystemExit(2)
    MARK.unlink(missing_ok=True)
    if not PY.is_file():
        venv.create(ENV, with_pip=True)
    sp.run(
        [
            PY,
            "-I",
            "-m",
            "pip",
            "--isolated",
            "--disable-pip-version-check",
            "install",
            "--no-index",
            "--no-deps",
            "--require-hashes",
            "--only-binary=:all:",
            "-r",
            LOCK,
        ],
        check=True,
    )
    media = media or install_media(info)
    compile_native()
    sp.run(
        [
            PY,
            "-I",
            "-c",
            "import av, cv2, numpy, moderngl, psutil, onnxruntime; from PySide6 import QtWidgets, QtMultimedia; assert 'CPUExecutionProvider' in onnxruntime.get_available_providers()",
        ],
        check=True,
    )
    MARK.write_text(
        json.dumps({"inputs": hashes, "media": str(media)}), encoding="utf8"
    )


if __name__ == "__main__":
    try:
        prepare()
    except (
        OSError,
        ValueError,
        RuntimeError,
        sp.SubprocessError,
        zipfile.BadZipFile,
        KeyboardInterrupt,
    ) as exc:
        print(
            f"\n配置未完成。请检查网络、磁盘空间和目录写入权限，重新启动即可重试。\n{exc}"
        )
        raise SystemExit(1)
