"""Local, versioned edit session. Authorizations come only from the launching user."""

import copy
import hashlib
import json
import os
import subprocess
import tempfile
from dataclasses import asdict
from pathlib import Path
from threading import RLock

import core
import creative
import effects
import transitions

OPS = frozenset(
    """add add_track remove_track split move_key set trim delete ripple
duplicate batch detach join key unkey curve interval speed reverse freeze ramp
effect_add effect_enable effect_move effect_remove effect_param effect_reset
transition framing mark point captions aspect crossfade fade track_audio layer
look template layer_style nest expand anchor matte roll ripple_trim magnetic_move close_gaps""".split()
)


def registry():
    return [
        {k: v for k, v in asdict(spec).items() if k != "template"}
        for spec in effects.BUILTINS
    ]


def load_project(path):
    raw = path.read_bytes()
    return core.check(core.unpack(json.loads(raw.decode("utf-8-sig")))), hashlib.sha256(
        raw
    ).digest()


class Session:
    def __init__(
        self,
        project,
        *,
        allow_edit=False,
        preview=False,
        imports=(),
        outdir=None,
        confirm=None,
        log=None,
        packs=(),
    ):
        self.path = Path(project).resolve(strict=True)
        if self.path.suffix.lower() != ".lilier":
            raise ValueError("需要已有的 .lilier 工程")
        self.doc, self.digest = load_project(self.path)
        self._configure(allow_edit, preview, imports, outdir, confirm, log, packs)

    def _configure(self, allow_edit, preview, imports, outdir, confirm, log, packs):
        self.initial = self.doc
        self.templates = {}
        for file in packs:
            items = creative.load_pack(file)
            if self.templates.keys() & items.keys():
                raise ValueError("模板包存在同名模板")
            self.templates.update(items)
        self.allow_edit = allow_edit
        self.preview_allowed = preview
        self.assets = [core.probe(p, core.canvas.rate(self.doc)) for p in imports]
        self.outdir = Path(outdir).resolve(strict=True) if outdir else None
        self.confirm = confirm
        self.log = log
        self.lock = RLock()
        self.revision = 0
        self.undo = []
        self.redo = []
        self.events = []

    def inspect(self):
        def summary(c):
            return {
                k: c[k]
                for k in (
                    "kind",
                    "total",
                    "audio",
                    "src",
                    "length",
                    "track",
                    "start",
                    "gain",
                    "x",
                    "y",
                    "scale",
                    "angle",
                    "opacity",
                    "fx",
                    "group",
                    "speed",
                    "keys",
                    "motion",
                    "entrance",
                    "intro",
                    "exit",
                    "outro",
                    "style",
                    "look",
                    "pitch",
                    "sound",
                )
                if k in c
            }

        with self.lock:
            return copy.deepcopy(
                {
                    "revision": self.revision,
                    "fps": core.canvas.rate(self.doc),
                    "duration": core.duration(self.doc),
                    "tracks": core.track_count(self.doc),
                    "mute": getattr(self.doc, "mute", []),
                    "solo": getattr(self.doc, "solo", []),
                    "clips": [summary(c) for c in self.doc],
                    "imports": [
                        summary(c)
                        if core.canvas.rate(self.doc) == core.canvas.rate(self.initial)
                        else summary(core.probe(c["path"], core.canvas.rate(self.doc)))
                        for c in self.assets
                    ],
                    "undo": len(self.undo),
                    "redo": len(self.redo),
                    "caption_count": sum(
                        len(core.canvas.captions(self.doc, lane))
                        for lane in core.canvas.lanes(self.doc)
                    ),
                    "caption_lanes": [
                        len(core.canvas.captions(self.doc, lane))
                        for lane in core.canvas.lanes(self.doc)
                    ],
                    "plugin_stacks": {
                        str(i): [v["enabled"] for v in core.frei0r_host.stack(c)]
                        for i, c in enumerate(self.doc)
                        if "frei0r" in c
                    },
                    "plugin_slots": [
                        i for i, c in enumerate(self.doc) if "frei0r" in c
                    ],
                    "operations": sorted(OPS) if self.allow_edit else [],
                    "preview": self.preview_allowed,
                    "output": self.outdir is not None,
                }
            )

    def catalog(self):
        return dict(
            creative.catalog(),
            transition=dict(transitions.KINDS),
            operations=sorted(OPS),
            beat_markers=dict(example={"op":"point","action":"beats","frames":[12,27,42]},
                              frames="工程绝对帧，保留已有标记，工程合计最多 2000 个"),
            limits=dict(steps=64, plan_bytes=262144, index_base=0, time_unit="frame"),
            templates=copy.deepcopy(self.templates),
            title_presets={
                "format": "UTF-8 JSON · .lilierpack",
                "limits": dict(bytes=65536, templates=[1, 64], name_chars=[1, 48]),
                "create": "复制 example_pack，更改可打印的名称和参数。每个预设只写一类。"
                "style、entrance、exit 分别从目录的 style、motion、exit 选 ID。"
                "字号 size (10–600) 和颜色 color (#RRGGBB) 成对填写，intro、outro 使用 1–600 整数帧。"
                "不含原文、路径、脚本或新渲染算法。",
                "example_pack": {
                    "version": 1,
                    "templates": {
                        "暮金": dict(
                            kind="title", style="shadow", size=112, color="#FFD28B"
                        ),
                        "轻盈入场": dict(kind="title", entrance="rise", intro=22),
                        "轻柔退场": dict(kind="title", exit="fade", outro=26),
                    },
                },
                "validate": "./lilier.ps1 agent catalog --pack titles.lilierpack",
                "import": "桌面「效果 → 载入模板包」导入全部并更新会话目录。"
                "单选文字后，文字、入场动画、出场动画页的「导入预设」只加入对应本机库。"
                "点击缩略图预览，应用后写入片段。",
                "use": "离线 run 或 MCP 启动时传 --pack titles.lilierpack。"
                "实时连接不接受文件，桌面载入模板包后重新查询 templates 和 revision。"
                "下例 i 为已有文字层索引，先预检。",
                "example_steps": [
                    dict(op="template", i=0, name=name)
                    for name in ("暮金", "轻盈入场", "轻柔退场")
                ],
            },
            effects=registry(),
            examples=[
                dict(
                    op="layer",
                    kind="title",
                    track=1,
                    start=0,
                    length=60,
                    text="Lilier Cut",
                    entrance="rise",
                    intro=15,
                    style="shadow",
                ),
                dict(
                    op="layer",
                    kind="sound",
                    track=2,
                    start=0,
                    length=24,
                    sound="chime",
                    pitch=0,
                ),
                dict(op="look", i=0, value={"id": "teal", "strength": 65}),
            ],
        )

    def expand_template(self, args):
        key = args.pop("name", None)
        if not isinstance(key, str) or key not in self.templates:
            raise ValueError("未知模板，请查询模板目录")
        fields = self.templates[key].copy()
        category = fields.pop("kind")
        target = args.pop("i", None)
        if target is not None:
            if args or type(target) is not int or target < 0:
                raise ValueError("套用到已有片段仅接受 i")
            return (
                dict(op="look", i=target, value=fields)
                if category == "look"
                else dict(op="layer_style", i=target, **fields)
            )
        allowed = {"track", "start", "length"}
        if category == "title":
            allowed.update(("text", "size", "color"))
        if category == "look" or args.keys() - allowed:
            raise ValueError("需要目标片段编号或新图层参数")
        return dict(op="layer", kind=category, **(fields | args))

    def verify(self, revision):
        if type(revision) is not int or revision != self.revision:
            raise ValueError("会话版本冲突，请重新查询工程")
        if hashlib.sha256(self.path.read_bytes()).digest() != self.digest:
            raise ValueError("原工程已改变，请重启会话")

    def record(self, names):
        row = {"revision": self.revision, "operations": names}
        if self.log:
            with Path(self.log).open("a", encoding="utf8") as stream:
                print(json.dumps(row, ensure_ascii=False), file=stream)
        self.events.append(row)

    def transaction(self, revision, steps, dry_run=True):
        with self.lock:
            self.verify(revision)
            if not self.allow_edit:
                raise PermissionError("会话只读")
            if type(dry_run) is not bool:
                raise ValueError("dry_run 必须是布尔值")
            if (
                not isinstance(steps, list)
                or not 1 <= len(steps) <= 64
                or len(json.dumps(steps)) > 262144
            ):
                raise ValueError("需要 1–64 个编辑步骤，最多 256 KiB")
            updated = self.doc
            names = []
            for index, step in enumerate(steps):
                if (
                    not isinstance(step, dict)
                    or not isinstance(step.get("op"), str)
                    or step.get("op") not in OPS
                ):
                    raise ValueError(f"第 {index + 1} 步未授权")
                args = step.copy()
                op = args["op"]
                if op == "template":
                    args.pop("op")
                    args = self.expand_template(args)
                    op = args["op"]
                if "i" in args and (
                    type(args["i"]) is not int or not 0 <= args["i"] < len(updated)
                ):
                    raise ValueError(f"第 {index + 1} 步片段编号越界")
                if op == "look" and ("i" not in args or "value" not in args):
                    raise ValueError("滤镜操作需要片段编号和 value，移除请传 null")
                if op == "add":
                    asset = args.pop("asset", None)
                    if (
                        type(asset) is not int
                        or not 0 <= asset < len(self.assets)
                        or "path" in args
                    ):
                        raise ValueError("仅允许按编号导入启动时指定的素材")
                    args["path"] = self.assets[asset]["path"]
                if (
                    op == "batch"
                    and args.get("action") == "attributes"
                    and type(args.get("source")) is not int
                ):
                    raise ValueError("请使用来源片段编号")
                try:
                    before = updated
                    updated = core.edit(updated, **args)
                    self.check_step(before, updated, args)
                except (
                    TypeError,
                    ValueError,
                    IndexError,
                    KeyError,
                    OSError,
                    subprocess.SubprocessError,
                ) as exc:
                    raise ValueError(
                        f"第 {index + 1} 步校验失败，请检查参数、素材和范围"
                    ) from exc
                names.append(op)
            if not dry_run and updated != self.doc:
                self.verify(revision)
                self.record(names)
                self.undo = (self.undo + [self.doc])[-100:]
                self.redo.clear()
                self.doc = updated
                self.revision += 1
            return {
                "revision": self.revision,
                "frames": core.duration(updated),
                "clips": len(updated),
                "dry_run": dry_run,
            }

    def check_step(self, before, updated, args):
        pass

    def history(self, revision, redo=False):
        with self.lock:
            self.verify(revision)
            src, dst = (self.redo, self.undo) if redo else (self.undo, self.redo)
            if not self.allow_edit or not src:
                raise ValueError("没有可回退的事务")
            self.record(["redo" if redo else "undo"])
            dst.append(self.doc)
            self.doc = src.pop()
            self.revision += 1
            return self.revision

    def frame(self, revision, frame):
        with self.lock:
            self.verify(revision)
            if not self.preview_allowed:
                raise PermissionError("未授权向客户端返回画面")
            if type(frame) is not int or not 0 <= frame < core.duration(self.doc):
                raise ValueError("帧号越界")
            with tempfile.TemporaryDirectory() as tmp:
                cmd = core.command(self.doc, "-", 270, frame, 1)
                data = subprocess.run(
                    core.graph_args(cmd, Path(tmp) / "frame.ffgraph"),
                    capture_output=True,
                    timeout=60,
                )
                if data.returncode or not data.stdout.startswith(b"\x89PNG"):
                    raise ValueError("取帧失败")
                self.record(["preview"])
                return data.stdout

    def output(self, revision, kind):
        with self.lock:
            self.verify(revision)
            if not self.outdir or kind not in ("lilier", "mp4") or not self.confirm:
                raise PermissionError("未授权输出")
            dest = self.outdir / f"{self.path.stem}-r{revision}.{kind}"
            if dest.exists():
                raise FileExistsError("输出已存在，请使用新的输出目录")
            if not self.confirm(dest, revision, core.duration(self.doc)):
                raise PermissionError("用户已取消")
            self.verify(revision)
            with tempfile.TemporaryDirectory(dir=self.outdir) as tmp:
                part = Path(tmp) / dest.name
                if kind == "lilier":
                    core.save(part, self.doc)
                else:
                    cmd = core.export_args(self.doc, part)
                    result = subprocess.run(
                        core.graph_args(cmd, Path(tmp) / "export.ffgraph"),
                        capture_output=True,
                    )
                    if result.returncode:
                        raise ValueError("导出失败，请检查素材、空间和 FFmpeg")
                self.verify(revision)
                self.record(["output_" + kind])
                os.link(part, dest)
            return {"revision": revision, "format": kind, "written": True}
