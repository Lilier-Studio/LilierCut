"""Offline dialogue extraction and bounded, overlap-add MDX vocal separation."""

import hashlib
import os
import shutil
import subprocess
import tempfile
import uuid
import wave
from pathlib import Path
from urllib.request import urlopen

import numpy as np

import audio_fx
import core
import dialogue

WHISPER = "ggml-tiny.bin"
VOCAL = "UVR-MDX-NET-Voc_FT.onnx"
MODELS = {
    WHISPER: (
        "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/",
        77691713,
        "be07e048e1e599ad46341c8d2a135645097a538221678b7acdd1b1919c6e1b21",
    ),
    VOCAL: (
        "https://github.com/TRvlvr/model_repo/releases/download/all_public_uvr_models/",
        66762490,
        "534b2070fcc7df514b13ef660dc8cbb328679c2374d04354a5c42bb14ecce111",
    ),
}


def verify(path, name):
    if path.stat().st_size != MODELS[name][1]:
        raise ValueError(f"文件大小不匹配，请重新下载 {name}")
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != MODELS[name][2]:
            raise ValueError(f"校验失败，请重新下载 {name}")
    return path


def install(root, name, progress, check):
    root.mkdir(parents=True, exist_ok=True)
    url, size, _ = MODELS[name]
    path = root / name
    if path.exists():
        return verify(path, name)
    with tempfile.NamedTemporaryFile(dir=root, delete=False) as file:
        part = Path(file.name)
    try:
        with urlopen(url + name, timeout=60) as remote, part.open("wb") as out:
            while block := remote.read(131072):
                check()
                if out.tell() + len(block) > size:
                    raise ValueError("下载大小异常")
                out.write(block)
                progress(out.tell(), size)
        verify(part, name)
        check()
        os.link(part, path)
        return path
    finally:
        part.unlink(missing_ok=True)


def transcript(doc, model, language, english=False):
    path = Path(model)
    if path.suffix.lower() != ".bin" or language not in (
        "auto",
        "zh",
        "en",
        "ja",
        "ko",
        "fr",
        "de",
        "es",
    ):
        raise ValueError("请选择有效的 Whisper 模型和语言")
    tail = (
        f"aresample=16000,whisper=model={core.canvas.escape(path.as_posix())}:language={language}"
        f":translate={int(english)}:use_gpu=0:queue=10:destination=-:format=srt"
    )
    return audio_fx.mix_filter(doc, tail) + ["-f", "null", "-"]


def recognize(doc, model, language, dual, progress, check):
    # Windows whisper.cpp uses narrow paths. Keep the filter argument ASCII even
    # with Unicode user profiles. Do not change the editor's working directory.
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        alias = folder / "speech.bin"
        try:
            os.link(model, alias)
        except OSError:
            shutil.copyfile(model, alias)
        check()
        original = []
        for translate in [False, True] if dual else [False]:
            args = core.graph_args(
                transcript(doc, alias.name, language, translate),
                folder / "transcript.ffgraph",
            )
            args[0] = shutil.which(args[0]) or args[0]
            with subprocess.Popen(
                args,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=folder,
                **core.hidden(),
            ) as proc:
                try:
                    while True:
                        check()
                        try:
                            output, _ = proc.communicate(timeout=0.2)
                            break
                        except subprocess.TimeoutExpired:
                            pass
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait()
            if proc.returncode:
                raise ValueError("转写失败，请检查 Whisper 模型、音轨与 FFmpeg 版本")
            parsed = rows(output, doc)
            if translate:
                return bilingual(original, parsed)
            original = parsed
            if dual:
                progress(1, 2)
        return original


def rows(data, doc):
    cues = dialogue.parse(
        data, {"length": core.duration(doc)}, fps=core.canvas.rate(doc)
    )
    return [[x.start, x.end, x.text] for x in cues]


def bilingual(original, translated):
    # Whisper can merge/split utterances during translation. Attach each translation once.
    result = [r[:] for r in original]
    for a, b, body in translated:
        weights = [max(0, min(y, b) - max(x, a)) for x, y, _ in original]
        if not any(weights):
            raise ValueError("译文没有对齐原文，请核对字幕时间")
        i = weights.index(max(weights))
        result[i][2] += "\n" + body
    core.canvas.check_lane(result, None)
    return result


def run_command(args, folder, check):
    with subprocess.Popen(
        core.graph_args(args, folder / "audio.ffgraph"),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        **core.hidden(),
    ) as proc:
        try:
            while proc.poll() is None:
                check()
                try:
                    proc.wait(timeout=0.15)
                except subprocess.TimeoutExpired:
                    pass
            if proc.returncode:
                raise ValueError("音频解码失败，请检查媒体文件和磁盘空间")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()


FFT, HOP, STEPS = 7680, 1024, 256
BLOCK = HOP * (STEPS - 1)
PAD = HOP * 16
WINDOW = np.hanning(FFT + 1)[:-1].astype("f")


def predict(session, audio):
    padded = np.pad(audio, ((FFT // 2, FFT // 2), (0, 0)), mode="reflect")
    frames = np.lib.stride_tricks.sliding_window_view(padded, FFT, axis=0)[::HOP]
    z = np.fft.rfft(frames * WINDOW, axis=2)[:, :, :3072].transpose(1, 2, 0)
    spec = np.stack([z.real, z.imag], axis=1).reshape(1, 4, 3072, STEPS).astype("f")
    spec[:, :, :3, :] = 0
    y = session.run(None, {session.get_inputs()[0].name: spec})[0][0]
    voiced = (y[::2] + 1j * y[1::2]).transpose(2, 0, 1)
    frames = np.fft.irfft(voiced, n=FFT, axis=2) * WINDOW
    result = np.zeros((BLOCK + FFT, 2), dtype="f")
    norm = np.zeros((BLOCK + FFT, 1), dtype="f")
    for i, frame in enumerate(frames):
        s = slice(i * HOP, i * HOP + FFT)
        result[s] += frame.T
        norm[s] += WINDOW[:, None] ** 2
    valid = slice(FFT // 2, -FFT // 2)
    return 1.021 * result[valid] / norm[valid]


def separate(doc, i, model, folder, progress, check):
    import onnxruntime as ort

    verify(Path(model), VOCAL)
    unique = uuid.uuid4().hex[:12]
    paths = [folder / f"{label}-{unique}.wav" for label in ("人声", "伴奏")]
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        root = Path(temp)
        raw = root / "input.f32"
        run_command(
            audio_fx.mix_filter(audio_fx.isolated(doc, i), "aresample=44100")
            + ["-ac", "2", "-f", "f32le", str(raw)],
            root,
            check,
        )
        size = raw.stat().st_size // 8
        if size <= 0:
            raise ValueError("没有声音可分离")
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = min(6, os.cpu_count() or 2)
        session = ort.InferenceSession(
            str(model), sess_options=opts, providers=["CPUExecutionProvider"]
        )
        check()
        step = BLOCK - PAD * 2
        tmp = [root / p.name for p in paths]
        with (
            raw.open("rb") as stream,
            wave.open(str(tmp[0]), "wb") as vocal,
            wave.open(str(tmp[1]), "wb") as backing,
        ):
            for dst in (vocal, backing):
                dst.setparams((2, 2, 44100, 0, "NONE", ""))
            for pos in range(0, size, step):
                check()
                start = max(0, pos - PAD)
                stream.seek(start * 8)
                buf = np.zeros((BLOCK, 2), dtype="f")
                left = start - pos + PAD
                data = np.frombuffer(
                    stream.read((BLOCK - left) * 8), dtype="f"
                ).reshape(-1, 2)
                buf[left : left + len(data)] = data
                span = slice(PAD, PAD + min(size - pos, step))
                v = predict(session, buf)[span]
                for dst, part in ((vocal, v), (backing, buf[span] - v)):
                    dst.writeframesraw(
                        np.rint(np.clip(part, -1, 1) * 32767).astype("<i2").tobytes()
                    )
                progress(min(pos + step, size), size)
        check()
        created = []
        try:
            for src, dst in zip(tmp, paths):
                os.link(src, dst)
                created.append(dst)
        except OSError:
            for dst in created:
                dst.unlink(missing_ok=True)
            raise
    return paths


def speech_clock(samples, frames):
    """32 quantiles of voiced energy, relative to the cue. No speech data is stored."""
    rms = np.sqrt(np.mean(samples.astype(float) ** 2, axis=1))
    peak = np.percentile(rms, 95)
    if peak < 0.0003:
        return None
    weights = np.clip((rms / peak - 0.06) * 3, 0, 1)
    cumulative = weights.cumsum()
    if not cumulative[-1]:
        return None
    q = np.linspace(0.001, 0.999, 33) * cumulative[-1]
    return np.rint(np.searchsorted(cumulative, q) * 10000 / frames).astype(int).tolist()


def analyze_speech(doc, rows, progress, check):
    fps = core.canvas.rate(doc)
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        raw = folder / "levels.f32"
        # Exactly 100 mono samples per frame even for 25, 48 and 120 fps.
        run_command(
            audio_fx.mix_filter(doc, f"aresample={fps * 100}")
            + ["-ac", "1", "-f", "f32le", str(raw)],
            folder,
            check,
        )
        clock = {}
        with raw.open("rb") as f:
            for i, (a, b, _) in enumerate(rows):
                check()
                f.seek(a * 400)
                if b - a > fps * 1800:
                    raise ValueError("单句太长，请先分割字幕")
                buf = np.frombuffer(f.read((b - a) * 400), dtype="<f")
                if len(buf) == (b - a) * 100:
                    ticks = speech_clock(buf.reshape(-1, 100), b - a)
                    if ticks:
                        clock[f"{a}-{b}"] = ticks
                progress(i + 1, len(rows))
        if not clock:
            raise ValueError("未找到清晰的声音，请检查静音、独奏与字幕范围")
        return clock
