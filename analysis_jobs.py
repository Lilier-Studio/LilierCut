"""Bounded FFmpeg decode windows and cancellable source-indexed analysis."""

import copy
import subprocess
import threading
import uuid

import struct
import cv2 as cv
import numpy as np
from PySide6.QtCore import QThread, Signal

import core
import motion
import masking


class Stopped(Exception):
    pass


class Job(QThread):
    progress = Signal(int, int)
    paused = Signal()
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, parent, fn):
        super().__init__(parent)
        self.fn = fn
        self.resume = threading.Event()
        self.resume.set()

    def checkpoint(self):
        if not self.resume.is_set():
            self.paused.emit()
        while not self.resume.wait(0.1):
            if self.isInterruptionRequested():
                raise Stopped
        if self.isInterruptionRequested():
            raise Stopped

    def run(self):
        try:
            self.checkpoint()
            value = self.fn(self.progress.emit, self.checkpoint)
            self.checkpoint()
            self.done.emit(value)
        except Stopped:
            self.failed.emit("已取消，保留分析前的结果")
        except Exception as e:
            self.failed.emit(str(e)[:220])


def frames(doc, i, start, end, checkpoint, height=540):
    """Inclusive, either direction. Use the same tap as the drawing canvas."""
    backward = end < start
    step = 1 if core.retime.special(doc[i]) else 16
    for pos in range(start, end + (-1 if backward else 1), -step if backward else step):
        checkpoint()
        lo, hi = (
            (max(end, pos - step + 1), pos)
            if backward
            else (pos, min(end, pos + step - 1))
        )
        cmd = core.command(
            doc, "-", height, lo, hi - lo + 1, matte_source=i, analysis=True
        )
        cmd[-2:-1] = ["bmp", "-pix_fmt", "bgr24"]
        with subprocess.Popen(cmd, stdout=subprocess.PIPE, **core.hidden()) as proc:
            try:
                decoded = []
                for _ in range(hi - lo + 1):
                    checkpoint()
                    header = proc.stdout.read(6)
                    if not header.startswith(b"BM"):
                        break
                    (size,) = struct.unpack("<I", header[2:])
                    data = header + proc.stdout.read(size - 6)
                    decoded.append(
                        cv.cvtColor(
                            cv.imdecode(np.frombuffer(data, np.uint8), cv.IMREAD_COLOR),
                            cv.COLOR_BGR2RGB,
                        )
                    )
            finally:
                if proc.poll() is None:
                    proc.kill()
        if len(decoded) != hi - lo + 1:
            raise ValueError("源画面缺帧，分析未应用")
        for j in reversed(range(len(decoded))) if backward else range(len(decoded)):
            checkpoint()
            yield lo + j, decoded[j]


def follow(
    doc,
    i,
    ref,
    lo,
    hi,
    points,
    mode,
    radius,
    search,
    progress,
    checkpoint,
    existing=None,
    object_mask=None,
):
    c = doc[i]
    if len(points) > 256:
        raise ValueError("每个追踪器最多 256 个点")
    if search < radius:
        raise ValueError("搜索半径不得小于特征半径")
    output = copy.deepcopy(existing or {})
    samples = output.setdefault("samples", {})
    first = next(frames(doc, i, ref, ref, checkpoint))[1]
    h, w = first.shape[:2]
    center = np.array([w, h]) * 0.5
    factor = 1080 / h * 100 / core.value_at(c, ref, "scale")

    def target(src):
        if not object_mask or str(src) not in object_mask:
            raise ValueError("请先对所选范围执行智能抠像")
        alpha = masking.decode(object_mask[str(src)])
        m = cv.moments(alpha)
        if m["m00"] < 1000:
            raise ValueError("目标丢失，请校正此帧")
        return np.array(
            [
                [
                    m["m10"] / m["m00"] * w / alpha.shape[1],
                    m["m01"] / m["m00"] * h / alpha.shape[0],
                ]
            ]
        )

    pts = (
        target(motion.source_at(c, ref))
        if mode == "object"
        else np.array(points, dtype="f").reshape(-1, 2) * [w / 1000, h / 1000]
    )
    origin = output.get("origin", ((pts - center) * factor).tolist())
    output.update(
        units=factor * h,
        mode=mode,
        origin=origin,
        reference=output.get("reference", motion.source_at(c, ref)),
        radius=radius,
        search=search,
    )

    def save(f, p, scores, manual=False):
        key = str(motion.source_at(c, f))
        if samples.get(key, {}).get("manual") and not manual:
            return np.array(samples[key]["points"]) / factor + center
        samples[key] = motion.sample(
            origin, (p - center) * factor, scores, mode, manual
        )
        return p

    save(ref, pts, [1] * len(pts), bool(existing))
    done = 1
    progress(done, hi - lo + 1)
    for direction, stop in ((1, hi), (-1, lo)):
        if stop == ref:
            continue
        prev, p = first, pts
        for f, img in frames(doc, i, ref + direction, stop, checkpoint):
            if mode == "object":
                p, scores = target(motion.source_at(c, f)), [1]
            else:
                p, scores = motion.step(prev, img, p, radius, search)
            p = save(f, p, scores)
            prev = img
            done += 1
            progress(done, hi - lo + 1)
    output["range"] = [min(map(int, samples)), max(map(int, samples))]
    return output


def propagate(prev, img, alpha):
    gray = lambda a: cv.cvtColor(a, cv.COLOR_RGB2GRAY)
    flow = cv.calcOpticalFlowFarneback(
        gray(img), gray(prev), None, 0.5, 4, 21, 3, 5, 1.2, 0
    )
    y, x = np.indices(flow.shape[:2], dtype="f")
    return cv.remap(alpha, x + flow[:, :, 0], y + flow[:, :, 1], cv.INTER_LINEAR)


def segment(
    doc,
    i,
    lo,
    hi,
    progress,
    checkpoint,
    *,
    root,
    portrait,
    device,
    budget,
    points=(),
    box=None,
    cloud=None,
    prompt="",
    existing=None,
):
    from segmentation import LocalSegmentationProvider

    model = LocalSegmentationProvider(root, portrait, device, budget)
    out = copy.deepcopy(existing or dict(type="ai", frames={}, id=uuid.uuid4().hex))
    c = doc[i]
    prev = None
    for f, img in frames(doc, i, lo, lo if c["kind"] == "image" else hi, checkpoint):
        src = str(motion.source_at(c, f))
        if prev is None:
            prompts = (
                cloud.predict(img, prompt=prompt)
                if cloud
                else [dict(points=points, box=box)]
            )
            checkpoint()
        if portrait:
            alpha = model.predict(img)
        elif prev is None:
            alpha = np.maximum.reduce([model.predict(img, **item) for item in prompts])
        else:
            alpha = propagate(prev, img, alpha)
            if (f - lo) % 6 == 0:
                h, w = alpha.shape
                masks = []
                for contour in cv.findContours(
                    (alpha > 128).astype("uint8"),
                    cv.RETR_EXTERNAL,
                    cv.CHAIN_APPROX_SIMPLE,
                )[0]:
                    if cv.contourArea(contour) < 64:
                        continue
                    x, y, bw, bh = cv.boundingRect(contour)
                    masks.append(
                        model.predict(
                            img,
                            box=[
                                x * 1000 / w,
                                y * 1000 / h,
                                (x + bw) * 1000 / w,
                                (y + bh) * 1000 / h,
                            ],
                        )
                    )
                    if len(masks) >= 12:
                        break
                if not masks:
                    raise ValueError(f"第 {f} 帧目标丢失，请重新标记")
                alpha = cv.addWeighted(np.maximum.reduce(masks), 0.85, alpha, 0.15, 0)
        out["frames"][src] = masking.encode(alpha)
        if c["kind"] == "image":
            out["still"] = out["frames"][src]
            progress(1, 1)
            break
        prev = img
        progress(f - lo + 1, hi - lo + 1)
    out["model"] = "MODNet" if portrait else "SAM 2.1"
    return out
