"""Limited edit language shared by local recipes and remote planners. No model code runs."""

from dataclasses import dataclass
import re
import core
import effects
import transitions
import retime


FIELDS = {k: v for k, v in core.LIMIT.items() if k in core.CHANNELS or k in ("x", "y")}
NAMES = {**core.CHANNELS, "x": "水平位置", "y": "垂直位置"}
MAX_STEPS = 96
MAX_CLIPS = 24


def targets(doc, selection, locked):
    if not selection or len(selection) > MAX_CLIPS:
        raise ValueError(f"请选择 1–{MAX_CLIPS} 个片段")
    if any(doc[i]["track"] in locked for i in selection):
        raise ValueError("选中轨道已锁定，请先解锁")
    if any(
        doc[i]["kind"]
        not in ("video", "image", "audio", "title", "sound", "shape", "adjustment")
        for i in selection
    ):
        raise ValueError("请在子序列内选择源素材进行 AI 剪辑")
    if any("group" in doc[i] for i in selection):
        raise ValueError("选中了编组，请先解组再使用 AI 剪辑")
    if any(retime.special(doc[i]) for i in selection):
        raise ValueError("倒放、定格和曲线变速片段暂不支持自动剪辑")
    return tuple(sorted(selection, key=lambda i: (doc[i]["start"], doc[i]["track"], i)))


def scene_command(clip, fps=30):
    if clip["kind"] != "video" or clip.get("speed", 100) != 100 or clip.get("phase", 0):
        raise ValueError("镜头检测需要原速视频")
    if clip["length"] > 600 * fps:
        raise ValueError("单次检测最多 10 分钟，请先分割")
    return [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-ss",
        str(clip["src"] / fps),
        "-t",
        str(clip["length"] / fps),
        "-i",
        clip["path"],
        "-map",
        "0:v:0",
        "-an",
        "-vf",
        f"fps={fps},scale=160:90,scdet=threshold=12,metadata=mode=print:key=lavfi.scd.time:file=-",
        "-f",
        "null",
        "-",
    ]


def scene_cuts(clip, data):
    cuts = []
    for match in re.finditer(rb"^frame:\s*(\d+)\s", data, re.MULTILINE):
        frame = int(match[1])
        if (cuts[-1] if cuts else 0) + 6 <= frame <= clip["length"] - 6:
            cuts.append(frame)
    if len(cuts) > 79:
        raise ValueError("检测到的切点过多，请先缩短选段")
    return cuts


def split_scenes(clip, cuts):
    if not cuts:
        raise ValueError("未检测到明显切换。可以改用取段或手动分割。")
    edges = [0, *cuts, clip["length"]]
    return {
        "steps": [
            dict(op="sequence", shots=[[1, a, b] for a, b in zip(edges, edges[1:])])
        ]
    }


def pauses(clip, wave, minimum=18, padding=4, fps=30):
    """Approximate internal gaps from the existing 300 Hz absolute-amplitude overview."""
    if not clip["audio"] or not wave or clip["length"] > 1800 * fps:
        return []
    # A missing tail is unknown audio, not silence. Ignore leading/trailing quiet.
    result = []
    last_loud = None
    for frame in range(clip["length"]):
        a = core.source_tick(clip, frame) * 3 // fps
        b = core.source_tick(clip, frame + 1) * 3 // fps
        if b > len(wave):
            break
        if max(wave[a:b], default=128) > 129:
            if last_loud is not None and frame - last_loud - 1 >= minimum:
                left, end = last_loud + 1 + padding, frame - padding
                if left < end:
                    result.append([left, end])
                    if len(result) == 80:
                        break
            last_loud = frame
    return result


def duck_points(voice, music, wave, level, fps=30):
    """Local envelope follower. All output coordinates are relative to the music clip."""
    if not voice["audio"] or not music["audio"] or voice["track"] == music["track"]:
        raise ValueError("压低配乐需要两个不同轨道的有声片段")
    if not wave:
        raise ValueError("人声参考波形尚未就绪，请稍后重试")
    if core.anchors(voice, "gain") or not voice["gain"]:
        raise ValueError("参考片段已静音或含音量动画，请选择原声片段")
    if level >= music["gain"]:
        raise ValueError("压低后的音量需低于原配乐音量")
    start = max(voice["start"], music["start"])
    end = min(voice["start"] + voice["length"], music["start"] + music["length"])
    if not 2 <= end - start <= 1800 * fps:
        raise ValueError("两段声音需要重叠至少 2 帧、最多 30 分钟")
    spans = []
    for frame in range(start, end):
        f = frame - voice["start"]
        a = core.source_tick(voice, f) * 3 // fps
        b = core.source_tick(voice, f + 1) * 3 // fps
        if b > len(wave):
            break
        if max(wave[a:b], default=128) <= 130:
            continue
        at = frame - music["start"]
        if spans and at - spans[-1][1] <= 18:
            spans[-1][1] = at
        else:
            spans.append([at, at])
    if not spans:
        raise ValueError("重叠区域没有检测到明显原声")
    points = {}
    last = music["length"] - 1
    for left, right in spans:
        if left > 0:
            points[max(0, left - 5)] = music["gain"]
        points[left] = points[right] = level
        if right < last:
            points[min(last, right + 12)] = music["gain"]
    if len(points) > 96:
        raise ValueError("音量变化过多，请缩短选段后再试")
    return [[at, points[at]] for at in sorted(points)]


def summary(doc, indices, frame, waves):
    """Explicit allowlist: never serialize a clip, path, project name or raw sample."""
    clips = []
    for number, index in enumerate(indices, 1):
        c = doc[index]
        props = {
            k: c.get(k, core.COLOR_DEFAULTS.get(k))
            for k in FIELDS
            if (c["audio"] if k == "gain" else c["kind"] not in ("audio", "sound"))
        }
        fx = [
            {"type": r["type"], "enabled": r["enabled"], "params": r["params"]}
            for r in effects.instances(c)[:24]
        ]
        animated = [k for k in core.CHANNELS if core.anchors(c, k)]
        gaps = pauses(c, waves.get(c["path"]), fps=core.canvas.rate(doc))
        clips.append(
            dict(
                clip=number,
                kind=c["kind"],
                audio=c["audio"],
                track=c["track"] + 1,
                start=c["start"],
                length=c["length"],
                speed=c.get("speed", 100),
                values=props,
                animated=animated,
                effects=fx,
                **{
                    k: c[k]
                    for k in ("look", "entrance", "intro", "style", "sound", "pitch")
                    if k in c
                },
                transition_after=(
                    {
                        k: c[transitions.OUT].get(k, "linear")
                        for k in ("kind", "frames", "align", "inside", "ease")
                    }
                    if transitions.OUT in c
                    else None
                ),
                pauses=gaps[:16],
                pauses_truncated=len(gaps) > 16,
            )
        )
    return {"fps": core.canvas.rate(doc), "playhead": frame, "clips": clips}


def recipe(name, doc, indices, waves, minimum=18, padding=4, voice=1, level=25):
    steps = []
    if name == "cut_rhythm":
        pairs = transitions.cuts(doc, list(indices))
        numbers = {i: n for n, i in enumerate(indices, 1)}
        prior = {id(b): end for _, b, _, end in transitions.links(doc)}
        for i, j in pairs:
            a, b = doc[i], doc[j]
            if transitions.OUT in a:
                continue
            length = min(a["length"], b["length"])
            room_left = b["start"] - prior.get(id(a), a["start"])
            room_right = (
                transitions.span(b)[0] - b["start"]
                if transitions.OUT in b
                else b["length"]
            )
            frames = min(18, length // 4, room_left * 2, room_right * 2)
            if frames < 3:
                continue
            steps.append(
                {
                    "op": "transition",
                    "clip": numbers[i],
                    "next": numbers[j],
                    "kind": "dissolve",
                    "frames": frames,
                    "align": "center",
                    "ease": "smooth",
                }
            )
        if not steps:
            raise ValueError("没有可补的切点：已有转场或相邻画面太短")
    elif name == "duck":
        if len(indices) != 2:
            raise ValueError("请同时选中人声和配乐两个片段，再指定人声参考")
        steps.append(dict(op="duck", clip=3 - voice, voice=voice, level=level))
    elif name == "pauses":
        if len(indices) != 1:
            raise ValueError("停顿粗剪请单选一个带声音的片段")
        c = doc[indices[0]]
        if not c["audio"]:
            raise ValueError("此片段没有声音")
        if c["length"] > 1800 * core.canvas.rate(doc):
            raise ValueError("请先分割为 30 分钟以内的片段")
        wave = waves.get(c["path"])
        if not wave:
            raise ValueError("波形尚未就绪，请稍后重试")
        cuts = pauses(c, wave, minimum, padding, core.canvas.rate(doc))
        if not cuts:
            raise ValueError("未发现符合条件的内部停顿，可降低最短停顿或缩短保留时间")
        shots = []
        left = 0
        for a, b in cuts:
            shots.append([1, left, a])
            left = b
        shots.append([1, left, c["length"]])
        steps.append(dict(op="sequence", shots=shots))
    elif name == "montage":
        shots = []
        for n, i in enumerate(indices, 1):
            length = doc[i]["length"]
            size = min(2 * core.canvas.rate(doc), length)
            left = (length - size) // 2
            shots.append([n, left, left + size])
        steps.append(dict(op="sequence", shots=shots))
    elif name == "push":
        for n, i in enumerate(indices, 1):
            c = doc[i]
            if c["kind"] in ("audio", "sound") or c["length"] < 3:
                raise ValueError("缓推淡入需要至少 3 帧的视频或图片")
            last = c["length"] - 1
            for field, end, start, finish in [
                ("scale", last, c["scale"], min(200, c["scale"] + 12)),
                (
                    "opacity",
                    min(last, round(core.canvas.rate(doc) / 2)),
                    0,
                    c["opacity"],
                ),
            ]:
                steps.append(
                    dict(
                        op="animate",
                        clip=n,
                        field=field,
                        mode="smooth",
                        points=[[0, start], [end, finish]],
                    )
                )
    else:
        raise ValueError("未知的本地方案")
    return {"steps": steps}


@dataclass
class Proposal:
    document: list
    lines: list
    frames: list
    selection: tuple


def integer(x, low, high):
    if type(x) is not int or not low <= x <= high:
        raise ValueError(f"需要 {low}–{high} 范围内的整数")
    return x


def exact(obj, keys):
    if not isinstance(obj, dict) or obj.keys() != set(keys.split()):
        raise ValueError("方案字段无效，请改写指令后重新生成")


def field_for(c, field):
    if (
        not isinstance(field, str)
        or field not in FIELDS
        or (not c["audio"] if field == "gain" else c["kind"] in ("audio", "sound"))
    ):
        raise ValueError("片段不支持该属性")
    channel = "motion" if field in ("x", "y") else field
    if core.anchors(c, channel):
        raise ValueError(NAMES[field] + "已有关键帧，不能覆盖；请保留该属性")
    return channel


def propose(doc, indices, plan, waves=None):
    """Validate the whole plan on copies. Never forward arbitrary model kwargs to edit."""
    exact(plan, "steps")
    steps = plan["steps"]
    if not isinstance(steps, list) or len(steps) > MAX_STEPS:
        raise ValueError("一次最多执行 96 步，请拆分任务")
    if not steps:
        raise ValueError("没有可执行步骤，请具体描述要调整的片段、属性和数值")
    d = doc
    lines, frames = [], []
    selection = indices
    budget = 192 - len(steps)
    ducked = False
    for step_no, step in enumerate(steps, 1):
        if not isinstance(step, dict):
            raise ValueError("无效的剪辑步骤")
        op = step.get("op")
        if ducked and op in ("sequence", "trim", "speed"):
            raise ValueError("请先完成时间调整，再做音量避让")
        if op == "sequence":
            exact(step, "op shots")
            shots = step["shots"]
            if (
                step_no != len(steps)
                or not isinstance(shots, list)
                or not 1 <= len(shots) <= 80
            ):
                raise ValueError("镜头编排必须是最后一步，最多 80 段")
            start = min(d[i]["start"] for i in indices)
            cursor = start
            ranges = []
            for shot in shots:
                if not isinstance(shot, list) or len(shot) != 3:
                    raise ValueError("镜头需要片段编号、起点和结束帧")
                n, a, b = shot
                i = indices[integer(n, 1, len(indices)) - 1]
                integer(a, 0, d[i]["length"] - 1)
                integer(b, a + 1, d[i]["length"])
                ranges.append([i, a, b])
                frames.append(cursor)
                lines.append(f"片段 {n} · 保留第 {a}–{b - 1} 帧 → 工程 {cursor} 帧")
                cursor += b - a
            d = core.edit(d, "sequence", indices=list(indices), shots=ranges)
            selection = (*indices, *range(len(doc), len(d)))
            lines.append(
                f"同轨紧排 {len(shots)} 段，共 {cursor - start} 帧；其他片段不移动"
            )
            frames.append(cursor - 1)
            continue
        n = integer(step.get("clip"), 1, len(indices))
        i = indices[n - 1]
        c = d[i]
        prefix = f"片段 {n} · "
        frame = c["start"]
        if op == "transition":
            exact(
                step,
                "op clip next kind frames align" + (" ease" if "ease" in step else ""),
            )
            ease = step.get("ease", "linear")
            target = integer(step["next"], 1, len(indices))
            j = indices[target - 1]
            kind = step["kind"]
            if (
                not isinstance(kind, str)
                or kind not in transitions.KINDS
                or d[j]["start"] <= c["start"]
            ):
                raise ValueError("转场需要按时间顺序指定相接的画面片段和内置类型")
            d = core.edit(
                d,
                "transition",
                indices=[i, j],
                kind=kind,
                frames=step["frames"],
                align=step["align"],
                inside=True,
                ease=ease,
            )
            left, end = transitions.span(d[i])
            frame = (left + end) // 2
            tail, head = transitions.handles(d[i], d[j])
            prefix = f"{n} → {target}  "
            text = f"{transitions.KINDS[kind]} {end - left} 帧 · {transitions.ALIGN[step['align']]} · {transitions.EASING[ease]}"
            if tail or head:
                text += f" · 重复尾 {tail} / 首 {head} 帧"
        elif op == "set":
            exact(step, "op clip values")
            values = step["values"]
            if not isinstance(values, dict) or not values:
                raise ValueError("缺少属性值")
            changes = []
            for k, v in values.items():
                field_for(c, k)
                integer(v, *FIELDS[k])
                unit = (
                    "°" if k in ("hue", "angle") else " px" if k in ("x", "y") else "%"
                )
                changes.append(
                    f"{NAMES[k]} {c.get(k, core.COLOR_DEFAULTS.get(k))} → {v}{unit}"
                )
            d = core.edit(d, "set", i, **values)
            text = "，".join(changes)
        elif op in ("animate", "duck"):
            if op == "duck":
                exact(step, "op clip voice level")
                source = integer(step["voice"], 1, len(indices))
                voice = d[indices[source - 1]]
                level = integer(step["level"], 0, 199)
                points = duck_points(
                    voice,
                    c,
                    (waves or {}).get(voice["path"]),
                    level,
                    core.canvas.rate(doc),
                )
                step = dict(
                    op="animate", clip=n, field="gain", points=points, mode="smooth"
                )
                ducked = True
            exact(step, "op clip field points mode")
            k, points, mode = step["field"], step["points"], step["mode"]
            if k == "gain" and not c["audio"]:
                raise ValueError("片段没有音频")
            if k == "motion":
                field_for(c, "x")
                axes = ("x", "y")
            else:
                if field_for(c, k) == "motion":
                    raise ValueError("位置动画请同时指定 X 和 Y")
                axes = (k,)
            if (
                not isinstance(points, list)
                or not 2 <= len(points) <= (96 if op == "duck" else 16)
                or mode not in ("linear", "smooth", "hold")
            ):
                raise ValueError("每条动画需要 2–16 个关键帧及有效插值")
            budget -= len(points)
            if budget < 0:
                raise ValueError("动画步骤过多，请拆分任务")
            prev = -1
            for point in points:
                if not isinstance(point, list) or len(point) != len(axes) + 1:
                    raise ValueError("无效的关键帧")
                prev = integer(point[0], prev + 1, c["length"] - 1)
                for axis, value in zip(axes, point[1:]):
                    integer(value, *FIELDS[axis])
                kw = (
                    dict(x=point[1], y=point[2])
                    if k == "motion"
                    else dict(value=point[1])
                )
                d = core.edit(d, "key", i, channel=k, frame=frame + prev, **kw)
            d = core.edit(d, "curve", i, channel=k, mode=mode)
            text = (
                NAMES[k]
                + " · "
                + core.CURVES[mode]
                + " · "
                + "，".join(f"{p[0]}帧: {'/'.join(map(str, p[1:]))}" for p in points)
            )
            if op == "duck":
                text = f"按片段 {source} 的原声避让 · {c['gain']}% → {level}% · {len(points)} 个音量关键帧"
            frame += points[-1][0]
        elif op == "look":
            import creative

            exact(step, "op clip id strength")
            value = dict(id=step["id"], strength=step["strength"])
            d = core.edit(d, "look", i, value=value)
            text = f"滤镜 · {creative.LOOKS[value['id']][0]} {value['strength']}%"
        elif op == "title_style":
            import creative

            exact(step, "op clip entrance intro style")
            if c["kind"] != "title":
                raise ValueError("请选择文字图层")
            d = core.edit(
                d,
                "layer_style",
                i,
                entrance=step["entrance"],
                intro=step["intro"],
                style=step["style"],
            )
            text = f"文字 · {creative.MOTIONS[step['entrance']]} {step['intro']} 帧 · {creative.STYLES[step['style']]}"
            frame += min(step["intro"], c["length"] - 1)
        elif op == "sound_style":
            import creative

            exact(step, "op clip sound pitch")
            if c["kind"] != "sound":
                raise ValueError("请选择合成音效")
            d = core.edit(d, "layer_style", i, sound=step["sound"], pitch=step["pitch"])
            text = f"音效 · {creative.SOUNDS[step['sound']]} {step['pitch']:+d} 半音"
        elif op == "effect":
            exact(step, "op clip type params")
            key, params = step["type"], step["params"]
            if (
                not isinstance(key, str)
                or key not in effects.BY_ID
                or not isinstance(params, dict)
            ):
                raise ValueError("仅可添加已注册内置效果")
            spec = effects.BY_ID[key]
            d = core.edit(d, "effect_add", i, type_id=key)
            uid = d[i]["fx"][-1]["id"]
            text = "添加" + spec.name
            for name, value in params.items():
                param = effects.parameter(spec, name, value)
                d = core.edit(d, "effect_param", i, instance=uid, key=name, value=value)
                text += f" · {param.label} {value} {param.unit}"
        elif op == "speed":
            exact(step, "op clip value")
            value = integer(step["value"], 25, 400)
            d = core.edit(d, "speed", i, value=value)
            text = f"速度 {c.get('speed', 100)}% → {value}% · {c['length']} → {d[i]['length']} 帧"
        elif op == "trim":
            exact(step, "op clip head tail")
            head = integer(step["head"], 0, c["length"] - 1)
            tail = integer(step["tail"], 0, c["length"] - head - 1)
            d = core.edit(
                d,
                "trim",
                i,
                left=c["start"] + head,
                right=c["start"] + c["length"] - tail,
            )
            frame += head
            text = f"裁去开头 {head} 帧、结尾 {tail} 帧，不移动其他片段"
        else:
            raise ValueError("方案包含不受支持的操作，未执行")
        lines.append(prefix + text)
        frames.append(frame)
    if d == doc:
        raise ValueError("所选片段已是目标状态，没有需要应用的变化")
    return Proposal(d, lines, frames, selection)
