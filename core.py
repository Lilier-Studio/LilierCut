import json, subprocess as sp, sys, copy, tempfile, os
from pathlib import Path
from fractions import Fraction
from uuid import uuid4

import matte
import aex_host
import frei0r_host
import creative
import layers as native
import effects
import transitions
import canvas
import retime
import fades
import audio_fx
import cue_points
from effects import FX

COLOR_DEFAULTS = {"brightness": 0, "contrast": 100, "saturation": 100, "hue": 0}

LIMIT = {
    "track": (0, 63),
    "start": (0, 9999999),
    "src": (0, 9999999),
    "length": (1, 9999999),
    "x": (-4000, 4000),
    "y": (-4000, 4000),
    "scale": (5, 200),
    "angle": (-180, 180),
    "opacity": (0, 100),
    "gain": (0, 200),
    "brightness": (-100, 100),
    "contrast": (0, 200),
    "saturation": (0, 200),
    "hue": (-180, 180),
}


def hidden():
    return {"creationflags": sp.CREATE_NO_WINDOW} if os.name == "nt" else {}


def can_splice(video, audio):
    return bool(
        video
        and video.get("codec_name") == "h264"
        and video.get("r_frame_rate") == video.get("avg_frame_rate") == "30/1"
        and video.get("start_time") == "0.000000"
        and (
            not audio
            or (
                audio.get("sample_rate") == "48000"
                and audio.get("start_time") == "0.000000"
            )
        )
    )


def probe(path, fps=30):
    path = str(Path(path).resolve(strict=True))
    info = json.loads(
        sp.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_streams",
                "-show_format",
                "-of",
                "json",
                path,
            ],
            timeout=20,
            **hidden(),
        )
    )
    return probe_info(path, fps, info)


def probe_info(path, fps, info):
    video = next(
        (
            i
            for i in info["streams"]
            if i["codec_type"] == "video"
            and not i.get("disposition", {}).get("attached_pic")
        ),
        None,
    )
    audio = next((i for i in info["streams"] if i["codec_type"] == "audio"), None)
    if not (video or audio):
        raise ValueError("未找到可用的音频或视频流")
    stream = video or audio
    still = (
        video
        and not audio
        and Path(path).suffix.lower() in (".jpg", ".jpeg", ".png", ".bmp", ".webp")
        and not info["format"].get("duration")
    )
    kind = "image" if still else ("video" if video else "audio")
    n = (
        9999999
        if still
        else round(
            Fraction(stream.get("duration") or info["format"].get("duration") or "0")
            * fps
        )
    )
    if n <= 0:
        raise ValueError("无法确定素材时长")
    return dict(
        path=path,
        kind=kind,
        proxy_ok=bool(
            video
            and kind == "video"
            and video.get("codec_name") in ("h264", "hevc", "vp9", "av1")
            and video.get("pix_fmt") == "yuv420p"
            and not video.get("tags", {}).get("alpha_mode")
            and max(video["width"], video["height"]) > 1920
        ),
        cut_30=can_splice(video, audio),
        **(
            {"cadence": fps}
            if video
            and not still
            and video.get("r_frame_rate") == video.get("avg_frame_rate") == f"{fps}/1"
            else {}
        ),
        gain=100,
        total=n,
        length=5 * fps if still else n,
        src=0,
        start=0,
        track=0,
        x=0,
        y=0,
        scale=100,
        angle=0,
        opacity=100,
        fx=[],
        audio=audio is not None,
    )


MAX_TRACKS = 64
CHANNELS = {
    "motion": "位置",
    "scale": "缩放",
    "angle": "旋转",
    "opacity": "不透明度",
    "gain": "音量",
    "brightness": "亮度",
    "contrast": "对比度",
    "saturation": "饱和度",
    "hue": "色相",
}
CURVES = {"linear": "线性", "smooth": "缓入缓出", "hold": "保持"}


class Project(list):
    """Preserve list indexing for existing callers, even in an empty project."""

    def __init__(self, clips, tracks=5, *, settings=None):
        super().__init__(clips)
        self.tracks = tracks
        source = clips if settings is None else settings
        self.fps = canvas.rate(source)
        self.caption_tracks = copy.deepcopy(canvas.extras(source))
        self.aspect = canvas.aspect(source)
        self.fill = getattr(source, "fill", False)
        self.marks = list(getattr(source, "marks", (None, None)))
        self.mute = list(getattr(source, "mute", []))
        self.solo = list(getattr(source, "solo", []))
        self.points = copy.deepcopy(cue_points.rows(source))
        self.captions = copy.deepcopy(canvas.captions(source))
        self.caption_style = copy.deepcopy(getattr(source, "caption_style", None))

    def __eq__(self, other):
        return (
            isinstance(other, list)
            and list.__eq__(self, other)
            and track_count(self) == track_count(other)
            and self.fps == canvas.rate(other)
            and self.caption_tracks == canvas.extras(other)
            and self.aspect == canvas.aspect(other)
            and self.fill == getattr(other, "fill", False)
            and self.marks == getattr(other, "marks", [None, None])
            and self.mute == getattr(other, "mute", [])
            and self.solo == getattr(other, "solo", [])
            and self.points == cue_points.rows(other)
            and self.captions == canvas.captions(other)
            and canvas.style(self) == canvas.style(other)
        )

    def __ne__(self, other):
        return not self == other


def track_count(d):
    if isinstance(d, Project):
        return d.tracks
    return 5


def unpack(raw):
    if isinstance(raw, list):
        return raw
    if (
        isinstance(raw, dict)
        and raw.get("version")
        in (3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19)
        and isinstance(raw.get("clips"), list)
    ):
        doc = Project(raw["clips"], raw["tracks"])
        if raw["version"] >= 12:
            doc.fps = raw.get("fps", 30)
            doc.caption_tracks = raw.get("caption_tracks", [])
        if raw["version"] >= 11:
            doc.mute = raw.get("mute", [])
            doc.solo = raw.get("solo", [])
            native.validate_mix(doc, track_count(doc))
        if raw["version"] >= 9:
            doc.points = raw.get("points", [])
            cue_points.validate(doc)
        if raw["version"] >= 8:
            doc.marks = raw.get("marks", [None, None])
            check_marks(doc)
        if raw["version"] >= 7:
            doc.aspect = raw.get("aspect", canvas.DEFAULT)
            doc.fill = raw.get("fill", False)
            doc.captions = raw.get("captions", [])
            doc.caption_style = raw.get("caption_style")
            canvas.check(doc)
        return doc
    raise ValueError("工程格式不正确")


def modern_clip(c):
    return (
        "frei0r" in c
        or isinstance(c.get("ramp"), dict)
        or c.get("matte", {}).get("type") == "path"
        or any(modern_clip(x) for x in c.get("children", []))
    )


def studio_clip(c):
    return (
        c.get("kind") == "null"
        or any(k in c for k in ("masks", "trackers", "parent", "uid"))
        or effects.extended(c)
        or any(map(studio_clip, c.get("children", [])))
    )


def extended_audio_text(d):
    return any(
        "audio_fx" in c or "layout" in c or extended_audio_text(c.get("children", []))
        for c in d
    )


def has_finish(d):
    return any("finish" in c or has_finish(c.get("children",[])) for c in d)


def format_version(d):
    if has_finish(d):
        return 19
    if extended_audio_text(d) or any(
        len(canvas.style(d, i)) > 3 for i in canvas.lanes(d)
    ):
        return 18
    if any(map(studio_clip, d)):
        return 17
    if creative.has_exit(d):
        return 16
    if aex_host.extended(d):
        return 15
    if frei0r_host.extended(d):
        return 14
    if creative.extended(d):
        return 13
    if canvas.rate(d) != 30 or canvas.extras(d) or any(map(modern_clip, d)):
        return 12
    if (
        getattr(d, "mute", [])
        or getattr(d, "solo", [])
        or any(c.get("kind") in native.KINDS or "pivot" in c or "matte" in c for c in d)
    ):
        return 11
    if any(
        k.startswith("fx:")
        for c in d
        for table in ("keys", "curves", "intervals")
        for k in c.get(table, {})
    ):
        return 10
    if cue_points.rows(d) or any("fades" in c for c in d):
        return 9
    if getattr(d, "marks", [None, None]) != [None, None] or any(
        "framing" in c for c in d
    ):
        return 8
    if (
        canvas.aspect(d) != canvas.DEFAULT
        or getattr(d, "fill", False)
        or canvas.captions(d)
        or any(retime.special(c) for c in d)
    ):
        return 7
    if any(
        "ease" in c[transitions.OUT]
        or c[transitions.OUT]["kind"] not in transitions.LEGACY
        for c in d
        if transitions.OUT in c
    ):
        return 6
    if any(transitions.attached(c) for c in d):
        return 5
    if any(effects.is_stack(c) for c in d):
        return 4
    return 3


def pack(d):
    version = format_version(d)
    if version >= 7:
        return dict(
            version=version,
            tracks=track_count(d),
            clips=list(d),
            aspect=canvas.aspect(d),
            fill=getattr(d, "fill", False),
            captions=canvas.captions(d),
            caption_style=canvas.style(d),
            **(
                {"fps": canvas.rate(d), "caption_tracks": canvas.extras(d)}
                if version >= 12
                else {}
            ),
            **(
                {"marks": list(getattr(d, "marks", (None, None)))}
                if version >= 8
                else {}
            ),
            **(
                {"mute": getattr(d, "mute", []), "solo": getattr(d, "solo", [])}
                if version >= 11
                else {}
            ),
            **({"points": cue_points.rows(d)} if version >= 9 else {}),
        )
    return (
        d
        if version == 3 and track_count(d) == 5
        else dict(version=version, tracks=track_count(d), clips=list(d))
    )


def relink_clip(c, media):
    if c.get("part"):
        if not media["audio"] or media["kind"] != "video":
            raise ValueError("分离片段需要带声音的视频")
        media = dict(media, kind=c["part"], audio=c["part"] == "audio")
    for k in ("path", "kind", "total", "audio", "proxy_ok"):
        c[k] = media[k]
    if c.get("hold"):
        c["audio"] = False
    if "finish" in c and "track" in c["finish"]:
        import finishing
        for k in (*finishing.ANALYSIS,*finishing.TEMPORAL):
            c["finish"].pop(k,None)
        if not c["finish"]:
            c.pop("finish")
    c["cut_30"] = media.get("cut_30", False)
    c.pop("cadence", None)
    if "cadence" in media:
        c["cadence"] = media["cadence"]


def relink_all(doc, old, media):
    for c in doc:
        if c.get("kind") == "compound":
            relink_all(c["children"], old, media)
            c["audio"] = any(x["audio"] for x in c["children"])
        elif c.get("kind") not in native.KINDS and c["path"] == old:
            relink_clip(c, media)


def source_tick(c, delta=0):
    # One tick is 1/100 of an input frame. Frame indices stay integral.
    return retime.tick(c, delta)


def available(c):
    if c.get("hold"):
        return 9999999
    if c.get("reverse"):
        return min(retime.REVERSE_LIMIT, c["src"] + 1)
    if "ramp" in c:
        return retime.ramp_length(c["ramp"]) - c["ramp_at"]
    return -((source_tick(c) - 100 * c["total"]) // c.get("speed", 100))


def offset(c):
    return c.get("key_offset", c["src"])


def advance(c, delta):
    tick = source_tick(c, delta)
    if c.get("speed", 100) != 100 or "key_offset" in c or retime.special(c):
        c["key_offset"] = offset(c) + delta
    if "ramp" in c:
        c["ramp_at"] += delta
    else:
        c["src"], phase = divmod(tick, 100)
        if phase or "phase" in c:
            c["phase"] = phase
    c["start"] += delta
    c["length"] -= delta
    return c


def anchors(c, channel):
    return (
        c.get("motion", [])
        if channel == "motion"
        else c.get("keys", {}).get(channel, [])
    )


def channels(c):
    if not c.get("fx"):
        return CHANNELS
    return {
        **CHANNELS,
        **{
            key: f"{i} {effects.BY_ID[row['type']].name} · {p.label}"
            for key, (i, row, p) in effects.bindings(c).items()
            if row["enabled"]
        },
    }


def keyframes(c, channel=None):
    return sorted(
        {
            c["start"] + pt[0] - offset(c)
            for k in ([channel] if channel else channels(c))
            for pt in anchors(c, k)
            if offset(c) <= pt[0] < offset(c) + c["length"]
        }
    )


def interval_curve(c, channel, at):
    return (
        c.get("intervals", {})
        .get(channel, {})
        .get(str(at), c.get("curves", {}).get(channel, "linear"))
    )


def bezier_y(t, u, v):
    return t**3 + 3 * t * (1 - t) * ((1 - t) * u + t * v) / 100


def bezier_progress(t, curve):
    if len(curve) == 4 and 0 < t < 1:
        # x handles are bounded to [0,100], making the time mapping monotone.
        lo, hi = 0.0, 1.0
        for _ in range(22):
            mid = (lo + hi) / 2
            if bezier_y(mid, *curve[2:]) < float(t):
                lo = mid
            else:
                hi = mid
        t = (lo + hi) / 2
    return bezier_y(t, *curve[:2])


def bezier_expression(t, curve):
    def cubic(z, u, v):
        return f"({z}^3+3*{z}*(1-{z})*((1-{z})*{u}+{z}*{v})/100)"

    if len(curve) == 2:
        return cubic(t, *curve)
    # Same bounded bisection as the inspector. Registers are private to
    # one FFmpeg expression. Preserve the exact end points outside the interval.
    x = cubic("ld(4)", *curve[2:])
    y = cubic("ld(4)", *curve[:2])
    return (
        f"(st(0,{t});if(gt(ld(0),0)*lt(ld(0),1),"
        "st(1,0);st(2,1);st(3,0);"
        "while(lt(ld(3),22),st(4,(ld(1)+ld(2))/2);"
        f"if(lt({x},ld(0)),st(1,ld(4)),st(2,ld(4)));st(3,ld(3)+1));"
        f"st(4,(ld(1)+ld(2))/2);{y},ld(0)))"
    )


def value_at(c, frame, channel):
    points = anchors(c, channel)
    if not points:
        if channel.startswith("fx:"):
            _, row, p = effects.bindings(c)[channel]
            return row["params"].get(p.key, p.default)
        return (
            (c["x"], c["y"])
            if channel == "motion"
            else c.get(channel, COLOR_DEFAULTS.get(channel))
        )
    at = offset(c) + frame - c["start"]
    values = points[0][1:]
    for a, b in zip(points, points[1:]):
        if at < a[0]:
            break
        if at >= b[0]:
            values = b[1:]
            continue
        values = interpolate(c, channel, a, b, at)
        break
    return tuple(values) if channel == "motion" else values[0]


def interpolate(c, channel, a, b, at):
    if at == b[0]:
        return b[1:]
    t = Fraction(at - a[0], b[0] - a[0])
    curve = interval_curve(c, channel, a[0])
    if curve == "smooth":
        t = t * t * (3 - 2 * t)
    elif curve == "hold":
        t = 0
    elif isinstance(curve, list):
        t = bezier_progress(t, curve)
    return [x + round((y - x) * t) for x, y in zip(a[1:], b[1:])]


def effect_steps(c, channel, first, size):
    """Integer change events for a render window, including its initial value."""
    points = anchors(c, channel)
    last = first + size - 1
    value = value_at(c, c["start"] + first - offset(c), channel)
    yield 0, value
    for a, b in zip(points, points[1:]):
        if b[0] <= first:
            continue
        if a[0] >= last:
            break
        pos, end = max(a[0], first), min(b[0], last)
        # Each supported curve is monotone within a segment. Search boundaries
        # instead of visiting every frame of long, almost stationary shots.
        target = interpolate(c, channel, a, b, end)[0]
        while value != target:
            lo, hi = pos + 1, end
            while lo < hi:
                mid = (lo + hi) // 2
                if interpolate(c, channel, a, b, mid)[0] == value:
                    lo = mid + 1
                else:
                    hi = mid
            pos = lo
            value = interpolate(c, channel, a, b, pos)[0]
            yield pos - first, value


def position(c, frame):
    return value_at(c, frame, "motion")


def expression(c, axis, first, size, counter):
    channel = "motion" if axis in ("x", "y") else axis
    points = anchors(c, channel)
    if not points:
        return str(c.get(axis, COLOR_DEFAULTS.get(axis)))
    col = 2 if axis == "y" else 1
    expr = str(points[0][col])
    for a, b in zip(points, points[1:]):
        if a[0] >= first + size:
            break
        if b[0] <= first:
            expr = str(b[col])
            continue
        u = f"({counter}+({first - a[0]}))/{b[0] - a[0]}"
        t = f"clip({u},0,1)"
        curve = interval_curve(c, channel, a[0])
        if curve == "smooth":
            t = f"({t}*{t}*(3-2*{t}))"
        elif curve == "hold":
            t = f"gte({u},1)"
        elif isinstance(curve, list):
            t = bezier_expression(t, curve)
        expr += f"+({b[col] - a[col]})*{t}"
    return f"({expr})"


def overlay_position(c, first, size, h):
    """Compensate rotation and scale about an untransformed local pivot."""

    def expr(k):
        return expression(c, k, first, size, "n-1")

    x, y = expr("x"), expr("y")
    if "pivot" in c:
        px, py = c["pivot"]
        angle = f"({expr('angle')})*PI/180"
        scale = f"({expr('scale')})/100"
        x = f"({x})+({px})-({scale})*(({px})*cos({angle})-({py})*sin({angle}))"
        y = f"({y})+({py})-({scale})*(({px})*sin({angle})+({py})*cos({angle}))"
    return f"({x})*{h}/1080", f"({y})*{h}/1080"


def validate_keys(c):
    fx = effects.bindings(c) if effects.is_stack(c) else {}
    valid = CHANNELS.keys() | fx.keys()
    intervals = c.get("intervals", {})
    curves = c.get("curves", {})
    keys = c.get("keys", {})
    if (
        not isinstance(curves, dict)
        or not isinstance(keys, dict)
        or not isinstance(intervals, dict)
        or keys.keys() - (valid - {"motion"})
        or curves.keys() - valid
        or intervals.keys() - valid
        or any(v not in CURVES for v in curves.values())
    ):
        raise ValueError("关键帧通道或插值无效")
    limits = {**LIMIT, **{key: (p.minimum, p.maximum) for key, (_, _, p) in fx.items()}}
    for k in valid:
        previous = None
        pts = anchors(c, k)
        if not isinstance(pts, list):
            raise ValueError("关键帧格式无效")
        intervals = c.get("intervals", {}).get(k, {})
        if not isinstance(intervals, dict):
            raise ValueError("分段插值无效")
        for mode in intervals.values():
            if isinstance(mode, list):
                if len(mode) not in (2, 4) or any(
                    type(v) != int or not 0 <= v <= 100 for v in mode
                ):
                    raise ValueError("曲线控制值需要在 0 至 100 之间")
            elif mode not in CURVES:
                raise ValueError("分段插值无效")
        fields = ["x", "y"] if k == "motion" else [k]
        for pt in pts:
            if (
                not isinstance(pt, list)
                or len(pt) != len(fields) + 1
                or any(type(x) != int for x in pt)
                or (previous is not None and pt[0] <= previous)
                or any(
                    not limits[f][0] <= v <= limits[f][1]
                    for f, v in zip(fields, pt[1:])
                )
            ):
                raise ValueError("关键帧数值或顺序无效")
            previous = pt[0]


def selected_points(c, channel, frames):
    if (
        not frames
        or any(type(f) != int for f in frames)
        or len(set(frames)) != len(frames)
    ):
        raise ValueError("请选择有效的关键帧")
    if not set(frames).issubset(keyframes(c, channel)):
        raise ValueError("部分关键帧不在当前片段内")
    return {f - c["start"] + offset(c) for f in frames}


def copy_points(c, channel, frames):
    selected = selected_points(c, channel, frames)
    first = min(selected)
    return [
        [at - first, values, copy.deepcopy(interval_curve(c, channel, at))]
        for at, *values in anchors(c, channel)
        if at in selected
    ]


def grouped_frames(c, frames):
    selected = set(frames)
    if (
        not selected
        or len(selected) != len(frames)
        or any(type(f) != int for f in frames)
        or not selected.issubset(keyframes(c))
    ):
        raise ValueError("请选择片段内的关键帧")
    groups = {}
    for channel in channels(c):
        hits = selected.intersection(keyframes(c, channel))
        if hits:
            groups[channel] = sorted(hits)
    return groups


def copy_bundle(c, frames):
    """Offsets on every channel share the earliest selected timeline frame."""
    groups = grouped_frames(c, frames)
    first = min(frames)
    result = {}
    for channel, hits in groups.items():
        points = copy_points(c, channel, hits)
        for point in points:
            point[0] += hits[0] - first
        result[channel] = points
    return result


def edit_bundle(c, args):
    """All channels at each chosen time are selected and edited together."""
    action = args.pop("action")
    occupied = set(keyframes(c))
    if action == "paste":
        frame = args.pop("frame")
        bundle = args.pop("points")
        if (
            type(frame) != int
            or not isinstance(bundle, dict)
            or not bundle
            or bundle.keys() - channels(c).keys()
        ):
            raise ValueError("跨属性关键帧数据无效")
        for pts in bundle.values():
            if (
                not isinstance(pts, list)
                or not pts
                or any(
                    not isinstance(pt, list) or len(pt) != 3 or type(pt[0]) != int
                    for pt in pts
                )
            ):
                raise ValueError("跨属性关键帧数据无效")
        groups = {k: {"frame": frame, "points": pts} for k, pts in bundle.items()}
        targets = {frame + pt[0] for pts in bundle.values() for pt in pts}
    elif action in ("move", "delete"):
        frames = args.pop("frames")
        groups = {k: {"frames": hits} for k, hits in grouped_frames(c, frames).items()}
        targets = set()
        if action == "move":
            delta = args.pop("delta")
            if type(delta) != int:
                raise ValueError("请输入整数帧差")
            for payload in groups.values():
                payload["delta"] = delta
            occupied.difference_update(frames)
            targets = {f + delta for f in frames}
    else:
        raise ValueError("不支持的跨属性操作")
    if occupied & targets:
        raise ValueError("目标帧已有关键帧，请选择空白位置")
    for k, payload in groups.items():
        edit_keys(c, "key_group", dict(channel=k, action=action, **payload))


def edit_group(c, channel, args):
    """Apply simultaneous translations without colliding with the moving set."""
    action = args.pop("action")
    remaining = {p[0]: p for p in anchors(c, channel)}
    modes = c.setdefault("intervals", {}).setdefault(channel, {})
    if action == "paste":
        frame = args.pop("frame")
        points = args.pop("points")
        if type(frame) != int or not points:
            raise ValueError("没有可粘贴的关键帧")
        targets = []
        for rel, values, mode in points:
            if type(rel) != int or rel < 0 or not isinstance(values, list):
                raise ValueError("关键帧数据无效")
            targets.append((offset(c) + frame - c["start"] + rel, values, mode))
    else:
        selected = selected_points(c, channel, args.pop("frames"))
        if action not in ("move", "delete"):
            raise ValueError("不支持此关键帧操作")
        delta = args.pop("delta") if action == "move" else 0
        if type(delta) != int:
            raise ValueError("请输入整数帧差")
        targets = []
        for at in sorted(selected):
            values = remaining.pop(at)[1:]
            mode = modes.pop(str(at), None)
            if action == "move":
                targets.append((at + delta, values, mode))
    for at, values, mode in targets:
        if not offset(c) <= at < offset(c) + c["length"]:
            raise ValueError("关键帧超出片段范围，请缩短移动距离")
        if at in remaining:
            raise ValueError("目标帧已有同属性关键帧，请换一个位置")
        remaining[at] = [at, *values]
        if mode is not None:
            modes[str(at)] = copy.deepcopy(mode)
    if not remaining:
        edit_keys(
            c,
            "clear_keys",
            dict(channel=channel, frame=min(selected) - offset(c) + c["start"]),
        )
    elif channel == "motion":
        c["motion"] = sorted(remaining.values())
    else:
        c.setdefault("keys", {})[channel] = sorted(remaining.values())


def edit_keys(c, op, args):
    channel = args.pop("channel", "motion")
    if channel not in channels(c) or (
        not c["audio"] if channel == "gain" else c["kind"] in ("audio", "sound")
    ):
        raise ValueError("当前片段不支持该关键帧")
    if channel.startswith("fx:"):
        effects.promote(c)
    if op == "key_group":
        edit_group(c, channel, args)
        return
    if op == "curve":
        c.setdefault("curves", {})[channel] = args.pop("mode")
        c.get("intervals", {}).pop(channel, None)
        return
    frame = args.pop("frame")

    def local(f):
        if type(f) != int or not c["start"] <= f < c["start"] + c["length"]:
            raise ValueError("关键帧需位于选中片段内")
        return offset(c) + f - c["start"]

    at = local(frame)
    old = anchors(c, channel)
    if op == "interval":
        if not any(p[0] == at for p in old[:-1]):
            raise ValueError("请选择有下一帧的关键帧")
        c.setdefault("intervals", {}).setdefault(channel, {})[str(at)] = args.pop(
            "mode"
        )
        return
    overrides = c.get("intervals", {}).get(channel, {})
    points = [p for p in old if p[0] != at]
    value = value_at(c, frame, channel)
    if op == "move_key":
        to = local(args.pop("to"))
        if len(points) == len(old) or any(p[0] == to for p in points):
            raise ValueError("请选择已有关键帧并移到空帧")
        if str(at) in overrides:
            overrides[str(to)] = overrides.pop(str(at))
        points.append([to, *next(p[1:] for p in old if p[0] == at)])
    if op == "key":
        if channel == "motion":
            points.append([at, args.pop("x", value[0]), args.pop("y", value[1])])
        else:
            points.append([at, args.pop("value", value)])
    if op == "unkey":
        overrides.pop(str(at), None)
    if op == "clear_keys":
        points = []
        overrides.clear()
    if channel == "motion":
        c["motion"] = sorted(points)
        if not points:
            c["x"], c["y"] = value
    else:
        if points:
            c.setdefault("keys", {})[channel] = sorted(points)
        else:
            c.get("keys", {}).pop(channel, None)
            if channel.startswith("fx:"):
                _, row, p = effects.bindings(c)[channel]
                effects.set_static(row, p, value)
                c.get("curves", {}).pop(channel, None)
                c.get("intervals", {}).pop(channel, None)
            else:
                c[channel] = value


def expand_selection(doc, indices):
    selected = set(indices)
    groups = {doc[i]["group"] for i in selected if "group" in doc[i]}
    if groups:
        selected.update(i for i, c in enumerate(doc) if c.get("group") in groups)
    return selected


def free_groups(doc):
    used = {c["group"] for c in doc if "group" in c}
    for number in range(1, len(doc) + 2):
        if number not in used:
            yield number


def check(doc, _depth=0):
    if _depth > native.MAX_DEPTH:
        raise ValueError("复合片段最多嵌套 8 层")
    canvas.check(doc)
    check_marks(doc)
    cue_points.validate(doc)
    if type(track_count(doc)) != int or not 1 <= track_count(doc) <= MAX_TRACKS:
        raise ValueError("工程需要 1 至 64 条轨道")
    native.validate_mix(doc, track_count(doc))
    ends = {}
    checked_paths = set()
    members = {}
    for c in sorted(doc, key=lambda c: c["start"]):
        c.setdefault("gain", 100)
        c.setdefault("kind", "video")
        if (
            c["kind"] not in ("video", "image", "audio", *native.KINDS)
            or type(c["audio"]) is not bool
            or type(c["total"]) is not int
            or not isinstance(c["fx"], list)
        ):
            raise ValueError("工程片段格式无效")
        if "group" in c:
            number = c["group"]
            if type(number) != int or not 1 <= number <= 9999999:
                raise ValueError("片段组号无效")
            members[number] = members.get(number, 0) + 1
        effects.validate(c)
        validate_keys(c)
        speed = c.get("speed", 100)
        if (
            type(speed) != int
            or not 25 <= speed <= 400
            or type(c.get("phase", 0)) != int
            or not 0 <= c.get("phase", 0) < 100
            or type(c.get("tail", 0)) != int
            or not 0 <= c.get("tail", 0) < speed
            or type(offset(c)) != int
        ):
            raise ValueError("速度范围为 25% 至 400%")
        if c["track"] >= track_count(doc):
            raise ValueError("请先添加目标轨道")
        for k, (a, b) in LIMIT.items():
            if k in COLOR_DEFAULTS:
                if c["kind"] in ("audio", "sound") and (k in c or anchors(c, k)):
                    raise ValueError("音频片段不支持调色")
                if k not in c:
                    continue
            if type(c[k]) != int or not a <= c[k] <= b:
                raise ValueError(k)
        if "_rate" in c or ("ramp_at" in c and "ramp" not in c):
            raise ValueError("非法时间映射字段")
        retime.validate(c)
        fades.validate(c)
        audio_fx.validate(c)
        if "finish" in c:
            import finishing
            finishing.validate(c)
        if "framing" in c:
            canvas.validate_framing(c, c["framing"])
        if c["length"] > available(c):
            raise ValueError("超出素材长度")
        if c["start"] < ends.get(c["track"], 0):
            raise ValueError("同轨片段不能重叠")
        ends[c["track"]] = c["start"] + c["length"]
        if c["kind"] == "compound":
            children = c.get("children")
            if not isinstance(children, list) or not children:
                raise ValueError("复合片段需要子序列")
            check(Project(children, MAX_TRACKS), _depth + 1)
        if "pivot" in c and (
            c["kind"] in ("audio", "sound")
            or not isinstance(c["pivot"], list)
            or len(c["pivot"]) != 2
            or any(type(v) is not int or abs(v) > 4000 for v in c["pivot"])
        ):
            raise ValueError("锚点需要两个 -4000 到 4000 的整数坐标")
        native.validate(c)
        matte.validate(c)
        frei0r_host.validate(c)
        if "aex" in c:
            if c["kind"] not in ("video", "image", "compound"):
                raise ValueError("AEX 仅支持视频、图片或复合片段")
            aex_host.validate(c["aex"])
        if c["kind"] in native.KINDS:
            continue
        path = c["path"]
        if not isinstance(path, str):
            raise ValueError("素材路径无效")
        if path not in checked_paths:
            if not Path(path).is_absolute() or not Path(path).is_file():
                raise ValueError("素材离线 " + path)
            checked_paths.add(path)
    if 1 in members.values():
        raise ValueError("片段组至少需要两个成员")
    list(transitions.links(doc))
    if any("uid" in c or "parent" in c or "trackers" in c or "masks" in c for c in doc):
        import motion, masking

        motion.validate(doc)
        for c in doc:
            masking.validate(c, doc)
    return doc


def clear_color(c):
    for k in COLOR_DEFAULTS:
        c.pop(k, None)
        for table in ("keys", "curves", "intervals"):
            c.get(table, {}).pop(k, None)


def color_active(c):
    return any(
        c.get(k, default) != default or anchors(c, k)
        for k, default in COLOR_DEFAULTS.items()
    )


ATTRIBUTE_LABELS = {**CHANNELS, "fx": "效果列表"}
ATTRIBUTE_DEFAULTS = {
    "x": 0,
    "y": 0,
    "angle": 0,
    "scale": 100,
    "opacity": 100,
    "gain": 100,
    **COLOR_DEFAULTS,
}


def supports_attribute(c, key):
    return c["audio"] if key == "gain" else c["kind"] not in ("audio", "sound")


def attribute_active(c, key):
    if key == "fx":
        return bool(c["fx"])
    fields = ("x", "y") if key == "motion" else (key,)
    return bool(anchors(c, key)) or any(
        c.get(k, ATTRIBUTE_DEFAULTS[k]) != ATTRIBUTE_DEFAULTS[k] for k in fields
    )


def paste_effects(dest, source, effect_ids, mode):
    """Keep source order. Appended instances own independent animation channels."""
    effects.validate(source)
    rows = effects.instances(source)
    if effect_ids is not None:
        if (
            not isinstance(effect_ids, list)
            or not effect_ids
            or any(not isinstance(uid, str) for uid in effect_ids)
            or len(set(effect_ids)) != len(effect_ids)
        ):
            raise ValueError("请选择有效的效果实例")
        selected = set(effect_ids)
        rows = [row for row in rows if row["id"] in selected]
        if len(rows) != len(selected):
            raise ValueError("来源效果已变化，请重新复制属性")

    if mode == "replace":
        for row in effects.instances(dest):
            effects.drop_animation(dest, row)
        dest.pop("fx_params", None)
        if not effects.is_stack(source):
            # Keep legacy projects in their original format when possible.
            dest["fx"] = [effects.BY_ID[row["type"]].name for row in rows]
            if "fx_params" in source:
                dest["fx_params"] = source["fx_params"].copy()
                effects.retain_enabled(dest)
            return
        dest["fx"] = []
    else:
        if not rows:
            raise ValueError("来源没有可追加的效果")
        effects.promote(dest)

    for row in rows:
        new = copy.deepcopy(row)
        if "span" in new:
            new["span"] = [v - offset(source) + offset(dest) for v in new["span"]]
        if mode == "append":
            new["id"] = uuid4().hex
        dest["fx"].append(new)
        for p in effects.BY_ID[row["type"]].parameters:
            copy_animation(
                dest, source, effects.channel(row, p), effects.channel(new, p)
            )


def paste_attributes(dest, source, channels, effect_ids=None, effect_mode="replace"):
    """Copy only selected properties, keeping all anchors relative to the clip in-point."""
    if (
        not isinstance(channels, list)
        or not channels
        or any(not isinstance(k, str) for k in channels)
        or len(set(channels)) != len(channels)
        or set(channels) - ATTRIBUTE_LABELS.keys()
    ):
        raise ValueError("请选择要粘贴的属性")
    if effect_mode not in ("replace", "append") or (
        "fx" not in channels and (effect_mode != "replace" or effect_ids is not None)
    ):
        raise ValueError("效果粘贴方式无效")
    for key in channels:
        if not supports_attribute(source, key) or not supports_attribute(dest, key):
            raise ValueError("目标片段不支持" + ATTRIBUTE_LABELS[key])
        if key == "fx":
            paste_effects(dest, source, effect_ids, effect_mode)
            continue
        for field in ("x", "y") if key == "motion" else (key,):
            if field in source:
                dest[field] = source[field]
            else:
                dest.pop(field, None)
        copy_animation(dest, source, key)


def copy_animation(dest, source, key, target=None):
    target = target or key
    shift = offset(dest) - offset(source)
    pts = [[at + shift, *values] for at, *values in anchors(source, key)]
    if key == "motion":
        dest.pop("motion", None)
        if pts:
            dest["motion"] = pts
    else:
        dest.get("keys", {}).pop(target, None)
        if pts:
            dest.setdefault("keys", {})[target] = pts
    for table in ("curves", "intervals"):
        dest.get(table, {}).pop(target, None)
        if key in source.get(table, {}):
            val = copy.deepcopy(source[table][key])
            if table == "intervals":
                val = {str(int(at) + shift): mode for at, mode in val.items()}
            dest.setdefault(table, {})[target] = val


def trim_clip(c, left, right):
    if type(left) != int or type(right) != int:
        raise ValueError("裁剪边界必须是整数帧")
    if right <= left:
        raise ValueError("每段至少保留 1 帧")
    if left < 0 or left < c["start"] - retime.left_room(c):
        raise ValueError("左边缘超出时间轴或素材起点")
    if right > c["start"] + available(c):
        raise ValueError("右边缘超出素材结尾")
    if right != c["start"] + c["length"]:
        c.pop("tail", None)
        c.pop("exit_tail", None)
    advance(c, left - c["start"])
    c["length"] = right - left


def renew_ids(clips):
    ids = {c["uid"]: uuid4().hex for c in clips if "uid" in c}
    for c in clips:
        if "uid" in c:
            c["uid"] = ids[c["uid"]]
            for data in c.get("trackers", {}).values():
                data["source"] = c["uid"]
        if c.get("parent", {}).get("id") in ids:
            c["parent"]["id"] = ids[c["parent"]["id"]]
        for m in c.get("masks", []):
            if m.get("layer") in ids:
                m["layer"] = ids[m["layer"]]


def split_clip(c, frame):
    """Shorten a working copy and return its independent right half."""
    if type(frame) != int or not c["start"] < frame < c["start"] + c["length"]:
        raise ValueError("请将播放头移到所选片段内部")
    n = frame - c["start"]
    right = advance(copy.deepcopy(c), n)
    renew_ids([right])
    if c.get("exit", "none") != "none":
        # Preserve only the part of the original exit visible before the cut.
        tail = right["length"] + c.get("exit_tail", 0)
        if tail < c.get("outro", 15):
            c["exit_tail"] = tail
        else:
            for k in ("exit", "outro", "exit_tail"):
                c.pop(k, None)
    if "fades" in c:
        fades.store(right, fades.window(c, n, c["length"]))
        fades.store(c, fades.window(c, 0, n))
    right.pop(transitions.IN, None)
    c.pop(transitions.OUT, None)
    c.pop("tail", None)
    c["length"] = n
    return right


def sequence(d, indices, shots):
    """Assemble ranges of selected clips on one track. Do not ripple other clips."""
    if (
        not isinstance(indices, list)
        or not indices
        or any(type(i) is not int or not 0 <= i < len(d) for i in indices)
        or len(indices) != len(set(indices))
        or not isinstance(shots, list)
        or not 1 <= len(shots) <= 80
    ):
        raise ValueError("无效的镜头序列，最多 80 段")
    if (
        any("group" in d[i] for i in indices)
        or len({d[i]["track"] for i in indices}) != 1
    ):
        raise ValueError("镜头编排需要同轨、未编组的片段")
    cursor = min(d[i]["start"] for i in indices)
    pieces = []
    used = set()
    for shot in shots:
        if (
            not isinstance(shot, list)
            or len(shot) != 3
            or any(type(x) is not int for x in shot)
        ):
            raise ValueError("镜头必须指定片段和整数帧范围")
        index, left, end = shot
        if index not in indices or not 0 <= left < end <= d[index]["length"]:
            raise ValueError("镜头超出选中片段范围")
        if transitions.attached(d[index]):
            raise ValueError("重新编排前请先移除相关转场")
        used.add(index)
        piece = copy.deepcopy(d[index])
        trim_clip(piece, piece["start"] + left, piece["start"] + end)
        piece["start"] = cursor
        pieces.append(piece)
        cursor += piece["length"]
    if used != set(indices):
        raise ValueError("编排必须保留每个选中片段的至少一部分")
    # Keep unselected indices stable; new cuts are appended like grouped splits.
    for i, piece in zip(indices, pieces):
        d[i] = piece
    d.extend(pieces[len(indices) :])


def check_marks(doc):
    marks = getattr(doc, "marks", [None, None])
    if (
        not isinstance(marks, list)
        or len(marks) != 2
        or any(
            v is not None and (type(v) is not int or not 0 <= v < 19999998)
            for v in marks
        )
    ):
        raise ValueError("入出点必须是非负整数帧")
    a, b = marks
    if a is not None and b is not None and a > b:
        raise ValueError("入点不能晚于出点，请先清除入出点或调整另一端")


def marked_range(doc):
    """Inclusive timeline marks. Intersect with current media without erasing stored positions."""
    a, b = getattr(doc, "marks", (None, None))
    if a is None and b is None:
        return None
    last = duration(doc) - 1
    start = a or 0
    if start > last:
        return None
    return start, min(last, b) if b is not None else last


def gaps(doc, track):
    """Finite half-open gaps, including leading silence but not the unbounded tail."""
    if type(track) is not int or not 0 <= track < track_count(doc):
        raise ValueError("无效轨道")
    end = 0
    for c in sorted((c for c in doc if c["track"] == track), key=lambda c: c["start"]):
        if end < c["start"]:
            yield end, c["start"]
        end = c["start"] + c["length"]


def close_gaps(doc, track, frame=None):
    if frame is not None and (type(frame) is not int or frame < 0):
        raise ValueError("请指定空隙内的整数帧")
    spans = [(a, b) for a, b in gaps(doc, track) if frame is None or a <= frame < b]
    if not spans:
        raise ValueError("没有可消除的空隙")
    shift = 0
    pos = 0
    for c in sorted((c for c in doc if c["track"] == track), key=lambda c: c["start"]):
        if pos < len(spans) and spans[pos][1] == c["start"]:
            a, b = spans[pos]
            shift += b - a
            pos += 1
        if shift and "group" in c:
            raise ValueError("消除空隙会移动编组片段，请先取消编组")
        c["start"] -= shift


def ripple_delete(doc, indices):
    """Remove time independently on each selected lane, preserving existing gaps."""
    removed = set(indices)
    shifts = {}
    for j in sorted(range(len(doc)), key=lambda j: doc[j]["start"]):
        clip = doc[j]
        lane = clip["track"]
        shift = shifts.get(lane, 0)
        if j in removed:
            shifts[lane] = shift + clip["length"]
        elif shift:
            if "group" in clip:
                raise ValueError("波纹删除会移动编组片段，请先取消编组")
            clip["start"] -= shift
    transitions.remove_links(doc, [doc[j] for j in removed])
    for j in sorted(removed, reverse=True):
        doc.pop(j)


def trim_cut(doc, i, side, delta, rolling):
    if side not in ("left", "right") or type(delta) is not int:
        raise ValueError("请选择边缘并输入整数帧偏移")
    clip = doc[i]
    start = clip["start"]
    end = start + clip["length"]
    lane = [c for c in doc if c is not clip and c["track"] == clip["track"]]
    if rolling:
        if side == "right":
            left = clip
            right = next((c for c in lane if c["start"] == end), None)
        else:
            right = clip
            left = next((c for c in lane if c["start"] + c["length"] == start), None)
        if not left or not right:
            raise ValueError("滚动编辑需要同轨相接的两个片段")
        if "group" in left or "group" in right:
            raise ValueError("切点涉及编组，请先取消编组")
        if transitions.OUT in left or transitions.IN in right:
            raise ValueError("请先移除切点上的转场")
        cut = right["start"] + delta
        trim_clip(left, left["start"], cut)
        trim_clip(right, cut, right["start"] + right["length"])
        return
    # A ripple head trim edits the source in-point, keeping the timeline start fixed.
    if side == "left":
        if delta >= clip["length"] or -delta > retime.left_room(clip):
            raise ValueError("入点超出素材范围，片段至少保留 1 帧")
        advance(clip, delta)
        clip["start"] = start
    else:
        trim_clip(clip, start, end + delta)
    shift = clip["length"] - (end - start)
    for c in lane:
        if c["start"] >= end and shift:
            if "group" in c:
                raise ValueError("波纹裁剪会移动编组片段，请先取消编组")
            c["start"] += shift


def magnetic_move(doc, i, track, frame):
    """Pick an insertion slot in the original timeline before closing the source slot."""
    if (
        type(track) is not int
        or not 0 <= track < track_count(doc)
        or type(frame) is not int
        or not 0 <= frame <= 9999999
    ):
        raise ValueError("请指定有效轨道和非负整数帧")
    clip = doc[i]
    old, start, length = clip["track"], clip["start"], clip["length"]
    target = sorted(
        (c for c in doc if c["track"] == track and c is not clip),
        key=lambda c: c["start"],
    )
    slot = next(
        (j for j, c in enumerate(target) if 2 * frame < 2 * c["start"] + c["length"]),
        len(target),
    )
    if old == track and slot == sum(c["start"] < start for c in target):
        return
    if transitions.attached(clip):
        raise ValueError("请先移除要移动片段的转场")
    # Only reject groups whose final position changes, including across tracks.
    positions = [(c, c["start"]) for c in doc if "group" in c]
    for c in doc:
        if c["track"] == old and c["start"] > start:
            c["start"] -= length
    if not target:
        at = 0
    elif slot == len(target):
        at = target[-1]["start"] + target[-1]["length"]
    else:
        at = target[slot]["start"]
        for c in target[slot:]:
            c["start"] += length
    clip.update(track=track, start=at)
    if any(c["start"] != before for c, before in positions):
        raise ValueError("磁性移动会改变编组位置，请先取消编组")


def edit(doc, op, i=0, **args):
    d = copy.deepcopy(doc)
    if op == "studio":
        operations = args.pop("operations")
        if args or not 1 <= len(operations) <= 12:
            raise ValueError("工作区操作无效")
        for index, action, params in operations:
            if action not in ("tracker", "masks", "bind", "layer", "bake"):
                raise ValueError("工作区操作无效")
            d = edit(d, action, index, **params)
        return check(d)
    if op == "finish":
        import finishing
        data=args.pop("value",{})
        aspect=args.pop("aspect",None)
        if args or type(i) is not int or not 0<=i<len(d) or not isinstance(data,dict):
            raise ValueError("无效的调色或画质设置")
        if "group" in d[i]:
            raise ValueError("请先取消编组，再调整画质和调色")
        if aspect is not None:
            if not isinstance(aspect,str) or aspect not in canvas.ASPECTS or not data.get("follow"):
                raise ValueError("请选择智能构图的目标画幅")
            d=Project(d,track_count(d))
            d.aspect=aspect
        d[i]["finish"]=copy.deepcopy(data)
        finishing.validate(d[i])
        if not data:
            d[i].pop("finish")
        return check(d)
    if op == "audio_fx":
        audio_fx.edit(d, args.pop("indices", [i]), args.pop("values", None))
        if args:
            raise ValueError("不支持的音频参数")
        return check(d)
    if op == "track_audio":
        track, mode = args.pop("track", None), args.pop("mode", None)
        if (
            type(track) is not int
            or not 0 <= track < track_count(d)
            or mode not in ("mute", "solo")
            or args
        ):
            raise ValueError("无效的轨道或声音模式")
        d = Project(d, track_count(d))
        values = set(getattr(d, mode))
        values.symmetric_difference_update([track])
        setattr(d, mode, sorted(values))
        if track in values:
            other = d.mute if mode == "solo" else d.solo
            if track in other:
                other.remove(track)
        return check(d)
    if op == "png_sequence":
        paths = args.pop("paths", None)
        hold = args.pop("hold", 1)
        track = args.pop("track", 0)
        start = args.pop("start", 0)
        if (
            args
            or not isinstance(paths, list)
            or not 1 <= len(paths) <= 120
            or type(hold) is not int
            or hold not in (1, 2, 3)
            or type(start) is not int
            or type(track) is not int
        ):
            raise ValueError("请选择 1–120 张 PNG 和每张 1、2 或 3 帧")
        import re

        paths = sorted(
            (Path(x).resolve(strict=True) for x in paths),
            key=lambda p: [
                int(x) if x.isdecimal() else x.casefold()
                for x in re.split(r"(\d+)", p.name)
            ],
        )
        for path in paths:
            with path.open("rb") as stream:
                header = stream.read(24)
            if (
                path.suffix.lower() != ".png"
                or len(header) != 24
                or not header.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
            ):
                raise ValueError("无效 PNG 图片 " + path.name)
        base = probe(paths[0])
        if base["kind"] != "image":
            raise ValueError("序列需要静态 PNG")
        children = [
            dict(base, path=str(path), start=j * hold, length=hold)
            for j, path in enumerate(paths)
        ]
        d.append(
            native.new("compound", track, start, len(paths) * hold, children=children)
        )
        return check(d)
    if op == "layer":
        kind = args.pop("kind", None)
        if kind not in ("shape", "title", "adjustment", "sound", "null"):
            raise ValueError("请选择图形、文字、合成音效或调整图层")
        c = native.new(kind, **args)
        if c["track"] == track_count(d):
            d = Project(d, track_count(d) + 1)
        d.append(c)
        return check(d)
    if op == "nest":
        native.nest(d, args.pop("indices", None))
        if args:
            raise ValueError("预合成参数无效")
        return check(d)
    if op == "point":
        d = Project(d, track_count(d))
        cue_points.edit(d, duration(d), **args)
        return check(d)
    if op == "crossfade":
        fades.crossfade(d, args.pop("indices", None), args.pop("curve", "sine"))
        if args:
            raise ValueError("交叉淡化参数无效")
        return check(d)
    if op == "mark":
        d = Project(d, track_count(d))
        side = args.pop("side", None)
        if side == "clear":
            d.marks = [None, None]
        elif side in ("in", "out"):
            frame = args.pop("frame", None)
            if type(frame) is not int or not 0 <= frame < duration(d):
                raise ValueError("请在工程范围内设置入出点")
            d.marks[0 if side == "in" else 1] = frame
        else:
            raise ValueError("未知入出点操作")
        if args:
            raise ValueError("入出点参数无效")
        return check(d)
    if op == "close_gaps":
        close_gaps(d, args.pop("track", None), args.pop("frame", None))
        if args:
            raise ValueError("空隙参数无效")
        return check(d)
    if op in ("aspect", "captions"):
        d = Project(d, track_count(d))
        if op == "aspect":
            fps = args.pop("fps", d.fps)
            if fps != d.fps and (
                d or canvas.lanes(d) or d.points or d.marks != [None, None]
            ):
                raise ValueError("请在空工程导入前选择帧率，以免更改已有帧的位置")
            d.fps = fps
            d.aspect = args.pop("value", d.aspect)
            d.fill = args.pop("fill", d.fill)
        else:
            args = copy.deepcopy(args)
            canvas.edit_lane(d, args)
        if args:
            raise ValueError("工程设置无效")
        return check(d)
    if op == "transition":
        indices = args.pop("indices", None)
        transitions.edit(
            d,
            indices,
            args.pop("kind", None),
            args.pop("frames", 15),
            args.pop("align", "center"),
            args.pop("inside", True),
            args.pop("ease", "linear"),
            args.pop("replace", isinstance(indices, list) and len(indices) == 2),
            args.pop("aex", None),
        )
        if args:
            raise ValueError("转场参数无效")
        return check(d)
    if op == "sequence":
        sequence(d, args.pop("indices", None), args.pop("shots", None))
        if args:
            raise ValueError("镜头序列参数无效")
        return check(d)
    if op in ("add_track", "remove_track"):
        count = track_count(d)
        at = args.pop("track", count if op == "add_track" else count - 1)
        if type(at) != int or not 0 <= at < count + int(op == "add_track") or args:
            raise ValueError("无效轨道")
        if op == "remove_track" and any(c["track"] == at for c in d):
            raise ValueError("只能删除空轨道")
        delta = 1 if op == "add_track" else -1
        for c in d:
            if c["track"] >= at:
                c["track"] += delta
        d = Project(d, count + delta)
        for mode in ("mute", "solo"):
            setattr(
                d,
                mode,
                [
                    t if t < at else t + delta
                    for t in getattr(d, mode)
                    if delta > 0 or t != at
                ],
            )
        return check(d)
    if op != "add" and (type(i) != int or not 0 <= i < len(d)):
        raise ValueError("请先选择片段")
    if op == "batch":
        indices = args.pop("indices")
        action = args.pop("action")
        if (
            not indices
            or any(type(j) != int or not 0 <= j < len(d) for j in indices)
            or len(set(indices)) != len(indices)
        ):
            raise ValueError("无效选择")
        if expand_selection(d, indices) != set(indices):
            raise ValueError("请完整选择片段组")
        group = [d[j] for j in indices]
        if action == "group":
            if len(group) < 2:
                raise ValueError("请选择至少两个片段")
            if "group" not in group[0] or len({c.get("group") for c in group}) > 1:
                number = next(free_groups(d))
                for c in group:
                    c["group"] = number
        elif action == "ungroup":
            for c in group:
                c.pop("group", None)
        elif action in ("split", "trim"):
            if "group" not in group[0] or any(
                c.get("group") != group[0]["group"] for c in group
            ):
                raise ValueError("请只选择一个完整的片段组")
            if action == "trim":
                left, right = args.pop("left_delta", 0), args.pop("right_delta", 0)
                if type(left) != int or type(right) != int:
                    raise ValueError("裁剪偏移必须是整数帧")
                for c in group:
                    trim_clip(c, c["start"] + left, c["start"] + c["length"] + right)
            else:
                frame = args.pop("frame")
                if type(frame) != int or not all(
                    c["start"] < frame < c["start"] + c["length"] for c in group
                ):
                    raise ValueError("请将播放头移到组内所有片段的共同区间内部")
                number = next(free_groups(d))
                for c in group:
                    d.append(dict(split_clip(c, frame), group=number))
        elif action == "attributes":
            source = args.pop("source")
            if type(source) is int and 0 <= source < len(doc):
                source = doc[source]
            if not isinstance(source, dict):
                raise ValueError("请先复制源片段的属性")
            channels = args.pop("channels")
            effect_ids = args.pop("effect_ids", None)
            effect_mode = args.pop("effect_mode", "replace")
            for j in indices:
                # A deepcopy of the document can still share tables between clips.
                d[j] = copy.deepcopy(doc[j])
                paste_attributes(d[j], source, channels, effect_ids, effect_mode)
        elif action == "move":
            dt = args.pop("frames", 0)
            dy = args.pop("tracks", 0)
            for c in group:
                c["start"] += dt
                c["track"] += dy
        elif action == "ripple":
            ripple_delete(d, indices)
        elif action == "delete":
            transitions.remove_links(d, group)
            for j in sorted(indices, reverse=True):
                d.pop(j)
        elif action == "duplicate":
            shift = max(
                max(x["start"] + x["length"] for x in d if x["track"] == c["track"])
                - c["start"]
                for c in group
            )
            numbers = free_groups(d)
            remap = {
                g: next(numbers)
                for g in sorted({c["group"] for c in group if "group" in c})
            }
            for c in group:
                duplicate = dict(copy.deepcopy(c), start=c["start"] + shift)
                if "group" in c:
                    duplicate["group"] = remap[c["group"]]
                d.append(duplicate)
            renew_ids(d[-len(group) :])
            transitions.copy_links(d[-len(group) :])
        else:
            raise ValueError("不支持此批量操作")
        if args:
            raise ValueError(args)
        return check(d)
    if op not in ("add", "relink") and "group" in d[i]:
        raise ValueError("请先取消编组，或对整组执行批量操作")
    if op in ("bind", "unbind", "bake", "tracker"):
        import motion

        motion.edit(d, i, op, **copy.deepcopy(args))
        return check(d)
    if op == "stems":
        return audio_fx.insert_stems(d, i, **args)
    if op == "masks":
        masks = copy.deepcopy(args.pop("value", []))
        if not isinstance(masks, list) or any(not isinstance(m, dict) for m in masks):
            raise ValueError("蒙版列表无效")
        for m in masks:
            if "layer_index" in m:
                if type(m["layer_index"]) != int or not 0 <= m["layer_index"] < len(d):
                    raise ValueError("遮罩图层不存在")
                peer = d[m.pop("layer_index")]
                m["layer"] = peer.setdefault("uid", uuid4().hex)
        if masks:
            d[i]["masks"] = masks
        else:
            d[i].pop("masks", None)
    elif op == "look":
        value = args.pop("value", None)
        if value is None:
            d[i].pop("look", None)
        else:
            d[i]["look"] = copy.deepcopy(value)
    elif op in ("frei0r", "aex"):
        value = args.pop("value", None)
        if op == "aex" and "track" in args:
            track = args.pop("track")
            c = d[i]
            if (
                args
                or value is None
                or type(track) is not int
                or track != c["track"] + 1
                or c["kind"] not in ("image", "video")
                or "aex" in c
                or transitions.attached(c)
            ):
                raise ValueError("分层需要无转场、无 AEX 的视频或图片")
            child = copy.deepcopy(c)
            child.pop("group", None)
            child.update(start=0, track=0, aex=copy.deepcopy(value))
            if child["audio"]:
                child.update(audio=False, part="video")
                child.pop("fades", None)
                child.pop("audio_fx", None)
                for field in ("keys", "curves", "intervals"):
                    child.get(field, {}).pop("gain", None)
            if track == track_count(d):
                d = Project(d, track + 1)
            d.append(
                native.new("compound", track, c["start"], c["length"], children=[child])
            )
            return check(d)
        if value is None:
            d[i].pop(op, None)
        else:
            d[i][op] = copy.deepcopy(value)
    elif op == "matte":
        values = args.pop("value", None)
        if values is None:
            d[i].pop("matte", None)
        else:
            d[i]["matte"] = copy.deepcopy(values)
    elif op == "anchor":
        pivot = [args.pop("x", None), args.pop("y", None)]
        if pivot == [0, 0] and all(type(v) is int for v in pivot):
            d[i].pop("pivot", None)
        else:
            d[i]["pivot"] = pivot
    elif op == "expand":
        native.expand(d, i)
    elif op == "layer_style":
        native.style(d[i], args)
        return check(d)
    elif op == "replace_children":
        c = d[i]
        children = args.pop("children", None)
        if c["kind"] != "compound" or not isinstance(children, list) or not children:
            raise ValueError("子序列不能为空")
        total = duration(children)
        if not c["src"] and c["length"] == c["total"]:
            c["length"] = total
        c.update(
            children=copy.deepcopy(list(children)),
            total=total,
            audio=any(x["audio"] for x in children),
        )
        c["path"] = native.label(c)
    elif op == "fade":
        fades.edit(
            d[i],
            args.pop("incoming", None),
            args.pop("outgoing", None),
            args.pop("curve", "linear"),
            args.pop("tail_curve", None),
        )
    elif op == "framing":
        values = args.pop("value", None)
        canvas.validate_framing(d[i], values)
        if tuple(values) == canvas.FULL_FRAME:
            d[i].pop("framing", None)
        else:
            d[i]["framing"] = values.copy()
    elif op == "key_bundle":
        edit_bundle(d[i], args)
    elif op in (
        "key_group",
        "key",
        "unkey",
        "clear_keys",
        "move_key",
        "curve",
        "interval",
    ):
        edit_keys(d[i], op, args)
    elif op == "effect_param" and "instance" not in args:
        effects.set_parameter(d[i], args.pop("key", None), args.pop("value", None))
    elif op in (
        "effect_add",
        "effect_span",
        "effect_move",
        "effect_enable",
        "effect_param",
        "effect_remove",
        "effect_reset",
    ):
        effects.edit_instance(d[i], op, args)
    elif op == "color_wheel":
        clip = d[i]
        frame = args.pop("frame")
        if clip["kind"] in ("audio", "sound"):
            raise ValueError("音频片段不支持调色")
        for channel in ("hue", "saturation"):
            value = args.pop(channel)
            if (
                type(value) is not int
                or not LIMIT[channel][0] <= value <= LIMIT[channel][1]
            ):
                raise ValueError("色轮参数超出范围")
            if value == value_at(clip, frame, channel):
                continue
            if anchors(clip, channel):
                edit_keys(clip, "key", dict(channel=channel, frame=frame, value=value))
            else:
                clip[channel] = value
    elif op == "reset_color":
        if d[i]["kind"] in ("audio", "sound"):
            raise ValueError("音频片段不支持调色")
        clear_color(d[i])
    elif op == "clear_motion":
        if "fx" in args:
            clear_color(d[i])
            d[i].pop("framing", None)
        if "scale" in args or "angle" in args:
            d[i].pop("pivot", None)
        d[i].pop("motion", None)
        d[i].get("intervals", {}).pop("motion", None)
        for key in ("scale", "angle", "opacity"):
            if key in args:
                d[i].get("keys", {}).pop(key, None)
                d[i].get("intervals", {}).pop(key, None)
    elif op == "relink":
        if d[i]["kind"] in native.KINDS:
            raise ValueError("请进入子序列重新链接源素材")
        old = d[i]["path"]
        media = probe(args.pop("path"), canvas.rate(d))
        relink_all(d, old, media)
    elif op == "detach":
        c = d[i]
        if c["kind"] != "video" or not c["audio"]:
            raise ValueError("请选择带声音的视频")
        track = args.pop("track")
        if track == track_count(d):
            d = Project(d, track + 1)
        sound = dict(
            copy.deepcopy(c), track=track, kind="audio", part="audio", fx=[], motion=[]
        )
        sound.pop("fx_params", None)
        sound.pop("framing", None)
        sound.pop("finish",None)
        sound = transitions.plain(sound)
        clear_color(sound)
        sound["keys"] = {k: v for k, v in sound.get("keys", {}).items() if k == "gain"}
        sound["intervals"] = {"gain": c.get("intervals", {}).pop("gain", {})}
        for k in ("masks", "uid", "trackers", "parent"):
            sound.pop(k, None)
        sound.pop("matte", None)
        sound.pop("frei0r", None)
        sound.pop("aex", None)
        sound.pop("look", None)
        sound.pop("pivot", None)
        c.update(audio=False, part="video")
        c.pop("fades", None)
        c.pop("audio_fx", None)
        c.get("keys", {}).pop("gain", None)
        d.append(sound)
    elif op == "join":
        j = args.pop("other")
        if type(j) != int or not 0 <= j < len(d):
            raise ValueError("请选择对应的声音片段")
        c, sound = d[i], d[j]
        if "group" in sound:
            raise ValueError("请先取消编组")
        if (
            c.get("part") != "video"
            or sound.get("part") != "audio"
            or any(c[k] != sound[k] for k in ("path", "length", "start", "src"))
            or source_tick(c) != source_tick(sound)
            or c.get("speed", 100) != sound.get("speed", 100)
            or any(
                c.get(k) != sound.get(k) for k in ("reverse", "ramp", "ramp_at", "hold")
            )
            or offset(c) != offset(sound)
        ):
            raise ValueError("请选择同源、对齐、同速度的分离画面和声音")
        c.pop("part")
        c.update(audio=True, gain=sound["gain"])
        if "audio_fx" in sound:
            c["audio_fx"] = sound["audio_fx"]
        if "fades" in sound:
            c["fades"] = sound["fades"]
        c.setdefault("intervals", {})["gain"] = sound.get("intervals", {}).get(
            "gain", {}
        )
        if anchors(sound, "gain"):
            c.setdefault("keys", {})["gain"] = anchors(sound, "gain")
        c.setdefault("curves", {})["gain"] = sound.get("curves", {}).get(
            "gain", "linear"
        )
        d.pop(j)
    elif op in ("reverse", "ramp"):
        retime.change(d[i], op, args, offset)
    elif op == "freeze":
        retime.freeze(
            d,
            i,
            args.pop("frame", None),
            args.pop("length", canvas.rate(d)),
            split_clip,
            value_at,
            CHANNELS,
        )
    elif op == "speed":
        c = d[i]
        rate = args.pop("value")
        if c["kind"] == "image" or type(rate) != int or not 25 <= rate <= 400:
            raise ValueError("音视频速度范围为 25% 至 400%")
        if retime.special(c):
            if "ramp" in c and rate == 100 and not args:
                retime.restore(c)
                return check(d)
            raise ValueError("请先退出特殊时间模式")
        span = min(
            c["length"] * c.get("speed", 100) - c.get("tail", 0),
            c["total"] * 100 - source_tick(c),
        )
        c["tail"] = (-span) % rate
        c.update(length=(span + rate - 1) // rate, speed=rate, key_offset=offset(c))
    elif op == "ripple":
        ripple_delete(d, [i])
    elif op in ("ripple_trim", "roll"):
        trim_cut(d, i, args.pop("side", None), args.pop("delta", None), op == "roll")
    elif op == "magnetic_move":
        magnetic_move(d, i, args.pop("track", None), args.pop("frame", None))
    elif op == "duplicate":
        c = transitions.plain(copy.deepcopy(d[i]))
        renew_ids([c])
        c["start"] = max(
            x["start"] + x["length"] for x in d if x["track"] == c["track"]
        )
        d.append(c)
        i = len(d) - 1
    elif op == "trim":
        c = d[i]
        left = args.pop("left", c["start"])
        right = args.pop("right", c["start"] + c["length"])
        trim_clip(c, left, right)
    elif op == "add":
        c = probe(args.pop("path"), canvas.rate(d))
        d.append(c)
        i = -1
    elif op == "delete":
        transitions.remove_links(d, [d.pop(i)])
    elif op == "split":
        d.insert(i + 1, split_clip(d[i], args.pop("frame")))
    elif op != "set":
        raise ValueError(op)
    if args and op not in ("set", "add", "clear_motion"):
        raise ValueError(args)
    if args.keys() - LIMIT.keys() - {"fx"}:
        raise ValueError(args)
    if args:
        if "fx" in args:
            if not isinstance(args["fx"], list) or any(
                not isinstance(k, str) for k in args["fx"]
            ):
                raise ValueError("请使用效果实例操作")
            if args["fx"] and (
                effects.is_stack(d[i]) or d[i]["kind"] in ("audio", "sound")
            ):
                raise ValueError("不能用名称列表覆盖效果实例或编辑音频")
            if not args["fx"]:
                for row in effects.instances(d[i]):
                    effects.drop_animation(d[i], row)
            args["fx"] = list(args["fx"])
        if "length" in args and args["length"] != d[i]["length"]:
            d[i].pop("tail", None)
            d[i].pop("exit_tail", None)
        d[i].update(args)
        if "fx" in args and isinstance(args["fx"], list):
            effects.retain_enabled(d[i])
    return check(d)


def duration(d):
    return max((c["start"] + c["length"] for c in d), default=0)


def spliceable(c):
    return (
        not transitions.attached(c)
        and not studio_clip(c)
        and "finish" not in c
        and "audio_fx" not in c
        and "fades" not in c
        and not retime.special(c)
        and "matte" not in c
        and "frei0r" not in c
        and "aex" not in c
        and "look" not in c
        and "pivot" not in c
        and c.get("cut_30")
        and c.get("proxy_ok")
        and c["kind"] == "video"
        and c.get("speed", 100) == 100
        and not c.get("phase")
        and not c.get("keys")
        and not c.get("motion")
    )


def preview_layers(d, start, count):
    """Plan one bounded decode for nearby cuts on a single CFR input.

    The edit document and export graph keep the original clips. Only static
    video shots differing in source range and overlay position may share a run.
    """
    runs = []
    for c in sorted(d, key=lambda item: (item["track"], item["start"])):
        left = max(start, c["start"])
        right = min(start + count, c["start"] + c["length"])
        if left >= right:
            continue
        if not spliceable(c):
            runs.append((None, [c]))
            continue
        shot = advance(dict(c), left - c["start"])
        shot["length"] = right - left
        # Leave animated, gapped, differently filtered and distant shots alone.
        signature = {
            k: v
            for k, v in effects.render_view(shot).items()
            if k
            not in ("start", "length", "src", "x", "y", "key_offset", "tail", "group")
        }
        if runs and signature == runs[-1][0]:
            shots = runs[-1][1]
            prev = shots[-1]
            origin = shots[0]
            if (
                len(shots) < 5
                and left == prev["start"] + prev["length"]
                and abs(shot["src"] - origin["src"] - (left - origin["start"])) <= 30
            ):
                shots.append(shot)
                continue
        runs.append((signature, [shot]))
    for _, shots in runs:
        if len(shots) == 1:
            yield shots[0], []
            continue
        begin = min(c["src"] for c in shots)
        pieces = [(c["src"] - begin, c["length"]) for c in shots]
        layer = dict(
            shots[0],
            src=begin,
            length=sum(n for _, n in pieces),
            key_offset=0,
            curves={"motion": "hold"},
            intervals={},
        )
        layer["motion"] = [[c["start"] - layer["start"], c["x"], c["y"]] for c in shots]
        yield layer, pieces


def preview_plan(d, start, count):
    """Map short, synchronised camera shots to bounded shared source ranges."""
    layers = list(preview_layers(d, start, count))
    cameras = {}
    for i, (c, pieces) in enumerate(layers):
        if not pieces and spliceable(c):
            cameras.setdefault((c["path"], c["src"] - c["start"]), []).append(i)
    windows = {}
    for ids in cameras.values():
        runs = []
        for i in sorted(ids, key=lambda j: layers[j][0]["src"]):
            c = layers[i][0]
            a, b = c["src"], c["src"] + c["length"]
            if not runs or a > runs[-1][1] + 60 or len(runs[-1][2]) >= 6:
                runs.append([a, b, [i]])
            else:
                runs[-1][1] = max(runs[-1][1], b)
                runs[-1][2].append(i)
        for lo, hi, ids_ in runs:
            if len({layers[i][0]["track"] for i in ids_}) > 1:
                for i in ids_:
                    windows[i] = (lo, hi - lo)
    return [(c, pieces, windows.get(i)) for i, (c, pieces) in enumerate(layers)]


def input_starts(plan):
    # Shared reads count once at the first shot, even on a different track.
    seen = set()
    for c, _, window in plan:
        if window:
            key = (c["path"], window)
            if key in seen:
                continue
            seen.add(key)
            yield c["start"] - c["src"] + window[0]
        else:
            yield c["start"]


def splice_filters(pieces, j, audio=False):
    """Split small frames (or PCM), trim precise ranges, and reset timestamps."""
    prefix, unit, multiplier = ("a", "sample", 1600) if audio else ("", "frame", 1)
    name = f"splice{prefix}{j}_"
    src = [f"[{name}in{i}]" for i in range(len(pieces))]
    dst = [f"[{name}out{i}]" for i in range(len(pieces))]
    chains = [f"{prefix}split={len(pieces)}" + "".join(src)]
    for (offset_, length), inp, out in zip(pieces, src, dst):
        lo, hi = offset_ * multiplier, (offset_ + length) * multiplier
        pad = f"apad=whole_len={length * multiplier}," if audio else ""
        chains.append(
            f"{inp}{prefix}trim=start_{unit}={lo}:end_{unit}={hi},"
            f"{pad}{prefix}setpts=PTS-STARTPTS{out}"
        )
    tail = "v=0:a=1,asetpts=N/SR/TB" if audio else "v=1:a=0,settb=1/30,setpts=N"
    chains.append("".join(dst) + f"concat=n={len(pieces)}:{tail}")
    return ";".join(chains)


_TAP = object()


def _compose(
    d,
    start,
    n,
    w,
    h,
    fps,
    a,
    g,
    inputs,
    j,
    preview,
    segment_frames,
    audition,
    want_audio,
    prefix="",
):
    """Append one sequence to a shared filter graph, returning its picture and audio buses."""
    samples = 48000 // fps
    overlay = "format=rgb:" if prefix else ""
    audio = []
    layers = (
        preview_plan(d, start, n)
        if preview and segment_frames and fps == 30
        else [(c, [], None) for c in sorted(d, key=lambda c: c["track"])]
    )
    across_cuts = segment_frames and any(
        start < at < start + n for at in input_starts(layers)
    )
    if not audition and any(transitions.OUT in c for c in d):
        # Paired overlays must stay below higher tracks. The two sides of
        # each cut are adjacent in this stable ordering, not timeline order.
        render = sorted(
            transitions.render_layers(d, layers, start, n, advance),
            key=lambda item: item[0]["track"],
        )
    else:
        render = ((c, pieces, window, None) for c, pieces, window in layers)
    sources = {
        m["layer"] for c in d for m in c.get("masks", []) if m["type"] == "track"
    }
    render = (
        (dict(c, _original=c) if "masks" in c or "parent" in c else c, p, q, r)
        for c, p, q, r in render
    )
    if any(retime.special(c) for c in d):
        render = retime.layers(render, start, n, offset)
    layer = 0
    for c, pieces, window, transition in render:
        if c["kind"] == "null":
            continue
        hidden_matte = c.get("uid") in sources and c.get("_tap") is not _TAP
        t = max(0, c["start"] - start)
        skip = max(0, start - c["start"])
        size = min(n - t, c["length"] - skip)
        if size <= 0:
            continue
        sound = (
            want_audio
            and c["audio"]
            and native.audible(d, c["track"])
            and (c["gain"] or anchors(c, "gain"))
        )
        if (audition or hidden_matte) and not sound:
            continue
        source, phase = divmod(source_tick(c, skip), 100)
        rate = c.get("_rate")
        speed = c.get("speed", 100)
        first = offset(c) + skip
        retimed = speed != 100 or phase
        # Reusing the same input stream label lets FFmpeg fan out decoded frames.
        read_size = (
            transition[1]
            if transition
            else max((lo + length for lo, length in pieces), default=size)
        )
        if c.get("hold"):
            read_size = 1
        elif rate:
            read_size = rate[0]
        origin, span = window or (source, read_size)
        lead = source - origin
        # Accurate input seek discards the frame just before a mixed-rate cut.
        # Convert from an earlier whole-second boundary, then trim on the project clock.
        preroll = 0
        if (
            c["kind"] == "video"
            and c.get("cadence") != fps
            and not (fps == 30 and c.get("cut_30"))
        ):
            preroll = origin - max(0, (origin - max(2, fps // 6)) // fps) * fps
        flow_input=bool(c.get("finish",{}).get("flow")) and not audition
        if flow_input:
            preroll=max(preroll,min(origin, max(6,fps//2)))
        key = (c["path"], origin, phase, span, speed, c["kind"] == "image", preroll,flow_input)
        if c["kind"] == "compound":
            child = Project(c["children"], MAX_TRACKS)
            child.fps = fps
            child.aspect, child.fill = canvas.aspect(d), getattr(d, "fill", False)
            sub = f"seq{j}_"
            if not audition:
                g.append(
                    f"color=black@0:s={w}x{h}:r={fps},format=rgba,trim=end_frame={size}[{sub}b0]"
                )
            last, mix, j = _compose(
                child,
                source,
                size,
                w,
                h,
                fps,
                a,
                g,
                inputs,
                j + 1,
                preview,
                segment_frames,
                audition,
                sound,
                sub,
            )
            video_input = f"[{sub}b{last}]"
            if sound and mix:
                sound_input = f"[{sub}mix]"
                g.append(
                    "".join(mix)
                    + f"amix=inputs={len(mix)}:normalize=0,apad=whole_len={size * samples}{sound_input}"
                )
            else:
                sound = False
        elif c["kind"] == "adjustment":
            if not (
                effects.active(c)
                or "frei0r" in c
                or "look" in c
                or "finish" in c
                or c.get("_tap") is _TAP
                or "matte" in c
                or "masks" in c
                or color_active(c)
                or c.get("keys")
                or c.get("motion")
                or c["scale"] != 100
                or c["angle"]
                or c["x"]
                or c["y"]
            ):
                continue
            # Use a local clock for effect envelopes. Retain the unfiltered
            # branch for opacity blending and frames outside this layer.
            g.append(f"[{prefix}b{layer}]split[{prefix}b{layer + 1}][under{j}]")
            layer += 1
            video_input = f"[adjust{j}]"
            g.append(
                f"[under{j}]trim=start_frame={t}:end_frame={t + size},setpts=PTS-STARTPTS{video_input}"
            )
        elif c["kind"] == "sound":
            if not sound:
                continue
            sound_input = f"[synth{j}]"
            g.append(creative.oscillator(c, source, size, samples) + sound_input)
        elif c["kind"] in ("shape", "title"):
            video_input = f"[graphic{j}]"
            g.append(native.graphic(c, w, h, size, fps, source) + video_input)
        else:
            if key not in inputs:
                inputs[key] = len(inputs)
                if c["kind"] == "image":
                    a += ["-loop", "1", "-framerate", str(fps)]
                else:
                    a += ["-ss", str((origin - preroll) / fps)]
                if rate:
                    a += ["-threads", "1"]
                elif preview:
                    a += [
                        "-threads",
                        "2" if segment_frames and not across_cuts else "4",
                    ]
                a += [
                    "-t",
                    str(
                        (
                            preroll
                            + span * speed / 100
                            + (fps if flow_input else 4 if retimed or fps != 30 else 1)
                        )
                        / fps
                    ),
                    "-i",
                    c["path"],
                ]
            stream = inputs[key]
            video_input, sound_input = f"[{stream}:v]", f"[{stream}:a]"
        if not audition and not hidden_matte and c["kind"] not in ("audio", "sound"):
            original = c.get("_original", c)
            if "parent" in c:
                c = dict(
                    c,
                    scale=100,
                    angle=0,
                    x=0,
                    y=0,
                    motion=[],
                    keys={
                        k: v
                        for k, v in c.get("keys", {}).items()
                        if k not in ("angle", "scale")
                    },
                )
                c.pop("pivot", None)
            sw = max(2, round(w * c["scale"] / 200) * 2)
            sh = max(2, round(h * c["scale"] / 200) * 2)
            fast = (
                not transition
                and preview
                and c.get("proxy_ok")
                and "finish" not in c
                and not studio_clip(c)
                and not c.get("keys")
                and "matte" not in c
                and "frei0r" not in c
                and "aex" not in c
            )
            flags = ":flags=fast_bilinear" if fast else ""
            filters = [f"fps={fps}"]
            if preroll:
                filters.extend([f"trim=start_frame={preroll}", "setpts=PTS-STARTPTS"])
            finish=c.get("finish",{})
            flow=False
            if flow_input or finish.get("track"):
                import video_analysis
                filters,flow=video_analysis.source_filters(c,origin,fps,preroll,w,h,phase)
            filters.extend(canvas.framing_filters(c))
            if getattr(d, "fill", False) or finish.get("follow"):
                # Crop the source to the canvas ratio before any animated transform.
                filters.append(f"crop=w='min(iw,ih*{w}/{h})':h='min(ih,iw*{h}/{w})'")
            if rate:
                src_len, dest_len, local = rate
                filters.extend(
                    [
                        f"trim=end_frame={src_len}",
                        f"settb=1/{fps * 10000}",
                        f"setpts=N*10000*{dest_len}/{src_len}",
                        f"fps={fps}:start_time=0:round=up",
                        "tpad=stop_mode=clone:stop=8",
                        f"trim=start_frame={local}:end_frame={local + size}",
                        "setpts=PTS-STARTPTS",
                    ]
                )
            if retimed and not flow:
                filters.extend(
                    [
                        f"settb=1/{fps * 10000}",
                        f"setpts=(N*100-{phase})*10000/{speed}",
                        f"fps={fps}:start_time=0:round=up",
                        "tpad=stop_mode=clone:stop=8",
                    ]
                )
            if not rate:
                filters.append(f"trim=end_frame={lead + read_size}")
            if c.get("reverse"):
                filters.extend(["reverse", "setpts=PTS-STARTPTS"])
            elif c.get("hold"):
                filters.extend(
                    [f"tpad=stop_mode=clone:stop={size}", f"trim=end_frame={size}"]
                )
            if transition:
                side, _, pad, progress, frames, kind, ease = transition
                filters.extend(
                    [
                        f"tpad=start={pad}:start_mode=clone:stop={size}:stop_mode=clone",
                        f"trim=end_frame={size}",
                        "setpts=N",
                    ]
                )
            if lead:
                # Keep sparse early timestamps for overlay framesync. The
                # overlay is disabled until t, so these frames never appear.
                filters.append(f"select='gte(n,{lead})+not(mod(n,15))'")
            if anchors(c, "scale"):
                scale = expression(c, "scale", first, size, "n")
                sw = f"'max(2,2*round({w}*{scale}/200))'"
                sh = f"'max(2,2*round({h}*{scale}/200))'"
                flags += ":eval=frame"
            filters.extend(
                [
                    f"scale={sw}:{sh}:force_original_aspect_ratio=decrease{flags}",
                    "setsar=1",
                ]
            )
            if anchors(c, "scale"):
                peak = max(pt[1] for pt in anchors(c, "scale"))
                pw, ph = (w * peak + 199) // 200 * 2, (h * peak + 199) // 200 * 2
                filters.extend(
                    [
                        "format=rgba",
                        f"pad={pw}:{ph}:(ow-iw)/2:(oh-ih)/2:color=black@0:eval=frame",
                    ]
                )
            if pieces:
                filters.append(splice_filters(pieces, j))
            filters.extend(
                effects.filters(
                    c,
                    layer=j,
                    first=first,
                    fps=fps,
                    steps=lambda channel: effect_steps(c, channel, first, size),
                )
            )
            filters.extend(frei0r_host.filters(c))
            if c.get("_input_tap") is _TAP:
                filters.append(
                    f"format=rgba,split[local_before_mask][resume{j}];[resume{j}]null"
                )
            if "aex" in c:
                filters.extend(
                    ["format=rgba", aex_host.render(c["aex"], fps, first, c["total"])]
                )
            filters.extend(creative.filters(c))
            adjustments = []
            for field in ("brightness", "contrast", "saturation"):
                default = COLOR_DEFAULTS[field]
                if anchors(c, field) or c.get(field, default) != default:
                    value = expression(c, field, first, size, "n")
                    adjustments.append(f"{field}='({value})/100'")
            if adjustments:
                filters.append("eq=" + ":".join(adjustments) + ":eval=frame")
            if c.get("hue") or anchors(c, "hue"):
                value = expression(c, "hue", first, size, "n")
                filters.append(f"hue=h='{value}'")
            if finish:
                import finishing,frame_pipe
                controls={k:v for k,v in finish.items() if k not in (*finishing.TEMPORAL,*finishing.ANALYSIS,"flow")}
                if controls:
                    filters.append(frame_pipe.node(stage="finish",fps=fps,first=first,values=controls))
            filters.append("format=yuva420p" if fast else "format=rgba")
            if c.get("_tap") is _TAP:
                filters.append(f"split[local_before_mask][resume{j}];[resume{j}]null")
            filters.extend(matte.filters(c, j))
            if c.get("masks") or "parent" in c:
                import motion, frame_pipe, masking

                if c.get("masks"):
                    tracks = []
                    for mask in c["masks"]:
                        if mask["type"] != "track":
                            continue
                        peer = next(x for x in d if x.get("uid") == mask["layer"])
                        sub = f"mask{j}_"
                        child = Project([peer], MAX_TRACKS, settings=d)
                        g.append(
                            f"color=black@0:s={w}x{h}:r={fps},format=rgba,trim=end_frame={size}[{sub}b0]"
                        )
                        last, _, j = _compose(
                            child,
                            start + t,
                            size,
                            w,
                            h,
                            fps,
                            a,
                            g,
                            inputs,
                            j + 1,
                            preview,
                            None,
                            False,
                            False,
                            sub,
                        )
                        tracks.append(f"[{sub}b{last}]")
                    if tracks:
                        filters.append(
                            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black@0,setsar=1,setpts=PTS-STARTPTS[fg{j}];[fg{j}]"
                            + "".join(tracks)
                            + f"hstack=inputs={len(tracks) + 1}:shortest=1"
                        )
                    filters.append(
                        frame_pipe.node(
                            stage="mask",
                            fps=fps,
                            first=first,
                            layer=motion.context([original])[0],
                            masks=masking.window(original, first, size),
                            tracks=len(tracks),
                        )
                    )
                    if tracks:
                        filters.append(f"crop={w}:{h}:0:0")
                if "parent" in c:
                    filters.append(f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black@0")
                    filters.append(
                        frame_pipe.node(
                            stage="transform",
                            fps=fps,
                            first=start + t,
                            layers=motion.context(d),
                            layer=motion.context([original])[0],
                        )
                    )
            if c["angle"] or anchors(c, "angle"):
                angle = expression(c, "angle", first, size, "n")
                dims = (
                    "ow='hypot(iw,ih)':oh=ow"
                    if anchors(c, "angle")
                    else f"ow=rotw({angle}*PI/180):oh=roth({angle}*PI/180)"
                )
                filters.append(f"rotate='{angle}*PI/180':{dims}:c=black@0")
            if anchors(c, "opacity"):
                alpha = expression(c, "opacity", first, size, "N")
                # geq evaluates each pixel, but the envelope only changes
                # once a frame. Cache it in each slice's expression state.
                alpha = f"if(eq(ld(8),N+1),ld(9),st(8,N+1);st(9,{alpha}))"
                filters.append(
                    f"split[base{j}][mask{j}];[mask{j}]alphaextract,geq=lum='lum(X,Y)*{alpha}/100'[alpha{j}];[base{j}][alpha{j}]alphamerge"
                )
            elif c["opacity"] != 100:
                opacity = c["opacity"] / 100
                filters.append(
                    f"lut=a='val*{opacity}'"
                    if fast
                    else f"colorchannelmixer=aa={opacity}"
                )
            if transition:
                # Each input has its own clip-local animation and transform.
                # Blend premultiplied full-frame layers, not the lower tracks.
                x, y = overlay_position(c, first, size, h)
                filters.append("setpts=PTS-STARTPTS")
                g.append(video_input + ",".join(filters) + f"[txsrc{j}]")
                g.append(
                    f"color=black@0:s={w}x{h}:r={fps},format=rgba,trim=end_frame={size}[txbg{j}]"
                )
                g.append(
                    f"[txbg{j}][txsrc{j}]overlay=x='(W-w)/2+({x})':y='(H-h)/2+({y})':format=rgb,format=gbrap,premultiply=inplace=1[tx{j}]"
                )
                if not side:
                    j += 1
                    continue
                mix = transitions.composite(kind, progress, frames, ease, j, fps, w, h)
                g.append(
                    f"{mix},unpremultiply=inplace=1,format=rgba,settb=1/{fps},setpts=N+{t}[v{j}]"
                )
                g.append(
                    f"[{prefix}b{layer}][v{j}]overlay={overlay}eof_action=pass:repeatlast=0:enable='between(n,{t},{t + size - 1})'[{prefix}b{layer + 1}]"
                )
                layer += 1
                j += 1
                continue
            filters.append(f"setpts=PTS-STARTPTS+{t - lead}")
            g.append(video_input + ",".join(filters) + f"[v{j}]")
            # FFmpeg overlay coordinates use one-based n. The enable expression uses zero-based n.
            x, y = overlay_position(c, first - t, t + size, h)
            g.append(
                f"[{prefix}b{layer}][v{j}]overlay='(W-w)/2+({x})':'(H-h)/2+({y})':{overlay}eof_action=pass:repeatlast=0:enable='between(n,{t},{t + size - 1})'[{prefix}b{layer + 1}]"
            )
            layer += 1
        if sound:
            chain = ["aresample=48000"]
            if preroll:
                chain.extend(
                    [f"atrim=start_sample={preroll * samples}", "asetpts=PTS-STARTPTS"]
                )
            if rate:
                src_len, dest_len, local = rate
                chain.extend(
                    [f"atrim=end_sample={src_len * samples}", "asetpts=PTS-STARTPTS"]
                )
                ratio = src_len / dest_len
                # Resampling yields predictable timing on very short sections; pitch follows speed.
                chain.extend(
                    [
                        f"asetrate={round(48000 * ratio)}",
                        "aresample=48000",
                        f"apad=whole_len={dest_len * samples}",
                        f"atrim=start_sample={local * samples}",
                        "asetpts=PTS-STARTPTS",
                    ]
                )

            if pieces:
                chain.append(splice_filters(pieces, j, audio=True))
            if retimed:
                chain.extend(
                    [
                        f"atrim=start_sample={round(phase * samples / 100)}",
                        "asetpts=PTS-STARTPTS",
                    ]
                )
                ratio = speed / 100
                if ratio < 0.5 or ratio > 2:
                    factor = 0.5 if ratio < 0.5 else 2
                    chain.append(f"atempo={factor}")
                    ratio /= factor
                chain.append(f"atempo={ratio}")
            chain.extend(
                [f"atrim=end_sample={(size + lead) * samples}", "asetpts=PTS-STARTPTS"]
            )
            if c.get("reverse"):
                chain.extend(
                    [
                        f"apad=whole_len={size * samples}",
                        "areverse",
                        "asetpts=PTS-STARTPTS",
                    ]
                )
            chain.extend(audio_fx.filters(c, (size + lead) * samples))
            if lead:
                # Feed silence from the start of a shared camera read so amix
                # need not buffer every stream up to the last delayed shot.
                chain.extend(
                    [f"asetnsamples=n={samples}:p=0", f"volume=0:enable='lt(n,{lead})'"]
                )
            if anchors(c, "gain"):
                gain = expression(c, "gain", first, size, "n")
                chain.extend(
                    [f"asetnsamples=n={samples}:p=0", f"volume='{gain}/100':eval=frame"]
                )
            else:
                chain.append(f"volume={c['gain'] / 100}")
            chain.extend(fades.filters(c, skip, size, samples))
            chain.append(f"adelay={(t - lead) * samples}S:all=1")
            g.append(sound_input + ",".join(chain) + f"[a{j}]")
            audio.append(f"[a{j}]")
        j += 1
    return layer, audio, j


def command(
    d,
    out,
    h=1080,
    start=0,
    count=None,
    fps=None,
    preview=False,
    segment_frames=None,
    *,
    audition=False,
    loop_frames=False,
    wave_output=False,
    resolution=None,
    matte_source=None,
    aex_source=None,
    analysis=False,
):
    check(d)
    fps = canvas.rate(d) if fps is None else fps
    if type(fps) is not int or fps not in canvas.RATES:
        raise ValueError("不支持的输出帧率")
    if resolution is not None:
        if audition or preview or loop_frames or wave_output or segment_frames:
            raise ValueError("自定义尺寸仅用于视频或 PNG 导出")
        target_w, target_h = canvas.output_dimensions(resolution)
        # Composite inside the largest even project-aspect rectangle that fits the target.
        x, y = canvas.ASPECTS[canvas.aspect(d)]
        h = 2 * int(min(target_w / x, target_h / y) * min(x, y) / 2)
    w, h = canvas.dimensions(d, h)
    n = count or duration(d) - start
    if n <= 0:
        raise ValueError("时间轴为空")
    if aex_source is not None:
        if matte_source is not None:
            raise ValueError("一次只能读取一个滤镜输入")
        matte_source = aex_source
    if matte_source is not None:
        if (
            out != "-"
            or (
                n != 1
                and not (
                    analysis and 1 <= n <= 60 and not retime.special(d[matte_source])
                )
            )
            or preview
            or audition
            or segment_frames
            or loop_frames
            or resolution
            or wave_output
        ):
            raise ValueError("路径底图仅用于单帧预览")
        c = d[matte_source]
        if (
            c["kind"] in ("audio", "sound")
            or not c["start"] <= start < c["start"] + c["length"]
        ):
            raise ValueError("请选择有效画面")
        # Tap the actual filter input, before rotation, opacity and overlay.
        d = Project(list(d), track_count(d), settings=d)
        tap = "_tap" if aex_source is None else "_input_tap"
        d[matte_source] = dict(c, **{tap: _TAP})
        if transitions.attached(c):
            d[matte_source] = dict(transitions.plain(c), **{tap: _TAP})
        if aex_source is not None:
            d[matte_source].pop("aex", None)
        if (
            transitions.attached(c)
            or aex_source is not None
            or analysis
            and c["kind"] != "adjustment"
        ):
            d[matte_source].pop("parent", None)
            d[matte_source].pop("masks", None)
            d = Project([d[matte_source]], track_count(d), settings=d)
    if loop_frames and (
        out != "-"
        or audition
        or preview
        or segment_frames
        or min(w, h) != 270
        or not 1 <= n <= 120
    ):
        raise ValueError("转场预演仅支持 1–120 帧的 270p 画面")
    a = ["ffmpeg", "-nostdin", "-v", "error", "-n", "-filter_complex_threads", "4"]
    g = [f"color=black:s={w}x{h}:r={fps}:d={n / fps + 0.01}[b0]"]
    if wave_output:
        if (
            preview
            or audition
            or loop_frames
            or segment_frames
            or Path(out).suffix.lower() != ".wav"
        ):
            raise ValueError("音频导出需要 WAV 新文件")
        audition = True
    if audition:
        if not wave_output and (
            out != "-" or preview or segment_frames or not 1 <= n <= max(600, fps * 10)
        ):
            raise ValueError(f"试听范围需要 1–{max(600, fps * 10)} 帧")
        g.clear()
    layer, audio, _ = _compose(
        d,
        start,
        n,
        w,
        h,
        fps,
        a,
        g,
        {},
        0,
        preview,
        segment_frames,
        audition,
        not loop_frames and not analysis and (audition or out != "-" or n > 1),
    )
    if audio:
        g.append(
            "".join(audio)
            + f"amix=inputs={len(audio)}:normalize=0,alimiter=latency=1,apad[a]"
        )
    elif audition:
        raise ValueError("此范围没有可试听的声音")
    elif preview:
        g.append("anullsrc=r=48000:cl=stereo[a]")
    if audition:
        return a + [
            "-filter_complex",
            ";".join(g),
            "-map",
            "[a]",
            "-ac",
            "2",
            "-ar",
            "48000",
            "-t",
            str(n / fps),
            "-f",
            "wav" if wave_output else "s16le",
            str(out),
        ]
    if segment_frames:
        g.append(f"[a]asetnsamples=n={48000 // fps}[pcm]")
    if matte_source is not None:
        g.append(f"[b{layer}]nullsink")
        return a + [
            "-filter_complex",
            ";".join(g),
            "-map",
            "[local_before_mask]",
            "-frames:v",
            str(n),
            "-f",
            "image2pipe",
            "-c:v",
            "png",
            "-",
        ]
    subtitles = canvas.filters(d, start, n, w, h)
    if subtitles:
        g.append(f"[b{layer}]" + ",".join(subtitles) + f"[b{layer + 1}]")
        layer += 1
    if resolution is not None and (w, h) != (target_w, target_h):
        g.append(
            f"[b{layer}]pad={target_w}:{target_h}:(ow-iw)/2:(oh-ih)/2:black[b{layer + 1}]"
        )
        layer += 1
    a += ["-filter_complex", ";".join(g), "-map", f"[b{layer}]"]
    if loop_frames:
        return a + ["-frames:v", str(n), "-pix_fmt", "rgb24", "-f", "rawvideo", "-"]
    if preview:
        mux = ["-f", "matroska"]
        if segment_frames:
            mux = [
                "-f",
                "segment",
                "-segment_format",
                "matroska",
                "-segment_time",
                str(segment_frames / fps),
                "-reset_timestamps",
                "1",
            ]
        return a + [
            "-map",
            "[pcm]" if segment_frames else "[a]",
            "-ac",
            "2",
            "-ar",
            "48000",
            "-c:a",
            "pcm_s16le",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            *(["-threads:v", "2", "-tune", "zerolatency"] if segment_frames else []),
            "-crf",
            "15",
            "-g",
            "5",
            "-pix_fmt",
            "yuv420p",
            "-t",
            str(n / fps),
            *mux,
            str(out),
        ]
    if n == 1 and out == "-":
        return a + ["-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-"]
    if audio:
        a += ["-map", "[a]", "-c:a", "aac"]
    return a + [
        "-t",
        str(n / fps),
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast" if h < 1080 else "veryfast",
        "-pix_fmt",
        "yuv420p",
        str(out),
    ]


def export_args(
    d,
    out,
    height=1080,
    encoder="libx264",
    quality=19,
    start=0,
    count=None,
    resolution=None,
):
    if count is None and type(start) is int:
        count = duration(d) - start
    if (
        type(start) is not int
        or type(count) is not int
        or start < 0
        or count < 1
        or start + count > duration(d)
    ):
        raise ValueError("导出范围超出工程")
    if encoder == "wav":
        if resolution is not None:
            raise ValueError("音频导出不需要图像尺寸")
        return command(d, out, start=start, count=count, wave_output=True)
    if encoder == "png":
        if (
            count != 1
            or height not in (720, 1080, 2160)
            or Path(out).suffix.lower() != ".png"
        ):
            raise ValueError("静帧需要指定单帧和 PNG 路径")
        return command(d, "-", height, start, 1, resolution=resolution)[:-1] + [
            str(out)
        ]
    if (
        height not in (720, 1080, 2160)
        or encoder not in ("libx264", "h264_nvenc", "h264_qsv")
        or quality not in (16, 19, 23)
    ):
        raise ValueError("导出参数无效")
    if Path(out).suffix.lower() != ".mp4":
        raise ValueError("导出需要 MP4 路径")
    args = command(d, out, height, start, count, resolution=resolution)
    k = args.index("-c:v")
    video = (
        ["-c:v", encoder, "-preset", "veryfast", "-crf", str(quality)]
        if encoder == "libx264"
        else ["-c:v", encoder, "-global_quality", str(quality)]
        if encoder == "h264_qsv"
        else [
            "-c:v",
            encoder,
            "-preset",
            "p4",
            "-rc",
            "vbr",
            "-cq",
            str(quality),
            "-b:v",
            "0",
        ]
    )
    return (
        args[:k] + video + ["-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out)]
    )


def graph_args(args, graph):
    """Move long filter expressions out of the Windows command line."""
    if "-filter_complex" not in args:
        return args
    if len(sp.list2cmdline(args).encode("utf-16-le")) < 48000:
        return args
    k = args.index("-filter_complex")
    compact = args[:k] + ["-/filter_complex", str(graph)] + args[k + 2 :]
    if len(sp.list2cmdline(compact).encode("utf-16-le")) > 62000:
        raise ValueError("素材数量超出当前 Windows 命令行限制，请分段处理")
    graph.write_text(args[k + 1], encoding="utf-8")
    return compact


def save(path, d):
    p = Path(path)
    if p.suffix != ".lilier":
        raise ValueError("需要 .lilier 扩展名")
    if any(p.resolve() == Path(c["path"]).resolve() for c in native.media(d)):
        raise ValueError("工程不能覆盖源素材")
    check(d)
    with tempfile.NamedTemporaryFile("w", dir=p.parent, delete=False) as f:
        json.dump(pack(d), f, indent=2)
        f.flush()
        os.fsync(f.fileno())
    try:
        Path(f.name).replace(p)
    finally:
        Path(f.name).unlink(missing_ok=True)


if __name__ == "__main__":
    p = Path(sys.argv[1])
    d = check(unpack(json.loads(p.read_text()))) if p.exists() else []
    for arg in sys.argv[2:]:
        req = json.loads(arg)
        if req["op"] == "export":
            req.pop("op")
            with tempfile.TemporaryDirectory() as tmp:
                sp.run(
                    graph_args(export_args(d, **req), Path(tmp) / "export.ffgraph"),
                    check=True,
                )
        else:
            d = edit(d, **req)
    if any(json.loads(x)["op"] != "export" for x in sys.argv[2:]):
        save(p, d)
    print(json.dumps(pack(d)))
