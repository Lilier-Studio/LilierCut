"""Advanced inspector pages share one unapplied grade, rendered by the export graph."""

from PySide6.QtCore import Qt, QTimer, QPointF, QEvent
from PySide6.QtGui import QColor, QPainter, QPen, QImage
from PySide6.QtWidgets import QHBoxLayout, QGridLayout, QSlider, QWidget, QSizePolicy
from ai_ui import text
from basics_ui import number
from grade_ui import ColorWheel
from workspace import Choice, Check, FocusedButton, label
from tool_rail import Form, Navigation
from speech_ui import run_task
from rail_files import FileStep
import canvas
import core
import finishing as fx
import theme
import video_analysis

SECTIONS = ("明暗", "HSL", "曲线", "色轮", "局部", "匹配")
TABS = ("基础", "专业", "画质", "人像")


def action(title, callback):
    obj = FocusedButton(title)
    obj.clicked.connect(callback)
    return obj


class CurvePlot(QWidget):
    def __init__(self, page):
        super().__init__()
        self.page = page
        self.setAccessibleName("曲线控制点，也可用下方五个数值框调整")
        self.setMinimumHeight(66)
        self.setMaximumHeight(154)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setFocusPolicy(Qt.StrongFocus)
        self.point = None

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.fillRect(self.rect(), QColor(theme.FIELD))
            p.setRenderHint(QPainter.Antialiasing)
            margin = round(self.width() * .1)
            p.translate(margin,8)
            w,h=self.width()-2*margin,self.height()-16
            p.setPen(QColor(theme.GRID))
            for i in range(5):
                p.drawLine(round(w * i / 4), 0, round(w * i / 4), h)
                p.drawLine(0, round(h * i / 4), w, round(h * i / 4))
            points = [
                QPointF(w * j / 4, h * (1 - field.value() / 100))
                for j, field in enumerate(self.page.knobs)
            ]
            color = QColor(
                (theme.LIGHT, theme.ERROR, theme.READY, theme.SKY)[
                    self.page.selector.currentIndex()
                ]
            )
            p.setPen(QPen(color, 2))
            for a, b in zip(points, points[1:]):
                p.drawLine(a, b)
            p.setBrush(QColor(theme.INK))
            for pt in points:
                p.drawEllipse(pt, 4, 4)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            j = max(
                0, min(4, round((event.position().x() - self.width()*.1)*5/self.width()))
            )
            self.point = self.page.knobs[j]
            self.saved = self.point.value()
            self.mouseMoveEvent(event)

    def mouseMoveEvent(self, event):
        if self.point is not None:
            self.point.setValue(
                round(100 * (1 - (event.position().y() - 8) / (self.height() - 16)))
            )

    def mouseReleaseEvent(self, event):
        self.mouseMoveEvent(event)
        self.point = None

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape and self.point is not None:
            self.point.setValue(self.saved)
            self.point = None
        else:
            super().keyPressEvent(event)


class RangeWheel(ColorWheel):
    def __init__(self, page):
        super().__init__(page.w)
        self.page = page
        self.setFixedSize(112, 112)
        self.setAccessibleName("色调分区色轮")
        self.setToolTip("左右调色相，上下调强度，Esc 取消拖动")
        self.origin = None

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.origin = (self.hue, self.saturation)
            self.pick(event.position())

    def edit(self, hue, saturation):
        self.page.knobs[0].setValue(hue)
        self.page.knobs[1].setValue(round(saturation / 2))

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape and self.origin:
            self.edit(*self.origin)
            self.origin = None
        elif event.key() in (Qt.Key_Up, Qt.Key_Down):
            self.edit(
                self.hue, self.saturation + (2 if event.key() == Qt.Key_Up else -2)
            )
        else:
            super().keyPressEvent(event)


class FinishPage(Form):
    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        self.w = panel.w
        self.fields = {}
        self.doc = None
        self.index = -1
        self.values = {}
        self.at = None
        self.data = None
        self.target = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.preview)
        self.nav = Navigation()
        self.nav.setAccessibleName("专业调色工具")
        for name in SECTIONS:
            self.nav.addTab(name)
        self.outer.insertWidget(0, self.nav)
        self.nav.currentChanged.connect(self.build)
        self.reset = action("重置本页", self.clear)
        self.reset.setToolTip("重置当前页或当前选中的通道")
        self.compare = FocusedButton("按住对比")
        self.compare.pressed.connect(lambda: self.display(None))
        self.compare.released.connect(lambda: self.display(self.data))
        self.actions.addWidget(self.reset)
        self.actions.addWidget(self.compare)
        self.applyBtn = action("应用", self.submit)
        self.applyBtn.setObjectName("primary")
        self.actions.setSpacing(3)
        self.analyze = action("分析片段", self.track)
        self.analyze.setObjectName("primary")
        self.analyze.setToolTip("分析源片段的运动、亮度和主体位置")
        self.analyze.hide()
        self.footer()
        self.actions.addWidget(self.analyze)
        self.status.setMinimumHeight(19)
        self.tab = 0
        self.serial = 0
        self.active = False
        self.nav.installEventFilter(self)

    def eventFilter(self, obj, event):
        if (
            obj is self.nav
            and event.type() == QEvent.KeyPress
            and event.key() == Qt.Key_Escape
        ):
            self.reject()
            return True
        return super().eventFilter(obj, event)

    def visibility(self, visible):
        self.active = visible
        if not visible:
            self.stop()
        elif self.tab:
            self.change()

    def bind(self, clip, editable):
        changed = (
            self.doc is not self.w.d
            or self.index != self.w.i
            or (editable and not self.isEnabled())
        )
        if changed or not editable:
            self.dispose()
            self.doc, self.index = self.w.d, self.w.i
            self.restore()
        ok = bool(
            editable and clip and clip["kind"] in ("video", "image", "adjustment")
        )
        self.setEnabled(ok)
        if self.tab and changed and ok:
            self.build()

    def restore(self):
        self.values = dict(fx.DEFAULT)
        if self.doc and 0 <= self.index < len(self.doc):
            self.values.update(self.doc[self.index].get("finish", {}))
        self.target = canvas.aspect(self.doc)

    def switch(self, tab):
        self.tab = tab
        self.stop()
        if self.child:
            self.pop()
        if tab and self.isEnabled():
            self.build()

    def add(self, obj):
        self.form.addWidget(obj)
        return obj

    def combo(self, title, options):
        obj = Choice()
        obj.addItems(options)
        obj.setAccessibleName(title)
        self.add(obj)
        return obj

    def slider(self, key, title, unit=""):
        lo, hi, _ = fx.LIMITS[key]
        row = QHBoxLayout()
        row.setSpacing(5)
        desc = label(title, "muted")
        desc.setFixedWidth(55)
        row.addWidget(desc)
        bar = QSlider(Qt.Horizontal)
        bar.setAccessibleName(title)
        bar.setRange(lo, hi)
        bar.setMinimumWidth(35)
        bar.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        field = number(title, lo, hi, self.values[key], unit)
        field.setFixedWidth(78)
        bar.setValue(field.value())
        bar.valueChanged.connect(field.setValue)
        field.valueChanged.connect(bar.setValue)
        field.valueChanged.connect(lambda v: self.update_value(key, v))
        self.fields[key] = field
        self.lines[key] = (desc, bar, field)
        row.addWidget(bar, 1)
        row.addWidget(field)
        self.form.addLayout(row)
        return field

    def check(self, key, title):
        obj = self.add(Check(title))
        obj.setChecked(bool(self.values[key]))
        obj.toggled.connect(lambda on: self.update_value(key, int(on)))
        self.fields[key] = obj
        return obj

    def choose(self, title, options):
        self.selector = self.combo(title, options)
        self.selector.setCurrentIndex(self.panel.indices.get(self.section, 0))

        def change(i):
            self.panel.indices[self.section] = i
            self.build()

        self.selector.currentIndexChanged.connect(change)
        return self.selector.currentIndex()

    def build(self, *_):
        if not self.tab or not self.doc or not self.isEnabled():
            return
        old = self.scroll.takeWidget()
        old.deleteLater()
        content = QWidget()
        from PySide6.QtWidgets import QVBoxLayout

        self.form = QVBoxLayout(content)
        self.form.setContentsMargins(0, 1, 4, 3)
        self.form.setSpacing(4)
        self.fields = {}
        self.lines = {}
        self.knobs = []
        self.nav.setVisible(self.tab == 1)
        self.section = (
            SECTIONS[self.nav.currentIndex()] if self.tab == 1 else TABS[self.tab]
        )
        c = self.doc[self.index]
        if self.section == "明暗":
            if c["kind"] != "adjustment":
                self.add(
                    action("自动调色 · 分析当前源帧", lambda: self.analyze_color(None))
                )
            for k, name in fx.BASE.items():
                self.slider(k, name, "" if k != "ev" else " 级")
            self.fields["ev"].setToolTip("每级为 0.1 EV")
        elif self.section == "HSL":
            i = self.choose("分色范围", fx.BANDS)
            for k, name in zip("hsl", ("色相", "饱和度", "明度")):
                self.slider(k + str(i), name)
            self.add(text("调整所选颜色及其邻近色，其他色段保持原有设置。", "muted"))
        elif self.section == "曲线":
            i = self.choose("曲线通道", fx.CHANNELS)
            self.plot = CurvePlot(self)
            self.form.addWidget(self.plot, 1)
            grid = QGridLayout()
            grid.setHorizontalSpacing(2)
            grid.setVerticalSpacing(1)
            grid.setAlignment(Qt.AlignTop)
            for j in range(5):
                k = f"c{i}{j}"
                field = number(f"{j * 25}% 输入的输出值", 0, 100, self.values[k])
                field.compact()
                field.setMinimumWidth(36)
                field.valueChanged.connect(lambda v, key=k: self.update_value(key, v))
                self.knobs.append(field)
                self.fields[k] = field
                grid.addWidget(label(f"{j * 25}%", "data"), 0, j, Qt.AlignCenter)
                grid.addWidget(field, 1, j)
            self.form.addLayout(grid)
        elif self.section == "色轮":
            i = self.choose("明度分区", fx.RANGES)
            self.wheel = RangeWheel(self)
            self.form.addWidget(self.wheel, 0, Qt.AlignCenter)
            self.knobs = [
                self.slider("angle" + str(i), "色相", "°"),
                self.slider("power" + str(i), "强度", "%"),
            ]
            self.wheel.sync(self.knobs[0].value(), 2 * self.knobs[1].value())
        elif self.section == "局部":
            self.slider("localLight", "明暗")
            self.slider("localSat", "饱和度")
            self.check("protect", "保护肤色")
            self.check("sample", "限制色相范围")
            self.slider("keyHue", "中心色相", "°")
            self.slider("width", "半宽", "°")
            self.check("area", "限制椭圆区域")
            for k, name in zip(("cx", "cy", "radius"), ("中心 X", "中心 Y", "半径")):
                self.slider(k, name, "%")
        elif self.section == "匹配":
            self.add(text("参考图像或视频首帧", "section"))
            self.add(action("选择参考文件", self.browse))
            self.slider("mix", "仿色强度", "%").setToolTip(
                "匹配参考画面的亮度和色彩分布"
            )
            self.add(
                text("使用当前源帧匹配参考画面，只在工程中保存颜色参数。", "muted")
            )
            content.setEnabled(c["kind"] != "adjustment")
        elif self.section == "画质":
            self.slider("noise", "视频降噪", "%")
            self.slider("detail", "超清细节", "%")
            if c["kind"] == "video":
                self.check("flow", "光流补帧 · 低帧率 / 匀速慢放")
                self.slider("shake", "防抖强度", "%")
                self.slider("flicker", "去频闪", "%")
            if c["kind"] != "adjustment":
                self.check("follow", "智能构图 · 跟随主体")
                self.aspect = self.combo(
                    "目标工程画幅", ["工程画幅    " + key for key in canvas.ASPECTS]
                )
                self.aspect.setCurrentIndex(list(canvas.ASPECTS).index(self.target))
                self.aspect.currentIndexChanged.connect(self.set_aspect)
                self.aspect.setEnabled(not self.w.nested)
                self.aspect.setVisible(bool(self.values["follow"]))
                self.aspect.setToolTip("改变画幅影响整个工程，主体跟随只作用于本片段。")
                self.fields["follow"].setToolTip(self.aspect.toolTip())
                if "track" in self.values:
                    self.add(action("重新分析运动、亮度与主体", self.track))
        elif self.section == "人像":
            self.add(text("人像美容 · 本地处理", "section"))
            self.slider("smooth", "磨皮", "%")
            self.slider("fair", "美白", "%")
            self.slider("rosy", "红润", "%")
            self.slider("mosaic", "马赛克", "%")
            self.check("manual", "手动指定人脸区域")
            for k, name in zip(
                ("faceX", "faceY", "faceSize"), ("中心 X", "中心 Y", "脸宽")
            ):
                self.slider(k, name, "%")
            self.fields["manual"].setToolTip("默认逐帧检测正脸，侧脸可手动定位")
            self.fields["mosaic"].setToolTip("马赛克优先于美容，请逐帧核对遮挡。")
            self.add(text("正脸检测可能漏检，请逐帧核对。", "muted"))
        self.form.addStretch()
        self.scroll.setWidget(content)
        self.toggle_controls()
        self.change()

    def toggle_controls(self):
        for group, keys in (
            ("sample", ("keyHue", "width")),
            ("area", ("cx", "cy", "radius")),
            ("manual", ("faceX", "faceY", "faceSize")),
        ):
            for key in keys:
                if key in self.fields:
                    for widget in self.lines[key]:
                        widget.setVisible(bool(self.values[group]))

    def set_aspect(self, i):
        self.target = list(canvas.ASPECTS)[i]
        self.change()

    def browse(self):
        self.push(
            FileStep(
                self,
                "选择参考图片或视频",
                self.analyze_color,
                (
                    ".png",
                    ".jpg",
                    ".jpeg",
                    ".webp",
                    ".bmp",
                    ".mp4",
                    ".mov",
                    ".mkv",
                    ".avi",
                    ".webm",
                ),
            )
        )

    def analyze_color(self, path):
        c = self.doc[self.index]
        fps = canvas.rate(self.doc)
        at = min(max(self.w.f, c["start"]), c["start"] + c["length"] - 1)
        run_task(
            self,
            "分析色彩分布",
            lambda p, check: video_analysis.color_sample(c, at, fps, path, p, check),
            self.receive,
        )

    def track(self):
        c = self.doc[self.index]
        fps = canvas.rate(self.doc)
        run_task(
            self,
            "分析运动、亮度与主体",
            lambda p, check: video_analysis.analyze(c, fps, p, check),
            self.receive,
        )

    def receive(self, values):
        self.values.update(values)
        self.build()

    def update_value(self, key, v):
        self.values[key] = v
        if key in ("area", "sample", "manual"):
            self.toggle_controls()
        if key == "follow":
            self.aspect.setVisible(bool(v))
            if v:
                self.scroll.ensureWidgetVisible(self.aspect, 0, 6)
        if self.section == "曲线":
            self.plot.update()
        if self.section == "色轮":
            self.wheel.sync(self.knobs[0].value(), 2 * self.knobs[1].value())
        self.change()

    def clear(self):
        for k in self.fields:
            self.values[k] = fx.DEFAULT[k]
        if self.section == "匹配":
            self.values.pop("match", None)
        if self.section == "画质":
            self.target = canvas.aspect(self.doc)
            for k in fx.ANALYSIS:
                self.values.pop(k, None)
        self.build()

    def reject(self):
        self.stop()
        self.restore()
        self.build()
        self.w.line.setFocus()

    def options(self):
        return dict(
            value=fx.compact(self.values),
            aspect=self.target
            if self.values["follow"] and self.target != canvas.aspect(self.doc)
            else None,
        )

    def change(self):
        self.stop()
        self.applyBtn.setEnabled(False)
        self.compare.setEnabled(False)
        self.at = None if self.w.playing else self.w.f
        needs = (
            any(self.values.get(k) for k in fx.TEMPORAL) and "track" not in self.values
        )
        self.analyze.setVisible(needs)
        self.applyBtn.setVisible(not needs)
        if not self.doc or not self.isEnabled():
            return
        c = self.doc[self.index]
        if self.values["flow"] and core.retime.special(c):
            self.status.setText("光流补帧仅支持正放、匀速片段。")
            return
        if self.values["mix"] and "match" not in self.values:
            self.status.setText("请先选择参考文件。")
            return
        if needs:
            self.status.setText("分析后预览，原片保持不变。")
            return
        if (
            self.options()["value"] == c.get("finish", {})
            and not self.options()["aspect"]
        ):
            self.status.setText("调整参数后在监视器预览。")
            return
        if self.w.playing or not c["start"] <= self.at < c["start"] + c["length"]:
            self.status.setText("请暂停并将播放头移到所选片段。")
            return
        self.status.setText("正在合成预览…")
        if self.active:
            self.timer.start(145)

    def preview(self):
        if (
            not self.active
            or not self.isVisible()
            or self.w.d is not self.doc
            or self.w.playing
        ):
            return
        try:
            plan = core.edit(self.doc, "finish", self.index, **self.options())
            args = core.command(plan, "-", 360, self.at, 1)
            serial = self.serial

            def ready(data):
                if self.serial != serial or self.w.playing or self.w.f != self.at:
                    return
                image = QImage.fromData(data)
                if image.isNull():
                    self.failed("")
                    return
                self.data = image
                self.display(image)
                self.applyBtn.setEnabled(True)
                self.compare.setEnabled(True)
                self.status.setText(
                    "草稿预览 · 应用全部调节"
                    if not self.options()["aspect"]
                    else "应用后工程画幅改为 " + self.target
                )

            self.w.job("gradeDraft", args, ready, self.failed)
        except (ValueError, OSError) as error:
            self.failed(str(error))

    def failed(self, message):
        self.status.setText("预览失败，请检查素材或参数")
        self.status.setToolTip(message[-300:])
        self.applyBtn.setEnabled(False)

    def display(self, image):
        self.w.view.gradeImage = image
        self.w.view.update()

    def stop(self):
        self.serial += 1
        self.applyBtn.setEnabled(False)
        self.compare.setEnabled(False)
        self.timer.stop()
        self.w.cancel("gradeDraft")
        self.data = None
        self.display(None)

    def submit(self):
        if (
            self.doc is self.w.d
            and self.index == self.w.i
            and self.applyBtn.isEnabled()
        ):
            if not self.w.apply("finish", **self.options()):
                self.status.setText(self.w.statusBar().currentMessage() or "未应用")

    def showEvent(self, event):
        super().showEvent(event)
        if self.tab:
            self.change()

    def hideEvent(self, event):
        self.stop()
        super().hideEvent(event)

    def dispose(self):
        self.stop()
        super().dispose()
