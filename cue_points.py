"""Project timeline flags: fixed frame positions, separate from export in/out marks."""

COLORS = {"sky": "天蓝", "mint": "薄荷绿", "gold": "金黄", "rose": "粉红"}
MAX_POINTS = 2000


def rows(doc):
    return getattr(doc, "points", [])


def validate(doc):
    points = rows(doc)
    if not isinstance(points, list) or len(points) > MAX_POINTS:
        raise ValueError("工程最多保存 2000 个标记")
    previous = -1
    for row in points:
        if not isinstance(row, list) or len(row) != 3:
            raise ValueError("标记格式错误")
        at, note, color = row
        if type(at) is not int or not previous < at < 19999998:
            raise ValueError("标记帧号无效或重复")
        if not isinstance(note, str) or len(note) > 120 or not note.isprintable():
            raise ValueError("标记备注限 120 个可打印字符")
        if not isinstance(color, str) or color not in COLORS:
            raise ValueError("标记颜色无效")
        previous = at


def edit(doc, end, **args):
    op = args.pop("action", None)
    if op == "beats":
        frames = args.pop("frames", None)
        if (
            args
            or not isinstance(frames, list)
            or not 1 <= len(frames) <= MAX_POINTS
            or any(type(f) is not int or not 0 <= f < end for f in frames)
        ):
            raise ValueError("节拍点需要位于工程内的整数帧")
        points = rows(doc)
        fresh = sorted(set(frames) - {p[0] for p in points})
        if not fresh:
            raise ValueError("这些位置已有标记")
        if len(points) + len(fresh) > MAX_POINTS:
            raise ValueError("标记超过 2000 个，请增大节拍间距")
        points.extend([f, "节拍", "mint"] for f in fresh)
        points.sort(key=lambda p: p[0])
        validate(doc)
        return
    at = args.pop("frame", None)
    if type(at) is not int or at < 0:
        raise ValueError("标记需要非负整数帧")
    points = rows(doc)
    row = next((row for row in points if row[0] == at), None)
    if op == "add":
        if row is not None:
            raise ValueError("此帧已有标记，请直接编辑")
        row = [at, "", "sky"]
        points.append(row)
    elif row is None:
        raise ValueError("找不到对应标记")
    if op in ("add", "update"):
        target = args.pop("to", at)
        if type(target) is not int or not 0 <= target < end:
            raise ValueError("请将标记放在工程范围内")
        row[:] = [target, args.pop("note", row[1]), args.pop("color", row[2])]
        points.sort(key=lambda r: r[0])
    elif op == "remove":
        points.remove(row)
    else:
        raise ValueError("无效标记操作")
    if args:
        raise ValueError("标记参数无效")
    validate(doc)
