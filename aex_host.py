"""Session-only AEX host. Project JSON carries a fingerprint and numbers, never code."""

import hashlib
import os
import re
import struct
import sys
from dataclasses import dataclass
from pathlib import Path

import frei0r_host
import plugin_probe

ENTRIES = [
    b"entryPointFunc",
    b"EntryPointFunc",
    b"MainEntry",
    b"EffectMain",
    b"main",
    b"PluginMain",
    b"FilterMain",
    b"PluginDataEntryFunction",
]
_active = {}
MODES = ("clip", "linear", "smooth", "in", "out")


@dataclass(frozen=True)
class Parameter:
    index: int
    kind: int
    low: float
    high: float
    default: float
    name: str
    choices: tuple = ()


@dataclass(frozen=True)
class Plugin:
    path: Path
    digest: str
    controls: dict
    transition: bool
    changed: bool


def validate(fx):
    if (
        not isinstance(fx, dict)
        or fx.keys() != {"sha256", "params"}
        or not isinstance(fx["sha256"], str)
        or not re.fullmatch("[0-9a-f]{64}", fx["sha256"])
        or not isinstance(fx["params"], dict)
        or len(fx["params"]) > 255
        or any(
            not isinstance(k, str)
            or not re.fullmatch("[1-9][0-9]{0,2}[xy]?", k)
            or int(k.rstrip("xy")) > 255
            or type(v) not in (float, int)
            or not -1e12 <= v <= 1e12
            for k, v in fx["params"].items()
        )
    ):
        raise ValueError("AEX 需要有效的文件指纹和数值参数")


def extended(doc):
    return any(
        "aex" in c
        or "aex" in c.get("transition_out", {})
        or extended(c.get("children", []))
        for c in doc
    )


def active(fx):
    return _active.get(fx["sha256"]) if fx else None


def title(fx):
    plugin = active(fx)
    return "AEX · " + (plugin.path.stem if plugin else fx["sha256"][:8])


def _adapter():
    root = Path(__file__).resolve().parent
    path = (
        root if getattr(sys, "frozen", False) else root / "build/native"
    ) / "lilier_aex.dll"
    if not path.is_file():
        raise ValueError("缺少原生宿主，请先运行 ./lilier.ps1 native")
    return path


def _filter(digest, fps, at, length, mode, params):
    config = struct.pack("<iiii", fps, at, length, mode)
    for key, value in params.items():
        # The high byte selects one component of a percentage point.
        axis = {"x": 1, "y": 2}.get(key[-1], 0)
        config += struct.pack("<id", int(key.rstrip("xy")) + 256 * axis, value)
    return "frei0r=filter_name=lilier_aex:filter_params=" + digest + config.hex()


def entry_index(data):
    # Some Adobe effects publish their entry point only at registration time.
    # Only the render child can perform registration after user confirmation.
    i = data.find(b"MIB84668")
    if i >= 0:
        entry = data[i + 16 : i + 80].split(b"\0")[0]
        kind = data.rfind(b"MIB8dnik", 0, i)
        if kind >= 0 and data[kind + 16 : kind + 20] != b"TKFe":
            raise ValueError("此模块不是画面效果，无法作为滤镜调用")
        if entry in ENTRIES[:-1] and (kind >= 0 or entry in ENTRIES[:4]):
            return ENTRIES.index(entry)
    if b"PluginDataEntryFunction\0" in data:
        return ENTRIES.index(b"PluginDataEntryFunction")
    raise ValueError("未找到支持的 x64 效果入口")


def probe(path, digest):
    """Only after confirmation in the local UI. Never called during project load."""
    path = Path(path).resolve(strict=True)
    size = path.stat().st_size
    if path.suffix.lower() != ".aex" or not 0 < size <= plugin_probe.MAX_SIZE:
        raise ValueError("需要 64 位 Windows .aex 文件")
    with path.open("rb") as file:
        if plugin_probe.inspect_pe(file, size)[0] != "x64":
            raise ValueError("仅支持 Windows x64 插件")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("文件与搜索记录不符，请重新搜索后确认")
    entry = entry_index(data)
    dll = _adapter()
    target = frei0r_host.directory() / dll.name
    if not target.exists():
        with target.open("xb") as file:
            file.write(dll.read_bytes())
    if target.read_bytes() != dll.read_bytes():
        raise ValueError("原生宿主已更改，请重新启动编辑器")
    os.environ["LILIER_AEX_" + digest] = str(entry) + str(path)
    return [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-f",
        "lavfi",
        "-i",
        "testsrc2=s=160x90:r=30,format=rgba,trim=end_frame=3",
        "-vf",
        _filter(digest, 30, 0, 3, -1, {}),
        "-f",
        "null",
        "-",
    ]


def _label(value):
    raw = bytes.fromhex(value)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("gb18030", "replace")


def finish(path, digest, code, log):
    lines = log.decode("utf-8", "replace").splitlines()
    if code:
        if "LoadLibrary error 126" in lines:
            raise ValueError(
                "缺少插件所需的依赖库。请检查原安装程序，单独复制 AEX 无法解决。"
            )
        if "Lilier: private host callback" in lines:
            raise ValueError("插件依赖当前未实现的宿主内部接口，移动文件无法解决。")
        reason = next((x for x in reversed(lines) if x.startswith("Lilier: ")), "")
        stage = re.search(r"cmd=(\d+) error=(\d+)", reason)
        if stage:
            where = {
                "1": "初始化",
                "4": "参数注册",
                "5": "序列初始化",
                "11": "渲染",
                "23": "预渲染",
                "24": "智能渲染",
            }.get(stage[1], "试算")
            raise ValueError(f"插件在{where}阶段返回错误 {stage[2]}，未应用。")
        if "unsupported suite" in reason:
            raise ValueError(
                "插件需要尚未支持的接口 " + reason.split("unsupported suite ")[-1][:96]
            )
        raise ValueError(f"插件试算失败（{code & 0xFFFFFFFF:#x}） {reason[:130]}")
    # Continuum AE 16 sometimes returns success with only the text "This filter
    # is not supported in this host." Match the changed-pixel mask of that
    # message on all three fixed 160x90 test frames, never on project footage.
    if (
        lines.count("LC_MASK f74b6357") == 3
        and lines.count("LC_FRAME 3488400 486") == 3
    ):
        raise ValueError("插件返回了“不支持当前宿主”的提示画面，已停止应用。")
    controls, frames = {}, []
    points = {}
    for line in lines:
        if line.startswith("LC_PARAM "):
            _, i, kind, lo, hi, default, name = line.split(" ", 6)
            name, _, options = name.partition(" ")
            choices = tuple(_label(options).split("|")) if options else ()
            item = Parameter(
                int(i),
                int(kind),
                float(lo),
                float(hi),
                float(default),
                _label(name) or "参数 " + i,
                choices if len(choices) == float(hi) else (),
            )
            if (
                0 < item.index < 256
                and item.low <= item.default <= item.high
                and item.name.casefold() != "placeholder"
            ):
                controls[i] = item
        elif line.startswith("LC_POINT "):
            _, i, x, y, name = line.split(" ", 4)
            for axis, value in zip("xy", (x, y)):
                if 0 <= float(value) <= 100:
                    points[i + axis] = Parameter(
                        int(i),
                        6,
                        0,
                        100,
                        float(value),
                        f"{_label(name)} {axis.upper()} (%)",
                    )
        elif line.startswith("LC_FRAME "):
            frames.append(tuple(map(int, line.split()[1:])))
    controls.update(points)
    if (
        len(frames) != 3
        or any(len(frame) != 2 for frame in frames)
        or not any(a for a, _ in frames)
    ):
        raise ValueError("未得到三帧有效的试算结果，暂不支持此插件")
    wipe = "1" in controls and controls["1"].name == "Completion"
    if wipe and not (frames[0][0] == 160 * 90 * 255 > frames[1][0] > frames[2][0] == 0):
        raise ValueError("转场的起点、中点或终点透明度异常，暂不支持")
    plugin = Plugin(
        Path(path), digest, controls, wipe, any(delta for _, delta in frames)
    )
    _active[digest] = plugin
    return plugin


def render(fx, fps, at, length, ease=None):
    validate(fx)
    plugin = active(fx)
    if not plugin or not plugin.path.is_file():
        raise ValueError(
            "AEX 未授权或离线，请在「效果 → 插件检查」试算同一文件，或移除效果"
        )
    if ease and not plugin.transition:
        raise ValueError("插件未通过双片段转场测试")
    for key, value in fx["params"].items():
        p = plugin.controls.get(key)
        if (
            not p
            or not p.low <= value <= p.high
            or (p.kind in (1, 4, 5, 7) and value != int(value))
            or (ease and key == "1")
        ):
            raise ValueError("AEX 参数无效或超出插件范围")
    return _filter(
        plugin.digest, fps, at, length, MODES.index(ease or "clip"), fx["params"]
    )
