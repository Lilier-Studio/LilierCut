"""Project-native layers. No generated media or flattened intermediate files."""

import copy
import re

import creative
import canvas
import transitions

KINDS = {
    "null": "空对象",
    "compound": "复合片段",
    "adjustment": "调整图层",
    "title": "文字",
    "shape": "图形",
    "sound": "合成音效",
}
MAX_DEPTH = 8


def media(doc, depth=0):
    if depth > MAX_DEPTH:
        raise ValueError("复合片段最多嵌套 8 层")
    for c in doc:
        if c.get("kind") == "compound":
            yield from media(c["children"], depth + 1)
        elif c.get("kind") not in KINDS:
            yield c


def audible(doc, track):
    solo = getattr(doc, "solo", [])
    return track not in getattr(doc, "mute", []) and (not solo or track in solo)


def validate_mix(doc, count):
    for name in ("mute", "solo"):
        tracks = getattr(doc, name, [])
        if (
            not isinstance(tracks, list)
            or any(type(t) is not int or not 0 <= t < count for t in tracks)
            or tracks != sorted(set(tracks))
        ):
            raise ValueError("静音或独奏的轨号无效")


def validate(c):
    import text_render

    text_render.validate(c)
    creative.validate(c)
    kind = c["kind"]
    if kind not in KINDS:
        if "children" in c:
            raise ValueError("只有复合片段可包含子序列")
        return
    if (
        c.get("part")
        or c.get("proxy_ok")
        or c.get("cut_30")
        or c.get("phase")
        or c.get("speed", 100) != 100
        or any(k in c for k in ("reverse", "hold", "ramp", "framing"))
        or transitions.attached(c)
    ):
        raise ValueError("图层不支持变速、转场或源画面裁剪")
    if kind == "compound":
        children = c.get("children")
        if not isinstance(children, list) or not children:
            raise ValueError("复合片段需要子序列")
        if c["total"] != max(x["start"] + x["length"] for x in children) or c[
            "audio"
        ] != any(x["audio"] for x in children):
            raise ValueError("复合片段时长或声音信息不一致")
    elif kind == "sound":
        if not c["audio"] or "children" in c or c["fx"]:
            raise ValueError("合成音效格式无效")
    elif c["audio"] or "children" in c or c["total"] != 9999999:
        raise ValueError("图层格式无效")
    if kind in ("shape", "title"):
        if not isinstance(c.get("color"), str) or not re.fullmatch(
            "#[0-9a-fA-F]{6}", c["color"]
        ):
            raise ValueError("请输入 #RRGGBB 格式的颜色")
        if kind == "title":
            text = c.get("text")
            if (
                not isinstance(text, str)
                or not text.strip()
                or len(text) > 200
                or any(
                    ord(ch) < 32 and not ("layout" in c and ch == "\n") for ch in text
                )
                or type(c.get("size")) is not int
                or not 10 <= c["size"] <= 600
            ):
                raise ValueError("文字限 1–200 字，多行请使用排版，字号为 10–600")
        elif c.get("shape") not in ("rect", "ellipse") or any(
            type(c.get(k)) is not int or not 1 <= c[k] <= 100
            for k in ("width", "height")
        ):
            raise ValueError("请选择矩形或椭圆，宽高为画幅的 1–100%")
    if c.get("path") != label(c):
        raise ValueError("图层名称无效")


def label(c):
    kind = c["kind"]
    if kind == "compound":
        return f"复合片段 · {len(c['children'])} 段"
    if kind == "title":
        return "文字 · " + c["text"][:40].replace("\n", " ").replace("/", "／").replace(
            "\\", "＼"
        )
    if kind == "sound":
        return (
            "音效 · "
            + creative.SOUNDS[creative.choice(c.get("sound"), creative.SOUNDS)]
        )
    if kind == "shape":
        return "椭圆" if c["shape"] == "ellipse" else "矩形"
    return KINDS[kind]


def style(c, args):
    keys = {
        "title": {
            "layout",
            "text",
            "size",
            "color",
            "entrance",
            "style",
            "intro",
            "exit",
            "outro",
        },
        "sound": {"sound", "pitch"},
        "shape": {"shape", "width", "height", "color"},
    }
    if c["kind"] not in keys or args.keys() - keys[c["kind"]]:
        raise ValueError("图层样式参数无效")
    if any(k in args and args[k] != c.get(k) for k in ("exit", "outro")):
        c.pop("exit_tail", None)
    c.update(copy.deepcopy(args))
    if c.get("layout") is None:
        c.pop("layout", None)
    if c.get("exit") == "none":
        creative.integer(c.get("outro", 15), 1, 600)
        c.pop("exit")
        c.pop("outro", None)
    if c["kind"] == "title" and not isinstance(c.get("text"), str):
        raise ValueError("请输入文字")
    c["path"] = label(c)


def new(kind, track, start, length, **options):
    if kind not in KINDS:
        raise ValueError("图层类型无效")
    c = {
        "kind": kind,
        "track": track,
        "start": start,
        "length": length,
        "src": 0,
        "total": 9999999,
        "x": 0,
        "y": 0,
        "scale": 100,
        "angle": 0,
        "opacity": 100,
        "gain": 100,
        "audio": False,
        "fx": [],
        "proxy_ok": False,
        "cut_30": False,
    }
    if kind == "compound":
        children = options.pop("children")
        c.update(
            children=children, total=length, audio=any(x["audio"] for x in children)
        )
    if kind == "title":
        c.update(size=96, color="#FFFFFF")
    if kind == "shape":
        c.update(shape="rect", width=40, height=40, color="#98C6E4")
    if kind == "sound":
        c.update(audio=True, total=length, pitch=0, sound="chime")
    if kind in ("title", "shape", "sound"):
        style(c, options)
    elif options:
        raise ValueError("图层参数无效")
    c["path"] = label(c)
    return c


def nest(doc, indices):
    if (
        not isinstance(indices, list)
        or not indices
        or any(type(i) is not int or not 0 <= i < len(doc) for i in indices)
        or len(set(indices)) != len(indices)
    ):
        raise ValueError("请选择要预合成的片段")
    ids = set(indices)
    clips = [x for i, x in enumerate(doc) if i in ids]
    groups = {x["group"] for x in clips if "group" in x}
    start = min(x["start"] for x in clips)
    end = max(x["start"] + x["length"] for x in clips)
    low = min(x["track"] for x in clips)
    high = max(x["track"] for x in clips)
    if any(x["audio"] for x in clips) and not audible(doc, low):
        raise ValueError("合成目标轨道已静音，请先检查轨道混音")
    for i, c in enumerate(doc):
        if i in ids:
            if c["audio"] and not audible(doc, c["track"]):
                raise ValueError("请先解除选中片段的静音或独奏限制")
            continue
        if c["kind"] not in ("audio", "sound") and any(
            x["kind"] == "adjustment"
            and x["track"] > c["track"]
            and x["start"] < c["start"] + c["length"]
            and c["start"] < x["start"] + x["length"]
            for x in clips
        ):
            raise ValueError("请一并选择调整图层作用范围内的下层画面")
        if (
            c.get("group") in groups
            or low <= c["track"] <= high
            and c["start"] < end
            and c["start"] + c["length"] > start
        ):
            raise ValueError("请一并选择组内和合成范围内的其他片段")
    for c in clips:
        c["track"] -= low
        c["start"] -= start
    doc[:] = [x for i, x in enumerate(doc) if i not in ids]
    doc.append(new("compound", low, start, end - start, children=clips))


def expand(doc, i):
    c = doc[i]
    if c["kind"] != "compound" or "group" in c:
        raise ValueError("请单选未编组的复合片段")
    if c["src"] or c["length"] != c["total"]:
        raise ValueError("请先将入点恢复为 0，时长恢复为完整子序列再展开")
    children = copy.deepcopy(c["children"])
    used = {x["group"] for x in doc if "group" in x}
    mapping = {}
    for x in children:
        x["start"] += c["start"]
        x["track"] += c["track"]
        if "group" in x:
            old = x["group"]
            if old not in mapping:
                number = old
                while number in used:
                    number = number % 9999999 + 1
                used.add(number)
                mapping[old] = number
            x["group"] = mapping[old]
    transitions.copy_links(children)
    doc[i : i + 1] = children


def graphic(c, w, h, count, fps, source=0):
    color = "0x" + c["color"][1:]
    base = f"color=black@0:s={w}x{h}:r={fps},format=rgba,trim=end_frame={count}"
    if c["kind"] == "title":
        px = max(1, round(c["size"] * min(w, h) / 1080))
        if "layout" in c:
            import text_render

            return base + "," + text_render.title(c, w, h, fps, source, px)
        return (
            base
            + f",drawtext=fontfile={canvas.font_path()}:text={canvas.escape(c['text'])}"
            f":expansion=none:fontsize={px}:fontcolor={color}"
            + creative.typography(c, px, source)
        )
    rw, rh = max(1, round(w * c["width"] / 100)), max(1, round(h * c["height"] / 100))
    if c["shape"] == "rect":
        return (
            base + f",drawbox=x={(w - rw) // 2}:y={(h - rh) // 2}:w={rw}:h={rh}"
            f":color={color}:t=fill:replace=1"
        )
    return (
        f"color={color}:s={w}x{h}:r={fps},format=yuva444p,trim=end_frame={count},"
        f"geq=lum='lum(X,Y)':cb='cb(X,Y)':cr='cr(X,Y)':a='255*lte(pow((2*X+1-W)/{rw},2)+pow((2*Y+1-H)/{rh},2),1)'"
    )
