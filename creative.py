"""Portable creative controls. Only fixed, local renderers emit FFmpeg syntax."""

import json
import re
from pathlib import Path

MOTIONS = {
    "none": "无动画",
    "fade": "淡入",
    "rise": "上浮",
    "slide": "从左滑入",
    "bounce": "弹落",
    "drift": "缓移",
}
EXITS = {
    "none": "无动画",
    "fade": "淡出",
    "sink": "下沉",
    "slide": "向右滑出",
    "bounce": "弹起",
    "drift": "缓移上浮",
}
STYLES = {
    "plain": "原色",
    "outline": "深色描边",
    "shadow": "投影",
    "plate": "墨色底板",
    "ice": "冰蓝外描边",
    "echo": "双色错位",
}
SOUNDS = {
    "click": "按键",
    "chime": "水晶提示",
    "impact": "低频冲击",
    "sweep": "转场上扬",
    "whoosh": "空气掠过",
    "ping": "水滴",
    "pulse": "双脉冲",
    "fall": "下坠",
}
# Row-major RGB transforms. Blend coefficients against the identity, preserving alpha.
LOOKS = {
    "amber": ("暖阳", (1.10, 0.06, 0, 0.02, 0.99, 0, 0, 0.04, 0.79)),
    "arctic": ("冰川", (0.78, 0.05, 0.02, 0, 0.98, 0.04, 0, 0.07, 1.10)),
    "film": ("旧胶片", (0.86, 0.22, 0.04, 0.06, 0.87, 0.04, 0.08, 0.13, 0.68)),
    "ink": ("银盐黑白", (0.24, 0.68, 0.08) * 3),
    "teal": ("青橙", (1.14, -0.04, -0.04, -0.06, 1.04, 0.08, -0.14, 0.15, 1.05)),
    "dusk": ("暮紫", (1.05, -0.05, 0.09, 0, 0.83, 0.06, 0.14, 0.01, 1.01)),
    "forest": ("松林", (0.86, 0.06, 0, 0.04, 1.05, 0.04, 0.03, 0.1, 0.78)),
    "vivid": ("鲜明", (1.18, -0.14, -0.04, -0.08, 1.12, -0.04, -0.08, -0.14, 1.22)),
}


def catalog():
    return dict(
        motion=MOTIONS,
        exit=EXITS,
        style=STYLES,
        sound=SOUNDS,
        look={k: v[0] for k, v in LOOKS.items()},
        ranges={
            "intro": [1, 600],
            "outro": [1, 600],
            "pitch": [-24, 24],
            "strength": [0, 100],
            "sound_length": [1, 1200],
        },
        plugins={
            "packs": "lilierpack/1",
            "native": "frei0r · 仅桌面逐次授权",
            "agent_dll": False,
        },
    )


def choice(key, table):
    if not isinstance(key, str) or key not in table:
        raise ValueError("模板编号无效")
    return key


def integer(v, lo, hi):
    if type(v) is not int or not lo <= v <= hi:
        raise ValueError(f"需要 {lo}–{hi} 的整数")
    return v


def validate(c):
    if any(
        k in c for k in ("entrance", "style", "intro", "exit", "outro", "exit_tail")
    ):
        if c["kind"] != "title":
            raise ValueError("文字效果仅用于文字图层")
        choice(c.get("entrance", "none"), MOTIONS)
        choice(c.get("style", "plain"), STYLES)
        integer(c.get("intro", 15), 1, 600)
        choice(c.get("exit", "none"), EXITS)
        integer(c.get("outro", 15), 1, 600)
        if "exit_tail" in c:
            integer(c["exit_tail"], 1, 600)
    if c["kind"] != "sound" and any(k in c for k in ("sound", "pitch")):
        raise ValueError("音色、音高仅用于合成音效")
    if c["kind"] == "sound":
        choice(c.get("sound"), SOUNDS)
        integer(c.get("pitch"), -24, 24)
        integer(c.get("total"), 1, 1200)
    if "look" in c:
        look = c["look"]
        if (
            c["kind"] in ("audio", "sound")
            or not isinstance(look, dict)
            or look.keys() != {"id", "strength"}
        ):
            raise ValueError("滤镜模板需要画面、模板编号和强度")
        choice(look["id"], LOOKS)
        integer(look["strength"], 0, 100)


def has_exit(doc):
    return any(
        "exit" in c
        or "outro" in c
        or "exit_tail" in c
        or has_exit(c.get("children", []))
        for c in doc
    )


def extended(doc):
    return any(
        c.get("kind") == "sound"
        or any(k in c for k in ("style", "intro", "entrance", "look"))
        or extended(c.get("children", []))
        for c in doc
    )


def filters(c):
    spec = c.get("look")
    if not spec or not spec["strength"]:
        return []
    ratio = spec["strength"] / 100
    matrix = LOOKS[spec["id"]][1]
    values = [(1 - ratio) * int(i % 4 == 0) + ratio * x for i, x in enumerate(matrix)]
    return [
        "format=rgba",
        "colorchannelmixer="
        + ":".join(
            f"{name}={v:.6f}"
            for name, v in zip("rr rg rb gr gg gb br bg bb".split(), values)
        ),
    ]


def typography(c, px, source):
    style = c.get("style", "plain")
    stroke = max(1, round(px * 0.046))
    gap = max(1, round(px * 0.065))
    extra = {
        "plain": "",
        "outline": f":borderw={stroke}:bordercolor=0x101420",
        "ice": f":borderw={stroke}:bordercolor=0x367AA9:shadowx={gap}:shadowy={gap}:shadowcolor=0x0C223B@0.9",
        "shadow": f":shadowx={gap}:shadowy={gap}:shadowcolor=black@0.8",
        "plate": f":box=1:boxcolor=0x101722@0.85:boxborderw={max(2, round(px * 0.18))}",
        "echo": f":shadowx={gap}:shadowy={-gap}:shadowcolor=0xEF5868@0.95:borderw={stroke}:bordercolor=0x478BBB",
    }[style]
    x, y, alpha = motion_expressions(c, px, source, "(w-text_w)/2", "(h-text_h)/2")
    if alpha:
        extra += ":alpha='" + "*".join(alpha) + "'"
    return f":x='{x}':y='{y}'" + extra


def motion_expressions(c, px, source, x, y):
    alpha = []
    motion = c.get("entrance", "none")
    if motion != "none":
        # Use the source frame so a seek or split cannot replay an entrance.
        t = f"min(1,(n+{source})/{c.get('intro', 15)})"
        remain = f"pow(1-{t},3)"
        if motion == "rise":
            y += f"+{px}*{remain}"
        elif motion == "slide":
            x += f"-{px * 2}*{remain}"
        elif motion == "bounce":
            y += f"-{px}*pow(1-{t},2)*cos({t}*9)"
        elif motion == "drift":
            x += f"-{px}*(1-{t})"
        alpha.append(f"{t}*{t}*(3-2*{t})")
    end = c.get("exit", "none")
    if end != "none":
        # Source-relative end stays fixed across seeks and partial renders.
        last = c["src"] + c["length"] + c.get("exit_tail", 0) - 1
        t = f"min(1,({last - source}-n)/{c.get('outro', 15)})"
        if end == "sink":
            y += f"+{px}*pow(1-{t},3)"
        elif end == "slide":
            x += f"+{px * 2}*pow(1-{t},3)"
        elif end == "bounce":
            y += f"-{px}*pow(1-{t},2)*cos({t}*9)"
        elif end == "drift":
            y += f"-{px}*(1-{t})"
        alpha.append(f"{t}*{t}*(3-2*{t})")
    return x, y, alpha


def oscillator(c, source, count, samples):
    # Evaluate from absolute sample index; no random phase or external sound files.
    span = c["total"] * samples
    pitch = 2 ** (c["pitch"] / 12)
    freq = f"(2*PI*{pitch:.10f}*ld(0))"
    voice = (
        {
            "click": "exp(-48*U)*(sin(1230*F)+.4*sin(2740*F))",
            "chime": "exp(-4.7*U)*(sin(784*F)+.54*sin(1175*F)+.26*sin(1571*F))",
            "impact": "exp(-6*U)*(sin((48+84*exp(-18*U))*F)+.4*exp(-22*U)*sin(175*F))",
            "sweep": "sin(PI*U)*(sin((160+740*U)*F)+.22*sin((240+1110*U)*F))",
            "whoosh": "pow(sin(PI*U),3)*sin((160+310*U)*F+6*sin(1271*F+3*sin(327*F)))",
            "ping": "exp(-7*U)*sin((910-380*exp(-20*U))*F)",
            "pulse": "(exp(-12*U)+exp(-16*abs(U-.38)))*sin(330*F)",
            "fall": "sin(PI*U)*sin((1060-490*U)*F)",
        }[c["sound"]]
        .replace("U", "ld(1)")
        .replace("F", freq)
    )
    expr = f"st(0,(n+{source * samples})/48000);st(1,(n+{source * samples})/{span});.34*min(1,ld(0)*900)*min(1,(1-ld(1))*80)*{voice}"
    return f"aevalsrc='{expr}':s=48000,atrim=end_sample={count * samples},aformat=channel_layouts=stereo"


def load_pack(path):
    """Only named, typed values. A pack cannot refer to media or executables."""
    p = Path(path)
    if p.suffix.lower() != ".lilierpack" or p.stat().st_size > 65536:
        raise ValueError("需要 64 KiB 以内的 .lilierpack")
    raw = json.loads(p.read_text("utf-8-sig"))
    if (
        not isinstance(raw, dict)
        or raw.keys() != {"version", "templates"}
        or type(raw["version"]) is not int
        or raw["version"] != 1
    ):
        raise ValueError("模板包格式不支持")
    rows = raw["templates"]
    if not isinstance(rows, dict) or not 1 <= len(rows) <= 64:
        raise ValueError("模板包需要 1–64 个模板")
    validate_templates(rows)
    return rows


def validate_templates(rows):
    for name, row in rows.items():
        if (
            not name.strip()
            or len(name) > 48
            or not name.isprintable()
            or not isinstance(row, dict)
        ):
            raise ValueError("无效的模板名称或内容")
        keys = {
            "title": {"entrance", "style", "intro"},
            "sound": {"sound", "pitch"},
            "look": {"id", "strength"},
        }
        kind = choice(row.get("kind"), keys)
        if kind == "title" and ("size" in row or "color" in row):
            integer(row.get("size"), 10, 600)
            if not isinstance(row.get("color"), str) or not re.fullmatch(
                "#[0-9a-fA-F]{6}", row["color"]
            ):
                raise ValueError("预设颜色需要 #RRGGBB")
            keys[kind].update(("size", "color"))
        if kind == "title":
            appearance = keys[kind] - {"entrance", "intro"}
            if row.keys() - {"kind"} not in (
                appearance,
                {"entrance", "intro"},
                {"exit", "outro"},
                keys[kind],
            ):
                raise ValueError("文字预设参数不匹配")
        elif row.keys() != keys[kind] | {"kind"}:
            raise ValueError("模板参数不匹配")
        if kind == "look":
            validate(dict(kind="video", look={k: row[k] for k in keys[kind]}))
        else:
            validate(dict(row, total=1))
