"""Cut-scoped video transitions. Project clips never overlap; only render inputs do."""

from copy import deepcopy
from itertools import pairwise
from uuid import uuid4

import aex_host
import effects
import retime

KINDS = {
    "dissolve": "交叉叠化",
    "wipe_right": "向右擦除",
    "wipe_left": "向左擦除",
    "wipe_down": "向下擦除",
    "wipe_up": "向上擦除",
    "iris": "圆形展开",
    "doors": "中间展开",
}
LEGACY = frozenset(KINDS)
KINDS.update(
    {
        "push_left": "向左推移",
        "push_right": "向右推移",
        "push_up": "向上推移",
        "push_down": "向下推移",
        "dip_black": "闪黑",
        "dip_white": "闪白",
    }
)
CLASSIC = frozenset(KINDS)
KINDS.update(
    {
        "blur": "失焦叠化",
        "glow": "柔光叠化",
        "light_leak": "胶片漏光",
        "zoom_in": "快速推近",
        "zoom_out": "快速拉远",
        "swish": "横向甩镜",
        "spin": "旋转切换",
        "shake": "镜头抖动",
        "glitch": "故障色差",
        "pixelize": "马赛克",
        "slide": "滑入覆盖",
        "soft_wipe": "羽化擦除",
        "diagonal": "对角擦除",
        "clock": "时钟扫转",
        "wave": "波浪擦除",
        "diamond": "菱形展开",
        "iris_close": "圆形收拢",
        "curtain": "上下开幕",
        "blinds": "百叶窗",
        "tiles": "方块溶解",
    }
)
EASING = {"linear": "线性", "smooth": "缓入缓出", "in": "缓入", "out": "缓出"}
ALIGN = {"center": "切点居中", "start": "从切点开始", "end": "在切点结束"}
IN, OUT = "transition_in", "transition_out"


def title(spec):
    return aex_host.title(spec["aex"]) if "aex" in spec else KINDS[spec["kind"]]


def attached(c):
    return IN in c or OUT in c


def span(c):
    spec = c[OUT]
    n = spec["frames"]
    cut = c["start"] + c["length"]
    left = cut - {"center": n // 2, "start": 0, "end": n}[spec["align"]]
    return left, left + n


def pair(a, b):
    if a["track"] != b["track"] or a["start"] + a["length"] != b["start"]:
        raise ValueError("转场两侧必须同轨相接。移动或裁开切点前请先移除转场")
    if any(
        c["kind"] not in ("video", "image")
        or c.get("speed", 100) != 100
        or c.get("phase")
        or retime.special(c)
        for c in (a, b)
    ):
        raise ValueError("转场仅支持原速视频和图片，变速前请先移除转场")


def links(doc):
    incoming = {}
    outgoing = {}
    for c in doc:
        if IN in c:
            uid = c[IN]
            if not isinstance(uid, str) or not 1 <= len(uid) <= 64 or uid in incoming:
                raise ValueError("转场入点标识无效或重复")
            incoming[uid] = c
        if OUT in c:
            spec = c[OUT]
            if (
                not isinstance(spec, dict)
                or spec.keys() - {"ease", "aex"}
                != {"id", "kind", "frames", "align", "inside"}
                or not isinstance(spec.get("ease", "linear"), str)
                or spec.get("ease", "linear") not in EASING
                or type(spec["inside"]) is not bool
                or not isinstance(spec["id"], str)
                or spec["id"] in outgoing
                or not isinstance(spec["kind"], str)
                or (spec["kind"] == "aex") != ("aex" in spec)
                or (spec["kind"] not in KINDS and spec["kind"] != "aex")
                or not isinstance(spec["align"], str)
                or spec["align"] not in ALIGN
                or type(spec["frames"]) is not int
                or not 3 <= spec["frames"] <= 120
            ):
                raise ValueError("转场类型、对齐或时长无效（3–120 帧）")
            if "aex" in spec:
                aex_host.validate(spec["aex"])
            outgoing[spec["id"]] = c
    if incoming.keys() != outgoing.keys():
        raise ValueError("转场缺少另一侧，请先移除转场")
    for uid, a in outgoing.items():
        b = incoming[uid]
        pair(a, b)
        start, end = span(a)
        if start < a["start"] or end > b["start"] + b["length"]:
            raise ValueError("转场超出片段，请缩短时长或更改对齐方式")
        if OUT in b and end > span(b)[0]:
            raise ValueError("同一片段两端的转场不能重叠")
        yield a, b, start, end


def cuts(doc, indices):
    if (
        not isinstance(indices, list)
        or not 2 <= len(indices) <= 24
        or any(type(i) is not int or not 0 <= i < len(doc) for i in indices)
        or len(set(indices)) != len(indices)
    ):
        raise ValueError("请按住 Ctrl 选中同轨相接的 2–24 个画面片段")
    if any("group" in doc[i] for i in indices):
        raise ValueError("请先取消编组")
    ids = sorted(indices, key=lambda i: doc[i]["start"])
    result = list(pairwise(ids))
    for i, j in result:
        pair(doc[i], doc[j])
    return result


def edit(doc, indices, kind, frames, align, inside, ease, replace, aex=None):
    pairs = cuts(doc, indices)
    if aex is not None and kind != "aex":
        raise ValueError("AEX 参数仅用于原生转场")
    if type(replace) is not bool or not isinstance(ease, str) or ease not in EASING:
        raise ValueError("转场覆盖或缓动参数无效")
    if kind != "remove" and (
        not isinstance(kind, str)
        or (kind not in KINDS and kind != "aex")
        or type(frames) is not int
        or not 3 <= frames <= 120
        or type(inside) is not bool
        or not isinstance(align, str)
        or align not in ALIGN
    ):
        raise ValueError("请检查转场类型、对齐和时长（3–120 帧）")
    if kind == "remove":
        if not any(OUT in doc[i] for i, _ in pairs):
            raise ValueError("所选切点没有转场")
        for i, j in pairs:
            doc[i].pop(OUT, None)
            doc[j].pop(IN, None)
        return
    for i, j in pairs:
        a, b = doc[i], doc[j]
        if OUT in a and not replace:
            continue
        uid = b.get(IN) or uuid4().hex
        plugin = aex if aex is not None else a.get(OUT, {}).get("aex")
        a[OUT] = {
            "id": uid,
            "kind": kind,
            "frames": frames,
            "align": align,
            "inside": inside,
        }
        if ease != "linear":
            a[OUT]["ease"] = ease
        if kind == "aex":
            aex_host.validate(plugin)
            a[OUT]["aex"] = deepcopy(plugin)
        b[IN] = uid


def remove_links(doc, deleted):
    ids = {c[IN] for c in deleted if IN in c} | {
        c[OUT]["id"] for c in deleted if OUT in c
    }
    if ids:
        for c in doc:
            if c.get(IN) in ids:
                del c[IN]
            if c.get(OUT, {}).get("id") in ids:
                del c[OUT]


def copy_links(copies):
    incoming = {c[IN] for c in copies if IN in c}
    outgoing = {c[OUT]["id"] for c in copies if OUT in c}
    new = {uid: uuid4().hex for uid in incoming & outgoing}
    for c in copies:
        left = c.pop(IN, None)
        right = c.pop(OUT, None)
        if left in new:
            c[IN] = new[left]
        if right and right["id"] in new:
            c[OUT] = dict(right, id=new[right["id"]])


def plain(c):
    result = dict(c)
    result.pop(IN, None)
    result.pop(OUT, None)
    return result


def handles(a, b):
    start, end = span(a)
    cut = b["start"]
    if a[OUT]["inside"]:
        return (
            end - cut if a["kind"] == "video" else 0,
            cut - start if b["kind"] == "video" else 0,
        )
    tail = (
        0
        if a["kind"] == "image"
        else max(0, a["src"] + a["length"] + end - cut - a["total"])
    )
    head = 0 if b["kind"] == "image" else max(0, cut - start - b["src"])
    return tail, head


def cache_inputs(doc, start, n, versions):
    if not any(OUT in c for c in doc):
        return []
    result = []
    for a, b, left, end in links(doc):
        if left < start + n and end > start:
            inputs = []
            for c in (a, b):
                view = effects.render_view(plain(c))
                view["start"] -= start
                inputs.append((view, versions[c["path"]]))
            result.append(
                (
                    a[OUT].get("aex", a[OUT]["kind"]),
                    a[OUT]["inside"],
                    a[OUT].get("ease", "linear"),
                    left - start,
                    end - start,
                    inputs,
                )
            )
    return result


def render_layers(doc, layers, start, n, advance):
    """Separate untouched sound, normal picture intervals, and pairs of short picture reads."""
    boundaries = {}
    extra = []
    for a, b, left, end in links(doc):
        lo, hi = max(start, left), min(start + n, end)
        if lo >= hi:
            continue
        boundaries.setdefault(id(a), [a["start"], b["start"]])[1] = left
        boundaries.setdefault(id(b), [b["start"], b["start"] + b["length"]])[0] = end
        for side, c in enumerate((a, b)):
            # Request real handles where possible. When entirely outside the source,
            # read just one boundary frame and let tpad clone it.
            src = 0 if c["kind"] == "image" else c["src"] + lo - c["start"]
            inside = a[OUT]["inside"] and c["kind"] == "video"
            floor = c["src"] if inside else 0
            last = floor + c["length"] - 1 if inside else c["total"] - 1
            first = max(floor, min(last, src))
            stop = max(first + 1, min(last + 1, src + hi - lo))
            pad = min(hi - lo - 1, max(0, floor - src))
            layer = advance(dict(c, audio=False), lo - c["start"])
            layer.update(
                src=first,
                length=hi - lo,
                key_offset=c.get("key_offset", c["src"]) + lo - c["start"],
            )
            extra.append(
                (
                    layer,
                    [],
                    None,
                    (
                        side,
                        stop - first,
                        pad,
                        lo - left,
                        end - left,
                        a[OUT].get("aex", a[OUT]["kind"]),
                        a[OUT].get("ease", "linear"),
                    ),
                )
            )
    for c, pieces, window in layers:
        if id(c) not in boundaries:
            yield c, pieces, window, None
            continue
        lo, hi = boundaries[id(c)]
        if c["audio"]:
            yield dict(c, kind="audio"), [], None, None
        if lo < hi:
            layer = advance(dict(c, audio=False), lo - c["start"])
            layer["length"] = hi - lo
            yield layer, [], None, None
    yield from extra


def progress(offset, length, ease, clock, fps=30):
    # Round timestamp to frame number, including when a seek begins inside the cut.
    # The perspective filter counts output frames from one.
    frame = "on-1" if clock == "on" else f"round({clock}*{fps})"
    p = f"clip(({frame}+{offset})/{length - 1},0,1)"
    return {
        "linear": p,
        "in": f"({p}*{p})",
        "out": f"({p}*(2-{p}))",
        "smooth": f"({p}*{p}*(3-2*{p}))",
    }[ease]


def camera(kind, p):
    """Map output corners into the source. Perspective evaluates once per frame."""
    pulse = f"(4*{p}*(1-{p}))"
    dx = dy = angle = "0"
    if kind == "spin":
        angle = f"(-2*PI*{p})"
        # Keep rotated corners inside the image, also for portrait projects.
        scale = f"(1/(1+max(W/H,H/W)*abs(sin({angle}))))"
    elif kind == "shake":
        scale = f"(1-0.14*{pulse})"
        dx = f"0.065*W*{pulse}*cos(8*PI*{p})"
        dy = f"0.055*H*{pulse}*sin(11*PI*{p})"
    else:
        zoom = p if kind == "zoom_in" else f"(1-{p})"
        scale = f"(1-0.65*{zoom}*{zoom})"
    corners = []
    for x, y in (("-W", "-H"), ("W", "-H"), ("-W", "H"), ("W", "H")):
        if kind == "spin":
            x, y = (
                f"({x}*cos({angle})-({y})*sin({angle}))",
                f"({y}*cos({angle})+({x})*sin({angle}))",
            )
        corners.extend((f"'(W+({x})*{scale})/2+{dx}'", f"'(H+({y})*{scale})/2+{dy}'"))
    return "perspective=" + ":".join(corners) + ":eval=frame"


def composite(kind, offset, length, ease, j, fps=30, width=480, height=270):
    a, b = f"[tx{j - 1}]", f"[tx{j}]"
    if isinstance(kind, dict):
        fx = aex_host.render(kind, fps, offset, length, ease)
        return a + b + f"hstack,format=rgba,{fx},crop=iw/2:ih:0:0,format=gbrap"
    p = progress(offset, length, ease, "T", fps)
    if kind == "slide":
        travel = progress(offset, length, ease, "t", fps)
        return (
            f"{b}pad=iw*2:ih:iw:0,crop=iw/2:ih:'round(ow*{travel})':0[slide{j}];"
            f"{a}[slide{j}]blend=all_expr='if(lt(W-X-0.5,round(W*{p})),B,A)'"
        )
    if kind.startswith("push_") or kind == "swish":
        vertical = kind in ("push_up", "push_down")
        p = progress(offset, length, ease, "t", fps)
        if kind in ("push_right", "push_down"):
            a, b = b, a
            p = f"(1-{p})"
        crop = (
            f"vstack,crop=iw:ih/2:0:'round(oh*{p})'"
            if vertical
            else f"hstack,crop=iw/2:ih:'round(ow*{p})':0"
        )
        if kind != "swish":
            return a + b + crop
        mix = a + b + crop
        p = progress(offset, length, ease, "T", fps)
    elif kind in ("zoom_in", "zoom_out", "spin", "shake"):
        move = camera(kind, progress(offset, length, ease, "on", fps))
        fade = f"blend=all_expr='A+(B-A)*{p}'"
        if kind == "zoom_in":
            return f"{a}{move}[zoom{j}];[zoom{j}]{b}{fade}"
        if kind == "zoom_out":
            return f"{b}{move}[zoom{j}];{a}[zoom{j}]{fade}"
        return f"{a}{b}{fade},{move}"
    else:
        mix = f"{a}{b}blend=all_expr='A+(B-A)*{p}'"

    if kind in ("blur", "glow", "swish", "glitch", "pixelize"):
        unit = max(1, round(min(width, height) / 32))
        effect = {
            "blur": f"gblur=sigma={unit}",
            "glow": f"gblur=sigma={unit * 2}",
            "swish": f"gblur=sigma={width / 12}:sigmaV=0",
            "glitch": f"rgbashift=rh={unit}:bh=-{unit}:edge=smear",
            "pixelize": f"pixelize=w={unit * 2}:h={unit * 2}",
        }[kind]
        # A clean copy at both endpoints, peak effect at the cut.
        strength = f"4*{p}*(1-{p})"
        if kind == "glitch":
            strength += f"*(0.6+0.4*sin(floor(Y*18/H)*13+45*{p}))"
        expr = f"A+(B-A)*{strength}"
        if kind == "glow":
            expr = f"A+(255-A)*B/255*{strength}"
        return (
            f"{mix},split[clean{j}][fx{j}];[fx{j}]{effect}[soft{j}];"
            f"[clean{j}][soft{j}]blend=all_expr='{expr}'"
        )
    if kind == "light_leak":
        # Warm orange streak sweeping across the premultiplied G/B/R/A planes.
        weight = f"4*{p}*(1-{p})*exp(-9*pow(X/W+0.2*Y/H-1.2*{p},2))"
        return (
            a
            + b
            + "blend="
            + ":".join(
                f"c{i}_expr='st(0,A+(B-A)*{p});ld(0)+({v}-ld(0))*{weight}'"
                for i, v in enumerate((176, 68, 255, 255))
            )
        )
    if kind in ("dip_black", "dip_white"):

        def dip(value):
            return f"if(lt({p},0.5),A+({value}-A)*2*{p},B+({value}-B)*2*(1-{p}))"

        rgb = dip(255 if kind == "dip_white" else 0)
        return (
            a
            + b
            + "blend="
            + ":".join(f"c{i}_expr='{rgb if i < 3 else dip(255)}'" for i in range(4))
        )
    return a + b + f"blend=all_expr='{blend(kind, p)}'"


def blend(kind, p):
    if kind == "dissolve":
        return f"A+(B-A)*{p}"
    if kind == "soft_wipe":
        return f"A+(B-A)*clip(5*{p}-4*(X+0.5)/W,0,1)"
    edge = {
        "wipe_right": "(X+0.5)/W",
        "wipe_left": "(W-X-0.5)/W",
        "wipe_down": "(Y+0.5)/H",
        "wipe_up": "(H-Y-0.5)/H",
        "doors": "abs(2*(X+0.5)/W-1)",
        "iris": "hypot(X+0.5-W/2,Y+0.5-H/2)/hypot(W/2,H/2)",
        "iris_close": "1-hypot(X+0.5-W/2,Y+0.5-H/2)/hypot(W/2,H/2)",
        "curtain": "abs(2*(Y+0.5)/H-1)",
        "diagonal": "((X+0.5)/W+(Y+0.5)/H)/2",
        "diamond": "abs((X+0.5)/W-0.5)+abs((Y+0.5)/H-0.5)",
        "clock": "mod(atan2(X+0.5-W/2,H/2-Y-0.5)+2*PI,2*PI)/(2*PI)",
        "blinds": "mod((Y+0.5)*8/H,1)",
        "wave": "((X+0.5)/W+0.08+0.08*sin(6*PI*Y/H))/1.16",
        "tiles": "mod(floor(X*12/W)*17+floor(Y*8/H)*31,97)/97",
    }[kind]
    return f"if(lt({edge},{p}),B,A)"
