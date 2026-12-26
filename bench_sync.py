"""Offline flash/tone checks. No input devices, network or personal media."""

import argparse
import array
import json
import subprocess as sp
import tempfile
import time
import wave
from pathlib import Path

import av
import core


def run(args):
    start = time.perf_counter()
    sp.run(args, check=True, **core.hidden())
    return round(time.perf_counter() - start, 3)


def source(root, seconds, fps):
    # A frame of white and an audio burst begin on the same edit boundary.
    cycle = root / "cycle.mp4"
    audio = root / "pulse.wav"
    samples = 48000 // fps
    offset = fps // 2
    with wave.open(str(audio), "wb") as stream:
        stream.setparams((1, 2, 48000, 0, "NONE", ""))
        block = array.array("h", [0]) * 48000
        for n in range(samples):
            block[samples * offset + n] = 10000 if n % 48 < 24 else -10000
        stream.writeframes(block.tobytes())
    base = ["ffmpeg", "-nostdin", "-n", "-v", "error"]
    run(
        base
        + [
            "-f",
            "lavfi",
            "-i",
            f"color=black:s=320x180:r={fps}:d=1,drawbox=color=white:t=fill:enable='eq(n,{offset})'",
            "-c:v",
            "libx264",
            "-bf",
            "0",
            str(cycle),
        ]
    )
    path = root / "signals.mkv"
    run(
        base
        + [
            "-stream_loop",
            str(seconds - 1),
            "-i",
            str(cycle),
            "-stream_loop",
            str(seconds - 1),
            "-i",
            str(audio),
            "-c",
            "copy",
            str(path),
        ]
    )
    return core.edit(core.edit([], "aspect", fps=fps), "add", path=path)


def measure(path, seconds, fps):
    flashes = []
    frames = 0
    with av.open(str(path)) as file:
        for f in file.decode(video=0):
            if memoryview(f.planes[0])[0] > 170:
                flashes.append(round(f.pts * f.time_base * 48000))
            frames += 1
    if frames != seconds * fps or len(flashes) != seconds:
        raise ValueError((frames, len(flashes), seconds, fps))
    deltas = []
    with sp.Popen(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(path),
            "-vn",
            "-ar",
            "48000",
            "-ac",
            "1",
            "-f",
            "s16le",
            "-",
        ],
        stdout=sp.PIPE,
        **core.hidden(),
    ) as proc:
        for i, stamp in enumerate(flashes):
            audio = array.array("h", proc.stdout.read(96000))
            first = next((n for n, x in enumerate(audio) if abs(x) > 3000), None)
            if first is None:
                proc.kill()
                raise ValueError(f"Missing pulse {i}")
            deltas.append(i * 48000 + first - stamp)
        proc.stdout.read()
        if proc.wait():
            raise ValueError("PCM decode failed")
    return dict(
        frames=frames,
        flashes=len(flashes),
        first_samples=deltas[0],
        last_samples=deltas[-1],
        worst_samples=max(map(abs, deltas)),
        worst_ms=round(max(map(abs, deltas)) / 48, 4),
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=int, default=3600)
    parser.add_argument("--fps", type=int, choices=core.canvas.RATES, default=25)
    parser.add_argument("--height", type=int, choices=(180, 720, 1080), default=720)
    args = parser.parse_args()
    if not 1 <= args.seconds <= 14400:
        parser.error("1–14400 seconds")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        doc = source(root, args.seconds, args.fps)
        assert core.duration(doc) == args.seconds * args.fps
        for encoder in ("h264_qsv", "h264_nvenc", "libx264"):
            seconds = args.seconds if encoder == "libx264" else min(12, args.seconds)
            out = root / (encoder + ".mp4")
            height = max(720, args.height) if encoder != "libx264" else args.height
            cmd = (
                core.export_args(doc, out, height, encoder, count=seconds * args.fps)
                if height >= 720
                else core.command(doc, out, height, count=seconds * args.fps)
            )
            try:
                elapsed = run(cmd)
            except sp.CalledProcessError:
                if encoder == "libx264":
                    raise
                print(
                    json.dumps(dict(encoder=encoder, status="unavailable")), flush=True
                )
                continue
            result = measure(out, seconds, args.fps)
            print(
                json.dumps(
                    dict(
                        encoder=encoder,
                        height=height,
                        fps=args.fps,
                        seconds=seconds,
                        render_seconds=elapsed,
                        **result,
                    )
                ),
                flush=True,
            )
            assert result["worst_samples"] < 48000 / args.fps
        # Random access into an hour-long source, including the final second.
        for i, at in enumerate(sorted({0, args.seconds // 2, args.seconds - 1})):
            part = root / f"part{i}.mkv"
            elapsed = run(
                core.command(
                    doc, part, 180, start=at * args.fps, count=args.fps, preview=True
                )
            )
            result = measure(part, 1, args.fps)
            print(
                json.dumps(dict(preview_second=at, render_seconds=elapsed, **result)),
                flush=True,
            )
            assert result["worst_samples"] < 48000 / args.fps


if __name__ == "__main__":
    main()
