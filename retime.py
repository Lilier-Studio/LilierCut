"""Clip time maps in integer hundredths of a project frame."""

from copy import deepcopy
from functools import lru_cache
import fades

REVERSE_LIMIT = 300


def special(c):
    return any(k in c for k in ("reverse", "hold", "ramp"))


def validate(c):
    import transitions

    if not special(c):
        return
    if (
        sum(k in c for k in ("reverse", "hold", "ramp")) != 1
        or c["kind"] == "image"
        or c.get("speed", 100) != 100
        or c.get("phase")
        or c.get("tail")
        or transitions.attached(c)
    ):
        raise ValueError("特殊时间模式不能叠加定速、图片或转场")
    if "reverse" in c and (
        c["reverse"] is not True
        or c["length"] > REVERSE_LIMIT
        or c["src"] >= c["total"]
    ):
        raise ValueError("倒放限 300 帧以内，请先分割片段")
    if "hold" in c and (
        c["hold"] is not True
        or c["audio"]
        or c["kind"] != "video"
        or c["src"] >= c["total"]
    ):
        raise ValueError("定格必须引用有效视频帧且静音")
    if "ramp" in c:
        ramp = c["ramp"]
        if isinstance(ramp, dict):
            check_curve(ramp)
            if (
                type(c.get("ramp_at")) is not int
                or c["ramp_at"] < 0
                or c["src"] + ramp["span"] > c["total"]
            ):
                raise ValueError("曲线变速源范围越界")
            return
        if (
            not isinstance(ramp, list)
            or len(ramp) != 4
            or any(type(v) is not int for v in ramp)
            or any(not 25 <= v <= 400 for v in ramp[:3])
            or not 24 <= ramp[3] <= 9999999
            or type(c.get("ramp_at")) is not int
            or c["ramp_at"] < 0
            or c["src"] + ramp[3] > c["total"]
        ):
            raise ValueError("变速曲线或源范围无效")


def check_curve(ramp):
    points = ramp.get("points")
    if (
        ramp.keys() != {"points", "span"}
        or type(ramp["span"]) is not int
        or not 24 <= ramp["span"] <= 9999999
        or not isinstance(points, list)
        or not 2 <= len(points) <= 12
        or any(
            not isinstance(p, list)
            or len(p) != 4
            or any(type(v) is not int for v in p)
            or any(not 25 <= v <= 400 for v in p[1:])
            for p in points
        )
        or points[0][0] != 0
        or points[-1][0] != 1000
        or any(a[0] >= b[0] for a, b in zip(points, points[1:]))
    ):
        raise ValueError(
            "曲线需要 2–12 个递增节点，覆盖源进度 0–1000，速度和手柄范围为 25–400%"
        )


def velocity(a, b, t):
    # Bezier handles at one and two thirds of each source interval.
    u = 1 - t
    return u**3 * a[1] + 3 * u * u * t * a[3] + 3 * u * t * t * b[2] + t**3 * b[1]


@lru_cache(maxsize=128)
def curve_sections(points, span):
    # Integrate reciprocal speed, keeping fractional time through every knot.
    # Subdivide where the output clock bends most. Bound FFmpeg input count.
    import bisect

    xs, ts = [0.0], [0.0]
    for a, b in zip(points, points[1:]):
        step = (b[0] - a[0]) * span / 1000 / 128
        for k in range(128):
            xs.append(a[0] * span / 1000 + (k + 1) * step)
            ts.append(ts[-1] + step * 100 / velocity(a, b, (k + 0.5) / 128))

    def at(x):
        i = max(1, min(len(xs) - 1, bisect.bisect_left(xs, x)))
        return ts[i - 1] + (x - xs[i - 1]) * (ts[i] - ts[i - 1]) / (xs[i] - xs[i - 1])

    total = round(ts[-1])
    bounds = [(0, 0), (span, total)]
    while len(bounds) < 49:
        best = (0.24, 0, 0, 0)
        for i, ((x, t), (end, stop)) in enumerate(zip(bounds, bounds[1:])):
            if end - x < 2 or stop - t < 2:
                continue
            for k in range(1, 8):
                mid = round(x + (end - x) * k / 8)
                goal = at(mid)
                stamp = round(goal)
                if x < mid < end and t < stamp < stop:
                    err = abs(
                        goal - (at(x) + (at(end) - at(x)) * (mid - x) / (end - x))
                    )
                    if err > best[0]:
                        best = (err, i + 1, mid, stamp)
        _, i, x, t = best
        if not i:
            break
        bounds.insert(i, (x, t))
    return tuple(
        (t, x, stop - t, end - x) for (x, t), (end, stop) in zip(bounds, bounds[1:])
    )


def source_span(ramp):
    return ramp["span"] if isinstance(ramp, dict) else ramp[3]


def sections(ramp):
    """Approximate a three-point speed profile with a bounded number of constant-rate spans."""
    if isinstance(ramp, dict):
        yield from curve_sections(tuple(map(tuple, ramp["points"])), ramp["span"])
        return
    a, m, b, span = ramp
    count = min(16, max(4, span // 12))
    at = source = 0
    for i in range(count):
        # Sample the curve at the center of each equal source interval.
        t = 2 * i + 1
        x, y, u = (a, m, t) if t <= count else (m, b, t - count)
        rate = x + round((y - x) * u / count)
        end = round((i + 1) * span / count)
        length = max(1, round((end - source) * 100 / rate))
        yield at, source, length, end - source
        at += length
        source = end


def ramp_length(ramp):
    return sum(length for _, _, length, _ in sections(ramp))


def tick(c, delta):
    base = c["src"] * 100
    if c.get("hold"):
        return base
    if c.get("reverse"):
        return base - 100 * delta
    if "ramp" in c:
        pos = c["ramp_at"] + delta
        for at, src, length, span in sections(c["ramp"]):
            if pos < at + length:
                return base + src * 100 + (pos - at) * span * 100 // length
        return base + source_span(c["ramp"]) * 100
    return base + c.get("phase", 0) + delta * c.get("speed", 100)


def left_room(c):
    if c.get("reverse"):
        return min(REVERSE_LIMIT - c["length"], c["total"] - 1 - c["src"])
    if c.get("hold"):
        return c["start"]
    if "ramp" in c:
        return c["ramp_at"]
    return tick(c, 0) // c.get("speed", 100)


def change(c, op, args, offset):
    import transitions

    if (
        transitions.attached(c)
        or c["kind"] == "image"
        or c.get("speed", 100) != 100
        or c.get("phase")
    ):
        raise ValueError("请先恢复原速并移除转场，再调整时间")
    if op == "reverse" and not c.get("hold") and "ramp" not in c:
        if c.get("reverse"):
            c["src"] -= c["length"] - 1
            del c["reverse"]
            if c.get("key_offset") == c["src"]:
                c.pop("key_offset")
        else:
            c.update(reverse=True, key_offset=offset(c), src=c["src"] + c["length"] - 1)
    elif op == "ramp" and not c.get("hold") and not c.get("reverse"):
        curve = args.pop("points", None)
        values = args.pop("rates", None)
        if curve is not None and values is not None:
            raise ValueError("请选择一种曲线模式")
        if curve is None and (
            not isinstance(values, list)
            or len(values) != 3
            or any(type(v) is not int or not 25 <= v <= 400 for v in values)
        ):
            raise ValueError("三个速度值必须为 25–400 的整数")
        if "ramp" in c:
            if c["ramp_at"] or c["length"] != ramp_length(c["ramp"]):
                raise ValueError("裁剪过的曲线片段请先恢复原速")
            span = source_span(c["ramp"])
        else:
            span = c["length"]
        if span < 24:
            raise ValueError("曲线变速至少需要 24 帧")
        if values == [100] * 3:
            restore(c)
            return
        if curve is not None:
            ramp = {"points": deepcopy(curve), "span": span}
            check_curve(ramp)
            if all(all(v == 100 for v in p[1:]) for p in curve):
                restore(c)
                return
        else:
            ramp = [*values, span]
        c.update(ramp=ramp, ramp_at=0, key_offset=offset(c), length=ramp_length(ramp))
    else:
        raise ValueError("请先退出倒放、定格或曲线变速")


def restore(c):
    if "ramp" not in c:
        return
    start = tick(c, 0) // 100
    end = (tick(c, c["length"]) + 99) // 100
    c.update(src=start, length=end - start)
    del c["ramp"], c["ramp_at"]
    if c.get("key_offset") == start:
        c.pop("key_offset")


def freeze(doc, i, frame, length, split_clip, value_at, channels):
    import transitions

    c = doc[i]
    if (
        c["kind"] != "video"
        or transitions.attached(c)
        or special(c)
        or "part" in c
        or type(frame) is not int
        or not c["start"] <= frame < c["start"] + c["length"]
    ):
        raise ValueError("请将播放头放在未拆合、未加转场的正放视频内")
    if type(length) is not int or not 1 <= length <= 18000:
        raise ValueError("定格时长应为 1–18000 帧")
    for other in doc:
        if (
            other is not c
            and other["track"] == c["track"]
            and other["start"] > c["start"]
        ):
            if "group" in other:
                raise ValueError("顺延会影响编组，请先解组")
            other["start"] += length
    import effects

    hold = deepcopy(c)
    from core import renew_ids

    renew_ids([hold])
    for channel, (_, row, p) in effects.bindings(hold).items():
        if c.get("keys", {}).get(channel):
            effects.set_static(row, p, value_at(c, frame, channel))
    for key in channels:
        if key == "motion":
            hold["x"], hold["y"] = value_at(c, frame, key)
        elif key != "gain" and (key in c or key in c.get("keys", {})):
            hold[key] = value_at(c, frame, key)
    for k in (
        "audio_fx",
        "fades",
        "keys",
        "motion",
        "curves",
        "intervals",
        "speed",
        "phase",
        "tail",
        "key_offset",
    ):
        hold.pop(k, None)
    hold.update(
        start=frame,
        src=tick(c, frame - c["start"]) // 100,
        length=length,
        audio=False,
        hold=True,
    )
    if frame == c["start"]:
        c["start"] += length
        doc.insert(i, hold)
    else:
        right = split_clip(c, frame)
        right["start"] += length
        doc[i + 1 : i + 1] = [hold, right]


def layers(render, start, n, offset):
    for item in render:
        c = item[0]
        if "ramp" not in c and not c.get("reverse"):
            yield item
            continue
        left = max(0, start - c["start"])
        end = min(c["length"], start + n - c["start"])
        if left >= end:
            continue
        if c.get("reverse"):
            # Bound each reverse filter's retained source frames.
            for pos in range(left, end, 15):
                size = min(15, end - pos)
                layer = dict(
                    c,
                    start=c["start"] + pos,
                    length=size,
                    src=c["src"] - pos - size + 1,
                    key_offset=offset(c) + pos,
                )
                if "fades" in c:
                    fades.store(layer, fades.window(c, pos, pos + size))
                yield layer, [], None, None
            continue
        for at, src, length, span in sections(c["ramp"]):
            local = at - c["ramp_at"]
            lo, hi = max(left, local), min(end, local + length)
            if lo >= hi:
                continue
            # Each virtual span starts on its own integral source boundary.
            layer = dict(
                c,
                start=c["start"] + lo,
                length=hi - lo,
                src=c["src"] + src,
                key_offset=offset(c) + lo,
            )
            layer.pop("ramp")
            layer.pop("ramp_at")
            layer["_rate"] = (span, length, lo - local)
            if "fades" in c:
                fades.store(layer, fades.window(c, lo, hi))
            yield layer, [], None, None
