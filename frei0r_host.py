"""Opt-in, session-local frei0r filter loading in FFmpeg, never in the editor."""

import hashlib
import os
from pathlib import Path
import re
import tempfile

_folder = None
_loaded = {}
_names = {}
MAX_SLOTS = 8


def identify(path):
    path = Path(path).resolve(strict=True)
    if (
        path.suffix.lower() != ".dll"
        or not path.is_file()
        or not 0 < path.stat().st_size <= 64 * 1024**2
    ):
        raise ValueError("请选择独立的 Windows frei0r 滤镜 DLL（最多 64 MiB）")
    data = path.read_bytes()
    if not data.startswith(b"MZ") or any(
        name not in data
        for name in (b"f0r_init", b"f0r_get_plugin_info", b"f0r_update")
    ):
        raise ValueError("未找到 frei0r 单输入滤镜接口")
    return hashlib.sha256(data).hexdigest(), data


def directory():
    global _folder
    if _folder is None:
        _folder = tempfile.TemporaryDirectory(
            prefix="lilier-fx-", ignore_cleanup_errors=True
        )
    os.environ["FREI0R_PATH"] = _folder.name
    return Path(_folder.name)


def enable(path, expected):
    """Explicit local trust decision. Never call in response to project data."""
    digest, data = identify(path)
    if digest != expected:
        raise ValueError("确认后文件发生变化，请重新选择")
    name = "lc" + digest
    target = directory() / (name + ".dll")
    if digest not in _loaded:
        with target.open("xb") as file:
            file.write(data)
    _loaded[digest] = target
    _names[digest] = Path(path).stem


def stack(c):
    value = c.get("frei0r")
    if value is None:
        return []
    if isinstance(value, dict):
        return [dict(value, enabled=True)]
    return value


def name(digest):
    return _names.get(digest, digest[:12] + "…")


def packed(rows):
    if not rows:
        return None
    if len(rows) == 1 and rows[0]["enabled"]:
        return dict(sha256=rows[0]["sha256"], params=rows[0]["params"])
    return rows


def extended(doc):
    return any(
        isinstance(c.get("frei0r"), list) or extended(c.get("children", []))
        for c in doc
    )


def validate(c):
    if "frei0r" not in c:
        return
    value = c["frei0r"]
    if isinstance(value, dict) and value.keys() != {"sha256", "params"}:
        raise ValueError("单滤镜格式无效")
    rows = stack(c)
    if (
        c["kind"] in ("audio", "sound")
        or not isinstance(rows, list)
        or not 1 <= len(rows) <= MAX_SLOTS
    ):
        raise ValueError("每个画面可使用 1–8 个外部滤镜")
    for fx in rows:
        if (
            not isinstance(fx, dict)
            or fx.keys() != {"sha256", "params", "enabled"}
            or type(fx["enabled"]) is not bool
            or not isinstance(fx["sha256"], str)
            or not re.fullmatch("[0-9a-f]{64}", fx["sha256"])
            or not isinstance(fx["params"], list)
            or len(fx["params"]) > 32
            or any(type(v) not in (int, float) or not 0 <= v <= 1 for v in fx["params"])
        ):
            raise ValueError("需要有效的插件摘要及最多 32 个 0–1 的数值参数")


def filters(c):
    validate(c)
    result = []
    for i, fx in enumerate(stack(c), 1):
        if fx["enabled"]:
            try:
                result.extend(_filter(fx))
            except (OSError, ValueError) as exc:
                raise ValueError(
                    f"第 {i} 个滤镜未授权或已更改。请重新授权、旁路或移除。"
                ) from exc
    return result


def _filter(fx):
    path = _loaded.get(fx["sha256"])
    if (
        not path
        or os.environ.get("FREI0R_PATH") != str(path.parent)
        or not path.is_file()
        or hashlib.sha256(path.read_bytes()).hexdigest() != fx["sha256"]
    ):
        raise ValueError(
            "插件未授权或已更改。请在「效果 → frei0r 滤镜」确认同一 DLL，或移除此效果。"
        )
    params = "|".join(str(x) for x in fx["params"])
    return [
        "format=rgba",
        "frei0r=filter_name="
        + path.stem
        + (":filter_params=" + params if params else ""),
    ]
