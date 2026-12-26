"""Trusted, built-in video effects. Project files supply only bounded integers."""

from dataclasses import dataclass
from uuid import uuid4


@dataclass(frozen=True)
class IntParameter:
    key: str
    label: str
    minimum: int
    maximum: int
    default: int
    unit: str


@dataclass(frozen=True)
class Effect:
    id: str
    name: str
    template: str
    category: str
    alias: str
    parameters: tuple[IntParameter, ...] = ()
    version: int = 1

    def render(self, values):
        # Keep the original filters byte-for-byte at their legacy defaults.
        if self.id == "ffmpeg.negate" and (mix := values.get("mix", 100)) != 100:
            # Blend each channel with its complement, preserving source alpha.
            expr = f"val+(maxval-2*val)*{mix}/100"
            return f"lutrgb=r='{expr}':g='{expr}':b='{expr}':a=val"
        if self.id == "ffmpeg.mono":
            return f"hue=s={(100 - values.get('mix', 100)) / 100:g}"
        if self.id == "ffmpeg.brighten":
            return f"eq=brightness={values.get('amount', 12) / 100:g}"
        return self.template.format(
            **{p.key: values.get(p.key, p.default) for p in self.parameters}
        )


# Names are the existing project keys. Only the registry owns filter syntax.
BUILTINS = (
    Effect(
        "ffmpeg.negate",
        "反色",
        "negate",
        "颜色校正",
        "Invert",
        (IntParameter("mix", "不透明度", 0, 100, 100, "%"),),
    ),
    Effect(
        "ffmpeg.mono",
        "黑白",
        "hue=s=0",
        "颜色校正",
        "Black & White",
        (IntParameter("mix", "黑白强度", 0, 100, 100, "%"),),
    ),
    Effect(
        "ffmpeg.gblur",
        "柔焦",
        "gblur=sigma={sigma}",
        "模糊与锐化",
        "Gaussian Blur",
        (IntParameter("sigma", "柔焦强度", 1, 20, 5, "px"),),
    ),
    Effect(
        "ffmpeg.brighten",
        "增亮",
        "eq=brightness=0.12",
        "颜色校正",
        "Brighten",
        (IntParameter("amount", "增亮幅度", 0, 100, 12, "%"),),
    ),
)
FX = {effect.name: effect for effect in BUILTINS}
from studio_registry import registry

STUDIO = tuple(registry(Effect, IntParameter))
BY_ID = {effect.id: effect for effect in BUILTINS + STUDIO}
PARAMETERS = {
    effect.id + "." + p.key: (effect.name, p)
    for effect in BUILTINS + STUDIO
    for p in effect.parameters
}


def is_stack(clip):
    entries = clip["fx"]
    return bool(entries) and isinstance(entries[0], dict)


def record(spec, uid, params):
    return dict(id=uid, type=spec.id, version=spec.version, enabled=True, params=params)


def instances(clip):
    """Read-only view. Legacy IDs are deterministic until the first stack edit."""
    if not clip["fx"] or is_stack(clip):
        return clip["fx"]
    values = clip.get("fx_params", {})
    result = []
    for i, name in enumerate(clip["fx"]):
        spec = FX[name]
        params = {}
        for p in spec.parameters:
            value = values.get(spec.id + "." + p.key, p.default)
            if value != p.default:
                params[p.key] = value
        result.append(record(spec, f"legacy-{i}", params))
    return result


def channel(row, parameter):
    # The order in the stack is deliberately not part of the channel ID.
    return f"fx:{row['type']}.{parameter.key}:{row['id']}"


def bindings(clip):
    return {
        channel(row, parameter): (index, row, parameter)
        for index, row in enumerate(instances(clip), 1)
        for parameter in BY_ID[row["type"]].parameters
    }


def promote(clip):
    if not is_stack(clip):
        clip["fx"] = instances(clip)
        clip.pop("fx_params", None)


def drop_animation(clip, row):
    for p in BY_ID[row["type"]].parameters:
        for table in ("keys", "intervals", "curves"):
            clip.get(table, {}).pop(channel(row, p), None)


def set_static(row, p, value):
    if value == p.default:
        row["params"].pop(p.key, None)
    else:
        row["params"][p.key] = value


def active(clip):
    return (
        any(row["enabled"] for row in clip["fx"])
        if is_stack(clip)
        else bool(clip["fx"])
    )


def render_view(clip):
    """Canonical, valid clip for preview, cache keys and adjacent-shot comparisons."""
    if not clip["fx"] and "group" not in clip and "fx_params" not in clip:
        return clip
    result = dict(clip)
    result.pop("group", None)
    result.pop("fx_params", None)
    rows = [row for row in instances(clip) if row["enabled"]]
    result["fx"] = [dict(row, id=str(i)) for i, row in enumerate(rows)]
    # Cache IDs must change together with the channels that address them.
    if is_stack(clip):
        rename = {
            channel(old, p): channel(new, p)
            for old, new in zip(rows, result["fx"])
            for p in BY_ID[old["type"]].parameters
        }
        for table in ("keys", "curves", "intervals"):
            if table in clip:
                result[table] = {
                    rename.get(k, k): v
                    for k, v in clip[table].items()
                    if not k.startswith("fx:") or k in rename
                }
                if not result[table]:
                    result.pop(table)
    return result


def animated_filter(spec, name, events, fps):
    # Only internal layer and row numbers enter FFmpeg labels. Project-provided
    # instance IDs are never parsed as filter syntax.
    if spec.id == "ffmpeg.gblur":
        target = "gblur@" + name

        def options(v):
            return {"sigma": v, "sigmaV": v}
    elif spec.id == "ffmpeg.negate":
        target = "lutrgb@" + name

        def options(v):
            return {k: f"val+(maxval-2*val)*{v}/100" for k in "rgb"}
    elif spec.id == "ffmpeg.mono":
        target = "hue@" + name

        def options(v):
            return {"s": (100 - v) / 100}
    elif spec.id == "ffmpeg.brighten":
        target = "eq@" + name

        def options(v):
            return {"brightness": v / 100}
    else:
        raise ValueError("该效果不支持动画")
    _, initial = next(events)
    params = options(initial)
    if spec.id == "ffmpeg.negate":
        params["a"] = "val"
    chain = target + "=" + ":".join(f"{k}={v}" for k, v in params.items())
    commands = []
    for frame, value in events:
        # Midway between timestamps avoids rounding onto the next frame.
        time = (frame - 0.5) / fps
        commands.append(
            f"{time:.8f} "
            + ",".join(f"{target} {key} {arg}" for key, arg in options(value).items())
        )
    if commands:
        chain = "sendcmd='" + ";".join(commands) + "'," + chain
    return chain


def extended(clip):
    return any(r["type"].startswith(("studio.", "look.")) for r in instances(clip))


def filters(clip, *, layer=0, fps=30, steps=None, first=0):
    from frame_pipe import node

    pending = []

    def flush():
        cfg = {k: clip[k] for k in ("keys", "curves", "intervals") if k in clip}
        return node(stage="effects", rows=pending, fps=fps, first=first, anim=cfg)

    for index, row in enumerate(instances(clip)):
        if not row["enabled"]:
            continue
        spec = BY_ID[row["type"]]
        if spec in STUDIO:
            pending.append(row)
            continue
        if pending:
            yield flush()
            pending.clear()
        animated = [
            channel(row, p)
            for p in spec.parameters
            if clip.get("keys", {}).get(channel(row, p))
        ]
        if animated:
            if steps is None:
                raise ValueError("效果动画需要渲染帧范围")
            yield animated_filter(spec, f"fx{layer}_{index}", steps(animated[0]), fps)
            continue
        params = row["params"]
        if params.get("mix") == 0 or params.get("amount") == 0:
            continue
        yield spec.render(params)
    if pending:
        yield flush()


def parameter(spec, key, value):
    for p in spec.parameters:
        if key == p.key:
            if type(value) is not int or not p.minimum <= value <= p.maximum:
                raise ValueError(f"{p.label}需要 {p.minimum}–{p.maximum} 的整数")
            return p
    raise ValueError("未知效果参数")


def validate_stack(clip):
    if "fx_params" in clip or clip["kind"] in ("audio", "sound"):
        raise ValueError("画面效果不能与旧参数混用或添加到音频")
    seen = set()
    for row in clip["fx"]:
        if not isinstance(row, dict) or row.keys() - {"cube", "span"} != {
            "id",
            "type",
            "version",
            "enabled",
            "params",
        }:
            raise ValueError("效果实例格式不正确")
        uid = row["id"]
        if not isinstance(uid, str) or not 1 <= len(uid) <= 64 or uid in seen:
            raise ValueError("效果实例编号无效或重复")
        seen.add(uid)
        kind = row["type"]
        if not isinstance(kind, str) or kind not in BY_ID:
            raise ValueError("未知效果")
        spec = BY_ID[kind]
        if kind == "look.cube":
            import color_lut

            if not isinstance(row.get("cube"), str):
                raise ValueError("缺少 LUT 数据")
            color_lut.table(kind, row["cube"])
        elif "cube" in row:
            raise ValueError("效果不支持 LUT")
        if "span" in row:
            span = row["span"]
            if (
                spec not in STUDIO
                or not isinstance(span, list)
                or len(span) != 2
                or any(type(k) != int for k in span)
                or span[0] >= span[1]
            ):
                raise ValueError("效果范围无效")
        if type(row["version"]) is not int or row["version"] != spec.version:
            raise ValueError("不支持的效果版本")
        if type(row["enabled"]) is not bool or not isinstance(row["params"], dict):
            raise ValueError("效果状态或参数格式不正确")
        for key, value in row["params"].items():
            parameter(spec, key, value)


def validate(clip):
    if is_stack(clip):
        return validate_stack(clip)
    if any(not isinstance(name, str) or name not in FX for name in clip["fx"]):
        raise ValueError("未知效果")
    values = clip.get("fx_params", {})
    if not isinstance(values, dict):
        raise ValueError("效果参数格式不正确")
    for key, value in values.items():
        if key not in PARAMETERS:
            raise ValueError("未知效果参数")
        name, spec = PARAMETERS[key]
        if (
            name not in FX
            or name not in clip["fx"]
            or clip["kind"] in ("audio", "sound")
        ):
            raise ValueError("请先在画面片段启用" + name)
        if type(value) is not int or not spec.minimum <= value <= spec.maximum:
            raise ValueError(f"{spec.label}需要 {spec.minimum}–{spec.maximum} 的整数")


def set_parameter(clip, key, value):
    if is_stack(clip):
        raise ValueError("请指定效果实例")
    if not isinstance(key, str) or key not in PARAMETERS:
        raise ValueError("未知效果参数")
    values = clip.setdefault("fx_params", {})
    values[key] = value
    validate(clip)
    if value == PARAMETERS[key][1].default:
        del values[key]
    if not values:
        del clip["fx_params"]


def retain_enabled(clip):
    """Removing an effect also removes its overrides, with undo handled by Editor."""
    if "fx_params" in clip:
        values = clip.pop("fx_params")
        keep = {k: v for k, v in values.items() if PARAMETERS[k][0] in clip["fx"]}
        if keep:
            clip["fx_params"] = keep


def edit_instance(clip, op, args):
    """Called only on core.edit's working copy. IDs are scoped to the clip."""
    if clip["kind"] in ("audio", "sound"):
        raise ValueError("请先选择视频或图片")
    # A caller may have constructed two clips from one shallow dictionary copy.
    rows = [dict(r, params=r["params"].copy()) for r in instances(clip)]
    if op == "effect_add":
        kind = args.pop("type_id", None)
        if not isinstance(kind, str) or kind not in BY_ID:
            raise ValueError("未知效果")
        row = record(BY_ID[kind], uuid4().hex, {})
        if kind.startswith("look.classic.") and "strength" in args:
            strength = args.pop("strength")
            set_static(row, parameter(BY_ID[kind], "mix", strength), strength)
        rows.append(row)
        if kind == "look.cube":
            rows[-1]["cube"] = args.pop("cube", None)
    else:
        uid = args.pop("instance", None)
        index = next((i for i, r in enumerate(rows) if r["id"] == uid), None)
        if index is None:
            raise ValueError("效果实例不存在")
        row = rows[index]
        if op == "effect_span":
            span = args.pop("span", None)
            if span is None:
                row.pop("span", None)
            else:
                row["span"] = list(span)
        elif op == "effect_remove":
            drop_animation(clip, row)
            rows.pop(index)
        elif op == "effect_move":
            target = args.pop("index", None)
            if type(target) is not int or not 0 <= target < len(rows):
                raise ValueError("效果位置无效")
            if target == index:
                return
            rows.insert(target, rows.pop(index))
        elif op == "effect_enable":
            enabled = args.pop("enabled", None)
            if type(enabled) is not bool:
                raise ValueError("效果开关需要布尔值")
            if enabled == row["enabled"]:
                return
            row["enabled"] = enabled
        elif op == "effect_reset":
            drop_animation(clip, row)
            row["params"] = {}
        elif op == "effect_param":
            key, value = args.pop("key", None), args.pop("value", None)
            p = parameter(BY_ID[row["type"]], key, value)
            if row["params"].get(key, p.default) == value:
                return
            set_static(row, p, value)
        else:
            raise ValueError("未知效果操作")
    clip.pop("fx_params", None)
    clip["fx"] = rows
