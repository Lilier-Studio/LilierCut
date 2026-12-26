"""Clip processing on the shared 48 kHz monitor / render bus."""

import re
from copy import deepcopy

BANDS = (80, 250, 1000, 4000, 12000)
TONE = {
    "off": "原声",
    "clean": "清晰",
    "warm": "磁性",
    "soft": "圆润",
    "studio": "录音棚",
}
VOICE = {
    "off": "原声",
    "deep": "低沉男声",
    "bright": "明亮女声",
    "child": "童声",
    "robot": "机器人",
}
NOISE = {
    "room": "环境底噪",
    "auto": "自适应",
    "wind": "风声",
    "hum50": "电流声 50 Hz",
    "hum60": "电流声 60 Hz",
}
LIMITS = {
    "noise": (0, 36),
    "balance": (-100, 100),
    "pitch": (-12, 12),
    "trim": (-360, 360),
}


def settings(c):
    return dict(
        {
            "noise": 0,
            "profile": "room",
            "tone": "off",
            "voice": "off",
            "pitch": 0,
            "balance": 0,
            "eq": [0] * len(BANDS),
            "trim": 0,
        },
        **c.get("audio_fx", {}),
    )


def validate(c):
    if "audio_fx" not in c:
        return
    v = c["audio_fx"]
    if (
        not c["audio"]
        or not isinstance(v, dict)
        or v.keys() != settings({}).keys()
        or not isinstance(v["profile"], str)
        or v["profile"] not in NOISE
        or not isinstance(v["tone"], str)
        or v["tone"] not in TONE
        or not isinstance(v["voice"], str)
        or v["voice"] not in VOICE
        or any(
            type(v[k]) is not int or not a <= v[k] <= b for k, (a, b) in LIMITS.items()
        )
        or not isinstance(v["eq"], list)
        or len(v["eq"]) != len(BANDS)
        or any(type(g) is not int or abs(g) > 12 for g in v["eq"])
    ):
        raise ValueError("音频处理参数无效，请检查音轨和数值范围")


def edit(d, indices, values):
    if (
        not isinstance(indices, list)
        or not indices
        or not isinstance(values, list)
        or len(indices) != len(values)
        or any(type(j) is not int or not 0 <= j < len(d) for j in indices)
        or len(set(indices)) != len(indices)
    ):
        raise ValueError("请选择有声片段")
    for j, v in zip(indices, values):
        c = d[j]
        if not c["audio"] or "group" in c:
            raise ValueError("请选择未编组的有声片段")
        c["audio_fx"] = deepcopy(v)
        validate(c)
        if v == settings({}):
            del c["audio_fx"]


def filters(c, count):
    if "audio_fx" not in c:
        return []
    v = c["audio_fx"]
    chain = ["aformat=sample_rates=48000:channel_layouts=stereo:sample_fmts=fltp"]
    if v["noise"]:
        profile = v["profile"]
        if profile == "wind":
            chain.append(f"highpass=f={80 + 3 * v['noise']}")
        if profile in ("hum50", "hum60"):
            hz = 50 if profile == "hum50" else 60
            chain.extend(
                f"equalizer=f={hz * i}:t=q:w=18:g=-{v['noise']}" for i in (1, 2, 3)
            )
        # afftdn has a 25 ms overlap buffer. Flush its tail and remove the
        # leading delay before evaluating sample-accurate volume envelopes.
        chain += [
            "apad=pad_len=1200",
            f"afftdn=nr={v['noise']}:nf=-40:tn={int(profile == 'auto')}:gs=4",
            "atrim=start_sample=1200",
            "asetpts=N/SR/TB",
        ]
    tone = v["tone"]
    if tone != "off":
        chain.append("highpass=f=70")
        curve = {
            "warm": (2, 3, 0, 1, -1),
            "clean": (-2, -2, 0, 3, 2),
            "soft": (0, 2, 1, -2, -2),
            "studio": (-1, -2, 1, 2, 1),
        }[tone]
        if tone == "studio":
            chain.append(
                "acompressor=threshold=0.125:ratio=3:attack=8:release=110:makeup=1.6"
            )
    else:
        curve = [0] * len(BANDS)
    for freq, g, x in zip(BANDS, v["eq"], curve):
        if g + x:
            chain.append(f"equalizer=f={freq}:t=q:w=1:g={g + x}")
    shift = (
        v["pitch"]
        + {"off": 0, "deep": -4, "bright": 4, "child": 7, "robot": -2}[v["voice"]]
    )
    if shift:
        chain += [
            "adelay=4096S:all=1",
            "apad=pad_len=4096",
            f"rubberband=pitch={2 ** (shift / 12):.9f}:pitchq=quality:window=short",
            "atrim=start_sample=4096",
            "asetpts=N/SR/TB",
        ]
    if v["voice"] == "robot":
        chain += ["tremolo=f=65:d=1", "aecho=0.8:0.9:20:0.48"]
    pan = v["balance"] / 100
    if pan:
        chain.append(
            f"pan=stereo|c0={min(1, 1 - pan):.3f}*c0|c1={min(1, 1 + pan):.3f}*c1"
        )
    if v["trim"]:
        chain.append(f"volume={v['trim'] / 10:.1f}dB")
    return chain + [
        "aresample=48000",
        f"apad=whole_len={count}",
        f"atrim=end_sample={count}",
        "asetpts=N/SR/TB",
    ]


def isolated(doc, index):
    import core
    import transitions

    clip = transitions.plain(deepcopy(doc[index]))
    for key in ("group", "uid", "trackers", "parent", "masks"):
        clip.pop(key, None)
    clip["start"] = 0
    project = core.Project([clip], core.track_count(doc))
    project.fps = core.canvas.rate(doc)
    return project


def mix_filter(doc, tail):
    """Use exactly the export mix, trimming the final silence pad before analysis."""
    import core

    args = core.command(doc, "analysis.wav", wave_output=True)
    k = args.index("-filter_complex") + 1
    graph = (
        args[k].removesuffix("[a]")
        + f",atrim=end_sample={core.duration(doc) * (48000 // core.canvas.rate(doc))},"
        + tail
        + "[a]"
    )
    return args[:k] + [graph, "-map", "[a]"]


def analyze(doc, index):
    d = isolated(doc, index)
    d[0].get("audio_fx", {}).update(trim=0)
    return mix_filter(
        d, "ebur128=metadata=1,ametadata=print:key=lavfi.r128.I:file=-"
    ) + ["-f", "null", "-"]


def correction(data, target):
    matches = re.findall(rb"lavfi\.r128\.I=(-?\d+(?:\.\d+)?)", data)
    if not matches or float(matches[-1]) <= -70:
        raise ValueError(
            "声音太短或过轻，无法测量响度。请选择至少 0.4 秒的非静音片段。"
        )
    return max(-360, min(360, round((target - float(matches[-1])) * 10)))


def stem_tracks(doc, index, locked):
    import core

    c = doc[index]
    blocked = (
        set(locked)
        | {
            x["track"]
            for x in doc
            if x["start"] < c["start"] + c["length"]
            and c["start"] < x["start"] + x["length"]
        }
        | set(getattr(doc, "mute", []))
    )
    tracks = [t for t in range(core.track_count(doc)) if t not in blocked]
    if len(tracks) < 2 or getattr(doc, "solo", []):
        raise ValueError("请先关闭独奏，预留两条未锁定、未静音的空轨道")
    return tracks[:2]


def insert_stems(doc, i, paths, tracks):
    import core

    c = doc[i]
    if not c["audio"] or len(paths) != 2 or len(tracks) != 2 or tracks[0] == tracks[1]:
        raise ValueError("人声和伴奏需要两个音频文件与两个轨道")
    for path, track in zip(paths, tracks):
        clip = core.probe(path, core.canvas.rate(doc))
        if clip["kind"] != "audio" or clip["total"] < c["length"]:
            raise ValueError("分离输出不完整")
        clip.update(track=track, start=c["start"], length=c["length"])
        doc.append(clip)
    c["gain"] = 0
    for field in ("keys", "curves", "intervals"):
        c.get(field, {}).pop("gain", None)
    return core.check(doc)
