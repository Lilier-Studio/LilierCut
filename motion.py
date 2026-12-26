"""Layer-space motion and source-clock tracking. Matrices use 1080-height editor units."""

import math
from uuid import uuid4
import numpy as np
import cv2 as cv
import core

MODES = {
    "point": "单点",
    "pair": "双点",
    "affine": "仿射",
    "plane": "平面四角",
    "object": "AI 目标",
}
CHANNELS = ["position", "angle", "scale"]


def step(prev, current, pts, radius=9, search=36):
    """LK plus forward/backward verification, with bounded template recovery."""
    a, b = [cv.cvtColor(im, cv.COLOR_RGB2GRAY) for im in (prev, current)]
    pts = np.asarray(pts, np.float32).reshape(-1, 1, 2)
    opts = dict(winSize=(radius * 2 + 1,) * 2, maxLevel=3)
    dst, ok, _ = cv.calcOpticalFlowPyrLK(a, b, pts, None, **opts)
    back, status, _ = cv.calcOpticalFlowPyrLK(b, a, dst, None, **opts)
    scores = []
    h, w = a.shape
    for j, pt in enumerate(pts[:, 0]):
        x, y = map(round, pt)
        r = radius
        left, top = max(0, x - r), max(0, y - r)
        source = a[top : y + r + 1, left : x + r + 1]
        i, k = max(0, left - search), max(0, top - search)
        roi = b[k : y + r + search + 1, i : x + r + search + 1]
        error = np.linalg.norm(pt - back[j, 0])
        quality = 0.0
        if ok[j, 0] and status[j, 0] and np.linalg.norm(pt - dst[j, 0]) <= search:
            quality = math.exp(-error / 2)
        if source.size and source.std() > 2:
            match = cv.matchTemplate(roi, source, cv.TM_CCOEFF_NORMED)
            _, peak, _, (dx, dy) = cv.minMaxLoc(match)
            loc = np.array([i + dx + x - left, k + dy + y - top])
            if quality < 0.5 or (peak > 0.95 and np.linalg.norm(loc - dst[j, 0]) > 2):
                dst[j, 0] = loc
                quality = max(0, peak)
            else:
                quality *= max(0, peak)
        else:
            quality = 0.0
        if quality < 0.15:
            dst[j, 0] = pt
        dst[j, 0] = np.clip(dst[j, 0], [0, 0], [w - 1, h - 1])
        scores.append(float(min(1, quality)))
    return dst[:, 0], scores


def sample(origin, points, scores, mode, manual=False):
    a, b = np.asarray(origin, "f"), np.asarray(points, "f")
    if (
        a.shape != b.shape
        or len(a) < dict(point=1, pair=2, affine=3, plane=4, object=1)[mode]
    ):
        raise ValueError("追踪点数量不足")
    if mode in ("point", "object"):
        mat = np.eye(3)
        mat[:2, 2] = (b - a).mean(0)
    elif mode == "plane":
        mat, _ = cv.findHomography(a, b, cv.RANSAC, 3.0)
    else:
        estimate = cv.estimateAffinePartial2D if mode == "pair" else cv.estimateAffine2D
        m, inliers = estimate(a, b, ransacReprojThreshold=3.0)
        mat = None if m is None else np.vstack((m, [0, 0, 1]))
    if mat is None or not np.isfinite(mat).all() or abs(np.linalg.det(mat)) < 1e-7:
        raise ValueError("无法估计变换，请校正追踪点，平面四角不能共线")
    return dict(
        points=b.tolist(),
        position=b.mean(0).tolist(),
        matrix=mat.tolist(),
        angle=math.degrees(math.atan2(mat[1, 0], mat[0, 0])),
        scale=math.hypot(mat[0, 0], mat[1, 0]) * 100,
        confidence=float(np.mean(scores)),
        manual=manual,
    )


def validate(d):
    ids = {c["uid"]: c for c in d if "uid" in c and isinstance(c["uid"], str)}
    if len(ids) != sum("uid" in c for c in d):
        raise ValueError("图层编号无效或重复")
    for c in d:
        trackers = c.get("trackers", {})
        if not isinstance(trackers, dict):
            raise ValueError("追踪器格式错误")
        if trackers and not c.get("uid"):
            raise ValueError("追踪器缺少素材编号")
        for key, t in trackers.items():
            if (
                not isinstance(t, dict)
                or t.get("mode") not in MODES
                or t.get("source") != c.get("uid")
                or not isinstance(t.get("samples"), dict)
                or not t["samples"]
            ):
                raise ValueError("追踪数据无效")
            origin = t.get("origin")
            if (
                not isinstance(origin, list)
                or not 1 <= len(origin) <= 256
                or not valid_points(origin)
                or type(t.get("reference")) != int
            ):
                raise ValueError("追踪参考帧无效")
            if any(
                type(t.get(k)) != int or not 1 <= t[k] <= 200
                for k in ("radius", "search")
            ):
                raise ValueError("追踪半径无效")
            for f, row in t["samples"].items():
                if (
                    not isinstance(f, str)
                    or not f.isdecimal()
                    or not isinstance(row, dict)
                    or not valid_points(row.get("points"))
                    or len(row["points"]) != len(origin)
                    or type(row.get("confidence")) not in (int, float)
                    or not 0 <= row["confidence"] <= 1
                ):
                    raise ValueError("追踪帧无效")
                _matrix(row.get("matrix"))
        seen = set()
        while "parent" in c:
            link = c["parent"]
            if (
                not isinstance(link, dict)
                or not isinstance(link.get("id"), str)
                or link["id"] not in ids
            ):
                raise ValueError("请先解除子图层绑定")
            if link["id"] in seen:
                raise ValueError("不允许循环父子绑定")
            seen.add(link["id"])
            c = ids[link["id"]]
            if (
                not link.get("channels")
                or not set(link["channels"]) <= set(CHANNELS)
                or (
                    link.get("tracker") and link["tracker"] not in c.get("trackers", {})
                )
            ):
                raise ValueError("绑定通道或追踪器无效")
            _matrix(link.get("rest"))


def valid_points(points):
    return isinstance(points, list) and all(
        isinstance(pt, list)
        and len(pt) == 2
        and all(type(x) in (int, float) and math.isfinite(x) for x in pt)
        for pt in points
    )


def _matrix(raw):
    try:
        mat = np.asarray(raw, dtype=float)
        if (
            mat.shape == (3, 3)
            and np.isfinite(mat).all()
            and abs(np.linalg.det(mat)) > 1e-8
        ):
            return mat
    except (ValueError, TypeError):
        pass
    raise ValueError("无效的变换矩阵")


def source_at(c, f):
    return core.source_tick(c, min(c["length"] - 1, max(0, f - c["start"]))) // 100


def lookup(tracker, source):
    rows = tracker["samples"]
    return rows.get(str(source)) or rows[min(rows, key=lambda k: abs(int(k) - source))]


def shift(x, y):
    return np.array([[1.0, 0, x], [0, 1.0, y], [0, 0, 1.0]])


def local(c, f):
    x, y = core.position(c, f)
    px, py = c.get("pivot", [0, 0])
    r = math.radians(core.value_at(c, f, "angle"))
    scale = core.value_at(c, f, "scale") / 100
    u, v = math.cos(r) * scale, math.sin(r) * scale
    return (
        shift(x + px, y + py)
        @ np.array([[u, -v, 0], [v, u, 0], [0, 0, 1]])
        @ shift(-px, -py)
    )


def track_matrix(c, f, tracker):
    t = c["trackers"][tracker]
    row = lookup(t, source_at(c, f))
    return _matrix(row["matrix"]) @ shift(*np.mean(t["origin"], axis=0))


def world(d, c, f):
    m = local(c, f)
    if "parent" not in c:
        return m
    link = c["parent"]
    parent = next(p for p in d if p.get("uid") == link["id"])
    current = world(d, parent, f)
    if link.get("tracker"):
        current = current @ track_matrix(parent, f, link["tracker"])
    rest = _matrix(link["rest"])
    channels = link["channels"]
    if set(channels) == set(CHANNELS):
        return current @ np.linalg.inv(rest) @ m
    linear = current @ np.linalg.inv(rest)
    r = math.atan2(linear[1, 0], linear[0, 0]) if "angle" in channels else 0
    s = math.hypot(linear[0, 0], linear[1, 0]) if "scale" in channels else 1
    x, y = (current if "position" in channels else rest)[:2, 2]
    u, v = s * math.cos(r), s * math.sin(r)
    return (
        shift(x, y)
        @ np.array([[u, -v, 0], [v, u, 0], [0, 0, 1]])
        @ shift(*-rest[:2, 2])
        @ m
    )


def bake(d, c, frames):
    values = []
    px, py = c.get("pivot", [0, 0])
    for f in frames:
        mat = world(d, c, f)
        if not np.allclose(mat[2], [0, 0, 1], atol=0.0001) or not np.allclose(
            mat[:2, 1], [-mat[1, 0], mat[0, 0]], atol=0.001
        ):
            raise ValueError("透视或非等比仿射请保留动态绑定")
        x, y = (mat @ [px, py, 1])[:2] - [px, py]
        values.append(
            [
                core.offset(c) + f - c["start"],
                round(x),
                round(y),
                round(math.degrees(math.atan2(mat[1, 0], mat[0, 0]))),
                round(math.hypot(*mat[:2, 0]) * 100),
            ]
        )
    c.pop("parent", None)
    for channel in ("motion", "angle", "scale"):
        for key in ("curves", "intervals"):
            c.get(key, {}).pop(channel, None)
    if len(values) == 1:
        _, c["x"], c["y"], c["angle"], c["scale"] = values[0]
        c.pop("motion", None)
        for k in ("angle", "scale"):
            c.get("keys", {}).pop(k, None)
    else:
        c["motion"] = [v[:3] for v in values]
        for i, k in enumerate(("angle", "scale"), 3):
            c.setdefault("keys", {})[k] = [[v[0], v[i]] for v in values]


def edit(
    d,
    i,
    op,
    *,
    frame=0,
    target=None,
    channels=None,
    keep=True,
    tracker=None,
    value=None,
    mask=None,
):
    c = d[i]
    if c["kind"] in ("sound", "audio"):
        raise ValueError("请选择画面图层")
    if op == "tracker":
        c.setdefault("uid", uuid4().hex)
        name = tracker or uuid4().hex
        if value is None:
            c.get("trackers", {}).pop(name, None)
        else:
            c.setdefault("trackers", {})[name] = dict(value, source=c["uid"])
        return
    if op == "unbind":
        if "parent" not in c:
            return
        if keep:
            before = world(d, c, frame)
            c.pop("parent", None)
            # Left-multiply each existing key so animation remains editable.
            delta = before @ np.linalg.inv(local(c, frame))
            frames = (
                range(c["start"], c["start"] + c["length"])
                if c.get("motion")
                or any(core.anchors(c, k) for k in ("angle", "scale"))
                else [frame]
            )
            helper = dict(
                c,
                uid=uuid4().hex,
                x=0,
                y=0,
                angle=0,
                scale=100,
                keys={},
                motion=[],
                pivot=[0, 0],
            )
            c["parent"] = dict(
                id=helper["uid"], channels=CHANNELS, rest=np.linalg.inv(delta).tolist()
            )
            bake([*d, helper], c, frames)
        else:
            c.pop("parent", None)
        return
    if op == "bake":
        bake(d, c, range(c["start"], c["start"] + c["length"]))
        return
    if (
        type(target) != int
        or not 0 <= target < len(d)
        or target == i
        or d[target]["kind"] in ("audio", "sound")
    ):
        raise ValueError("请选择其他图层作为父级")
    p = d[target]
    p.setdefault("uid", uuid4().hex)
    if tracker and tracker not in p.get("trackers", {}):
        raise ValueError("追踪器不存在")
    base = world(d, p, frame)
    if tracker:
        base = base @ track_matrix(p, frame, tracker)
    rest = base if keep else np.eye(3)
    c["parent"] = dict(
        id=p["uid"],
        rest=rest.tolist(),
        channels=CHANNELS if channels is None else list(channels),
        tracker=tracker,
    )


def context(doc):
    keys = (
        "uid",
        "parent",
        "trackers",
        "start",
        "length",
        "src",
        "phase",
        "speed",
        "ramp",
        "ramp_at",
        "hold",
        "reverse",
        "key_offset",
        "x",
        "y",
        "pivot",
        "scale",
        "angle",
        "keys",
        "curves",
        "intervals",
        "motion",
    )
    return [{k: c[k] for k in keys if k in c} for c in doc]


def warp(image, config, f):
    from frame_ops import warp_rgba

    mat = world(config["layers"], config["layer"], f)
    h, w = image.shape[:2]
    px = shift(w / 2, h / 2) @ np.diag([h / 1080, h / 1080, 1])
    transform = px @ mat @ np.linalg.inv(px)
    if np.allclose(transform[:, :2], np.eye(3)[:, :2]) and np.allclose(
        transform[2, 2], 1
    ):
        # Integer translation preserves straight alpha exactly.
        x, y = np.rint(transform[:2, 2]).astype(int)
        if np.allclose([x, y], transform[:2, 2], atol=1e-4):
            result = np.zeros_like(image)
            if abs(x) < w and abs(y) < h:
                result[max(0, y) : min(h, h + y), max(0, x) : min(w, w + x)] = image[
                    max(0, -y) : min(h, h - y), max(0, -x) : min(w, w - x)
                ]
            return result
    # Sparse titles/stickers should not allocate four full-canvas float buffers.
    x, y, width, height = cv.boundingRect(cv.extractChannel(image, 3))
    if not width or not height:
        return np.zeros_like(image)
    return warp_rgba(
        image[y : y + height, x : x + width],
        lambda a: cv.warpPerspective(a, transform @ shift(x, y), (w, h)),
        transparent_border=True,
    )
