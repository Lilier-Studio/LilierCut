"""Portable clip finishing parameters. Numeric controls stay integral in the project."""

import colorsys
import threading
from pathlib import Path

import cv2 as cv
import numpy as np

BANDS = ("红", "橙", "黄", "绿", "青", "蓝", "紫", "洋红")
RANGES = ("阴影", "中间调", "高光")
CHANNELS = ("亮度", "红", "绿", "蓝")
BASE = {
    "temp": "色温",
    "tint": "色调",
    "ev": "曝光",
    "high": "高光",
    "low": "阴影",
    "white": "白场",
    "black": "黑场",
}
LIMITS = {k: (-100, 100, 0) for k in BASE}
LIMITS.update(
    ev=(-30, 30, 0),
    keyHue=(0, 359, 25),
    width=(1, 180, 35),
    localSat=(-100, 100, 0),
    localLight=(-100, 100, 0),
    cx=(0, 100, 50),
    cy=(0, 100, 50),
    radius=(1, 100, 40),
    faceX=(0, 100, 50),
    faceY=(0, 100, 45),
    faceSize=(3, 90, 32),
)
for k in ("protect", "area", "sample", "flow", "follow", "manual"):
    LIMITS[k] = (0, 1, 0)
for k in (
    "noise",
    "detail",
    "shake",
    "flicker",
    "smooth",
    "fair",
    "rosy",
    "mosaic",
    "mix",
):
    LIMITS[k] = (0, 100, 0)
for i in range(8):
    for k in "hsl":
        LIMITS[k + str(i)] = (-100, 100, 0)
for i in range(3):
    LIMITS["angle" + str(i)] = (-180, 180, 0)
    LIMITS["power" + str(i)] = (0, 100, 0)
for i in range(4):
    for j in range(5):
        LIMITS[f"c{i}{j}"] = (0, 100, j * 25)

DEFAULT = {k: v[2] for k, v in LIMITS.items()}
TEMPORAL = ("shake", "flicker", "follow")
ANALYSIS = ("track", "origin")
QUALITY = (*TEMPORAL, "flow", "noise", "detail", *ANALYSIS)
PORTRAIT = ("smooth", "fair", "rosy", "mosaic", "manual", "faceX", "faceY", "faceSize")


def compact(values):
    result = {k: v for k, v in values.items() if k not in DEFAULT or v != DEFAULT[k]}
    if not any(result.get(k) for k in TEMPORAL):
        for key in ANALYSIS:
            result.pop(key, None)
    if not result.get("mix"):
        result.pop("match", None)
    return result


def validate(clip):
    if "finish" not in clip:
        return
    p = clip["finish"]
    if not isinstance(p, dict) or clip["kind"] not in ("image", "video", "adjustment"):
        raise ValueError("请选择视频、图片或调整图层")
    for key, v in p.items():
        if key in (*ANALYSIS, "match"):
            continue
        if (
            key not in LIMITS
            or type(v) is not int
            or not LIMITS[key][0] <= v <= LIMITS[key][1]
        ):
            raise ValueError("画质或调色参数超出范围")
    if clip["kind"] != "video" and any(p.get(k) for k in ("shake", "flow", "flicker")):
        raise ValueError("防抖、补帧和去频闪只支持视频")
    if p.get("flow") and any(k in clip for k in ("reverse", "ramp", "hold")):
        raise ValueError("光流补帧仅支持正放、匀速片段，请先关闭补帧。")
    if p.get("follow") and clip["kind"] == "adjustment":
        raise ValueError("请在原片上使用智能构图")
    if "match" in p or p.get("mix"):
        m = p.get("match")
        if (
            not isinstance(m, list)
            or len(m) != 6
            or any(type(v) is not int or abs(v) > 10000 for v in m)
        ):
            raise ValueError("请先选取参考画面")
    if any(k in p for k in ANALYSIS) or any(p.get(k) for k in TEMPORAL):
        path = p.get("track")
        if (
            not isinstance(path, list)
            or not 1 <= len(path) <= 54000
            or type(p.get("origin")) is not int
            or not 0 <= p["origin"] < clip["total"]
            or any(
                not isinstance(row, list)
                or len(row) != 5
                or any(type(v) is not int or abs(v) > 10000 for v in row)
                for row in path
            )
        ):
            raise ValueError("请分析当前片段的运动、构图和亮度")


def byte(a):
    return np.clip(a + 0.5, 0, 255).astype(np.uint8)


def auto(rgb):
    data = cv.resize(rgb, (128, 72), interpolation=cv.INTER_AREA).astype("f")
    y = cv.cvtColor(data, cv.COLOR_RGB2GRAY)
    lo, mid, hi = np.percentile(y, [3, 50, 97])
    r, g, b = data.mean((0, 1))
    return dict(
        ev=int(np.clip(round(np.log2(119 / max(15, mid)) * 7), -14, 14)),
        temp=int(np.clip(round((b - r) * 0.32), -45, 45)),
        tint=int(np.clip(round((g - (r + b) * 0.5) * 0.5), -40, 40)),
        low=int(np.clip(round((26 - lo) * 0.6), -35, 30)),
        high=int(np.clip(round((229 - hi) * 0.6), -40, 35)),
        white=int(np.clip(round((245 - hi) * 0.45), -20, 34)),
        black=int(np.clip(round((9 - lo) * 0.45), -30, 18)),
    )


def match(source, reference):
    def stats(a):
        data = cv.cvtColor(
            cv.resize(a, (160, 90), interpolation=cv.INTER_AREA), cv.COLOR_RGB2LAB
        ).reshape(-1, 3)
        return data.mean(0), data.std(0)

    mean, std = stats(source)
    target, spread = stats(reference)
    gain = np.clip((spread + 8) / (std + 8), 0.5, 2)
    return [
        *np.rint(gain * 1000).astype(int).tolist(),
        *np.rint((target - mean * gain) * 10).astype(int).tolist(),
    ]


def curve(points):
    return byte(
        np.interp(np.arange(256), np.arange(5) * 63.75, np.array(points) * 2.55)
    )


def tone(rgb, p):
    # Luma-dependent controls operate before the channel curves.
    out = rgb
    if any(p[k] for k in BASE) or any(p[f"power{i}"] for i in range(3)):
        x = rgb.astype("f") / 255
        y = cv.cvtColor(x, cv.COLOR_RGB2GRAY)
        x *= 2 ** (p["ev"] / 10)
        x += (
            np.array(
                [
                    p["temp"] + 0.35 * p["tint"],
                    -0.7 * p["tint"],
                    -p["temp"] + 0.35 * p["tint"],
                ],
                "f",
            )
            / 500
        )
        shadow = (1 - y) ** 2
        light = y * y
        x += (
            (p["low"] * shadow + p["high"] * light) * 0.003
            + (p["black"] * shadow**3 + p["white"] * light**3) * 0.0025
        )[:, :, None]
        for i, weight in enumerate((shadow, 2 * y * (1 - y), light)):
            if p[f"power{i}"]:
                tint = np.array(
                    colorsys.hsv_to_rgb((p[f"angle{i}"] % 360) / 360, 1, 1), "f"
                )
                x += (
                    weight[:, :, None] * (tint - tint.mean()) * (p[f"power{i}"] * 0.006)
                )
        out = byte(x * 255)
    for i in range(4):
        points = [p[f"c{i}{j}"] for j in range(5)]
        if points == [0, 25, 50, 75, 100]:
            continue
        lut = curve(points)
        if not i:
            y = cv.cvtColor(out, cv.COLOR_RGB2GRAY)
            out = byte(out.astype("f") + (lut[y].astype("f") - y)[:, :, None])
        else:
            if out is rgb:
                out = rgb.copy()
            out[:, :, i - 1] = lut[out[:, :, i - 1]]
    if any(p[k + str(i)] for k in "hsl" for i in range(8)):
        h, l, s = cv.split(cv.cvtColor(out.astype("f") / 255, cv.COLOR_RGB2HLS))
        centers = [0, 30, 60, 120, 180, 230, 275, 315, 360]
        lut = np.array(
            [
                np.interp(
                    np.arange(360), centers, [p[k + str(i % 8)] for i in range(9)]
                )
                for k in "hsl"
            ],
            "f",
        )
        dh, ds, dl = lut[:, np.rint(h).astype(int) % 360]
        out = byte(
            cv.cvtColor(
                cv.merge(
                    (
                        (h + dh * 0.45) % 360,
                        np.clip(l + dl * 0.003 * s, 0, 1),
                        np.clip(s * (1 + ds / 100), 0, 1),
                    )
                ),
                cv.COLOR_HLS2RGB,
            )
            * 255
        )
    if p["mix"]:
        lab = cv.cvtColor(out, cv.COLOR_RGB2LAB).astype("f")
        values = np.asarray(p["match"], "f")
        target = cv.cvtColor(
            byte(lab * values[:3] / 1000 + values[3:] / 10), cv.COLOR_LAB2RGB
        )
        out = cv.addWeighted(out, 1 - p["mix"] / 100, target, p["mix"] / 100, 0)
    return out


def oval(shape, x, y, rx, ry):
    h, w = shape[:2]
    yy, xx = np.ogrid[:h, :w]
    dist = ((xx.astype("f") - x) / max(rx, 1)) ** 2 + (
        (yy.astype("f") - y) / max(ry, 1)
    ) ** 2
    return np.clip((1 - dist) * 3, 0, 1)


def blend(a, b, mask):
    return byte(a.astype("f") + (b.astype("f") - a) * mask[:, :, None])


def local(rgb, p):
    hsv = cv.cvtColor(rgb, cv.COLOR_RGB2HSV)
    hue = hsv[:, :, 0].astype("f") * 2
    mask = np.ones(hue.shape, "f")
    if p["sample"]:
        diff = np.abs((hue - p["keyHue"] + 180) % 360 - 180)
        mask *= np.clip(2 - 2 * diff / p["width"], 0, 1) * np.clip(
            hsv[:, :, 1] / 32, 0, 1
        )
    if p["area"]:
        h, w = mask.shape
        mask *= oval(
            mask.shape,
            w * p["cx"] / 100,
            h * p["cy"] / 100,
            w * p["radius"] / 100,
            h * p["radius"] / 100,
        )
    if p["protect"]:
        mask *= 1 - skin(rgb)
    gray = cv.cvtColor(rgb, cv.COLOR_RGB2GRAY)[:, :, None].astype("f")
    target = gray + (rgb - gray) * (1 + p["localSat"] / 100) + p["localLight"] * 0.85
    return blend(rgb, target, mask)


def skin(rgb):
    _, cr, cb = cv.split(cv.cvtColor(rgb, cv.COLOR_RGB2YCrCb))
    return (
        np.clip((cr.astype("f") - 131) / 12, 0, 1)
        * np.clip((135 - cb.astype("f")) / 13, 0, 1)
        * np.clip((cb.astype("f") - 69) / 14, 0, 1)
        * np.clip((186 - cr.astype("f")) / 12, 0, 1)
    )


_detectors = threading.local()


def faces(gray):
    if not hasattr(_detectors, "face"):
        path = Path(cv.data.haarcascades) / "haarcascade_frontalface_default.xml"
        model = cv.CascadeClassifier()
        storage = cv.FileStorage(
            path.read_text(encoding="utf8"),
            cv.FILE_STORAGE_READ | cv.FILE_STORAGE_MEMORY,
        )
        model.read(storage.getFirstTopLevelNode())
        storage.release()
        if model.empty():
            raise ValueError("缺少 OpenCV 正脸检测数据，请改用手动区域")
        _detectors.face = model
    return _detectors.face.detectMultiScale(gray, 1.12, 5, minSize=(20, 20))


def portrait(rgb, p):
    h, w = rgb.shape[:2]
    if p["manual"]:
        size = min(h, w) * p["faceSize"] / 100
        targets = [
            (w * p["faceX"] / 100, h * p["faceY"] / 100, size * 0.5, size * 0.63)
        ]
    else:
        factor = min(1, 480 / max(h, w))
        gray = cv.resize(
            cv.cvtColor(rgb, cv.COLOR_RGB2GRAY),
            (max(1, round(w * factor)), max(1, round(h * factor))),
        )
        targets = [
            (
                (x + a * 0.5) / factor,
                (y + b * 0.5) / factor,
                a * 0.54 / factor,
                b * 0.64 / factor,
            )
            for x, y, a, b in faces(gray)
        ]
    out = rgb.copy()
    for x, y, rx, ry in targets:
        x0, y0 = max(0, int(x - rx)), max(0, int(y - ry))
        patch = out[y0 : int(y + ry) + 1, x0 : int(x + rx) + 1]
        if patch.size == 0:
            continue
        mask = oval(patch.shape, x - x0, y - y0, rx, ry)
        if p["mosaic"]:
            block = max(2, round(min(patch.shape[:2]) * p["mosaic"] / 480))
            small = cv.resize(
                patch,
                (max(1, patch.shape[1] // block), max(1, patch.shape[0] // block)),
                interpolation=cv.INTER_AREA,
            )
            patch[:] = blend(
                patch,
                cv.resize(small, patch.shape[1::-1], interpolation=cv.INTER_NEAREST),
                mask,
            )
        else:
            color = skin(patch) * mask
            target = patch.astype("f")
            if p["smooth"]:
                smooth = cv.bilateralFilter(patch, 9, 42, 6)
                target += (smooth - target) * (0.008 * p["smooth"])
            target += (
                np.array([0.24, 0.23, 0.24], "f") * p["fair"]
                + np.array([0.25, -0.035, 0.01], "f") * p["rosy"]
            )
            patch[:] = blend(patch, target, color)
    return out


def render(image, values):
    p = DEFAULT | values
    rgb = np.ascontiguousarray(image[:, :, :3])
    if p["noise"]:
        rgb = cv.bilateralFilter(rgb, 7, 6 + p["noise"] * 0.72, 5)
    if p["detail"]:
        a = p["detail"] * 0.018
        rgb = cv.addWeighted(rgb, 1 + a, cv.GaussianBlur(rgb, (0, 0), 1.15), -a, 0)
    rgb = tone(rgb, p)
    if p["localLight"] or p["localSat"]:
        rgb = local(rgb, p)
    if any(p[k] for k in PORTRAIT[:4]):
        rgb = portrait(rgb, p)
    return np.dstack((rgb, image[:, :, 3]))
