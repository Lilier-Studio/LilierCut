"""One hour of synthetic edits. Exercises actual Qt seeks, caching and playback."""

from pathlib import Path
import json
import subprocess as sp
import tempfile
from time import perf_counter as clock

import psutil
from PySide6.QtWidgets import QApplication
import core
from app import Editor
import workspace
from bench_seek import MeasuredMonitor, measure, wait


class DisplayMonitor(MeasuredMonitor):
    def paintEvent(self, event):
        super().paintEvent(event)
        if (
            hasattr(self, "painted")
            and self.img is not None
            and self.w.currentKey in self.w.ram
        ):
            self.painted.add(self.w.f)


def exercise(w, source, fps):
    # Reuse one short fixture so long-project performance is independent of disk capacity.
    clip = core.probe(source, fps)
    doc = core.Project([dict(clip, start=i * 5 * fps) for i in range(720)])
    doc.fps = fps
    for lane in range(4):
        doc = core.edit(
            doc,
            "captions",
            lane=lane,
            rows=[
                [i * 5 * fps, (i * 5 + 4) * fps, f"轨道 {lane + 1} · 段落 {i + 1}"]
                for i in range(720)
            ],
        )
    assert core.duration(doc) == 3600 * fps
    path = source.parent / f"long-{fps}.lilier"
    core.save(path, doc)
    start = clock()
    w.read(path)
    w.fit()
    assert w.d == doc
    wait(lambda: w.currentKey in w.ram)
    opened = clock() - start
    pos = [n * fps + 1 for n in (35, 3560, 1628, 3201, 483, 1850, 2100, 643, 56, 3590)]
    cold = measure(w, pos)
    hot = measure(w, pos)
    w.seek(3596 * fps)
    w.preview.cancel_pending()
    w.ram.clear()
    events = []
    w.view.painted = set()
    w.preview.frame.connect(lambda frame, img: events.append((frame, clock())))
    start = clock()
    w.play()
    wait(lambda: not w.playing, 30000)
    assert events and events[-1][0] == 3600 * fps - 1, w.statusBar().currentMessage()
    assert all(l[0] < r[0] for l, r in zip(events, events[1:]))
    stats = dict(
        fps=fps,
        clips=len(w.d),
        cues=2880,
        preview_height=w.res.currentData(),
        open_first_ms=round(opened * 1000, 1),
        cold_seek=cold,
        ram_seek=hot,
        play_first_ms=round((events[0][1] - start) * 1000, 1),
        shown=len(events),
        gaps=[
            (l[0], r[0], round((r[1] - l[1]) * 1000))
            for l, r in zip(events, events[1:])
            if l[0] + 1 != r[0]
        ],
        painted=len(w.view.painted),
        skipped=fps * 4 - len(events),
        play_seconds=round(events[-1][1] - events[0][1], 3),
        rss_mib=round(psutil.Process().memory_info().rss / 2**20, 1),
    )
    w.ram.clear()
    stats["disk_seek"] = measure(w, [3596 * fps + i * fps // 3 for i in range(10)])
    print(json.dumps(stats), flush=True)


def main():
    app = QApplication([])
    app.setStyle("Fusion")
    workspace.Monitor = DisplayMonitor
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "人工样片.mp4"
        sp.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=s=640x360:r=30:d=5",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:sample_rate=48000:duration=5",
                "-c:v",
                "libx264",
                "-c:a",
                "aac",
                str(source),
            ],
            check=True,
        )
        for fps in (25, 60):
            before = clock()
            w = Editor(tmp)
            try:
                w.setFixedSize(1366, 768)
                w.show()
                app.processEvents()
                print(
                    json.dumps({"window_ms": round((clock() - before) * 1000, 1)}),
                    flush=True,
                )
                exercise(w, source, fps)
            finally:
                w.saved = w.d
                w.close()
                w.deleteLater()
                app.processEvents()


if __name__ == "__main__":
    main()
