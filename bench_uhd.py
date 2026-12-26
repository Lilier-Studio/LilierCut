"""Real editor, five UHD layers. Source from hardware.py. No persistent projects."""

import json
import argparse
import subprocess
import shutil
import tempfile
from pathlib import Path
from bench_seek import MeasuredMonitor, measure, wait, clock
import workspace
from app import Editor
from core import probe, edit, duration
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest


def fixtures():
    """Five distinct 20s UHD test patterns. Reuse the same files across runs."""
    folder = Path(".lab/uhd20")
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for i in range(5):
        path = folder / f"pattern-{i}.mp4"
        if not path.exists():
            partial = path.with_suffix(".part.mp4")
            args = [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-y",
                "-f",
                "lavfi",
                "-i",
                f"testsrc2=s=3840x2160:r=30:d=20,hue=h={67 * i}",
                "-f",
                "lavfi",
                "-i",
                f"sine=f={330 + 55 * i}:r=48000:d=20",
                "-c:a",
                "aac",
                "-g",
                "150",
                "-b:v",
                "16M",
                "-c:v",
            ]
            if subprocess.run(args + ["h264_nvenc", str(partial)]).returncode:
                subprocess.run(
                    args + ["libx264", "-preset", "ultrafast", str(partial)], check=True
                )
            partial.rename(path)
        assert probe(path)["total"] == 600
        paths.append(path)
    return paths


def jump_cuts(doc):
    """Cut the top layer every two seconds, alternating contiguous and offset shots."""
    for frame in range(60, duration(doc), 60):
        doc = edit(doc, "split", len(doc) - 1, frame=frame)
    for i in range(5, len(doc), 2):
        doc = edit(doc, "set", i, src=doc[i]["start"] - 30, x=240)
    return doc


def staggered_cuts(doc):
    """One cut every 15 frames, rotating over all five layers."""
    end = duration(doc)
    for track in reversed(range(5)):
        i = track
        for frame in range(15 * (track + 1), end, 75):
            doc = edit(doc, "split", i, frame=frame)
            i += 1
        for j in range(track + 1, i + 1, 2):
            doc = edit(doc, "set", j, src=doc[j]["start"] - 15, x=120)
    return doc


def camera_cuts(doc):
    """Rotate five synchronised cameras. Keep each track's look and layout."""
    # All fixtures have the same format and duration. Start with the
    # corresponding probed source on each track and trim before adding.
    shots = []
    for track, style in enumerate(doc):
        bounds = [0, *range((track + 1) * 15, duration(doc), 75), duration(doc)]
        for i, (a, b) in enumerate(zip(bounds, bounds[1:])):
            src = doc[(track + i) % len(doc)]
            shot = edit([src], "trim", left=a, right=b)
            shot = edit(
                shot,
                "set",
                track=track,
                scale=style["scale"],
                opacity=style["opacity"],
                fx=style["fx"],
                gain=style["gain"],
            )
            shots.extend(shot)
    return shots


def run(w, paths, proxy, cold_only=False, cuts=False, staggered=False, cameras=False):
    w.resize(1366, 768)
    w.show()
    w.proxy.setChecked(proxy)
    w.d = [
        dict(
            probe(path),
            track=i,
            scale=100 - i * 10,
            opacity=80 if i else 100,
            fx=[] if i else ["增亮", "柔焦"],
            gain=15,
        )
        for i, path in enumerate(paths)
    ]
    total = w.d[0]["length"]
    if cameras:
        w.d = camera_cuts(w.d)
    elif staggered:
        w.d = staggered_cuts(w.d)
    elif cuts:
        w.d = jump_cuts(w.d)
    w.saved = w.d
    w.refresh()
    w.seek(0)
    w.timer.stop()
    w.preview.prefetch.stop()
    wait(lambda: not w.jobs and not w.proxies.pending, 180000)
    w.preview.cancel_pending()
    w.preview.ready.clear()
    w.preview.total_size = 0
    w.ram.clear()
    w.timer.stop()
    events = []
    paints = []
    segments = []
    sync = []
    pv = w.preview

    def frame(i, img):
        events.append((i, clock()))
        w.view.pending = paints
        if pv.sink:
            sync.append(abs(pv.sink.processedUSecs() / 1000 - i * 1000 / 30))

    pv.frame.connect(frame)
    pv.changed.connect(lambda: segments.append((len(pv.ready), clock())))
    for mode in ["cold"] if cold_only else ["cold", "warm"]:
        w.seek(0)
        events.clear()
        paints.clear()
        sync.clear()
        segments.clear()
        start = clock()
        w.play()
        wait(lambda: not w.playing, 160000)
        assert events and events[-1][0] == total - 1, w.statusBar().currentMessage()
        gaps = sorted(
            round(1000 * (b[1] - a[1]), 2) for a, b in zip(events, events[1:])
        )
        w.line.setFocus()
        input_times = []
        for _ in range(15):
            painted = []
            w.view.pending = painted
            t = clock()
            QTest.keyClick(w.line, Qt.Key_Left)
            wait(lambda: bool(painted))
            input_times.append(round((painted[0] - t) * 1000, 2))
        print(
            json.dumps(
                dict(
                    inputs=len(set(paths)),
                    clips=len(w.d),
                    proxy=len(w.proxies.paths),
                    mode=mode,
                    ready_ms=[
                        round((t - start) * 1000)
                        for j, (n, t) in enumerate(segments)
                        if n and n > segments[j - 1][0]
                    ],
                    key_max_ms=max(input_times),
                    first_ms=round((events[0][1] - start) * 1000),
                    paint_ms=round((paints[0] - start) * 1000),
                    painted=len(paints),
                    fps=round((len(events) - 1) / (events[-1][1] - events[0][1]), 2),
                    dropped=total - len(events),
                    frames=total,
                    stalls_ms=round(
                        sum(gap - 1000 / 30 for gap in gaps if gap > 66.67), 2
                    ),
                    gap95=gaps[int(0.95 * len(gaps))],
                    gapmax=gaps[-1],
                    gap_end_frame=max(
                        zip(events, events[1:]),
                        key=lambda pair: pair[1][1] - pair[0][1],
                    )[1][0],
                    clock_max_ms=round(max(sync), 2) if sync else None,
                    seek=measure(
                        w, [total - 120 + (i * 43 + 31) % 120 for i in range(30)]
                    ),
                )
            ),
            flush=True,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--cameras", action="store_true")
    modes.add_argument("--cuts", action="store_true")
    modes.add_argument("--staggered", action="store_true")
    parser.add_argument("--long", action="store_true")
    parser.add_argument("--cold-only", action="store_true")
    options = parser.parse_args()
    app = QApplication([])
    app.setStyle("Fusion")
    workspace.Monitor = MeasuredMonitor
    with tempfile.TemporaryDirectory() as tmp:
        if options.long or options.cuts or options.staggered or options.cameras:
            cases = [(fixtures(), False)]
        else:
            source = Path(".lab/2160-30.mp4")
            copies = [shutil.copyfile(source, Path(tmp) / f"{i}.mp4") for i in range(5)]
            cases = [([source] * 5, False), (copies, False), (copies, True)]
        for paths, proxy in cases:
            w = Editor(tmp)
            try:
                run(
                    w,
                    paths,
                    proxy,
                    options.cold_only,
                    options.cuts,
                    options.staggered,
                    options.cameras,
                )
            finally:
                w.saved = w.d
                w.close()
                w.deleteLater()
                app.processEvents()
