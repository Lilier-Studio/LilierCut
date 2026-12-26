"""Output-time audio envelopes. Each edge is [visible frames, original frames, skipped frames, curve]."""

from math import pi, sin

CURVES = {"linear": "线性", "sine": "等功率", "smooth": "缓入缓出"}
LIMIT = 18000
SAMPLES = 1600


def edges(c):
    return c.get("fades", [None, None])


def length(edge):
    return edge[0] if edge else 0


def validate(c):
    if "fades" not in c:
        return
    pair = c["fades"]
    if (
        not c["audio"]
        or c["kind"] == "image"
        or not isinstance(pair, list)
        or len(pair) != 2
        or pair == [None, None]
    ):
        raise ValueError("淡化需要带声音的片段和有效的淡入或淡出")
    for edge in pair:
        if edge is None:
            continue
        if (
            not isinstance(edge, list)
            or len(edge) != 4
            or any(type(v) is not int for v in edge[:3])
            or not isinstance(edge[3], str)
            or edge[3] not in CURVES
        ):
            raise ValueError("音频淡化参数无效")
        visible, span, phase, _ = edge
        if visible < 1 or phase < 0 or not visible + phase <= span <= LIMIT:
            raise ValueError("淡化范围无效，最长 18000 帧")
    if sum(map(length, pair)) > c["length"]:
        raise ValueError("淡入与淡出总长超过片段，请先缩短淡化")


def store(c, pair):
    if any(pair):
        c["fades"] = pair
    else:
        c.pop("fades", None)


def window(c, left, right):
    """Keep the exact two partial ramps for a half-open slice, even inside a fade."""
    pair = []
    for edge, skip in zip(edges(c), (left, c["length"] - right)):
        keep = min(length(edge) - skip, right - left)
        pair.append(
            [keep, edge[1], edge[2] + skip, edge[3]] if edge and keep > 0 else None
        )
    return pair


def edit(c, incoming, outgoing, curve, tail_curve=None):
    if not c["audio"] or c["kind"] == "image":
        raise ValueError("请选择带声音的片段")
    if any(type(v) is not int or not 0 <= v <= LIMIT for v in (incoming, outgoing)):
        raise ValueError("淡化时长需要 0–18000 整数帧")
    if tail_curve is None:
        tail_curve = curve
    if any(not isinstance(v, str) or v not in CURVES for v in (curve, tail_curve)):
        raise ValueError("淡化曲线无效")
    pair = []
    for old, n, mode in zip(edges(c), (incoming, outgoing), (curve, tail_curve)):
        if old and old[0] == n and old[3] == mode:
            pair.append(old)
        else:
            pair.append([n, n, 0, mode] if n else None)
    store(c, pair)
    validate(c)


def overlap(doc, indices):
    if (
        not isinstance(indices, list)
        or len(indices) != 2
        or any(type(i) is not int or not 0 <= i < len(doc) for i in indices)
        or indices[0] == indices[1]
    ):
        raise ValueError("请选择两段分属不同轨道且首尾重叠的声音")
    a, b = sorted((doc[i] for i in indices), key=lambda c: c["start"])
    if any("group" in c or not c["audio"] or c["kind"] == "image" for c in (a, b)):
        raise ValueError("请选择两段未编组的有声片段")
    end = a["start"] + a["length"]
    if (
        a["track"] == b["track"]
        or not a["start"] < b["start"] < end < b["start"] + b["length"]
    ):
        raise ValueError("请将后段放到另一轨，使其开头与前段结尾部分重叠")
    if end - b["start"] > LIMIT:
        raise ValueError("重叠区不能超过 18000 帧")
    return a, b, end - b["start"]


def crossfade(doc, indices, curve):
    a, b, n = overlap(doc, indices)
    if not isinstance(curve, str) or curve not in CURVES:
        raise ValueError("交叉淡化曲线无效")
    store(a, [edges(a)[0], [n, n, 0, curve]])
    store(b, [[n, n, 0, curve], edges(b)[1]])
    validate(a)
    validate(b)


def factor(edge, delta):
    if not edge or delta >= edge[0]:
        return 1.0
    _, span, phase, curve = edge
    x = min(1, max(0, (delta + phase) / span))
    if curve == "sine":
        return sin(pi * x / 2)
    if curve == "smooth":
        return x * x * (3 - 2 * x)
    return x


def gain(c, delta):
    head, tail = edges(c)
    return factor(head, delta) * factor(tail, c["length"] - delta)


def filters(c, skip, size, samples=SAMPLES):
    if "fades" not in c:
        return []
    terms = []
    for edge, base, sign in zip(edges(c), (skip, c["length"] - skip), (1, -1)):
        if edge is None:
            continue
        visible, span, phase, curve = edge
        if base - (size if sign < 0 else 0) >= visible:
            continue
        sample = f"{base * samples}+n" if sign > 0 else f"{base * samples - 1}-n"
        x = f"clip((({sample})+{phase * samples})/{span * samples - 1},0,1)"
        if curve == "sine":
            x = f"sin(PI/2*{x})"
        elif curve == "smooth":
            x = f"({x}*{x}*(3-2*{x}))"
        terms.append(f"if(lt({sample},{visible * samples}),{x},1)")
    if not terms:
        return []
    # Explicit stereo prevents ambiguous channel negotiation on mono AAC inputs.
    env = "*".join(terms)
    return [
        "aformat=channel_layouts=stereo",
        f"aeval=exprs='val(0)*{env}|val(1)*{env}':c=same",
    ]
