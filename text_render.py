"""Styled text rendered by libass on a virtual clock of 100 ms per project frame."""

import hashlib
import re
import tempfile
import unicodedata
from functools import lru_cache
from pathlib import Path

import canvas

MOTIONS = {
    "none": "静态",
    "karaoke": "卡拉 OK",
    "reveal": "逐字出现",
    "highlight": "逐字高亮",
}
LOOKS = {
    "plain": "描边",
    "neon": "霓虹花字",
    "bubble": "对话气泡",
    "label": "墨色底板",
    "comic": "漫画花字",
}
ALIGN = {"left": "左对齐", "center": "居中", "right": "右对齐"}
LOOPS = {
    "none": "无循环",
    "float": "上下浮动",
    "swing": "左右摇摆",
    "pulse": "呼吸闪烁",
}
DEFAULT = {
    "align": "center",
    "spacing": 0,
    "leading": 20,
    "accent": "",
    "ink": "#FFCF54",
    "look": "plain",
    "loop": "none",
}


def validate(c):
    if "layout" not in c:
        return
    data = c["layout"]
    if (
        c["kind"] != "title"
        or not isinstance(data, dict)
        or data.keys() != DEFAULT.keys()
    ):
        raise ValueError("文字排版格式无效")
    if (
        any(
            not isinstance(data[k], str) or data[k] not in opts
            for k, opts in (("align", ALIGN), ("look", LOOKS), ("loop", LOOPS))
        )
        or any(
            type(data[k]) is not int or not a <= data[k] <= b
            for k, a, b in (("spacing", 0, 50), ("leading", 0, 150))
        )
        or not isinstance(data["accent"], str)
        or len(data["accent"]) > 60
        or not isinstance(data["ink"], str)
        or not re.fullmatch("#[0-9A-Fa-f]{6}", data["ink"])
    ):
        raise ValueError("请检查排版、强调文字和颜色")


@lru_cache(maxsize=1)
def scratch():
    return tempfile.TemporaryDirectory(prefix="lilier-text-")


def stamp(frame):
    return (
        f"{frame // 36000}:{frame // 600 % 60:02}:{frame // 10 % 60:02}.{frame % 10}0"
    )


def literal(s):
    # Break ASS control sequences even across adjacent user-supplied characters.
    return s.replace("\\", "\\\u200b").replace("{", "\\{").replace("}", "\\}")


def bgr(rgb):
    return "&H" + rgb[5:7] + rgb[3:5] + rgb[1:3] + "&"


def render(w, h, fps, start, entries, alpha=False):
    script = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Base,Microsoft YaHei,40,&H00FFFFFF,&H00FFFFFF,&H00101410,&H88000000,0,0,0,0,100,100,0,0,1,0,0,5,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    script += "".join(
        f"Dialogue: {layer},{stamp(a)},{stamp(b)},Base,,0,0,0,,{body}\n"
        for layer, a, b, body in entries
    )
    data = script.encode("utf-8-sig")
    folder = Path(scratch().name)
    path = folder / (hashlib.sha256(data).hexdigest() + ".ass")
    if not path.exists():
        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as file:
            file.write(data)
        Path(file.name).replace(path)
    return f"settb=1/100,setpts=(N+{start})*10,ass=filename={canvas.escape(path.as_posix())}:alpha={int(alpha)},settb=1/{fps},setpts=N"


def width(line, px, gap=0):
    return round(
        sum(1 if unicodedata.east_asian_width(x) in "WF" else 0.61 for x in line) * px
        + max(0, len(line) - 1) * gap
    )


def decoration(look, px):
    stroke = max(1, px // 20)
    return {
        "plain": rf"\bord{stroke}",
        "bubble": r"\bord0\b1",
        "label": r"\bord0",
        "neon": rf"\bord{stroke * 2}\3c&H952A66&\blur{stroke}\shad{stroke}\4c&HFF9E49&\b1",
        "comic": rf"\bord{stroke * 2}\3c&H261E46&\shad{stroke * 2}\4c&H5256FF&\b1\i1",
    }[look]


def plate(look, x, y, w, h, px):
    r = max(2, px // 4)
    w, h = max(4 * r, w + 4 * r), h + 2 * r
    x, y = x - w // 2, y - h // 2
    shape = f"m 0 0 l {w} 0 {w} {h} 0 {h}"
    if look == "bubble":
        shape = (
            f"m {r} 0 l {w - r} 0 b {w} 0 {w} 0 {w} {r} l {w} {h - r} b {w} {h} {w} {h} {w - r} {h} "
            f"l {4 * r} {h} {2 * r} {h + 2 * r} {2 * r} {h} {r} {h} b 0 {h} 0 {h} 0 {h - r} l 0 {r} b 0 0 0 0 {r} 0"
        )
    return rf"{{\an7\pos({x},{y})\p1\1c&H291911&\1a&H20&}}{shape}"


def captions(doc, lane, w, h, start, n):
    size, color, margin, mode, look, *clocks = canvas.style(doc, lane)
    px = max(6, round(size * min(w, h) / 1080))
    base = {"white": "#FFFFFF", "yellow": "#FFFF00", "cyan": "#00FFFF"}[color]
    active = "#FFCF54" if color != "yellow" else "#5BFFFF"
    entries = []
    for a, b, body in canvas.captions(doc, lane):
        if a >= start + n or b <= start:
            continue
        lines = list(canvas.wrap(body, max(4, int(1.66 * w / px))))
        y = round(h * (100 - margin) / 100) - px // 2
        lineheight = round(px * 1.28)
        if y - (len(lines) - 1) * lineheight < px // 2:
            raise ValueError("字幕超出画幅，请缩小字号或拆分长句")
        if look in ("bubble", "label"):
            entries.append(
                (
                    0,
                    a,
                    b,
                    plate(
                        look,
                        w // 2,
                        y - (len(lines) - 1) * lineheight // 2,
                        max(width(s, px) for s in lines),
                        len(lines) * lineheight,
                        px,
                    ),
                )
            )
        clock = clocks[0].get(f"{a}-{b}") if clocks else None

        def tick(index, total, clock=clock, a=a, b=b):
            if clock is None:
                return round(index * (b - a) * 10 / total)
            i, rem = divmod(index * 32, total)
            value = clock[i] + (clock[min(32, i + 1)] - clock[i]) * rem / total
            return round(value * (b - a) / 1000)

        total = sum(map(len, lines))
        index = 0
        for j, line in enumerate(lines):
            pos = y - (len(lines) - 1 - j) * lineheight
            tags = rf"\pos({w // 2},{pos})\fs{px}\1c{bgr(base)}" + decoration(look, px)
            if mode == "none":
                content = literal(line)
            else:
                if mode == "reveal":
                    tags += r"\2a&HFF&\bord0\shad0"
                else:
                    tags += rf"\1c{bgr(active)}\2c{bgr(base)}"
                content = ""
                for ch in line:
                    at = tick(index, total)
                    end = tick(index + 1, total)
                    kind = "kf" if mode == "karaoke" else "k"
                    content += rf"{{\kt{at}\{kind}{end - at}}}" + literal(ch)
                    index += 1
            entries.append((1, a, b, "{" + tags + "}" + content))
    return render(w, h, canvas.rate(doc), start, entries)


def title(c, w, h, fps, source, px):
    opt = c["layout"]
    lines = c["text"].split("\n")
    gap = round(opt["spacing"] * min(w, h) / 1080, 2)
    height = round(px * (1 + opt["leading"] / 100))
    align = opt["align"]
    x = {"left": round(w * 0.06), "center": w // 2, "right": round(w * 0.94)}[align]
    anchor = {"left": 4, "center": 5, "right": 6}[align]
    widest = max(width(s, px, gap) for s in lines)
    mid = x + {4: 1, 5: 0, 6: -1}[anchor] * (widest // 2)
    look = opt["look"]
    entries = []
    last = c["src"] + c["length"] + c.get("exit_tail", 0)
    if look in ("bubble", "label"):
        entries.append(
            (
                0,
                0,
                last,
                plate(look, mid, h // 2, widest, (len(lines) - 1) * height + px, px),
            )
        )
    style = c.get("style", "plain")
    edge = max(1, round(px * 0.05))
    if look == "plain":
        effects = {
            "plain": "",
            "outline": rf"\bord{edge}",
            "shadow": rf"\shad{edge}",
            "ice": rf"\bord{edge}\3c&HA97A36&\shad{edge}",
            "echo": rf"\bord{edge}\3c&HBB8847&\shad{edge}\4c&H6858EF&",
            "plate": "",
        }[style]
        if style == "plate":
            entries.append(
                (
                    0,
                    0,
                    last,
                    plate(
                        "label", mid, h // 2, widest, (len(lines) - 1) * height + px, px
                    ),
                )
            )
    else:
        effects = decoration(look, px)
    for j, line in enumerate(lines):
        y = round((h + (2 * j - len(lines) + 1) * height) / 2)
        tags = (
            rf"\an{anchor}\pos({x},{y})\fs{px}\fsp{gap}\1c{bgr(c['color'])}" + effects
        )
        content = literal(line)
        if opt["accent"]:
            word = literal(opt["accent"])
            content = (
                rf"{{\1c{bgr(opt['ink'])}\b1}}" + word + rf"{{\1c{bgr(c['color'])}\b0}}"
            ).join(literal(part) for part in line.split(opt["accent"]))
        entries.append((1, 0, last, "{" + tags + "}" + content))
    graph = render(w, h, fps, source, entries, True)
    # Preserve clip-relative animation through seeks, trims and splits.
    from creative import motion_expressions

    dx, dy, alpha = motion_expressions(c, px, source, "0", "0")
    cycle = f"(n+{source})*PI/{fps}"
    if opt["loop"] == "float":
        dy += f"+{px * 0.16}*sin({cycle})"
    if opt["loop"] == "swing":
        dx += f"+{px * 0.24}*sin({cycle})"
    if opt["loop"] == "pulse":
        alpha.append(f"(0.76+0.24*cos({cycle}))")
    if dx != "0" or dy != "0":
        pad = px * 4
        graph += f",pad=iw+{2 * pad}:ih+{2 * pad}:{pad}:{pad}:black@0,crop={w}:{h}:'{pad}-({dx})':'{pad}-({dy})'"
    if alpha:
        expr = "*".join(alpha).replace("n+", "N+").replace("-n)", "-N)")
        graph += (
            f",format=gbrap,geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='alpha(X,Y)*{expr}'"
        )
    return graph
