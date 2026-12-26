"""Deterministic frame processing. Geometry operates on premultiplied pixels."""

import math

import cv2 as cv
import numpy as np

import effects
import color_lut


def byte(x):
    return np.clip(x, 0, 255).astype(np.uint8)


def warp_rgba(image, operation, *, transparent_border=False):
    # A previously opaque crop can acquire fractional coverage along a
    # transformed edge. Only skip conversion when the sampler stays in bounds.
    if not transparent_border and image[:, :, 3].min() == 255:
        return operation(image)
    v = image.astype("f")
    v[:, :, :3] *= v[:, :, 3:] / 255
    result = operation(v)
    result[:, :, :3] *= 255 / np.maximum(result[:, :, 3:], 1e-5)
    return byte(result + 0.5)


def particles(kind, w, h, t, p):
    rng = np.random.default_rng(232)
    mask = np.zeros((h, w), np.uint8)
    speed = {
        "snow": 0.2,
        "rain": 0.86,
        "stars": 0,
        "dust": -0.03,
        "bokeh": -0.08,
        "float": -0.13,
    }[kind]
    for x, y, r in rng.random((int(30 + p * 170), 3)):
        phase = t * 2 + 35 * x
        x = int(w * ((x + math.sin(phase) * (0.024 if speed else 0)) % 1))
        y = int(h * ((y + t * speed * (r + 0.45)) % 1))
        radius = max(1, round((0.4 + r) * h / 200))
        v = int(115 + 100 * math.sin(phase))
        if kind == "rain":
            cv.line(mask, (x, y), (x - radius * 2, y + radius * 7), 180, 1, cv.LINE_AA)
        elif kind == "stars":
            for a, b in ((1, 0), (0, 1)):
                cv.line(
                    mask,
                    (x - 2 * radius * a, y - 2 * radius * b),
                    (x + 2 * radius * a, y + 2 * radius * b),
                    v,
                    1,
                    cv.LINE_AA,
                )
        elif kind == "bokeh":
            cv.circle(mask, (x, y), radius * 6, v // 2, -1, cv.LINE_AA)
        elif kind == "dust":
            cv.circle(mask, (x, y), max(1, radius // 2), v, -1)
        elif kind == "float":
            cv.circle(mask, (x, y), 2 * radius, 200, 1, cv.LINE_AA)
        else:
            cv.circle(mask, (x, y), radius, 218, -1, cv.LINE_AA)
    blur = cv.GaussianBlur(mask, (0, 0), max(0.5, h / (65 if kind == "bokeh" else 240)))
    rgb = cv.addWeighted(mask, 0.8, blur, 0.9, 0)[:, :, None]
    return byte(
        rgb
        * np.array(
            [0.55, 0.82, 1] if kind in ("snow", "rain", "float") else [1, 0.8, 0.48],
            "f",
        )
    )


def apply(image, row, frame=0, fps=30, params=None):
    uid = row["type"]
    params = params if params is not None else row.get("params", {})
    mix = params.get("mix", 100) / 100
    if not mix:
        return image
    p = params.get("amount", 48) / 100
    kind = uid.split(".", 1)[1]
    h, w = image.shape[:2]
    t = frame / fps
    rgb = np.ascontiguousarray(image[:, :, :3])
    alpha = image[:, :, 3]
    rng = np.random.default_rng(frame % 2**32)
    k = max(1, round(h * p / 28))

    def blur(x, s=1):
        from masking import blur as soften

        return soften(x, max(0.5, k * s) / 0.45)

    def gray():
        return cv.cvtColor(rgb, cv.COLOR_RGB2GRAY)

    def mono(x):
        return cv.cvtColor(x, cv.COLOR_GRAY2RGB)

    def grid():
        y, x = np.indices((h, w), dtype="f")
        return x - w * 0.5, y - h * 0.5

    def remap(x, y):
        return warp_rgba(
            image,
            lambda a: cv.remap(
                a,
                (x + w * 0.5).astype("f"),
                (y + h * 0.5).astype("f"),
                cv.INTER_LINEAR,
                borderMode=cv.BORDER_REFLECT_101,
            ),
        )

    if uid.startswith("look.classic."):
        from creative import LOOKS

        matrix = np.array(LOOKS[uid.split(".")[-1]][1], "f").reshape(3, 3)
        out = cv.transform(rgb, np.eye(3, dtype="f") * (1 - mix) + matrix * mix)
        mix = 1
    elif uid == "ffmpeg.negate":
        out = 255 - rgb
    elif uid == "ffmpeg.mono":
        out = mono(gray())
    elif uid == "ffmpeg.brighten":
        out = cv.add(rgb, (31, 31, 31))
    elif uid == "ffmpeg.gblur":
        out = cv.GaussianBlur(rgb, (0, 0), 5)
    elif uid.startswith("look."):
        out = color_lut.transform(rgb, uid, row.get("cube", ""))
    elif kind in ("glow", "bloom", "neon"):
        if kind == "glow":
            light = blur(cv.subtract(rgb, (78, 78, 78)), 0.65)
        elif kind == "bloom":
            light = blur(
                cv.multiply(
                    rgb,
                    mono(cv.threshold(gray(), 165, 255, cv.THRESH_BINARY)[1]),
                    scale=1 / 255,
                ),
                1.8,
            )
        else:
            edge = cv.Canny(gray(), 55, 145)
            light = byte(
                cv.add(edge, blur(edge, 0.25))[:, :, None]
                * np.array([0.25, 0.84, 1], "f")
            )
        out = cv.addWeighted(rgb, 1, light, 1 + p * 2, 0)
    elif kind == "flare":
        x, y = grid()
        r = np.hypot(x + 0.24 * w, y + 0.18 * h) / h
        v = (
            np.exp(-r * 12)
            + 0.2 * np.exp(-abs(r - 0.34) * 65)
            + 0.24 * np.exp(-abs(y / h + 0.18) * 140)
        )
        out = byte(rgb + v[:, :, None] * np.array([620, 415, 262], "f") * p)
    elif kind == "flash":
        out = cv.convertScaleAbs(
            rgb, alpha=1, beta=(0.5 + 0.5 * math.cos(t * 10)) ** 4 * 390 * p
        )
    elif kind in ("dispersion", "rgb"):
        out = rgb.copy()
        for ch, d in [(0, -1), (2, 1)]:
            m = cv.getRotationMatrix2D(
                (w / 2, h / 2), 0, 1 + d * p * 0.08 if kind == "dispersion" else 1
            )
            if kind == "rgb":
                m[0, 2] = k * d
            out[:, :, ch] = cv.warpAffine(
                rgb[:, :, ch], m, (w, h), borderMode=cv.BORDER_REFLECT
            )
    elif kind in ("shake", "zoom"):
        x, y = grid()
        if kind == "shake":
            out = remap(x + k * math.sin(71 * t + 2), y + k * math.sin(92 * t + 1))
        else:
            z = 1 + 0.05 * p + 0.45 * p * (1 - math.exp(-max(0, t) / 4))
            out = remap(x / z, y / z)
    elif kind == "radial":

        def radial(a):
            s = np.zeros_like(a, dtype="f")
            for z in np.linspace(1, 1 + 0.42 * p, 9):
                s += cv.warpAffine(
                    a, cv.getRotationMatrix2D((w / 2, h / 2), 0, z), (w, h)
                )
            return s / 9

        out = warp_rgba(image, radial)
    elif kind == "motion":
        out = warp_rgba(image, lambda a: cv.blur(a, (4 * k + 1, 1)))
    elif kind in ("ripple", "fisheye", "twist", "kaleido", "crt"):
        x, y = grid()
        r = np.hypot(x, y) / h
        if kind == "ripple":
            delta = r - (0.1 + t * 0.58) % 0.87
            z = 1 + p * 0.4 * np.cos(delta * 82) * np.exp(-160 * delta**2)
            out = remap(x * z, y * z)
        elif kind == "fisheye":
            z = 1 - 0.88 * p * np.exp(-4 * r * r)
            out = remap(x * z, y * z)
        elif kind == "crt":
            z = 1 + p * 0.35 * r * r
            out = remap(x * z, y * z)
            out[:, :, :3] = byte(
                out[:, :, :3] * (1 - p * 0.36 * (np.arange(h)[:, None, None] % 2))
            )
        else:
            angle = np.arctan2(y, x)
            if kind == "twist":
                angle += p * 5 * np.exp(-7 * r * r)
            else:
                a = math.pi / (3 + int(p * 10))
                angle = abs((angle + a) % (2 * a) - a)
            out = remap(r * h * np.cos(angle), r * h * np.sin(angle))
    elif kind == "glitch":
        out = rgb.copy()
        for _ in range(10):
            y = rng.integers(h)
            band = out[y : y + int(rng.integers(1, k * 4 + 1))]
            band[:] = np.roll(band, int(rng.integers(-k * 7, k * 7 + 1)), axis=1)
            band[:, :, 1] //= 2
    elif kind == "scan":
        out = rgb.copy()
        out[:: max(3, round(h / 135))] = byte(
            out[:: max(3, round(h / 135))] * (1 - 0.94 * p)
        )
    elif kind in ("pixel", "mosaic", "split"):
        if kind == "split":
            n = 2 + int(2 * p)
            tile = warp_rgba(image, lambda a: cv.resize(a, (math.ceil(w / n), h)))
            out = np.tile(tile, (1, n, 1))[:, :w]
        else:
            mode = cv.INTER_NEAREST if kind == "pixel" else cv.INTER_AREA
            dim = max(2, k * 2)
            out = warp_rgba(
                image,
                lambda a: cv.resize(
                    cv.resize(
                        a, (max(1, w // dim), max(1, h // dim)), interpolation=mode
                    ),
                    (w, h),
                    interpolation=cv.INTER_NEAREST,
                ),
            )
    elif kind == "halftone":
        x, y = grid()
        dot = np.hypot(x % (2 * k) - k, y % (2 * k) - k) / k
        out = mono(
            np.where(dot > 1.32 * np.sqrt(1 - gray() / 255), 255, 0).astype("uint8")
        )
    elif kind == "invert":
        out = 255 - rgb
    elif kind == "emboss":
        out = mono(
            cv.filter2D(
                gray(), -1, np.array([[-2, -1, 0], [-1, 0, 1], [0, 1, 2]]), delta=128
            )
        )
    elif kind == "sketch":
        g = gray()
        out = mono(cv.divide(g, cv.max(blur(g), 1), scale=255))
    elif kind == "grain":
        out = byte(rgb + rng.standard_normal((h, w, 1), dtype=np.float32) * p * 63)
    elif kind == "mirror":
        out = cv.flip(image, 1)
    elif kind in ("vignette", "edgeblur"):
        x, y = grid()
        m = np.clip((np.hypot(x / w, y / h) - 0.19) * p * 5, 0, 1)[:, :, None]
        out = byte((1 - m) * rgb + (m * blur(rgb) if kind == "edgeblur" else 0))
    elif kind in ("snow", "rain", "stars", "dust", "bokeh", "float"):
        out = cv.add(rgb, particles(kind, w, h, t, p))
    else:
        raise ValueError("未知帧处理器")
    if out.shape[2] == 3:
        result = np.empty_like(image)
        result[:, :, :3] = out
        result[:, :, 3] = alpha
    else:
        result = byte(out) if out.dtype != np.uint8 else out
    if mix == 1:
        return result
    if out.shape[2] == 3:
        return cv.addWeighted(image, 1 - mix, result, mix, 0)
    a = image[:, :, 3:].astype("f") * (1 - mix)
    b = result[:, :, 3:].astype("f") * mix
    result_rgb = (rgb * a + result[:, :, :3] * b) / np.maximum(0.0001, a + b)
    return byte(np.concatenate([result_rgb, a + b], axis=2) + 0.5)


def process(image, config, frame):
    import core

    at = config["first"] + frame
    if config["stage"] == "finish":
        import finishing
        return finishing.render(image,config["values"])
    if config["stage"] == "source":
        import video_analysis
        return video_analysis.transform(image,config,frame)
    if config["stage"] == "effects":
        for row in config["rows"]:
            if "span" in row and not row["span"][0] <= at < row["span"][1]:
                continue
            params = row["params"].copy()
            for param in effects.BY_ID[row["type"]].parameters:
                key = effects.channel(row, param)
                if core.anchors(config["anim"], key):
                    params[param.key] = core.value_at(
                        dict(config["anim"], src=0, start=0), at, key
                    )
            image = apply(image, row, at, config["fps"], params)
        return image
    if config["stage"] == "transform":
        from motion import warp

        return warp(image, config, at)
    from masking import composite

    return composite(image, config, at)
