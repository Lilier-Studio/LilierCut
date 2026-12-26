"""Portable effect stacks: relative keyframes, no paths or executable expressions."""

import json
from pathlib import Path

import core
import effects


def pack(clip):
    if not clip["fx"]:
        raise ValueError("请先添加画面效果")
    out = {"fx": [], "src": 0, "kind": "video"}
    core.paste_effects(out, clip, None, "replace")
    effects.promote(out)
    return {
        "version": 1,
        **{k: v for k, v in out.items() if k in ("fx", "keys", "intervals", "curves")},
    }


def unpack(data):
    if (
        not isinstance(data, dict)
        or data.get("version") != 1
        or data.keys() - {"version", "fx", "keys", "curves", "intervals"}
        or not isinstance(data.get("fx"), list)
        or not data["fx"]
    ):
        raise ValueError("无效的效果预设")
    c = {**data, "src": 0, "kind": "video"}
    effects.validate_stack(c)
    allowed = effects.bindings(c).keys()
    for key in ("keys", "intervals", "curves"):
        table = c.get(key, {})
        if not isinstance(table, dict) or table.keys() - allowed:
            raise ValueError("预设只能包含效果参数动画")
    core.validate_keys(c)
    for table in c.get("intervals", {}).values():
        if any(str(int(number)) != number for number in table):
            raise ValueError("无效的预设帧号")
    return c


def store(path, clip):
    path = Path(path)
    if path.suffix.lower() != ".lilierfx":
        path = Path(str(path) + ".lilierfx")
    data = pack(clip)
    unpack(data)
    with path.open("x", encoding="utf8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return path


def load(path):
    with Path(path).open("rb") as f:
        raw = f.read(2**20 + 1)
    if len(raw) > 2**20:
        raise ValueError("预设超过 1 MiB")
    try:
        return unpack(json.loads(raw.decode("utf-8-sig")))
    except (TypeError, KeyError, RecursionError, UnicodeError) as e:
        raise ValueError("无法读取效果预设，请检查文件") from e


def choose(w, save=False):
    from PySide6.QtWidgets import QFileDialog

    if w.line.drag or w.view.origin or not w.d:
        return
    doc, selected = w.d, w.selection()
    dialog = QFileDialog.getSaveFileName if save else QFileDialog.getOpenFileName
    path = dialog(
        w,
        "另存效果组合" if save else "追加效果组合",
        "",
        "Lilier Cut 效果预设 (*.lilierfx)",
    )[0]
    if not path or w.d is not doc or w.selection() != selected:
        return
    try:
        if save:
            dest = store(path, w.d[w.i])
            w.note("已保存效果组合 " + dest.name)
        else:
            source = load(path)
            if w.apply(
                "attributes", source=source, channels=["fx"], effect_mode="append"
            ):
                w.note(
                    f"已向 {len(selected)} 个片段追加 {len(source['fx'])} 个效果 · " + w.hint("undo", "撤销")
                )
                if len(selected) == 1:
                    w.effectPanel.reveal()
    except FileExistsError:
        w.note("预设已存在，请另选新文件名")
    except (ValueError, OSError) as e:
        w.note("效果预设操作失败 · " + str(e))
