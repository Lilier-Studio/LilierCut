"""Native source view, frame navigation and transactional draft for compositing."""

from copy import deepcopy
from pathlib import Path
from uuid import uuid4

import cv2 as cv
import numpy as np
from PySide6.QtCore import Qt, QTimer, QSignalBlocker
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import (
    QDialog,
    QLabel,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QWidget,
    QTabWidget,
    QScrollArea,
    QProgressBar,
    QMessageBox,
    QLineEdit,
    QSlider,
    QInputDialog,
    QColorDialog,
    QFileDialog,
)
import analysis_jobs as jobs
import core, masking, motion, theme
from workspace import Choice, Check, Number, FocusedButton, label
from studio_canvas import Canvas
from vision_ui import options, Settings


def btn(name, fn):
    button = FocusedButton(name)
    button.setAutoDefault(False)
    button.clicked.connect(lambda _=False: fn())
    return button


def choice(name, items):
    widget = Choice()
    widget.setAccessibleName(name)
    for key, text in items.items():
        widget.addItem(text, key)
    return widget


def number(name, a, b, v):
    n = Number()
    n.setAccessibleName(name)
    n.setRange(a, b)
    n.setValue(v)
    return n


def row(*items):
    r = QHBoxLayout()
    r.setSpacing(4)
    for item in items:
        if item is None:
            r.addStretch()
        elif isinstance(item, str):
            r.addWidget(QLabel(item))
        else:
            r.addWidget(item)
    return r


def hint(text):
    title = label(text, "muted")
    title.setWordWrap(True)
    return title


def raster(text):
    img = QImage(1600, 900, QImage.Format_Grayscale8)
    img.fill(0)
    p = QPainter(img)
    p.setPen(QColor("white"))
    p.setFont(theme.font(min(550, 1440 // max(1, len(text))), bold=True))
    p.drawText(img.rect(), Qt.AlignCenter, text)
    p.end()
    return masking.encode(np.frombuffer(img.bits(), np.uint8).reshape(900, 1600))


class Studio(QDialog):
    def __init__(self, w, page=0):
        super().__init__(w)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle("图层工作区 · " + Path(w.d[w.i]["path"]).name)
        self.w, self.doc, self.index = w, w.d, w.i
        self.c = w.d[w.i]
        self.masks = deepcopy(self.c.get("masks", []))
        self.trackers = deepcopy(self.c.get("trackers", {}))
        self.points = []
        self.prompts = []
        self.prompt_frame = None
        self.box = None
        self.task = None
        self.busy = False
        self.ready = False
        self.sequence = 0
        self.begin = self.c["start"]
        self.end = self.begin + self.c["length"] - 1
        self.f = min(self.end, max(self.begin, w.f))
        self.resize(
            min(1180, w.screen().availableGeometry().width() - 40),
            min(700, w.screen().availableGeometry().height() - 70),
        )
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)
        body = QHBoxLayout()
        outer.addLayout(body, 1)
        left = QVBoxLayout()
        body.addLayout(left, 1)
        self.canvas = Canvas(self)
        self.result = Check("查看合成")
        self.result.toggled.connect(self.render)
        self.result.setToolTip("取消勾选可在素材画面中编辑节点、手柄和提示点")
        self.clock = number("当前工程帧", self.begin, self.end, self.f)
        self.clock.set_unit("帧")
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(self.begin, self.end)
        self.slider.setValue(self.f)
        self.slider.setAccessibleName("逐帧定位")
        self.slider.valueChanged.connect(self.clock.setValue)
        self.clock.valueChanged.connect(self.seek)
        self.caption = label("素材画面", "section")
        left.addLayout(row(self.caption, None, self.result))
        left.addWidget(self.canvas, 1)
        self.prev = btn("上一帧", self.clock.stepDown)
        self.next = btn("下一帧", self.clock.stepUp)
        left.addLayout(row(self.prev, self.slider, self.next, self.clock))
        self.lo = number("分析起帧", self.begin, self.end, self.begin)
        self.hi = number("分析末帧", self.begin, self.end, self.end)
        self.range = QWidget()
        bar = row("分析范围", self.lo, "至", self.hi, "帧（含）", None)
        bar.setContentsMargins(0, 0, 0, 0)
        self.range.setLayout(bar)
        left.addWidget(self.range)
        self.tabs = QTabWidget()
        self.tabs.setFixedWidth(350)
        body.addWidget(self.tabs)
        self.mask_page()
        self.track_page()
        self.ai_page()
        self.tabs.setCurrentIndex(page)
        if self.c["kind"] == "adjustment":
            self.tabs.setTabEnabled(1, False)
        self.tabs.currentChanged.connect(self.switch)
        self.msg = hint("")
        self.msg.setMinimumHeight(24)
        self.msg.setMinimumWidth(310)
        self.msg.setMaximumWidth(530)
        self.progress = QProgressBar()
        self.progress.setMaximumWidth(220)
        self.pause = btn("暂停", self.paused)
        self.stop = btn("停止", self.cancel_task)
        self.save = btn("应用", self.commit)
        self.dest.currentIndexChanged.connect(self.update_save)
        self.save.setObjectName("primary")
        self.rejectBtn = btn("取消", self.reject)
        outer.addLayout(
            row(
                self.msg,
                None,
                self.progress,
                self.pause,
                self.stop,
                self.rejectBtn,
                self.save,
            )
        )
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.fetch)
        self.running(False)
        self.read_keyframes()
        self.load_masks()
        self.load_tracks()
        self.switch()
        self.finished.connect(self.cleanup)

    def section(self, name):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)
        scroll.setWidget(panel)
        self.tabs.addTab(scroll, name)
        return layout

    def page(self):
        return self.tabs.currentIndex()

    def switch(self):
        self.range.setVisible(self.page() != 0)
        self.result.setChecked(False)
        self.canvas.selected = -1
        self.render()

    def current(self):
        index = self.list.currentIndex()
        return self.masks[index] if 0 <= index < len(self.masks) else None

    def track(self):
        return self.trackers.get(self.tracker.currentData())

    def mask_page(self):
        layout = self.section("蒙版")
        self.kind = choice(
            "添加蒙版", {k: v for k, v in masking.TYPES.items() if k != "ai"}
        )
        self.kind.setCurrentIndex(self.kind.findData("pen"))
        self.add = btn("添加蒙版", self.new_mask)
        layout.addLayout(row(self.kind, self.add))
        self.list = choice("当前蒙版", {})
        self.list.setMinimumContentsLength(8)
        self.list.setSizeAdjustPolicy(Choice.AdjustToMinimumContentsLengthWithIcon)
        self.list.currentIndexChanged.connect(self.select_mask)
        self.remove = btn("移除", self.remove_mask)
        layout.addLayout(
            row(
                self.list,
                btn("上移", lambda: self.move_mask(-1)),
                btn("下移", lambda: self.move_mask(1)),
                self.remove,
            )
        )
        self.empty = hint(
            "添加蒙版后，在左侧画面标记范围。可叠加多个蒙版，或转到智能抠像生成 Alpha。"
        )
        layout.addWidget(self.empty)
        self.controls = QWidget()
        layout.addWidget(self.controls)
        layout.addStretch()
        col = QVBoxLayout(self.controls)
        col.setSpacing(8)
        col.setContentsMargins(0, 0, 0, 0)
        self.mode = choice("蒙版运算", masking.MODES)
        self.invert = Check("反转")
        self.alpha = Check("查看 Alpha")
        col.addLayout(row(self.mode, self.invert, self.alpha))
        self.tool = choice(
            "画面工具",
            dict(
                enumerate(
                    [
                        "编辑节点",
                        "移动",
                        "缩放",
                        "旋转",
                        "画笔添加",
                        "画笔擦除",
                        "吸管取色",
                    ]
                )
            ),
        )
        self.tool.currentIndexChanged.connect(self.canvas.update)
        self.tool.activated.connect(lambda: self.result.setChecked(False))
        self.brush = number("画笔宽度", 1, 500, 50)
        self.brush.set_unit("px")
        self.tool.currentIndexChanged.connect(
            lambda: self.brush.setEnabled(self.tool.currentIndex() in (4, 5))
        )
        self.brush.setEnabled(False)
        col.addLayout(row(self.tool, "笔宽", self.brush))
        self.help = hint("")
        col.addWidget(self.help)
        self.colors = QLineEdit()
        self.colors.setAccessibleName("抠除颜色，以空格分隔")
        self.colors.editingFinished.connect(self.update_colors)
        col.addWidget(self.colors)
        self.key = btn("设关键帧", self.toggle_key)
        col.addLayout(
            row(
                btn("上一关键帧", lambda: self.jump(-1)),
                self.key,
                btn("下一关键帧", lambda: self.jump(1)),
            )
        )
        self.fields = {}
        self.ranges = {}
        self.cells = {}
        self.keyInfo = label("", "data")
        col.addWidget(self.keyInfo)
        self.follow = choice("跟随追踪器", {None: "不跟随"})
        col.addLayout(row("轨迹", self.follow))
        self.follow.activated.connect(
            lambda: self.set_mask("tracker", self.follow.currentData())
        )
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(6)
        col.addLayout(grid)
        for i, (k, (name, a, b, v)) in enumerate(masking.FIELDS.items()):
            self.ranges[k] = (a, b, v)
            n = self.fields[k] = number(name, a, b, v)
            n.setMinimumWidth(78)
            n.set_unit(
                "°"
                if k in ("angle", "direction")
                else "px"
                if k
                in ("stroke", "glow", "blur", "distance", "spread", "grow", "feather")
                else "%"
            )
            title = QLabel(
                {
                    "strokeAlpha": "透明度",
                    "shadow": "透明度",
                    "opacity": "不透明度",
                    "blur": "模糊",
                    "spread": "扩展量",
                }.get(k, name)
            )
            title.setToolTip(name)
            title.setBuddy(n)
            self.cells[k] = (title, n)
            if k in ("stroke", "shadow", "tolerance"):
                section = label(
                    {"stroke": "描边", "shadow": "阴影", "tolerance": "色度抠图"}[k],
                    "section",
                )
                section.setContentsMargins(0, 5, 0, 0)
                if k == "tolerance":
                    self.keyLabel = section
                grid.addWidget(
                    section, {"stroke": 5, "shadow": 8, "tolerance": 12}[k], 0, 1, 4
                )
            pos = i + (0 if i < 9 else 3 if i < 12 else 6 if i < 17 else 9)
            grid.addWidget(title, pos // 2, (pos % 2) * 2)
            grid.addWidget(n, pos // 2, (pos % 2) * 2 + 1)
            n.valueChanged.connect(lambda x, k=k: self.set_mask(k, x))
        self.inside = Check("内描边")
        self.inside.clicked.connect(lambda v: self.set_mask("inside", v))
        col.addLayout(
            row(
                btn("描边颜色", lambda: self.pick("strokeColor")),
                self.inside,
                btn("阴影颜色", lambda: self.pick("shadowColor")),
            )
        )
        self.mode.activated.connect(
            lambda: self.set_mask("mode", self.mode.currentData())
        )
        self.invert.clicked.connect(lambda v: self.set_mask("invert", v))
        self.alpha.clicked.connect(self.preview_alpha)

    def new_mask(self):
        kind = self.kind.currentData()
        m = dict(type=kind)
        if kind == "text":
            text, ok = QInputDialog.getText(self, "文字蒙版", "文字（最多 80 字）")
            if not ok or not text.strip():
                return
            m.update(text=text[:80], data=raster(text[:80]))
        elif kind == "image":
            file = QFileDialog.getOpenFileName(
                self,
                "导入灰度或 Alpha 图片",
                "",
                "图片 (*.png *.tif *.tiff *.jpg *.webp *.bmp)",
            )[0]
            if not file:
                return
            image = QImage(file)
            if image.isNull() or image.width() * image.height() > 16777216:
                self.msg.setText("请选择可读取且不超过 1600 万像素的图片")
                return
            img = image.convertToFormat(QImage.Format_RGBA8888)
            data = np.frombuffer(img.bits(), np.uint8).reshape(
                img.height(), img.width(), 4
            )
            m["data"] = masking.encode(
                data[:, :, 3]
                if data[:, :, 3].min() < 255
                else cv.cvtColor(data, cv.COLOR_RGBA2GRAY)
            )
        elif kind == "track":
            choices = {
                f"T{c['track'] + 1} · {i + 1} · {Path(c['path']).name}": i
                for i, c in enumerate(self.doc)
                if i != self.index
                and c["kind"] not in ("sound", "audio", "adjustment", "null")
            }
            if not choices:
                self.msg.setText("需要另一条轨道上的画面作为遮罩")
                return
            name, ok = QInputDialog.getItem(
                self,
                "轨道遮罩",
                "选取 Alpha 来源（隐藏来源画面）",
                list(choices),
                0,
                False,
            )
            if not ok:
                return
            m["layer_index"] = choices[name]
        elif kind == "key":
            m["colors"] = ["#00ff00"]
        self.masks.append(m)
        self.result.setChecked(False)
        self.load_masks(len(self.masks) - 1)

    def move_mask(self, step):
        i = self.list.currentIndex()
        if i >= 0 and 0 <= i + step < len(self.masks):
            self.masks.insert(i + step, self.masks.pop(i))
            self.load_masks(i + step)

    def remove_mask(self):
        if self.current():
            i = self.list.currentIndex()
            self.masks.pop(i)
            self.load_masks(min(i, len(self.masks) - 1))

    def load_masks(self, index=0):
        with QSignalBlocker(self.list):
            self.list.clear()
            for i, m in enumerate(self.masks):
                self.list.addItem(f"{i + 1}  {masking.TYPES[m['type']]}")
            self.list.setCurrentIndex(index)
        self.select_mask()

    def select_mask(self):
        m = self.current()
        self.controls.setVisible(bool(m))
        self.empty.setVisible(not m)
        self.remove.setEnabled(bool(m))
        if m:
            kind = m["type"]
            self.tool.setCurrentIndex(
                {"pen": 0, "free": 0, "brush": 4, "key": 6}.get(kind, 1)
            )
            self.help.setText(
                dict(
                    pen="单击加点，拖出切线。三点自动闭合。\n方向键微调，Delete 删点，Esc 取消拖动。",
                    free="按住绘制闭合路径。",
                    key="吸管可多次采样。删除不需要的色值。",
                ).get(kind, "拖动画面编辑，Esc 取消本次拖动。")
            )
            self.keyLabel.setVisible(kind == "key")
            self.colors.setVisible(kind == "key")
            self.colors.setText(" ".join(m.get("colors", [])))
            for k in ("tolerance", "soft", "spill", "preserve", "strength"):
                for widget in self.cells[k]:
                    widget.setVisible(kind == "key")
            self.mode.setCurrentIndex(self.mode.findData(m.get("mode", "add")))
            self.follow.setCurrentIndex(max(0, self.follow.findData(m.get("tracker"))))
            for k in ("invert", "alpha", "inside"):
                getattr(self, k).setChecked(m.get(k, False))
            self.sync_values()
        self.canvas.update()
        self.update_save()
        if self.result.isChecked():
            self.render()

    def at(self):
        return core.offset(self.c) + self.f - self.begin

    def sync_values(self):
        m = self.current()
        if not m:
            return
        self.busy = True
        for k, n in self.fields.items():
            n.setValue(round(m.get(k, self.ranges[k][2])))
        self.busy = False
        keys = m.get("keys", {})
        self.key.setText("移除关键帧" if str(self.at()) in keys else "添加关键帧")
        self.keyInfo.setText(
            f"共 {len(keys)} 个关键帧 · 修改动画时自动记录"
            if keys
            else "先添加关键帧，再逐帧调整"
        )

    def set_mask(self, k, v):
        if self.busy or not self.current():
            return
        self.current()[k] = v
        self.changed()

    def pick(self, k):
        value = QColorDialog.getColor(QColor(self.current().get(k, "#FFFFFF")), self)
        if value.isValid():
            self.set_mask(k, value.name())

    def preview_alpha(self, on):
        for mask in self.masks:
            mask.pop("alpha", None)
        if on:
            self.current()["alpha"] = True
        self.result.setChecked(on)
        self.render()

    def update_colors(self):
        self.set_mask("colors", self.colors.text().split())

    def snapshot(self, m):
        return {k: deepcopy(m.get(k, self.ranges[k][2])) for k in self.fields} | (
            {"points": deepcopy(m["points"])} if "points" in m else {}
        )

    def toggle_key(self):
        m = self.current()
        keys = m.setdefault("keys", {})
        at = str(self.at())
        if at in keys:
            del keys[at]
        else:
            keys[at] = self.snapshot(m)
        self.sync_values()
        self.render()

    def jump(self, direction):
        keys = [
            int(k) - core.offset(self.c) + self.begin
            for k in self.current().get("keys", {})
        ]
        candidates = [f for f in keys if (f - self.f) * direction > 0]
        if candidates:
            self.clock.setValue(min(candidates, key=lambda f: abs(self.f - f)))

    def changed(self):
        m = self.current()
        if self.page() == 0 and m and m.get("keys") and not self.busy:
            m["keys"][str(self.at())] = self.snapshot(m)
            self.sync_values()
        self.canvas.update()
        self.update_save()
        if self.result.isChecked():
            self.render()

    def track_page(self):
        col = self.section("运动追踪")
        self.tracker = choice("当前追踪器", {})
        self.tracker.currentIndexChanged.connect(self.select_track)
        col.addLayout(row(self.tracker, btn("新建", self.reset_points)))
        self.motion = choice("追踪类型", motion.MODES)
        self.radius = number("特征半径", 3, 80, 12)
        self.search = number("搜索半径", 8, 200, 42)
        for widget in (self.radius, self.search):
            widget.valueChanged.connect(self.canvas.update)
        col.addLayout(row("类型", self.motion))
        col.addLayout(row("特征半径", self.radius, "搜索半径", self.search))
        col.addWidget(
            hint(
                "单击加点，拖动校正。实线为特征，虚线为搜索区。平面请标四角，AI 目标需先抠像。"
            )
        )
        self.confidence = label("", "data")
        col.addWidget(self.confidence)
        col.addLayout(
            row(
                btn("向后追 1 帧", lambda: self.analyze(-2)),
                btn("校正此帧", lambda: self.analyze(0)),
                btn("向前追 1 帧", lambda: self.analyze(2)),
            )
        )
        self.both = btn("双向追踪", lambda: self.analyze(1))
        col.addLayout(
            row(
                btn("向后追踪", lambda: self.analyze(-1)),
                self.both,
                btn("向前追踪", lambda: self.analyze(3)),
            )
        )
        self.dest = choice("应用目标", {"none": "仅保存追踪数据", "null": "新建空对象"})
        for i, c in enumerate(self.doc):
            if (
                i != self.index
                and c["track"] not in self.w.line.locked
                and c["kind"] not in ("sound", "audio")
            ):
                self.dest.addItem(f"T{c['track'] + 1} · {Path(c['path']).name[:16]}", i)
        col.addWidget(label("应用追踪数据", "section"))
        col.addWidget(self.dest)
        self.channels = [Check(name) for name in ("位置", "旋转", "缩放")]
        for b in self.channels:
            b.setChecked(True)
        col.addLayout(row(*self.channels))
        self.keep = Check("保留原位置偏移")
        self.keep.setChecked(True)
        self.dest.currentIndexChanged.connect(
            lambda: self.keep.setEnabled(type(self.dest.currentData()) is int)
        )
        self.keep.setEnabled(False)
        self.bake = Check("转换为可编辑关键帧")
        col.addWidget(self.keep)
        col.addWidget(self.bake)
        col.addWidget(
            hint("要让蒙版跟随，请在蒙版页选择轨迹。保留动态绑定可使用仿射或透视矩阵。")
        )
        col.addStretch()

    def reset_points(self):
        self.tracker.setCurrentIndex(0)
        self.points = []
        self.canvas.update()

    def load_tracks(self, uid=None):
        with QSignalBlocker(self.tracker):
            self.tracker.clear()
            self.tracker.addItem("新追踪器", None)
            self.follow.clear()
            self.follow.addItem("不跟随", None)
            for name, t in self.trackers.items():
                title = motion.MODES[t["mode"]] + " · " + name[:5]
                self.tracker.addItem(title, name)
                self.follow.addItem(title, name)
            self.tracker.setCurrentIndex(
                self.tracker.findData(uid) if uid else self.tracker.count() - 1
            )
            self.follow.setCurrentIndex(
                max(0, self.follow.findData((self.current() or {}).get("tracker")))
            )
        self.select_track()

    def normalized(self, p):
        ratio = (
            self.canvas.img.width() / self.canvas.img.height()
            if self.canvas.img
            else 16 / 9
        )
        unit = (self.track() or {}).get("units", 1080) / 1000
        return [500 + p[0] / (unit * ratio), 500 + p[1] / unit]

    def select_track(self):
        t = self.track()
        self.motion.setEnabled(not t)
        if t:
            self.motion.setCurrentIndex(self.motion.findData(t["mode"]))
            self.radius.setValue(t["radius"])
            self.search.setValue(t["search"])
            self.locate()
        else:
            self.points = []
            self.confidence.setText("等待标记目标")
        self.canvas.update()

    def locate(self):
        t = self.track()
        if not t:
            return
        source = motion.source_at(self.c, self.f)
        sample = motion.lookup(t, source)
        self.points = [self.normalized(p) for p in sample["points"]]
        text = (
            f"源帧 {source} · 置信度 {sample['confidence']:.1%}"
            if str(source) in t["samples"]
            else "当前帧未分析 · 显示最近结果"
        )
        self.confidence.setText(text + (" · 手动" if sample.get("manual") else ""))

    def analyze(self, direction):
        f = self.f
        lo, hi = self.lo.value(), self.hi.value()
        if not lo <= f <= hi:
            self.msg.setText("请将参考帧移到分析范围内")
            return
        if direction in (0, 2, 3):
            lo = f
        if direction in (0, -2, -1):
            hi = f
        if direction == -2:
            lo = max(lo, f - 1)
        if direction == 2:
            hi = min(hi, f + 1)
        uid = self.tracker.currentData() or uuid4().hex
        mode = self.motion.currentData()
        pts = deepcopy(self.points)
        if mode == "point" and len(pts) != 1:
            self.msg.setText("单点追踪需要一个点，可点新建重新标记")
            return
        args = (
            self.doc,
            self.index,
            f,
            lo,
            hi,
            pts,
            mode,
            self.radius.value(),
            self.search.value(),
        )
        existing = self.track()
        alpha = next((m["frames"] for m in self.masks if m["type"] == "ai"), None)

        def ready(track):
            self.trackers[uid] = track
            self.load_tracks(uid)
            if abs(direction) == 2:
                self.clock.setValue(hi if direction > 0 else lo)
            self.msg.setText(f"已记录 {len(track['samples'])} 个源帧 · 应用后写入工程")

        self.run(lambda p, c: jobs.follow(*args, p, c, existing, alpha), ready)

    def ai_page(self):
        col = self.section("智能抠像")
        self.ai = choice(
            "分割方式",
            dict(
                person="人物 · MODNet",
                object="指定物体 · SAM 2.1",
                cloud="自然语言 · 视觉服务 + SAM 2.1",
            ),
        )
        col.addWidget(self.ai)
        self.promptTool = choice(
            "提示工具", dict(enumerate(["正向点", "负向点", "矩形框选", "画笔选区"]))
        )
        col.addLayout(row(self.promptTool, btn("清空提示", self.clear_prompts)))
        self.prompt = QLineEdit()
        self.prompt.setPlaceholderText("例如，抠出左侧的红色汽车")
        self.prompt.setAccessibleName("自然语言目标")
        col.addWidget(self.prompt)
        self.reuse = Check("仅更新选中的智能蒙版在此区间的帧")
        col.addWidget(self.reuse)
        col.addWidget(
            hint(
                "标记物体时会将当前帧设为分析起帧。人物逐帧生成软 Alpha，物体通过光流传播并定期重新分割。云端只定位目标。"
            )
        )
        col.addWidget(btn("模型下载与服务设置…", lambda: Settings(self.w).exec()))
        start = btn("开始分析", self.segment)
        start.setObjectName("primary")
        col.addWidget(start)
        col.addStretch()

        def mode():
            self.promptTool.setEnabled(self.ai.currentIndex() == 1)
            self.prompt.setEnabled(self.ai.currentIndex() == 2)
            self.canvas.update()

        self.ai.currentIndexChanged.connect(mode)
        mode()

    def mark_frame(self):
        if self.ai.currentData() != "object":
            return False
        if self.prompts or self.box:
            if self.prompt_frame != self.f:
                self.msg.setText(
                    f"请返回第 {self.prompt_frame} 帧修改提示，或清空后重新标记"
                )
                return False
        self.prompt_frame = self.f
        self.lo.setValue(self.f)
        return True

    def clear_prompts(self):
        self.box = None
        self.prompts = []
        self.canvas.update()

    def segment(self):
        lo, hi = self.lo.value(), self.hi.value()
        if lo > hi:
            self.msg.setText("分析起帧不能晚于末帧")
            return
        mode = self.ai.currentData()
        if mode == "object" and (self.prompts or self.box) and self.prompt_frame != lo:
            self.msg.setText(
                f"请将起帧改回标记所在的第 {self.prompt_frame} 帧，或清空提示后重新标记"
            )
            return
        opts = options(self.w)
        if mode != "cloud":
            opts.pop("cloud", None)
        if mode == "cloud":
            api = opts.get("cloud")
            if not api or not self.prompt.text().strip():
                self.msg.setText("请先配置视觉服务并输入目标描述")
                return
            if (
                QMessageBox.question(
                    self,
                    "确认上传单帧",
                    f"向 {api.base} 的 {api.model} 发送工程第 {lo} 帧的素材画面和文字指令。可能产生费用。第 {lo}–{hi} 帧在本机分割。继续？",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                != QMessageBox.Yes
            ):
                return
        reuse = self.reuse.isChecked()
        if reuse and (self.current() or {}).get("type") != "ai":
            self.msg.setText("请在蒙版页选中已有智能蒙版")
            return
        opts.update(
            points=deepcopy(self.prompts),
            box=self.box,
            portrait=mode == "person",
            prompt=self.prompt.text(),
            existing=self.current() if reuse else None,
        )

        def ready(m):
            index = self.list.currentIndex()
            if reuse:
                self.masks[index] = m
            else:
                self.masks.append(m)
                index = len(self.masks) - 1
            self.load_masks(index)
            self.tabs.setCurrentIndex(0)
            self.clock.setValue(lo)
            self.result.setChecked(True)
            self.msg.setText(
                f"{m['model']} · 已完成 {len(m['frames'])} 个源帧，应用后写入工程"
            )

        self.run(
            lambda p, c: jobs.segment(self.doc, self.index, lo, hi, p, c, **opts), ready
        )

    def running(self, busy):
        for b in (self.progress, self.pause, self.stop):
            b.setVisible(busy)
        for b in (
            self.tabs,
            self.clock,
            self.slider,
            self.range,
            self.result,
            self.save,
            self.rejectBtn,
            self.prev,
            self.next,
        ):
            b.setEnabled(not busy)
        self.pause.setText("暂停")
        self.progress.setRange(0, 0)
        self.update_save()

    def run(self, fn, done):
        if self.task:
            return
        self.running(True)
        job = self.task = jobs.Job(self, fn)
        self.msg.setText("正在分析 · " + Path(self.c["path"]).name[:22])
        job.progress.connect(self.report)
        job.paused.connect(self.confirm_pause)
        job.failed.connect(self.msg.setText)
        job.done.connect(done)
        job.finished.connect(self.end_task)
        job.start()

    def confirm_pause(self):
        if self.task and not self.task.resume.is_set():
            self.pause.setText("继续")
            self.msg.setText("已暂停 · 保留当前进度")

    def report(self, n, total):
        self.progress.setRange(0, total)
        self.progress.setValue(n)
        self.progress.setFormat("%v / %m 帧")

    def end_task(self):
        self.task.deleteLater()
        self.task = None
        self.running(False)

    def paused(self):
        if not self.task:
            return
        pause = self.task.resume.is_set()
        if pause:
            self.task.resume.clear()
        else:
            self.task.resume.set()
        self.pause.setText("撤销暂停请求" if pause else "暂停")
        self.msg.setText("已请求暂停 · 当前帧完成后生效" if pause else "正在分析…")

    def cancel_task(self):
        if self.task:
            self.task.requestInterruption()
            self.task.resume.set()
            self.msg.setText("正在停止当前任务…")

    def seek(self, value):
        # Controls are disabled during analysis. Completion may select a frame
        # before QThread.finished arrives, so keep both frame readouts in sync.
        self.f = value
        self.slider.setValue(value)
        self.read_keyframes()
        self.sync_values()
        self.locate()
        self.render()

    def read_keyframes(self):
        for m in self.masks:
            if m.get("keys"):
                vals = masking.at_frame(m, self.at())
                for k in (*self.fields, "points"):
                    if k in vals:
                        m[k] = deepcopy(vals[k])

    def update_save(self):
        valid = self.ready and self.task is None
        if valid:
            try:
                ops = self.operations()
                valid = bool(ops)
                if valid and self.page() == 0:
                    for m in self.masks:
                        if (
                            m["type"] in ("pen", "free")
                            and len(m.get("points", [])) < 3
                        ):
                            valid = False
                            break
            except ValueError:
                valid = False
        self.save.setEnabled(valid)

    def render(self):
        self.ready = False
        self.save.setEnabled(False)
        self.caption.setText(
            ("工程合成" if self.result.isChecked() else "素材画面")
            + f"   ·   第 {self.f} 帧"
        )
        self.sequence += 1
        self.w.cancel("studioView")
        self.timer.start(70)

    def operations(self, preview=False):
        ops = []
        for uid, t in self.trackers.items():
            if self.c.get("trackers", {}).get(uid) != t:
                ops.append((self.index, "tracker", dict(tracker=uid, value=t)))
        masks = deepcopy(self.masks)
        # Scrubbing only changes the displayed values. Never write interpolated
        # samples over the stored defaults for fully keyed properties.
        for m in masks:
            keys = m.get("keys")
            if keys:
                first = keys[min(keys, key=int)]
                for k in (*self.fields, "points"):
                    if all(k in v for v in keys.values()):
                        m[k] = deepcopy(first[k])
            if not preview:
                m.pop("alpha", None)
        if masks != self.c.get("masks", []):
            ops.append((self.index, "masks", dict(value=masks)))
        target = self.dest.currentData()
        if target != "none":
            if not self.track():
                raise ValueError("请先完成追踪")
            if target == "null":
                k = max(x["track"] for x in self.doc) + 1
                while k in self.w.line.locked:
                    k += 1
                if k > core.track_count(self.doc):
                    raise ValueError("请先添加未锁定的上方轨道")
                target = len(self.doc)
                ops.append(
                    (
                        0,
                        "layer",
                        dict(
                            track=k,
                            start=self.begin,
                            length=self.c["length"],
                            kind="null",
                        ),
                    )
                )
            channels = [
                k for k, b in zip(motion.CHANNELS, self.channels) if b.isChecked()
            ]
            ops.append(
                (
                    target,
                    "bind",
                    dict(
                        frame=self.f,
                        target=self.index,
                        tracker=self.tracker.currentData(),
                        channels=channels,
                        keep=self.keep.isChecked() and target != len(self.doc),
                    ),
                )
            )
            if self.bake.isChecked():
                ops.append((target, "bake", {}))
        return ops

    def fetch(self):
        seq = self.sequence

        def receive(data):
            if seq != self.sequence:
                return
            img = QImage.fromData(data)
            if img.isNull():
                self.msg.setText("预览未完成")
                return
            self.canvas.img = img
            self.ready = True
            self.update_save()
            if not self.result.isChecked():
                self.locate()
            self.canvas.update()

        try:
            doc = self.doc
            if self.result.isChecked():
                ops = self.operations(True)
                if ops:
                    doc = core.edit(doc, "studio", operations=ops)
            args = core.command(
                doc,
                "-",
                540,
                self.f,
                1,
                matte_source=None if self.result.isChecked() else self.index,
            )
            self.w.job("studioView", args, receive, self.msg.setText)
        except (ValueError, OSError) as e:
            self.msg.setText(str(e))

    def commit(self):
        if self.task or self.doc is not self.w.d:
            return
        try:
            ops = self.operations()
            if not ops:
                self.msg.setText("请先添加蒙版、分析轨迹或选择应用目标")
                return
            core.edit(self.doc, "studio", operations=ops)
            if self.w.apply("studio", operations=ops):
                self.accept()
        except (ValueError, OSError) as e:
            self.msg.setText(str(e))

    def cleanup(self):
        self.timer.stop()
        self.w.cancel("studioView")

    def reject(self):
        if self.task:
            self.cancel_task()
        elif self.canvas.drag:
            self.canvas.cancel()
        else:
            super().reject()
