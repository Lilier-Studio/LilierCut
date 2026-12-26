"""Onset candidates on the integer project clock. No network or model files."""

from pathlib import Path
from tempfile import TemporaryDirectory
import numpy as np
import audio_fx
import canvas
from speech_tools import run_command

RATE = 16000
HOP = 160
WINDOW = 512


def detect(samples, fps, spacing, progress, check):
    if len(samples) < WINDOW:
        return []
    # Bound the transient FFT buffers independently of track length.
    frames = np.lib.stride_tricks.sliding_window_view(samples, WINDOW)[::HOP]
    taper = np.hanning(WINDOW).astype("f")
    flux = []
    prev = np.zeros(WINDOW // 2 + 1, "f")
    for pos in range(0, len(frames), 512):
        check()
        batch = frames[pos : pos + 512].astype("f") / 32768
        spectrum = np.log1p(np.abs(np.fft.rfft(batch * taper, axis=1)) * 4)
        change = np.diff(spectrum, axis=0, prepend=prev[None])
        prev = spectrum[-1]
        flux.extend(np.maximum(change, 0).mean(axis=1))
        progress(min(pos + 512, len(frames)), len(frames))
    strength = np.asarray(flux)
    if strength.max() < 0.004:
        return []
    baseline = np.convolve(np.pad(strength, (20, 20)), np.ones(41) / 41, "valid")
    peaks = np.flatnonzero(
        (strength > baseline * 1.45 + 0.002)
        & (strength >= np.r_[0, strength[:-1]])
        & (strength > np.r_[strength[1:], 0])
    )
    taken = np.zeros(len(strength), bool)
    result = []
    width = max(1, round(spacing * RATE / (1000 * HOP)))
    for idx in peaks[np.argsort(-strength[peaks])]:
        if taken[idx] or strength[idx] < strength.max() * 0.065:
            continue
        taken[max(0, idx - width + 1) : idx + width] = True
        result.append(round((int(idx) * HOP + WINDOW // 2) * fps / RATE))
    return sorted(set(result))


def analyze(doc, index, spacing, progress, check):
    clip = doc[index]
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        path = folder / "rhythm.s16"
        args = audio_fx.mix_filter(audio_fx.isolated(doc, index), "aresample=16000")
        run_command(args + ["-ac", "1", "-f", "s16le", str(path)], folder, check)
        if path.stat().st_size < WINDOW * 2:
            return []
        samples = np.memmap(path, dtype="<i2", mode="r")
        try:
            return [
                clip["start"] + f
                for f in detect(samples, canvas.rate(doc), spacing, progress, check)
                if f < clip["length"]
            ]
        finally:
            del samples
