"""Basic integer-fps cuts and gaps. Never follow media paths supplied by an OTIO file."""

import argparse
import json
from pathlib import Path

import opentimelineio as otio

import core
import layers


def span(start, length, fps=30):
    t = otio.opentime.RationalTime
    return otio.opentime.TimeRange(t(start, fps), t(length, fps))


def export_timeline(doc):
    core.check(doc)
    fps = core.canvas.rate(doc)
    timeline = otio.schema.Timeline(name="Lilier Cut")
    losses = []
    for field in ("captions", "caption_tracks", "points", "mute", "solo", "fill"):
        if getattr(doc, field, None):
            losses.append("未转换工程设置 " + field)
    if (
        getattr(doc, "marks", [None, None]) != [None, None]
        or core.canvas.aspect(doc) != "16:9"
    ):
        losses.append("未转换入出点或画幅")
    for track in range(core.track_count(doc)):
        clips = sorted(
            (c for c in doc if c["track"] == track), key=lambda c: c["start"]
        )
        lane = otio.schema.Track(
            name=f"T{track + 1}",
            kind="Audio"
            if clips and all(c["kind"] in ("audio", "sound") for c in clips)
            else "Video",
        )
        at = 0
        for c in clips:
            name = f"T{track + 1} 第 {c['start']} 帧"
            if c["start"] > at:
                lane.append(otio.schema.Gap(source_range=span(0, c["start"] - at, fps)))
            if (
                c["kind"] in layers.KINDS
                or core.retime.special(c)
                or c.get("speed", 100) != 100
                or c.get("phase")
            ):
                lane.append(otio.schema.Gap(source_range=span(0, c["length"], fps)))
                losses.append(name + " 图层或特殊时间映射以等长空隙代替")
            else:
                omitted = [
                    k
                    for k in (
                        "group",
                        "keys",
                        "motion",
                        "fx",
                        "frei0r",
                        "aex",
                        "look",
                        "framing",
                        "pivot",
                        "matte",
                        "fades",
                        "transition_out",
                        "part",
                    )
                    if c.get(k)
                ]
                omitted.extend(
                    k for k, v in core.ATTRIBUTE_DEFAULTS.items() if c.get(k, v) != v
                )
                if c["kind"] == "audio" and lane.kind == "Video":
                    omitted.append("混合轨音频")
                if omitted:
                    losses.append(name + " 忽略 " + ", ".join(omitted))
                ref = otio.schema.ExternalReference(
                    target_url=Path(c["path"]).as_uri(),
                    available_range=span(0, c["total"], fps),
                )
                lane.append(
                    otio.schema.Clip(
                        name=Path(c["path"]).name,
                        media_reference=ref,
                        source_range=span(c["src"], c["length"], fps),
                    )
                )
            at = c["start"] + c["length"]
        timeline.tracks.append(lane)
    timeline.metadata["LilierCut"] = {"fps": fps, "losses": losses}
    return otio.adapters.write_to_string(timeline, adapter_name="otio_json"), losses


def frames(time, fps):
    if time.rate != fps or not time.value.is_integer() or time.value < 0:
        raise ValueError("请统一轨道帧率并使用非负整数帧")
    return int(time.value)


def import_timeline(data, assets):
    allowed = {Path(p).resolve(strict=True).as_uri(): p for p in assets}
    tl = otio.adapters.read_from_string(data, adapter_name="otio_json")
    if (
        not isinstance(tl, otio.schema.Timeline)
        or not 1 <= len(tl.tracks) <= 64
        or tl.tracks.source_range
    ):
        raise ValueError("仅支持 1–64 条未裁切的平面轨道")
    doc = core.Project([], len(tl.tracks))
    meta = tl.metadata.get("LilierCut", {})
    fps = meta.get("fps") if hasattr(meta, "get") else None
    if fps is not None:
        doc = core.edit(doc, "aspect", fps=fps)
    warnings = []
    for track, lane in enumerate(tl.tracks):
        if (
            not isinstance(lane, otio.schema.Track)
            or lane.source_range
            or not lane.enabled
            or lane.effects
        ):
            raise ValueError("不支持嵌套、轨道裁切、禁用轨或轨道效果")
        at = 0
        for item in lane:
            if (
                not isinstance(item, (otio.schema.Clip, otio.schema.Gap))
                or not item.source_range
            ):
                raise ValueError("只能导入含明确源范围的片段和空隙")
            if fps is None:
                raw = item.source_range.duration.rate
                if raw not in core.canvas.RATES:
                    raise ValueError("不支持的工程帧率")
                fps = int(raw)
                doc = core.edit(doc, "aspect", fps=fps)
            size = frames(item.source_range.duration, fps)
            if isinstance(item, otio.schema.Clip):
                ref = item.media_reference
                if (
                    not isinstance(ref, otio.schema.ExternalReference)
                    or ref.target_url not in allowed
                ):
                    raise ValueError(f"T{track + 1} 第 {at} 帧缺少明确指定的本机素材")
                if not item.enabled or item.effects:
                    raise ValueError("请先移除禁用片段、变速与效果")
                doc = core.edit(
                    doc,
                    "add",
                    path=allowed[ref.target_url],
                    track=track,
                    start=at,
                    src=frames(item.source_range.start_time, fps),
                    length=size,
                )
                if lane.kind == "Audio" and doc[-1]["kind"] != "audio":
                    raise ValueError("声音轨需要独立音频文件")
                if item.markers:
                    warnings.append(f"T{track + 1} 第 {at} 帧未导入片段标记")
            at += size
        if lane and isinstance(lane[-1], otio.schema.Gap):
            warnings.append(f"T{track + 1} 末尾空隙不延长工程")
    warnings.append("仅导入切点、源范围和轨间时间位置，忽略其他元数据")
    return core.check(doc), warnings


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--asset", action="append", default=[])
    args = parser.parse_args()
    text = args.source.read_text(encoding="utf-8-sig")
    if (args.source.suffix, args.target.suffix) == (".lilier", ".otio"):
        result, messages = export_timeline(core.unpack(json.loads(text)))
    elif (args.source.suffix, args.target.suffix) == (".otio", ".lilier"):
        doc, messages = import_timeline(text, args.asset)
        result = json.dumps(core.pack(doc), indent=2)
    else:
        parser.error("需要从 .lilier 转换到 .otio，或反向转换")
    with args.target.open("x", encoding="utf8") as f:
        f.write(result)
    for message in messages:
        print(message)
