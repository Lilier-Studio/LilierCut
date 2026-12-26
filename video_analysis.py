"""Cancellable source-space motion and exposure analysis, independent of seek order."""

from pathlib import Path
import subprocess
import struct

import cv2 as cv
import numpy as np

import finishing as fx


def decode(path, at, fps, count, check):
    import core

    # Start at a whole second so variable cadence aligns to the project clock.
    second, skip = divmod(at, fps)
    args = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-ss",
        str(second),
        "-i",
        str(path),
        "-an",
        "-vf",
        f"fps={fps},trim=start_frame={skip},scale=384:384:force_original_aspect_ratio=decrease",
        "-frames:v",
        str(count),
        "-f",
        "image2pipe",
        "-c:v",
        "bmp",
        "-pix_fmt",
        "bgr24",
        "-",
    ]
    with subprocess.Popen(
        args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **core.hidden()
    ) as proc:
        try:
            for _ in range(count):
                check()
                head = proc.stdout.read(6)
                if not head.startswith(b"BM"):
                    break
                length = struct.unpack("<I", head[2:])[0]
                data = head + proc.stdout.read(length - 6)
                image = cv.imdecode(np.frombuffer(data, np.uint8), cv.IMREAD_COLOR)
                if image is None:
                    break
                yield cv.cvtColor(image, cv.COLOR_BGR2RGB)
        finally:
            if proc.poll() is None:
                proc.kill()


def still(path, at, fps, check):
    stream = decode(path, at, fps, 1, check)
    try:
        result = next(stream, None)
        if result is None:
            raise ValueError("无法读取指定帧，请检查图片、视频或素材位置。")
        return result
    finally:
        stream.close()


def color_sample(clip, at, fps, reference, progress, check):
    import core

    src = (
        0
        if clip["kind"] == "image"
        else core.source_tick(clip, at - clip["start"]) // 100
    )
    original = still(clip["path"], src, fps, check)
    progress(1, 2)
    if not reference:
        return fx.auto(original)
    if not Path(reference).is_file():
        raise ValueError("请选择本地参考图片或视频。")
    target = still(reference, 0, fps, check)
    return dict(match=fx.match(original, target), mix=80)


def movement(prev, gray):
    pts = cv.goodFeaturesToTrack(prev, 140, 0.01, 7)
    if pts is None or len(pts) < 4:
        return np.zeros(2)
    nxt, good, err = cv.calcOpticalFlowPyrLK(prev, gray, pts, None)
    use = (good.ravel() > 0) & (err.ravel() < 28)
    if use.sum() < 4:
        return np.zeros(2)
    return np.median((nxt - pts)[use].reshape(-1, 2), axis=0) / gray.shape[::-1]


def subject(gray):
    h, w = gray.shape
    found = fx.faces(gray)
    if len(found):
        x, y, a, b = max(found, key=lambda box: box[2] * box[3])
        return [(x + 0.5 * a) / w, (y + 0.75 * b) / h]
    # Favor a connected, textured foreground when no frontal face is visible.
    e = cv.absdiff(gray, cv.GaussianBlur(gray, (0, 0), 6))
    edge = cv.GaussianBlur(e.astype("f"), (0, 0), max(2, min(w, h) / 9))
    total = edge.sum()
    if total < 1:
        return [0.5, 0.5]
    weights = edge**3
    return [
        np.average(np.arange(w), weights=weights.sum(0)) / w,
        np.average(np.arange(h), weights=weights.sum(1)) / h,
    ]


def smooth(data, radius):
    size = radius * 2 + 1
    window = np.pad(data, ((radius, radius), (0, 0)), mode="edge")
    sums = np.vstack((np.zeros(data.shape[1]), np.cumsum(window, axis=0)))
    return (sums[size:] - sums[:-size]) / size


def analyze(clip, fps, progress, check):
    import core

    if clip["kind"] == "image":
        origin, count = 0, 1
    else:
        ticks = [core.source_tick(clip, i) // 100 for i in (0, clip["length"] - 1)]
        origin = min(ticks)
        count = max(ticks) - origin + 1
    if count > 54000:
        raise ValueError("单次最多分析 54000 个源帧，请先分割片段。")
    prev = None
    rows = []
    cuts = [0]
    pos = np.zeros(2)
    for i, rgb in enumerate(decode(clip["path"], origin, fps, count, check)):
        gray = cv.cvtColor(rgb, cv.COLOR_RGB2GRAY)
        if prev is not None:
            delta = cv.absdiff(gray, prev)
            if delta.mean() > 55 and delta.std() > 32:
                cuts.append(i)
                pos = np.zeros(2)
            else:
                pos += movement(prev, gray)
        if i == cuts[-1] or i % max(1, fps // 8) == 0:
            center = subject(gray)
        rows.append([*pos, max(8, gray.mean()), *center])
        prev = gray
        progress(i + 1, count)
    if not rows or len(rows) < count - 1:
        raise ValueError("素材缺帧，请检查源文件。")
    cuts.append(len(rows))
    output = []
    for a, b in zip(cuts, cuts[1:]):
        check()
        data = np.array(rows[a:b])
        avg = smooth(data, max(2, round(fps * 0.24)))
        shifts = np.clip(avg[:, :2] - data[:, :2], -0.075, 0.075)
        gain = np.clip(avg[:, 2] / data[:, 2] - 1, -0.35, 0.35)
        output.extend(
            np.rint(np.column_stack((shifts, gain, avg[:, 3:])) * 10000)
            .astype(int)
            .tolist()
        )
    return dict(origin=origin, track=output)


def transform(image, config, frame):
    h, w = image.shape[:2]
    index = (
        config["first"] + (frame * config["step"] + config["phase"]) // 100
    ) - config["origin"]
    rows = config["track"]
    dx, dy, gain, cx, cy = rows[min(max(0, index), len(rows) - 1)]
    strength = config["shake"] / 100
    zoom = 1 + 0.16 * strength
    offset = np.array([w * dx, h * dy]) * strength / 10000
    if config["follow"]:
        ratio = config["ratio"]
        room = np.array([max(0, w - h * ratio), max(0, h - w / ratio)]) * 0.5
        offset += np.clip([w * (0.5 - cx / 10000), h * (0.5 - cy / 10000)], -room, room)
    if strength or offset.any():
        mat = np.array(
            [
                [zoom, 0, (1 - zoom) * w * 0.5 + offset[0]],
                [0, zoom, (1 - zoom) * h * 0.5 + offset[1]],
            ],
            "f",
        )
        image = cv.warpAffine(image, mat, (w, h), borderMode=cv.BORDER_REFLECT_101)
    if gain and config["flicker"]:
        image = image.copy()
        image[:, :, :3] = fx.byte(
            image[:, :, :3].astype("f") * (1 + gain * config["flicker"] / 1e6)
        )
    return image


def source_filters(c, origin, fps, preroll, w, h, phase):
    import frame_pipe

    p = c["finish"]
    flow = p.get("flow") and not any(
        k in c for k in ("hold", "reverse", "_rate", "ramp")
    )
    speed = c.get("speed", 100) if flow else 100
    phase = phase if flow else 0
    if flow:
        drop, rem = divmod(preroll * 100 + phase, speed)
        filters = [
            "settb=AVTB",
            f"setpts=(PTS-STARTPTS)*100/{speed}-{rem}/({fps}*{speed}*TB)",
            "tpad=stop_mode=clone:stop=6",
            f"minterpolate=fps={fps}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1:mb_size=8",
        ]
    else:
        drop = preroll
        filters = [f"fps={fps}"]
    if drop or flow:
        filters += [f"trim=start_frame={drop}", "setpts=PTS-STARTPTS"]
    if p.get("track"):
        filters.append(
            frame_pipe.node(
                stage="source",
                fps=fps,
                first=origin,
                track=p["track"],
                origin=p["origin"],
                step=speed,
                phase=phase,
                ratio=w / h,
                **{k: p.get(k, 0) for k in fx.TEMPORAL},
            )
        )
    return filters, flow
