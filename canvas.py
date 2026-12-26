"""Project aspect and editable multi-lane caption metadata. No paths in caption data."""

import os
import unicodedata
from pathlib import Path

ASPECTS = {
    "16:9": (16, 9),
    "9:16": (9, 16),
    "1:1": (1, 1),
    "4:3": (4, 3),
    "3:4": (3, 4),
}
COLORS = {"white": "白色", "yellow": "黄色", "cyan": "青色"}
DEFAULT = "16:9"

# Margins in source percentages (before mirroring), followed by flip flags.
FULL_FRAME = (0, 0, 0, 0, False, False)


def validate_framing(c, values):
    if c["kind"] in ("audio", "sound"):
        raise ValueError("请选择视频或图片")
    if (
        not isinstance(values, list)
        or len(values) != 6
        or any(type(v) is not int or not 0 <= v <= 95 for v in values[:4])
        or any(type(v) is not bool for v in values[4:])
    ):
        raise ValueError("裁剪边距须为 0–95 的整数，翻转须为开关")
    left, top, right, bottom = values[:4]
    if left + right > 95 or top + bottom > 95:
        raise ValueError("宽度和高度均须保留至少 5%")


def framing_filters(c):
    left, top, right, bottom, mirror, flip = c.get("framing", FULL_FRAME)
    if left or top or right or bottom:
        # exact avoids silently moving an odd crop boundary on subsampled inputs.
        yield (
            f"crop=w='max(1,round(iw*{100 - left - right}/100))':"
            f"h='max(1,round(ih*{100 - top - bottom}/100))':"
            f"x=round(iw*{left}/100):y=round(ih*{top}/100):exact=1"
        )
    if mirror:
        yield "hflip"
    if flip:
        yield "vflip"


def output_dimensions(resolution):
    if (
        not isinstance(resolution, (list, tuple))
        or len(resolution) != 2
        or any(type(v) is not int or not 64 <= v <= 4096 or v % 2 for v in resolution)
        or resolution[0] * resolution[1] > 4096 * 2160
    ):
        raise ValueError("宽高须为 64–4096 的偶数，总像素不能超过 4096 × 2160")
    return tuple(resolution)


def aspect(doc):
    return getattr(doc, "aspect", DEFAULT)


RATES = (24, 25, 30, 48, 50, 60, 120)
MAX_LANES = 4


def rate(doc):
    return getattr(doc, "fps", 30)


def extras(doc):
    return getattr(doc, "caption_tracks", [])


def captions(doc, lane=0):
    if lane:
        return extras(doc)[lane - 1]["rows"]
    return getattr(doc, "captions", [])


def lanes(doc):
    if extras(doc) or captions(doc):
        return range(1 + len(extras(doc)))
    return range(0)


def edit_lane(doc, args):
    lane = args.pop("lane", 0)
    if (
        type(lane) is not int
        or not 0 <= lane <= len(extras(doc)) + 1
        or lane >= MAX_LANES
    ):
        raise ValueError("字幕轨号无效，最多 4 条轨道")
    if args.pop("remove", False):
        if not 1 <= lane <= len(extras(doc)):
            raise ValueError("只能移除已有的附加字幕轨")
        doc.caption_tracks.pop(lane - 1)
        return
    rows = args.pop("rows", None)
    settings = args.pop("style", None)
    if not lane:
        doc.captions = rows
        doc.caption_style = settings if rows else None
        return
    data = dict(
        rows=rows,
        style=settings if settings is not None else [54, "white", 8 + 10 * lane],
    )
    if lane > len(extras(doc)):
        doc.caption_tracks.append(data)
    else:
        doc.caption_tracks[lane - 1] = data


def dimensions(doc, short):
    x, y = ASPECTS[aspect(doc)]
    long = round(short * max(x, y) / min(x, y) / 2) * 2
    return (long, short) if x >= y else (short, long)


def check(doc):
    if type(getattr(doc, "fill", False)) is not bool:
        raise ValueError("画幅适配方式无效")
    if not isinstance(aspect(doc), str) or aspect(doc) not in ASPECTS:
        raise ValueError("画幅无效")
    if type(rate(doc)) is not int or rate(doc) not in RATES:
        raise ValueError("不支持的工程帧率")
    if not isinstance(extras(doc), list) or len(extras(doc)) >= MAX_LANES:
        raise ValueError("最多四条字幕轨")
    check_lane(captions(doc), getattr(doc, "caption_style", None))
    for lane in extras(doc):
        if (
            not isinstance(lane, dict)
            or lane.keys() != {"rows", "style"}
            or lane["style"] is None
        ):
            raise ValueError("字幕轨格式错误")
        check_lane(lane["rows"], lane["style"])


def check_lane(rows, style):
    import text_render

    if not isinstance(rows, list) or len(rows) > 1500:
        raise ValueError("字幕轨最多 1500 条")
    previous = 0
    for row in rows:
        if not isinstance(row, list) or len(row) != 3:
            raise ValueError("字幕格式错误")
        a, b, body = row
        if type(a) is not int or type(b) is not int or not previous <= a < b <= 9999999:
            raise ValueError("字幕不能重叠，结束帧必须晚于开始帧")
        if (
            not isinstance(body, str)
            or not body.strip()
            or len(body) > 500
            or any(ord(ch) < 32 and ch != "\n" for ch in body)
        ):
            raise ValueError("每条字幕需要 1–500 字，请检查控制符")
        previous = b
    if style is not None and (
        not isinstance(style, list)
        or len(style) not in (3, 5, 6)
        or (
            len(style) >= 5
            and (
                not isinstance(style[3], str)
                or style[3] not in text_render.MOTIONS
                or not isinstance(style[4], str)
                or style[4] not in text_render.LOOKS
            )
        )
        or type(style[0]) is not int
        or not 20 <= style[0] <= 120
        or not isinstance(style[1], str)
        or style[1] not in COLORS
        or type(style[2]) is not int
        or not 2 <= style[2] <= 80
    ):
        raise ValueError("字幕样式无效")

    if style and len(style) == 6:
        clock = style[5]
        if (
            not isinstance(clock, dict)
            or len(clock) > 1500
            or any(
                not isinstance(key, str)
                or len(key) > 16
                or not isinstance(seq, list)
                or len(seq) != 33
                or any(type(x) is not int or not 0 <= x <= 10000 for x in seq)
                or seq != sorted(seq)
                for key, seq in clock.items()
            )
        ):
            raise ValueError("字幕节奏无效")


def style(doc, lane=0):
    if lane:
        return extras(doc)[lane - 1]["style"]
    return getattr(doc, "caption_style", None) or [54, "white", 8]


def window(doc, start, n, lane=0):
    return [
        [max(0, a - start), min(n, b - start), body]
        for a, b, body in captions(doc, lane)
        if a < start + n and b > start
    ]


def escape(value):
    # Escape AVOption tokens, then filtergraph separators. Never interpolate expressions.
    for symbols in ("\\': \n", "\\'[],; \n"):
        value = "".join(("\\" if c in symbols else "") + c for c in value)
    return value


def wrap(body, limit):
    for line in body.splitlines():
        current = ""
        used = 0
        for ch in line:
            width = 2 if unicodedata.east_asian_width(ch) in ("F", "W") else 1
            if used + width > limit:
                yield current
                current = ""
                used = 0
            current += ch
            used += width
        if current:
            yield current


def font_path():
    fontdir = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "Fonts"
    path = next(
        (
            fontdir / name
            for name in ("msyh.ttc", "simhei.ttf", "simsun.ttc", "arial.ttf")
            if (fontdir / name).is_file()
        ),
        None,
    )
    if path is None:
        raise ValueError("找不到字幕字体，请检查系统字体")
    return escape(path.as_posix())


def filters(doc, start, n, w, h):
    return [
        item for lane in lanes(doc) for item in lane_filters(doc, start, n, w, h, lane)
    ]


def lane_filters(doc, start, n, w, h, lane):
    rows = window(doc, start, n, lane)
    if not rows:
        return []
    if len(style(doc, lane)) >= 5:
        import text_render

        return [text_render.captions(doc, lane, w, h, start, n)]
    path = font_path()
    size, color, margin = style(doc, lane)
    px = max(5, round(size * min(w, h) / 1080))
    edge = max(1, round(px / 18))
    result = []
    for a, b, body in rows:
        lines = list(wrap(body, max(4, int(1.65 * 1080 * w / min(w, h) / size))))
        for i, line in enumerate(reversed(lines)):
            y = round(h * (100 - margin) / 100) - px - i * round(1.3 * px)
            if y < 0:
                raise ValueError("字幕超出画幅，请缩小字号、底距或拆分长句")
            result.append(
                f"drawtext=fontfile={path}:text={escape(line)}:expansion=none:fontsize={px}:fontcolor={color}:borderw={edge}:bordercolor=black:x=(w-text_w)/2:y={y}:fix_bounds=1:enable='between(n,{a},{b - 1})'"
            )
    return result
