import subprocess as s, time, pathlib, json

d = pathlib.Path(".lab")


def run(*args):
    t = time.perf_counter()
    p = s.run(["ffmpeg", "-loglevel", "error", "-y", *args], capture_output=True)
    return [
        round(time.perf_counter() - t, 3),
        p.returncode,
        p.stderr.decode(errors="replace")[:350],
    ]


for h, f in [(1080, 24), (1080, 30), (1080, 60), (2160, 30)]:
    path = str(d / f"{h}-{f}.mp4")
    base = (
        "-f",
        "lavfi",
        "-i",
        f"testsrc2=size={h * 16 // 9}x{h}:rate={f}:duration=4",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:duration=4",
        "-c:a",
        "aac",
    )
    result = {"nvenc": run(*base, "-c:v", "h264_nvenc", path)}
    if result["nvenc"][1]:
        result["cpu"] = run(*base, "-c:v", "libx264", "-preset", "ultrafast", path)
    for mode in ["none", "cuda", "d3d11va"]:
        result[mode] = run("-hwaccel", mode, "-i", path, "-an", "-f", "null", "-")
    with open("hardware.jsonl", "a") as out:
        print(json.dumps([h, f, result]), file=out)
