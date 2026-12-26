"""Timeline segment cache, FFmpeg/PyAV decode and Qt audio output."""

import hashlib
import json
import queue
import threading
import time
from pathlib import Path
from collections import OrderedDict
import av
import psutil
import layers
import effects
import transitions
import canvas
import fades
import cue_points
from PySide6.QtCore import QObject, QTimer, Signal, Qt
from PySide6.QtGui import QImage
from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices
from core import (
    duration,
    command,
    advance,
    preview_plan,
    input_starts,
    can_splice,
    Project,
    track_count,
)

SPAN = 60
UHD_SPAN = 15  # Match the preview encoder GOP.
PCM = 1600 * 2 * 2


class FrameCache:
    """GUI-thread LRU of composite images, indexed by segment digest and offset."""

    def __init__(self, limit=192 * 1024**2):
        self.limit = limit
        self.clear()

    def clear(self):
        self.images = OrderedDict()
        self.offsets = {}
        self.used = 0

    def __len__(self):
        return len(self.images)

    def __contains__(self, key):
        return key in self.images

    def __getitem__(self, key):
        self.images.move_to_end(key)
        return self.images[key]

    def put(self, key, image):
        size = image.sizeInBytes()
        if not size or size > self.limit:
            return
        if key in self.images:
            self.used -= self.images.pop(key).sizeInBytes()
        self.images[key] = image
        self.used += size
        segment, offset = key
        self.offsets.setdefault(segment, set()).add(offset)
        while self.used > self.limit:
            (segment, offset), old = self.images.popitem(last=False)
            self.used -= old.sizeInBytes()
            self.offsets[segment].remove(offset)
            if not self.offsets[segment]:
                del self.offsets[segment]

    def ranges(self, segment):
        """Half-open resident runs for the ruler, without touching recency."""
        start = end = None
        for offset in sorted(self.offsets.get(segment, ())):
            if offset != end:
                if start is not None:
                    yield start, end
                start = offset
            end = offset + 1
        if start is not None:
            yield start, end


def key_for(d, start, n, h, versions):
    # Normalise each intersecting clip to the requested window. Splits or
    # trims outside it leave both source offset and local length unchanged.
    active = []
    if any("parent" in c or "masks" in c for c in d):
        # A referenced parent may be outside this cache window.
        import motion

        active.append((start, motion.context(d)))
    for c in d:
        left = max(start, c["start"])
        right = min(start + n, c["start"] + c["length"])
        if left >= right:
            continue
        clip = advance(transitions.plain(c), left - c["start"])
        if "fades" in c:
            fades.store(clip, fades.window(c, left - c["start"], right - c["start"]))
        if clip.get("exit", "none") != "none":
            clip["exit_tail"] = (
                clip.get("exit_tail", 0) + c["start"] + c["length"] - right
            )
        clip.update(start=left - start, length=right - left)
        if c.get("masks"):
            import masking, core

            clip["masks"] = masking.window(
                c, core.offset(c) + left - c["start"], right - left
            )
        stamps = [versions[m["path"]] for m in layers.media([c])]
        active.append(
            (effects.render_view(clip), stamps, layers.audible(d, c["track"]))
        )
    active.extend(transitions.cache_inputs(d, start, n, versions))
    active.append(canvas.rate(d))
    for lane in canvas.lanes(d):
        if len(canvas.style(d, lane)) > 3:
            active.extend(
                (lane, a - start, b - start)
                for a, b, _ in canvas.captions(d, lane)
                if a < start + n and b > start
            )
    for lane in range(1, len(canvas.extras(d)) + 1):
        rows = canvas.window(d, start, n, lane)
        if rows:
            active.append((lane, rows, canvas.style(d, lane)))
    rows = canvas.window(d, start, n)
    if rows or canvas.aspect(d) != canvas.DEFAULT or getattr(d, "fill", False):
        active.append(
            (
                canvas.aspect(d),
                getattr(d, "fill", False),
                rows,
                canvas.style(d) if rows else None,
            )
        )
    return hashlib.sha256(
        json.dumps([h, n, active], sort_keys=True).encode()
    ).hexdigest()


def versions_for(d):
    result = {}
    for path in dict.fromkeys(c["path"] for c in layers.media(d)):
        s = Path(path).stat()
        result[path] = (s.st_mtime_ns, s.st_size)
    return result


def rgb(frame):
    plane = frame.reformat(format="rgb24").planes[0]
    return QImage(
        plane, frame.width, frame.height, plane.line_size, QImage.Format_RGB888
    ).copy()


def extract_range(path, first, last, fps=30):
    """Read inclusive neighbours with one demuxer seek on the project cache."""
    result = {}
    with av.open(str(path)) as media:
        stream = media.streams.video[0]
        media.seek(int(first / fps / stream.time_base), stream=stream)
        for frame in media.decode(video=0):
            offset = round(frame.pts * stream.time_base * fps)
            if offset > last:
                break
            if offset >= first:
                result[offset] = rgb(frame)
            if offset == last:
                break
    return result


def extract(path, offset):
    image = extract_range(path, offset, offset).get(offset)
    if image is None:
        raise ValueError("预览缓存缺帧")
    return image


def decode(path, skip, count, fps=30):
    pcm = 4 * (48000 // fps)
    # PCM in the preview file is always interleaved signed stereo at 48 kHz.
    with av.open(str(path)) as media:
        sound = b"".join(
            bytes(f.planes[0])[: f.samples * 4] for f in media.decode(audio=0)
        )
    sound = sound.ljust(count * pcm, b"\0")
    with av.open(str(path)) as media:
        got = 0
        for i, f in enumerate(media.decode(video=0)):
            if i >= count:
                break
            got += 1
            if i >= skip:
                yield rgb(f), sound[i * pcm : (i + 1) * pcm]
        if got != count:
            raise ValueError(f"缓存帧数异常 {got}/{count}")


class ScrubDecoder:
    """Used serially by the editor pool. Reuse a demuxer for adjacent seeks."""

    def __init__(self):
        self.media = None
        self.identity = None
        self.frames = None
        self.last = None

    def close(self):
        if self.media is not None:
            self.media.close()
        self.media = self.frames = self.last = self.identity = None

    def read(self, path, identity, first, last, fps, output=None):
        if identity != self.identity:
            self.close()
            self.media = av.open(str(path))
            self.identity = identity
            self.stream = self.media.streams.video[0]
            self.stream.codec_context.thread_count = (
                1 if self.stream.codec_context.width <= 1920 else 4
            )
            self.stream.codec_context.thread_type = "SLICE"
        stream = self.stream
        if output and (
            stream.start_time not in (None, 0)
            or stream.sample_aspect_ratio not in (None, 1)
            or stream.average_rate != fps
            or stream.codec_context.pix_fmt != "yuv420p"
        ):
            raise ValueError("nonstandard source")
        if self.last is None or not 0 < first - self.last <= 4:
            self.frames = None
            self.media.seek(round(first / fps / stream.time_base), stream=stream)
            self.frames = self.media.decode(video=0)
        result = {}
        for frame in self.frames:
            pos = round(frame.pts * stream.time_base * fps)
            self.last = pos
            if pos > last:
                break
            if pos >= first:
                if output:
                    width, height = output
                    if (
                        getattr(frame, "rotation", 0)
                        or frame.width * height != frame.height * width
                    ):
                        raise ValueError("requires full compositor")
                    frame = frame.reformat(
                        width=width,
                        height=height,
                        format="rgb24",
                        interpolation="FAST_BILINEAR",
                    )
                result[pos] = rgb(frame)
            if pos == last:
                break
        return result


class Reader:
    def __init__(self):
        self.requests = queue.SimpleQueue()
        self.frames = queue.Queue(10)
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def push(self, item):
        while not self.stop.is_set():
            try:
                self.frames.put(item, timeout=0.05)
                return
            except queue.Full:
                continue

    def run(self):
        try:
            while not self.stop.is_set():
                req = self.requests.get()
                if req is None:
                    return
                path, pos, skip, n, fps = req
                for i, (img, pcm) in enumerate(decode(path, skip, n, fps), pos + skip):
                    if self.stop.is_set():
                        return
                    self.push((i, img, pcm))
        except Exception as exc:
            self.push(str(exc))

    def close(self):
        self.stop.set()
        self.requests.put(None)


class Preview(QObject):
    frame = Signal(int, QImage)
    complete = Signal(str)
    changed = Signal()
    message = Signal(str)

    def __init__(self, w):
        super().__init__(w)
        self.w = w
        self.reader = None
        self.ready = OrderedDict()
        self.total_size = 0
        self.busy = None
        self.batch = []
        self.job_name = "cache"
        self.trailing = None
        self.until = 0
        self.primed = False
        self.watch = QTimer(self)
        self.watch.setInterval(15)
        self.watch.timeout.connect(self.collect)
        self.pool = []
        self.ranges = {}
        self.widths = {}
        self.sink = None
        self.ticker = QTimer(self)
        self.ticker.setTimerType(Qt.PreciseTimer)
        self.ticker.timeout.connect(self.tick)
        self.prefetch = QTimer(self)
        self.prefetch.setSingleShot(True)
        self.prefetch.timeout.connect(self.warm)
        self.d = []
        self.h = 360
        self.versions = {}
        self.end = 0
        self.cadence = {}

    def reset(self, d, h):
        # Group membership, instance IDs and bypassed rows do not affect pixels.
        if (
            cue_points.rows(d)
            or getattr(d, "marks", [None, None]) != [None, None]
            or any("group" in c or c["fx"] for c in d)
        ):
            d = Project([effects.render_view(c) for c in d], track_count(d), settings=d)
            d.marks = [None, None]
            d.points = []
        versions = versions_for(d)
        if (d, h, versions) != (self.d, self.h, self.versions):
            self.cancel_pending()
            self.ranges = {}
            self.widths.clear()
            self.d, self.h, self.versions = d, h, versions
            self.end = duration(d)
            self.check_legacy()

    def check_legacy(self):
        """Probe missing cadence metadata off the UI thread, once per source version."""
        if "cadence" in self.w.jobs:
            return
        for c in layers.media(self.d):
            path = c["path"]
            key = (path, self.versions[path])
            if c.get("proxy_ok") and "cut_30" not in c and key not in self.cadence:
                break
        else:
            return

        def finish(data):
            try:
                streams = json.loads(data)["streams"]
                video = next(
                    (
                        s
                        for s in streams
                        if s["codec_type"] == "video"
                        and not s.get("disposition", {}).get("attached_pic")
                    ),
                    None,
                )
                audio = next((s for s in streams if s["codec_type"] == "audio"), None)
                self.cadence[key] = can_splice(video, audio)
            except (ValueError, KeyError, TypeError):
                self.cadence[key] = False
            self.check_legacy()

        self.w.job(
            "cadence",
            ["ffprobe", "-v", "error", "-show_streams", "-of", "json", path],
            finish,
            lambda _: finish(b"{}"),
        )

    def render_doc(self):
        if not self.cadence:
            return self.d
        return Project(
            [
                dict(c, cut_30=True)
                if c["kind"] not in layers.KINDS
                and "cut_30" not in c
                and self.cadence.get((c["path"], self.versions[c["path"]]))
                else c
                for c in self.d
            ],
            track_count(self.d),
            settings=self.d,
        )

    def span_at(self, pos):
        base = pos // SPAN * SPAN
        if base not in self.widths:
            sources = {
                (
                    c["path"],
                    c["src"] * 100 - c["start"] * c.get("speed", 100),
                    c.get("speed", 100),
                )
                for c in self.d
                if c.get("proxy_ok")
                and c["kind"] == "video"
                and c["start"] < base + SPAN
                and c["start"] + c["length"] > base
            }
            self.widths[base] = UHD_SPAN if len(sources) >= 3 else SPAN
        return self.widths[base]

    def windows(self, left, right):
        while left < min(right, self.end):
            entry = self.segment(left)
            yield entry
            left = entry[1] + entry[2]

    def segment(self, pos):
        width = self.span_at(pos)
        start = pos // width * width
        if start not in self.ranges:
            n = min(width, self.end - start)
            k = key_for(self.d, start, n, self.h, self.versions)
            self.ranges[start] = (k, start, n)
        return self.ranges[start]

    def frame_key(self, pos):
        key, start, _ = self.segment(pos)
        return key, pos - start

    def path(self, k):
        return Path(self.w.tmp.name) / (k + ".mkv")

    def cancel_pending(self):
        self.prefetch.stop()
        self.watch.stop()
        if self.busy:
            self.busy = None
            self.w.cancel(self.job_name)
        self.discard_trailing()
        for _, part in self.batch:
            part.unlink(missing_ok=True)
        self.batch.clear()

    def warm(self):
        if self.reader or not self.d or self.w.direct():
            return
        self.plan(self.w.f, 1)

    def plan(self, pos, ahead):
        if pos >= self.end:
            return
        base = pos // SPAN * SPAN
        # The horizon governs when to start, not where to cut the job.
        needed = next(
            (
                r
                for r in self.windows(pos, base + ahead * SPAN)
                if r[0] not in self.ready
            ),
            None,
        )
        if not needed or self.busy == needed[0]:
            return
        self.cancel_pending()
        self.launch(self.spans_for(needed), self.job_name)

    def spans_for(self, needed):
        _, start, n = needed
        spans = [needed]
        if self.span_at(start) == UHD_SPAN:
            # Avoid repeated GOP prerolls when a decoder is already running.
            # Keep continuous layers decoding across cuts on other tracks.
            # Limit extra inputs so dense edits cannot open unbounded decoders.
            limit = min(self.end, start + (300 if self.reader else 120))
            # Count decoder starts, not edit points. Compatible cuts share
            # an input in the same FFmpeg graph used by command().
            plan = preview_plan(self.render_doc(), start, limit - start)
            entrants = sorted(at for at in input_starts(plan) if start < at < limit)
            if len(entrants) > 4:
                limit = entrants[4]
            for other in self.windows(start + n, limit):
                digest, at, size = other
                if (
                    self.span_at(at) != UHD_SPAN
                    or at + size > limit
                    or digest in self.ready
                    or any(digest == row[0] for row in spans)
                ):
                    break
                spans.append(other)
        return spans

    def discard_trailing(self):
        if self.trailing:
            name, parts, _ = self.trailing
            self.trailing = None
            self.w.cancel(name)
            for _, part in parts:
                part.unlink(missing_ok=True)

    def prime_next(self):
        # Overlap only the tail of a long job with the next cut-heavy preroll.
        if (
            not self.reader
            or self.primed
            or not 1 <= len(self.batch) <= 6
            or self.until >= self.end
            or self.until - self.last < 120
            or "proxy" in self.w.jobs
            or "export" in self.w.jobs
        ):
            return
        self.primed = True
        needed = self.segment(self.until)
        if needed[0] in self.ready or needed[2] != UHD_SPAN:
            return
        spans = self.spans_for(needed)
        if len(spans) < 6:
            return
        end = spans[-1][1] + spans[-1][2]
        # After collapsing nearby jumps the next graph may have no
        # delayed inputs left. In that case avoid a competing decoder.
        if not any(
            self.until < at < end
            for at in input_starts(
                preview_plan(self.render_doc(), self.until, end - self.until)
            )
        ):
            return
        pending = {key for key, _ in self.batch}
        if any(key in pending for key, _, _ in spans):
            return
        if (
            sum(
                c["start"] < end and c["start"] + c["length"] > self.until
                for c in self.d
            )
            > 10
        ):
            return
        try:
            if (
                psutil.cpu_count() or 1
            ) < 8 or psutil.virtual_memory().available < 4 * 1024**3:
                return
        except (OSError, psutil.Error):
            return
        self.launch(spans, "cache2" if self.job_name == "cache" else "cache", True)

    def launch(self, spans, name, background=False):
        k, start, n = spans[0]
        until = spans[-1][1] + spans[-1][2]
        pattern = self.path(k).with_suffix(".%d.part")
        parts = [
            (digest, pattern.with_name(pattern.name.replace("%d", str(i))))
            for i, (digest, _, _) in enumerate(spans)
        ]
        multi = len(spans) > 1
        try:
            for _, part in parts:
                part.unlink(missing_ok=True)
            args = command(
                self.render_doc(),
                pattern if multi else parts[0][1],
                self.h,
                start,
                sum(r[2] for r in spans),
                preview=True,
                segment_frames=n if multi else None,
            )
        except Exception as e:
            if not background:
                self.fail(str(e))
            return
        if background:
            self.trailing = name, parts, until
        else:
            self.batch, self.until = parts, until
            self.primed = False
            self.busy = k
            self.changed.emit()
            if multi:
                self.watch.start()

        def finish(_):
            if self.job_name == name:
                self.collect(True)

        def failed(msg):
            if self.job_name == name:
                self.fail(msg)
            else:
                self.discard_trailing()

        self.w.job(name, args, finish, failed)

    def collect(self, finished=False):
        # A new muxer file means FFmpeg closed its predecessor. Never offer
        # the last file to PyAV before successful process completion.
        if finished:
            self.watch.stop()
        changed = False
        while self.batch and (
            finished or len(self.batch) > 1 and self.batch[1][1].exists()
        ):
            k, partial = self.batch[0]
            path = self.path(k)
            try:
                partial.replace(path)
                self.ready[k] = path.stat().st_size
                self.total_size += self.ready[k]
                while self.total_size > 1024**3 and len(self.ready) > 24:
                    old = next(iter(self.ready))
                    try:
                        self.path(old).unlink(missing_ok=True)
                    except PermissionError:
                        break
                    self.total_size -= self.ready.pop(old)
            except OSError as e:
                self.fail(str(e))
                return
            self.batch.pop(0)
            changed = True
        if changed:
            if finished and self.trailing:
                self.job_name, self.batch, self.until = self.trailing
                self.trailing = None
                self.primed = False
                self.watch.start()
            self.busy = self.batch[0][0] if self.batch else None
            if self.busy and self.job_name not in self.w.jobs:
                self.collect(True)
                return
            if not finished:
                self.prime_next()
            self.changed.emit()
            if self.reader:
                self.feed()

    def fail(self, msg):
        self.cancel_pending()
        if self.reader:
            self.stop()
            self.complete.emit(msg)
        else:
            self.message.emit(msg)

    def play(self, start):
        self.stop()
        self.fps = canvas.rate(self.d)
        self.pcm = 4 * (48000 // self.fps)
        self.reader = Reader()
        self.origin = self.next = start
        self.sent = 0
        self.shown = 0
        self.late = 0
        self.last = start - 1
        self.pool = []
        self.data = bytearray()
        self.started = None
        self.waiting = False
        fmt = QAudioFormat()
        fmt.setChannelCount(2)
        fmt.setSampleRate(48000)
        fmt.setSampleFormat(QAudioFormat.Int16)
        device = QMediaDevices.defaultAudioOutput()
        if not device.isNull() and device.isFormatSupported(fmt):
            self.sink = QAudioSink(device, fmt, self)
            self.sink.setBufferSize(self.pcm * 5)
            self.io = self.sink.start()
            if self.io is None:
                self.sink.deleteLater()
                self.sink = None
        self.feed()
        if self.reader:
            # Keep several audio-clock observations per project frame.
            self.ticker.start(min(7, max(2, 200 // self.fps)))

    def feed(self):
        if not self.reader:
            return
        pos = max(self.origin, self.last)
        while self.next < min(self.end, pos + SPAN * 2):
            k, start, n = self.segment(self.next)
            if k not in self.ready:
                break
            self.ready.move_to_end(k)
            self.reader.requests.put(
                (self.path(k), start, self.next - start, n, self.fps)
            )
            self.next = start + n
        self.plan(pos, 4)

    def tick(self):
        while len(self.pool) < 7:
            try:
                item = self.reader.frames.get_nowait()
            except queue.Empty:
                break
            if isinstance(item, str):
                self.fail(item)
                return
            index, img, audio = item
            self.pool.append((index, img))
            self.data.extend(audio)
        now = time.perf_counter()
        if not self.pool and not self.data and self.last < self.end - 1:
            if not self.waiting:
                self.waiting = True
                self.message.emit("正在准备下一段…")
            return
        if self.started is None or self.waiting:
            self.waiting = False
            self.started = now - (self.last + 1 - self.origin) / self.fps
            self.message.emit(
                "分段预览" if self.sink else "分段预览 · 未检测到音频输出"
            )
        if self.sink:
            if self.data:
                written = self.io.write(
                    bytes(self.data[: max(0, self.sink.bytesFree())])
                )
                if written < 0:
                    self.fail("音频输出中断")
                    return
                del self.data[:written]
                self.sent += written
            elapsed = min(
                self.sent // self.pcm,
                int(self.sink.processedUSecs() * self.fps / 1000000),
            )
        else:
            self.data.clear()
            elapsed = int((now - self.started) * self.fps)
        target = self.origin + elapsed
        latest = None
        while self.pool and self.pool[0][0] <= target:
            latest = self.pool.pop(0)
        if latest:
            index, img = latest
            self.late += index - self.last - 1
            self.last = index
            self.shown += 1
            self.frame.emit(index, img)
            if index % 15 == 0 or self.next <= index + SPAN:
                self.feed()
        if self.last == self.end - 1 and target >= self.end:
            self.stop()
            self.complete.emit(f"播放结束 · 显示 {self.shown} 帧 · 跳过 {self.late} 帧")

    def stop(self):
        self.discard_trailing()
        self.ticker.stop()
        self.prefetch.stop()
        self.pool = []
        if self.reader:
            self.reader.close()
            self.reader = None
        if self.sink:
            self.sink.reset()
            self.sink.deleteLater()
            self.sink = None
