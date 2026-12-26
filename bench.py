from core import *
import psutil, time, statistics, tempfile
from PySide6.QtCore import QUrl, QEventLoop, QTimer
from PySide6.QtWidgets import QApplication
from PySide6.QtMultimedia import QMediaPlayer, QVideoSink, QAudioOutput

app = QApplication([])


def play(path, f):
    p = QMediaPlayer()
    sink = QVideoSink()
    sound = QAudioOutput()
    sound.setMuted(True)
    p.setAudioOutput(sound)
    p.setVideoSink(sink)
    loop = QEventLoop()
    stamps = []
    times = []

    def frame(v):
        if v.isValid():
            stamps.append(v.startTime())
            times.append(time.monotonic())

    sink.videoFrameChanged.connect(frame)
    p.mediaStatusChanged.connect(
        lambda s: loop.quit() if s == QMediaPlayer.EndOfMedia else None
    )
    p.setSource(QUrl.fromLocalFile(str(path.resolve())))
    timer = QTimer()
    timer.timeout.connect(loop.quit)
    timer.start(9000)
    p.play()
    loop.exec()
    p.stop()
    return [
        len(set(stamps)),
        round((len(times) - 1) / (times[-1] - times[0]), 2) if len(times) > 1 else None,
        round(1 - len(set(stamps)) / (4 * f), 4),
    ]


def gpu():
    return list(
        map(
            int,
            sp.check_output(
                [
                    "nvidia-smi",
                    "--query-gpu=utilization.gpu,memory.used",
                    "--format=csv,noheader,nounits",
                ]
            ).split(b","),
        )
    )


with tempfile.TemporaryDirectory() as tmp:
    for h, f in [(1080, 24), (1080, 30), (1080, 60), (2160, 30)]:
        for k in [1, 3, 5]:
            for effects in [False, True]:
                d = [
                    dict(
                        probe(f".lab/{h}-{f}.mp4"),
                        length=4 * f,
                        total=4 * f,
                        track=i,
                        scale=100 - i * 10,
                        opacity=80 if i else 100,
                        fx=["增亮", "柔焦"] if effects and i == 0 else [],
                    )
                    for i in range(k)
                ]

                def build(out, start=0, count=None):
                    a = command(d, out, h, start, count, f)
                    if effects:
                        idx = a.index("-filter_complex") + 1
                        a[idx] = (
                            a[idx]
                            .replace("format=rgba[v", "format=rgba[v")
                            .replace(
                                "format=rgba,",
                                "format=rgba,drawbox=x=0:y=0:w=iw/5:h=ih:color=black@0:t=fill:replace=1,fade=in:duration=1:alpha=1,",
                                1,
                            )
                        )
                    return a

                path = Path(tmp) / "test.mp4"
                t = time.monotonic()
                p = psutil.Popen(build(path))
                samples = []
                while p.poll() is None:
                    try:
                        samples.append(
                            [
                                p.cpu_percent(0.15),
                                p.memory_info().rss // 1048576,
                                p.io_counters().write_bytes // 1048576,
                                *gpu(),
                            ]
                        )
                    except psutil.NoSuchProcess:
                        break
                if p.returncode:
                    raise RuntimeError(p.returncode)
                sec = time.monotonic() - t
                latency = []
                for pos in [3 * f, f // 2, 2 * f]:
                    t = time.monotonic()
                    sp.check_output(build("-", pos, 1))
                    latency.append(round(1000 * (time.monotonic() - t)))
                result = [
                    h,
                    f,
                    k,
                    effects,
                    round(sec, 2),
                    round(4 * f / sec, 1),
                    statistics.median(latency),
                    [max(x) for x in zip(*samples)],
                    *play(path, f),
                ]
                with open("bench.jsonl", "a") as file:
                    print(json.dumps(result), file=file)
                path.unlink()
