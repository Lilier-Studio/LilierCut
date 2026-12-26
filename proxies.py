"""Session-local proxies. Keep all paths out of project and export data."""

import json, shutil, uuid
import layers
from pathlib import Path
import canvas
from core import probe_info, Project, track_count

LIMIT = 2 * 1024**3


class Proxies:
    def __init__(self, w):
        self.w = w
        self.paths = {}
        self.skipped = set()
        self.size = 0
        self.pending = None
        self.pending_stamp = None

    def height(self):
        return max(540, self.w.res.currentData())

    def __bool__(self):
        return bool(self.paths)

    def next(self):
        if self.pending and not any(
            self.stamp(c["path"]) == self.pending_stamp for c in layers.media(self.w.d)
        ):
            self.cancel()
        if self.pending or not self.w.proxy.isChecked():
            return
        for c in layers.media(self.w.d):
            p = c["path"]
            if not c.get("proxy_ok"):
                continue
            fps = canvas.rate(self.w.d)
            stamp = self.stamp(p)
            if not stamp or stamp in self.paths or stamp in self.skipped:
                continue
            target = Path(self.w.tmp.name) / (uuid.uuid4().hex + ".mkv")
            space = min(
                LIMIT - self.size, shutil.disk_usage(target.parent).free - 1024**3
            )
            if space < max(16 * 1024**2, c["total"] * 24000):
                self.skipped.add(stamp)
                self.w.note("可用空间或代理配额不足，使用原片")
                continue
            self.pending = target
            self.pending_stamp = stamp
            height = self.height()
            width = height * 16 // 9
            self.w.proxy.setText("制作代理…")

            def progress(data):
                for line in data.splitlines():
                    if line.startswith(b"frame=") and line[6:].strip().isdigit():
                        percent = min(99, 100 * int(line[6:]) // max(1, c["total"]))
                        self.w.proxy.setText(f"代理 {percent}%")

            def finish(error=None, data=None):
                self.pending = None
                self.w.proxy.setText("自动代理")
                try:
                    if error:
                        raise RuntimeError(error)
                    info = json.loads(data)
                    result = probe_info(str(target), fps, info)
                    # A longer audio stream must not hide truncated video.
                    video = next(
                        s for s in info["streams"] if s["codec_type"] == "video"
                    )
                    duration = video.get("tags", {}).get("DURATION")
                    if duration:
                        hours, minutes, seconds = duration.split(":")
                        frames = round(
                            (int(hours) * 3600 + int(minutes) * 60 + float(seconds))
                            * fps
                        )
                        if frames != c["total"]:
                            raise ValueError("代理视频帧数不匹配")
                    if result["total"] != c["total"] or result["audio"] != (
                        c["audio"] or bool(c.get("part"))
                    ):
                        raise ValueError("代理时长或音轨不匹配")
                    self.paths[stamp] = str(target)
                    self.size += target.stat().st_size
                    self.w.note("代理已就绪 · " + Path(p).name)
                    if not self.w.playing:
                        self.w.seek(self.w.f)
                except Exception as exc:
                    self.skipped.add(stamp)
                    target.unlink(missing_ok=True)
                    self.w.note("代理失败，继续使用原片 · " + str(exc)[-140:])
                self.next()

            self.w.job(
                "proxy",
                [
                    "ffmpeg",
                    "-nostdin",
                    "-progress",
                    "pipe:1",
                    "-nostats",
                    "-v",
                    "error",
                    "-threads",
                    "4",
                    "-filter_threads",
                    "2",
                    "-i",
                    p,
                    "-map",
                    "0:V:0",
                    "-map",
                    "0:a:0?",
                    # Reordered packets beyond an MP4 edit list can add a tail
                    # frame. Bound both streams to the source's project duration.
                    "-t",
                    f"{c['total'] / fps:.9f}",
                    "-vf",
                    f"fps={fps},scale={width}:{height}:flags=fast_bilinear:force_original_aspect_ratio=decrease:force_divisible_by=2",
                    "-c:v",
                    "libx264",
                    "-threads",
                    "3",
                    "-preset",
                    "ultrafast",
                    "-crf",
                    "19",
                    "-g",
                    "5",
                    "-bf",
                    "0",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "pcm_s16le",
                    "-ac",
                    "2",
                    "-ar",
                    "48000",
                    "-fs",
                    str(space),
                    str(target),
                ],
                lambda _: self.w.job(
                    "proxy",
                    [
                        "ffprobe",
                        "-v",
                        "error",
                        "-show_streams",
                        "-show_format",
                        "-of",
                        "json",
                        str(target),
                    ],
                    lambda data: finish(data=data),
                    finish,
                ),
                finish,
                progress,
            )
            break

    def stamp(self, p):
        try:
            s = Path(p).stat()
        except OSError:
            return
        return (p, s.st_size, s.st_mtime_ns, canvas.rate(self.w.d), self.height())

    def document(self):
        if not self.w.proxy.isChecked() or not self.paths:
            return self.w.d

        def resolve(c):
            if c["kind"] == "compound":
                return dict(c, children=[resolve(x) for x in c["children"]])
            if c["kind"] not in layers.KINDS and (
                proxy := self.paths.get(self.stamp(c["path"]))
            ):
                return dict(c, path=proxy, cut_30=False, cadence=canvas.rate(self.w.d))
            return c

        return Project(
            [resolve(c) for c in self.w.d], track_count(self.w.d), settings=self.w.d
        )

    def cancel(self):
        self.w.cancel("proxy")
        self.pending.unlink(missing_ok=True)
        self.pending = None
        self.w.proxy.setText("自动代理")

    def toggle(self, *_):
        if self.pending and (
            not self.w.proxy.isChecked() or self.pending_stamp[-1] != self.height()
        ):
            self.cancel()
        self.next()
        self.w.seek(self.w.f)
