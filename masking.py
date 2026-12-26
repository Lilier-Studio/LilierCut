"""Layer-local soft coverage and straight-alpha compositing."""

import base64
import math
import re
import zlib
import numpy as np
import cv2 as cv

from frame_ops import byte
import motion

TYPES = dict(
    line="线性",
    band="镜面",
    circle="圆形",
    ellipse="椭圆",
    rect="矩形",
    round="圆角矩形",
    star="星形",
    heart="心形",
    text="文字",
    pen="钢笔路径",
    free="自由绘制",
    brush="画笔",
    image="灰度 / Alpha",
    track="轨道遮罩",
    key="色度抠图",
    ai="智能抠像",
)
MODES = dict(add="相加", subtract="相减", intersect="相交", exclude="排除")
FIELDS = dict(
    x=("中心 X", -100, 200, 50),
    y=("中心 Y", -100, 200, 50),
    width=("宽度", 1, 300, 100),
    height=("高度", 1, 300, 100),
    angle=("旋转", -360, 360, 0),
    feather=("羽化", 0, 300, 0),
    grow=("扩展", -200, 200, 0),
    opacity=("不透明度", 0, 100, 100),
    hardness=("硬度", 0, 100, 100),
    stroke=("描边", 0, 160, 0),
    strokeAlpha=("描边透明度", 0, 100, 100),
    glow=("发光", 0, 150, 0),
    shadow=("阴影透明度", 0, 100, 0),
    blur=("阴影模糊", 0, 200, 16),
    distance=("距离", 0, 400, 18),
    direction=("方向", -360, 360, 45),
    spread=("阴影扩展", 0, 100, 0),
    tolerance=("容差", 0, 100, 22),
    soft=("边缘过渡", 1, 100, 12),
    spill=("去溢色", 0, 100, 75),
    preserve=("保留阴影", 0, 100, 0),
    strength=("抠除强度", 0, 100, 100),
)


def encode(gray):
    h, w = gray.shape
    return (
        f"{w}:{h}:"
        + base64.b64encode(zlib.compress(gray.astype("uint8").tobytes(), 3)).decode()
    )


def decode(data):
    try:
        w, h, raw = data.split(":", 2)
        h, w = int(h), int(w)
        if not 0 < w * h <= 16777216 or min(w, h) < 1:
            raise ValueError()
        block = zlib.decompressobj().decompress(
            base64.b64decode(raw, validate=True), w * h + 1
        )
        return np.frombuffer(block, np.uint8).reshape(h, w)
    except (AttributeError, ValueError, zlib.error):
        raise ValueError("蒙版缓存损坏") from None


def validate(c, doc):
    if "masks" not in c:
        return
    masks = c["masks"]
    if (
        not isinstance(masks, list)
        or len(masks) > 32
        or c["kind"] in ("audio", "sound", "null")
    ):
        raise ValueError("最多 32 个画面蒙版")
    for m in masks:
        if (
            not isinstance(m, dict)
            or m.get("type") not in TYPES
            or m.get("mode", "add") not in MODES
        ):
            raise ValueError("蒙版类型无效")
        if m.get("tracker") and m["tracker"] not in c.get("trackers", {}):
            raise ValueError("请解除蒙版追踪")
        if m["type"] == "track":
            peer = next(
                (x for x in doc if x.get("uid") and x["uid"] == m.get("layer")), None
            )
            if (
                peer is None
                or peer is c
                or peer["kind"] in ("audio", "null", "sound", "adjustment")
                or "parent" in peer
                or any(a.get("type") == "track" for a in peer.get("masks", []))
            ):
                raise ValueError("轨道遮罩需独立画面源，不能嵌套引用")
            if c["scale"] > 100 or core_scale(c):
                raise ValueError("轨道遮罩请在原始尺寸下编辑")
        strokes = m.get("strokes", [])
        if not isinstance(strokes, list) or any(
            not isinstance(s, dict)
            or type(s.get("erase")) != bool
            or type(s.get("width")) != int
            or not 1 <= s["width"] <= 500
            or not isinstance(s.get("points"), list)
            or not 1 <= len(s["points"]) <= 100000
            or any(
                not isinstance(p, list)
                or len(p) != 2
                or any(type(x) != int or not 0 <= x <= 1000 for x in p)
                for p in s["points"]
            )
            for s in strokes
        ):
            raise ValueError("画笔笔触无效")
        if m["type"] in ("text", "image"):
            decode(m.get("data"))
        if m["type"] == "ai" and (
            not isinstance(m.get("frames"), dict) or not m["frames"]
        ):
            raise ValueError("请先分析智能蒙版")
        colors = m.get("colors", ["#00FF00"])
        if (
            not isinstance(colors, list)
            or not 1 <= len(colors) <= 24
            or any(
                not isinstance(v, str) or not re.fullmatch("#[A-Fa-f0-9]{6}", v)
                for v in colors
                + [m.get("strokeColor", "#FFFFFF"), m.get("shadowColor", "#000000")]
            )
        ):
            raise ValueError("请使用 #RRGGBB 颜色，最多采样 24 色")
        keys = m.get("keys", {})
        if not isinstance(keys, dict) or any(
            not isinstance(k, str)
            or not re.fullmatch("-?(0|[1-9][0-9]{0,8})", k)
            or k == "-0"
            for k in keys
        ):
            raise ValueError("蒙版关键帧错误")
        for value in [m, *keys.values()]:
            if not isinstance(value, dict):
                raise ValueError("蒙版关键帧无效")
            for k, (_, lo, hi, default) in FIELDS.items():
                v = value.get(k, default)
                if type(v) not in (int, float) or not lo <= v <= hi:
                    raise ValueError("蒙版参数超出范围")
            if m["type"] in ("pen", "free"):
                path = value.get("points", m.get("points", []))
                if (
                    not isinstance(path, list)
                    or not 3 <= len(path) <= 4096
                    or any(
                        not isinstance(pt, list)
                        or len(pt) != 6
                        or any(
                            type(n) not in (int, float) or not -4000 <= n <= 5000
                            for n in pt
                        )
                        for pt in path
                    )
                ):
                    raise ValueError("闭合路径至少需要三个节点及其手柄")


def window(c, first, size):
    """Keep only requested source frames in FFmpeg jobs and preview keys."""
    import core

    result = []
    for mask in c.get("masks", []):
        if mask["type"] == "ai":
            frames = mask["frames"]
            if size < len(frames):
                keys = {
                    str(core.source_tick(c, first - core.offset(c) + n) // 100)
                    for n in range(size)
                }
                mask = dict(
                    mask, frames={k: frames[k] for k in sorted(keys) if k in frames}
                )
        result.append(mask)
    return result


def core_scale(c):
    return bool(c.get("keys", {}).get("scale"))


def at_frame(m, at):
    result = {k: default for k, (_, _, _, default) in FIELDS.items()}
    result.update(m)
    keys = m.get("keys", {})
    if keys:
        frames = sorted(map(int, keys))
        a = max((f for f in frames if f <= at), default=frames[0])
        b = min((f for f in frames if f >= at), default=frames[-1])
        left, right = keys[str(a)], keys[str(b)]
        t = (at - a) / (b - a) if b > a else 0
        for k in FIELDS:
            x, y = left.get(k, result[k]), right.get(k, result[k])
            result[k] = x + (y - x) * t
        if "points" in left:
            x, y = left["points"], right.get("points", [])
            result["points"] = (
                (np.array(x) * (1 - t) + np.array(y) * t).tolist()
                if len(x) == len(y)
                else x
            )
    return result


def color(s):
    return np.frombuffer(bytes.fromhex(s[1:]), np.uint8).astype("f")


def chroma(rgb, m):
    v = rgb.astype("f") / 255
    val = v.max(2)
    chroma = v - v.mean(2, keepdims=True)
    alpha = np.ones_like(val)
    fixed = v.copy()
    for key in m.get("colors", ["#00FF00"]):
        c = color(key) / 255
        axis = c - c.mean()
        delta = (
            np.linalg.norm(chroma - axis, axis=2) * 0.75 + np.abs(val - c.max()) * 0.25
        )
        a = np.clip((delta - m["tolerance"] / 100) * 100 / m["soft"], 0, 1)
        alpha = np.minimum(alpha, a * a * (3 - 2 * a))
        amt = np.clip(chroma @ axis / (axis @ axis + 1e-6), 0, 1)
        fixed -= axis * (amt * m["spill"] / 100)[:, :, None]
    rgb[:] = byte(fixed * 255 + 0.5)
    alpha = np.maximum(alpha, (1 - val) * m["preserve"] / 100)
    return byte((1 - (1 - alpha) * m["strength"] / 100) * 255)


def path_points(points):
    t = np.linspace(0, 1, 24, endpoint=False)[:, None]
    path = []
    for a, b in zip(points, points[1:] + points[:1]):
        a, b = np.array(a), np.array(b)
        path.extend(
            (1 - t) ** 3 * a[:2]
            + 3 * (1 - t) ** 2 * t * a[4:]
            + 3 * (1 - t) * t * t * b[2:4]
            + t**3 * b[:2]
        )
    return np.array(path) / 1000


def shape(m, w, h, rgb, tracks, source):
    kind = m["type"]
    gray = np.zeros((h, w), np.uint8)
    if kind == "key":
        gray = chroma(rgb, m)
    elif kind == "track":
        gray = tracks.pop(0)
    elif kind in ("text", "image", "ai"):
        if kind == "ai":
            raw = m.get("still") or m["frames"].get(str(source))
            if raw is None:
                return np.full_like(gray, 255)
        else:
            raw = m["data"]
        gray = cv.resize(decode(raw), (w, h))
    elif kind in ("circle", "ellipse"):
        cv.ellipse(
            gray,
            (w // 2, h // 2),
            (min(w, h) // 3,) * 2 if kind == "circle" else (w // 3, h // 3),
            0,
            0,
            360,
            255,
            -1,
            cv.LINE_AA,
        )
    elif kind in ("line", "band"):
        gray[: h // 2] = 255 if kind == "line" else 0
        if kind == "band":
            gray[h // 4 : h * 3 // 4] = 255
    elif kind in ("rect", "round"):
        x, y = w // 6, h // 6
        r = min(w, h) // 9 if kind == "round" else 0
        cv.rectangle(gray, (x + r, y), (w - x - r, h - y), 255, -1)
        cv.rectangle(gray, (x, y + r), (w - x, h - y - r), 255, -1)
        for a in (x + r, w - x - r):
            for b in (y + r, h - y - r):
                cv.circle(gray, (a, b), r, 255, -1, cv.LINE_AA)
    elif kind in ("pen", "free", "star", "heart"):
        if kind == "star":
            a = np.arange(10) * math.pi / 5 - math.pi / 2
            pts = np.column_stack((np.cos(a), np.sin(a))) * np.tile([0.46, 0.2], 5)[
                :, None
            ] * min(w, h) + [w / 2, h / 2]
        elif kind == "heart":
            a = np.linspace(0, math.tau, 128)
            pts = np.column_stack(
                (
                    16 * np.sin(a) ** 3,
                    -13 * np.cos(a)
                    + 5 * np.cos(2 * a)
                    + 2 * np.cos(3 * a)
                    + np.cos(4 * a),
                )
            ) * min(w, h) / 38 + [w / 2, h * 0.46]
        else:
            pts = path_points(m["points"]) * [w, h]
        cv.fillPoly(gray, [np.rint(pts).astype("int32")], 255, cv.LINE_AA)
    for stroke in m.get("strokes", []):
        points = np.asarray(stroke["points"]) * [w / 1000, h / 1000]
        size = max(1, round(stroke["width"] * h / 1080))
        ink = 0 if stroke["erase"] else 255
        cv.polylines(gray, [points.astype("int32")], False, ink, size, cv.LINE_AA)
        cv.circle(gray, tuple(points[0].astype(int)), size // 2, ink, -1, cv.LINE_AA)
    return gray


def grow(gray, r):
    n = round(abs(r))
    if not n:
        return gray
    return (cv.dilate if r > 0 else cv.erode)(
        gray, cv.getStructuringElement(cv.MORPH_ELLIPSE, (2 * n + 1,) * 2)
    )


def blur(gray, r):
    if r <= 0:
        return gray
    if r <= 8:
        return cv.GaussianBlur(gray, (0, 0), max(0.35, r * 0.45))
    # Three box passes approximate a Gaussian without a growing convolution cost.
    k = 2 * round(0.45 * r) + 1
    for _ in range(3):
        gray = cv.blur(gray, (k, k))
    return gray


def composite(image, config, at):
    import core

    c = config["layer"]
    source = motion.source_at(c, c["start"] + at - core.offset(c))
    parts = np.split(image, config["tracks"] + 1, axis=1)
    fg = parts[0].copy()
    tracks = [a[:, :, 3] for a in parts[1:]]
    h, w = fg.shape[:2]
    rgb = fg[:, :, :3]
    scale = h / 1080
    coverage = None
    borders = []
    for mask in config["masks"]:
        m = at_frame(mask, at)
        a = shape(m, w, h, rgb, tracks, source)
        angle = math.radians(m["angle"])
        u, v = math.cos(angle), math.sin(angle)
        matrix = (
            motion.shift(w * m["x"] / 100, h * m["y"] / 100)
            @ np.array([[u, -v, 0], [v, u, 0], [0, 0, 1]])
            @ np.diag([m["width"] / 100, m["height"] / 100, 1])
            @ motion.shift(-w / 2, -h / 2)
        )
        if m.get("tracker"):
            t = c["trackers"][m["tracker"]]
            factor = h / t.get("units", 1080)
            center = motion.shift(w / 2, h / 2) @ np.diag([factor, factor, 1])
            matrix = (
                center
                @ np.array(motion.lookup(t, source)["matrix"])
                @ np.linalg.inv(center)
                @ matrix
            )
        if not np.allclose(matrix, np.eye(3)):
            a = cv.warpPerspective(
                a,
                matrix,
                (w, h),
                borderMode=cv.BORDER_REPLICATE
                if m["type"] in ("line", "band")
                else cv.BORDER_CONSTANT,
            )
        if m.get("invert"):
            a = 255 - a
        a = grow(a, m["grow"] * scale)
        a = blur(a, (m["feather"] + (100 - m["hardness"]) * 0.6) * scale)
        if m.get("alpha"):
            fg[:, :, :3] = a[:, :, None]
            fg[:, :, 3] = 255
            break
        if len(config["masks"]) == 1 and not (m["stroke"] or m["shadow"]):
            if m.get("mode") == "subtract":
                a = 255 - cv.convertScaleAbs(a, alpha=m["opacity"] / 100)
                m["opacity"] = 100
            fg[:, :, 3] = cv.multiply(a, fg[:, :, 3], scale=m["opacity"] / 25500)
            break
        x = a.astype("f") * (m["opacity"] / 25500)
        op = m.get("mode", "add")
        if coverage is None:
            coverage = 1 - x if op == "subtract" else x
        elif op == "add":
            coverage += x * (1 - coverage)
        elif op == "subtract":
            coverage *= 1 - x
        elif op == "intersect":
            coverage *= x
        else:
            coverage = coverage + x - 2 * coverage * x
        if m["stroke"] or m["shadow"]:
            borders.append((m, a))
    else:
        alpha = coverage * fg[:, :, 3] / 255
        if borders:
            premult = rgb * alpha[:, :, None]
            for m, a in borders:
                if m["shadow"]:
                    angle = math.radians(m["direction"])
                    offset = motion.shift(
                        math.cos(angle) * m["distance"] * scale,
                        math.sin(angle) * m["distance"] * scale,
                    )
                    shade = cv.warpAffine(
                        blur(grow(a, m["spread"] * scale), m["blur"] * scale),
                        offset[:2],
                        (w, h),
                    )
                    behind = shade * (m["shadow"] / 25500) * (1 - alpha)
                    premult += behind[:, :, None] * color(
                        m.get("shadowColor", "#000000")
                    )
                    alpha += behind
                if m["stroke"]:
                    width = max(1, m["stroke"] * scale)
                    line = (
                        a - grow(a, -width) if m.get("inside") else grow(a, width) - a
                    )
                    if m["glow"]:
                        line = cv.add(line, blur(line, m["glow"] * scale))
                    ink = line * (m["strokeAlpha"] / 25500)
                    premult = premult * (1 - ink[:, :, None]) + ink[:, :, None] * color(
                        m.get("strokeColor", "#FFFFFF")
                    )
                    alpha += ink * (1 - alpha)
            rgb[:] = byte(premult / np.maximum(1e-6, alpha[:, :, None]) + 0.5)
        fg[:, :, 3] = byte(alpha * 255 + 0.5)
    if len(parts) == 1:
        return fg
    return np.concatenate([fg, *parts[1:]], axis=1)
