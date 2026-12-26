import json, pathlib

P = pathlib.Path


def rows(name):
    return [json.loads(s) for s in P(name + ".jsonl").read_text().splitlines()]


out = [
    """# Windows 11 x64 性能实验

RTX 3060 Laptop 6 GiB，开始时系统可用内存约 13.6 GiB。FFmpeg 9.1 full，Qt 6.12.1。由 hardware.py 合成 4 秒 testsrc2 与单音，NVENC H.264。相同源独立打开多路，OS 文件缓存可能偏乐观。后台下载及其他进程影响计时。单轮短测，数字用于筛选路径。

## 解码及编码耗时（秒）

包括启动、IO 和上下文建立，编码还包括造帧与 AAC。CUDA 和 D3D11VA 使用 ffmpeg -hwaccel 并输出至 null，返回码见 hardware.jsonl。没有逐帧 GPU 跟踪或证明零拷贝。短测试没有观察到硬解速度优势。

尺寸 | fps | NVENC | CPU 解码 | CUDA 解码 | D3D11VA
---|---|---|---|---|---"""
]
for h, f, r in rows("hardware")[-4:]:
    out.append(
        "|".join(
            map(str, [h, f] + [r[k][0] for k in ("nvenc", "none", "cuda", "d3d11va")])
        )
    )
out.append("""
## 跨路径对照

基础组含不同缩放、上层 80% 透明和音频混合。FX 组另加底层亮度、模糊、透明矩形遮罩、1 秒 Alpha 淡入。没有做双源交叉溶解。编码含 x264 veryfast 和音频。冷定位取三个时间点启动子进程到返回 PNG 的中位毫秒，排除 UI 防抖。缓存列为 Qt QVideoSink 收到帧的时间戳计数与首尾时间跨度，音频静音。计数不代表屏幕刷新。

实时列来自 live.py，FFmpeg 无音频输出 BGRA，经管道到 Qt 960×540 离屏 QPainter。从第一帧开始计时，晚一个帧周期则丢弃，仍会解码积压帧。按 4 秒内按期绘制数量计算，过载会连续丢帧。不能当作 GUI 或 MLT 播放实测。540p 列来自 low.py，先在滤镜图中缩小。资源峰值顺序为编码进程 CPU %（每核 100）、RSS MiB、写入 MiB、全机 NVIDIA GPU % 和显存 MiB。采样间隔至少 150ms，可能漏峰，磁盘写入未计最终关闭时的缓冲。原始数据 bench.jsonl、live.jsonl、low.jsonl。

源|轨|FX|编码 fps|定位 ms|缓存 fps / 丢帧%|首帧 ms|实时 fps / 丢帧%|540p fps / 丢帧%|资源峰值
---|---|---|---|---|---|---|---|---|---""")
live = {tuple(x[:4]): x for x in rows("live")}
low = {tuple(x[:4]): x for x in rows("low")}


def rate(x):
    return f"{x[5]} / {100 * x[6]:.1f}" if x else "—"


for h, f, k, e, t, s, l, m, n, c, r in rows("bench")[-24:]:
    key = h, f, k, e
    x = live[key]
    out.append(
        f"{h}p{f}|{k}|{int(e)}|{s}|{l}|{c} / {r * 100:.1f}|{x[4]}|{rate(x)}|{rate(low.get(key))}|{' / '.join(map(str, m))}"
    )
out.append(
    "优先缩放再合成。原尺寸 BGRA 回读在 4K30 单流已需要约 1 GB/s，避免在 Python 与 GPU 之间逐帧搬运。后续比较 MLT consumer 与共享纹理时需同时记录音频时钟漂移、呈现队列、显存和长时 P95。"
)
P("ENGINE_BENCHMARK.md").write_text("\n".join(out), encoding="utf8")

import ast

if P("mlt-full.txt").stat().st_size:
    out.append("""
## MLT 原生 consumer

MLT 7.43.0，sdl2_audio，SDL dummy，real_time=1，buffer=12。测到末帧位置或 12 秒截止。这里的掉帧比例用内部 drop_count 除以预期帧数，未接显示回调。分辨率为请求的 profile。每路独立 avformat 输入，affine 旋转缩放与 mix 叠加，效果组另加亮度、模糊、反色。和 FFmpeg 专项的效果、音频和输出端不同，不能直接排名。列为墙钟秒数、内部丢帧数和比例。原始行另有最后位置。

源 | 轨 | FX | 原尺寸 秒 / 丢帧 / % | 540p 秒 / 丢帧 / %
---|---|---|---|---""")

    def native(name):
        return [
            ast.literal_eval(line)
            for line in P(name).read_text().splitlines()
            if line.strip()
        ]

    def stats(v):
        return (
            f"{v[4]} / {v[6]} / {v[6] * 25 / v[1]:.1f}%"
            if v[5] == 4 * v[1] - 1
            else f"未到末帧 ({v[5]})"
        )

    for a, b in zip(native("mlt-full.txt"), native("mlt-low.txt"), strict=True):
        assert a[:4] == b[:4]
        out.append(f"{a[0]}p{a[1]}|{a[2]}|{int(a[3])}|{stats(a)}|{stats(b)}")
    P("ENGINE_BENCHMARK.md").write_text("\n".join(out), encoding="utf8")

# Editor-level measurements have a different clock from isolated engine probes.
if P("desktop-raw.jsonl").exists() and P("desktop-proxy.jsonl").exists():
    tables=["""# 0.2 桌面播放实测

Windows 11 x64，RTX 3060 Laptop 6 GiB。4 秒、30 fps 合成素材，同一 H.264 文件在 1、3、5 轨分别解码，底轨增亮与模糊，上层缩放及透明度。打开真实 Qt 窗口，预览 540p。记录点击播放至第一张 QImage 交付、接收帧数、首尾帧间平均交付率及最长帧间隔。这里不测物理屏幕呈现或音画回环。冷指分段缓存未生成，热指同一工程第二遍。代理制作时间不计入首帧等待。短片单次测试，不能代表多路不同机位或长片。

源 | 轨 | 输入 | 缓存 | 首帧 ms | 收到 / 120 | fps | 最大间隔 ms
---|---|---|---|---|---|---|---"""]
    for name in ("desktop-raw","desktop-proxy"):
        for m in rows(name):
            if name=="desktop-proxy" and not m['proxy']:continue
            tables.append(f"{m['height']}p|{m['tracks']}|{'代理' if m['proxy'] else '原片'}|{'冷' if m['mode']=='cold' else '热'}|{m['first_ms']}|{m['received']}|{m['fps']}|{m['max_gap_ms']}")
    tables.append("""
4K 五轨首次播放在原片路径出现长间隔，540p 代理显著改善本组结果。测试记录的是界面交付，不应与下方的 MLT 内部掉帧计数直接对比。

复现时先运行 python hardware.py 生成素材。在已安装依赖的虚拟环境使用 python editor_bench.py 和 python editor_bench.py --proxy，分别保存标准输出至 desktop-raw.jsonl 和 desktop-proxy.jsonl，再执行 python -X utf8 report.py。下文保留 0.1 引擎独立实验。
""")
    P("ENGINE_BENCHMARK.md").write_text("\n".join(tables+out),encoding="utf8")
