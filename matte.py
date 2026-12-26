"""Validated, clip-local mask and chroma-key settings."""

import re


def validate(c):
    if "matte" not in c:
        return
    m = c["matte"]
    if c["kind"] in ("audio","sound") or not isinstance(m, dict):
        raise ValueError("遮罩需要画面片段")
    if m.get("type") == "path":
        points = m.get("points")
        if (
            m.keys() != {"type", "points", "invert", "feather"}
            or type(m["invert"]) is not bool
            or type(m["feather"]) is not int
            or not 0 <= m["feather"] <= 100
            or not isinstance(points, list)
            or not 3 <= len(points) <= 64
            or any(
                not isinstance(pt, list)
                or len(pt) != 2
                or any(type(v) is not int or not 0 <= v <= 1000 for v in pt)
                for pt in points
            )
            or len(set(map(tuple, points))) != len(points)
        ):
            raise ValueError("自由路径需要 3–64 个不同的顶点，坐标范围为 0–1000")
        (x, y), (u, v) = points[:2]
        if not any((a - x) * (v - y) != (b - y) * (u - x) for a, b in points[2:]):
            raise ValueError("遮罩顶点不能都在同一直线上")
        return
    if m.get("type") == "key":
        if (
            m.keys() != {"type", "color", "similarity", "blend"}
            or not isinstance(m["color"], str)
            or not re.fullmatch("#[0-9A-Fa-f]{6}", m["color"])
            or type(m["similarity"]) is not int
            or not 1 <= m["similarity"] <= 100
            or type(m["blend"]) is not int
            or not 0 <= m["blend"] <= 100
        ):
            raise ValueError("色度键需要 HEX 颜色、1–100% 容差与 0–100% 柔化")
        return
    if (
        m.get("type") not in ("rect", "ellipse")
        or m.keys() != {"type", "x", "y", "width", "height", "invert", "feather"}
        or any(
            type(m[k]) is not int or not a <= m[k] <= b
            for k, a, b in (
                ("x", 0, 100),
                ("y", 0, 100),
                ("width", 1, 200),
                ("height", 1, 200),
                ("feather", 0, 100),
            )
        )
        or type(m["invert"]) is not bool
    ):
        raise ValueError("请检查遮罩中心、尺寸和羽化范围")


def filters(c, j):
    if "matte" not in c:
        return []
    m = c["matte"]
    if m["type"] == "key":
        # colorkey overwrites alpha. Multiply its output by the input alpha.
        color = "0x" + m["color"][1:]
        return [
            f"split=3[src{j}][orig{j}][key{j}];[orig{j}]alphaextract[oa{j}];"
            f"[key{j}]colorkey={color}:{m['similarity'] / 100}:{m['blend'] / 100},alphaextract[ka{j}];"
            f"[oa{j}][ka{j}]blend=all_expr='A*B/255'[matte{j}];[src{j}][matte{j}]alphamerge"
        ]
    if m["type"] == "path":
        # Rasterise just one frame. Half-open edges count each vertex once.
        edges = []
        for (x, y), (u, v) in zip(m["points"], m["points"][1:] + m["points"][:1]):
            if y == v:
                continue
            if y > v:
                x, y, u, v = u, v, x, y
            edges.append(
                f"gte(ld(1),{y})*lt(ld(1),{v})*lt(ld(0),{x}+(ld(1)-{y})*({u - x})/{v - y})"
            )
        bit = "mod(" + "+".join(edges) + ",2)"
        if m["invert"]:
            bit = "1-" + bit
        expr = f"st(0,(X+0.5)*1000/W);st(1,(Y+0.5)*1000/H);255*({bit})"
        # Dimension-relative blur. Keep it independent of the project's resolution.
        blur = ""
        if m["feather"]:
            radius = f"min(64,min(w,h)*{m['feather']}/2000)"
            blur = f",boxblur=luma_radius='{radius}':luma_power=2"
        return [
            f"split=3[pic{j}][alpha{j}][poly{j}];[poly{j}]trim=end_frame=1,alphaextract,geq=lum='{expr}':i=nearest{blur}[maskpath{j}];"
            f"[alpha{j}]alphaextract[origA{j}];[origA{j}][maskpath{j}]blend=all_mode=multiply:repeatlast=1[matte{j}];[pic{j}][matte{j}]alphamerge"
        ]
    xy = [
        f"abs(({axis}+0.5-{extent}*{m[key]}/100)*200/({extent}*{m[dim]}))"
        for axis, extent, key, dim in (
            ("X", "W", "x", "width"),
            ("Y", "H", "y", "height"),
        )
    ]
    x, y = xy
    distance = (
        f"max({x},{y})" if m["type"] == "rect" else f"sqrt(pow({x},2)+pow({y},2))"
    )
    strength = (
        f"clip((1-{distance})*100/{m['feather']},0,1)"
        if m["feather"]
        else f"lte({distance},1)"
    )
    if m["invert"]:
        strength = f"1-({strength})"
    return [
        f"split[pic{j}][shape{j}];[shape{j}]alphaextract,geq=lum='lum(X,Y)*({strength})':i=nearest[matte{j}];[pic{j}][matte{j}]alphamerge"
    ]
