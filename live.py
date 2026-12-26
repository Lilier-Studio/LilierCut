from core import *
from PySide6.QtGui import QImage, QPainter
import time, psutil

canvas = QImage(960, 540, QImage.Format_RGB32)
for h, f in [(1080, 24), (1080, 30), (1080, 60), (2160, 30)]:
    for k in [1, 3, 5]:
        for fx in (False, True):
            d = [
                dict(
                    probe(f".lab/{h}-{f}.mp4"),
                    length=4 * f,
                    total=4 * f,
                    track=i,
                    audio=False,
                    scale=100 - i * 10,
                    opacity=80 if i else 100,
                    fx=["增亮", "柔焦"] if fx and i == 0 else [],
                )
                for i in range(k)
            ]
            a = command(d, "-", h, fps=f)
            if fx:
                idx = a.index("-filter_complex") + 1
                a[idx] = a[idx].replace(
                    "format=rgba,",
                    "format=rgba,drawbox=x=0:y=0:w=iw/5:h=ih:color=black@0:t=fill:replace=1,fade=in:duration=1:alpha=1,",
                    1,
                )
            a = a[: a.index("-c:v")] + ["-f", "rawvideo", "-pix_fmt", "bgra", "-"]
            w = h * 16 // 9
            t = time.perf_counter()
            p = psutil.Popen(a, stdout=sp.PIPE)
            shown = peak = 0
            for i in range(4 * f):
                data = p.stdout.read(w * h * 4)
                assert len(data) == w * h * 4
                now = time.perf_counter()
                if not i:
                    first = now
                if i % 10 == 0:
                    try:
                        peak = max(peak, p.memory_info().rss // 1048576)
                    except psutil.NoSuchProcess:
                        pass
                due = first + i / f
                if now >= due + 1 / f:
                    continue
                if due > now:
                    time.sleep(due - now)
                with QPainter(canvas) as painter:
                    painter.drawImage(
                        canvas.rect(), QImage(data, w, h, QImage.Format_RGB32)
                    )
                shown += 1
            assert not p.wait()
            with open("live.jsonl", "a") as out:
                print(
                    json.dumps(
                        [
                            h,
                            f,
                            k,
                            fx,
                            round((first - t) * 1000),
                            shown / 4,
                            round(1 - shown / (4 * f), 4),
                            round(time.perf_counter() - t, 2),
                            peak,
                        ]
                    ),
                    file=out,
                )
