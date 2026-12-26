from PySide6.QtWidgets import *
from PySide6.QtGui import QColor, QPainter, QPen, QLinearGradient
from PySide6.QtCore import Qt, QRect, QSize
import canvas
import monitor_handles as handles
from core import LIMIT, position, CHANNELS, COLOR_DEFAULTS, track_count
from timeline import Timeline
from curves import edit_interval

from PySide6.QtCore import QEvent, QSignalBlocker, QMimeData, QUrl
from PySide6.QtGui import QIcon, QPixmap, QPalette, QDrag
from pathlib import Path
import math
from theme import (
    STYLE,
    SKY,
    LIGHT,
    FAINT,
    FOCUS,
    frost,
    TEXT,
    MUTED,
    WARN,
    EDGE_COLOR,
    DISABLED,
    BASE,
    BLACK,
    STAGE,
    FIELD,
    INK,
    DARK,
    RAISED,
    PANEL,
    glyph,
    icon,
    font,
)
from timeline import tc
from shortcuts import Shortcuts, ShortcutDialog, tip


def label(text, name):
    l = QLabel(text)
    l.setTextFormat(Qt.PlainText)
    l.setObjectName(name)
    return l


def action(bar, text, command, fn):
    a = bar.addAction(text)
    if command:
        a.setProperty("command", command)
    a.triggered.connect(lambda checked=False: fn())
    return a


def flex(bar):
    spacer = QWidget()
    spacer.setObjectName("spacer")
    spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
    bar.addWidget(spacer)


class Monitor(QWidget):
    def __init__(self, w):
        super().__init__()
        self.w = w
        self.img = None
        self.transitionImage = None
        self.gradeImage = None
        self.origin = None
        self.draft = {}
        self.handle = None
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.ClickFocus)
        self.setMinimumSize(220, 150)
        self.button = QPushButton(icon("import", DARK), "  导入素材", self)
        self.button.setObjectName("primary")
        self.button.setFixedHeight(32)
        self.button.clicked.connect(w.load)
        self.setAccessibleName("节目监视器")

    def canvas(self):
        s = QSize(*canvas.dimensions(self.w.d, 1080)).scaled(
            self.width() - 20, self.height() - 20, Qt.KeepAspectRatio
        )
        return QRect(
            (self.width() - s.width()) // 2,
            (self.height() - s.height()) // 2,
            s.width(),
            s.height(),
        )

    def import_center(self):
        r = self.canvas()
        return (
            r.left() + round(0.33 * r.width())
            if r.width() >= 390 and r.width() > r.height()
            else self.width() // 2
        )

    def align_import(self):
        self.button.adjustSize()
        self.button.move(
            self.import_center() - self.button.width() // 2, self.height() // 2 + 19
        )

    def resizeEvent(self, e):
        self.align_import()

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(BASE))
        r = self.canvas()
        p.fillRect(r, QColor(BLACK))
        if not self.w.d:
            from launch_ui import stage_art

            p.setRenderHint(QPainter.SmoothPixmapTransform)
            cx = self.import_center()
            side = min(r.width(), r.height())
            p.fillRect(r, QColor(STAGE))
            # Keep the artwork square, including when the project is vertical.
            art_rect = QRect(
                r.right() + 1 - side, r.top() + (r.height() - side) // 2, side, side
            )
            art = stage_art(round(side * self.devicePixelRatioF()))
            p.drawImage(art_rect, art)
            shade = QLinearGradient(r.right() + 1 - side, r.top(), r.right(), r.top())
            for x, alpha in (
                ((0, 255), (0.20, 230), (0.7, 154), (1, 118))
                if cx != self.width() // 2
                else ((0, 255), (0.50, 232), (1, 200))
            ):
                color = QColor(STAGE)
                color.setAlpha(alpha)
                shade.setColorAt(x, color)
            p.fillRect(r, shade)
            if r.height() > side:
                fade = QLinearGradient(0, art_rect.top(), 0, art_rect.bottom())
                for at, opacity in [(0, 255), (0.32, 0), (0.68, 0), (1, 255)]:
                    color.setAlpha(opacity)
                    fade.setColorAt(at, color)
                p.fillRect(art_rect, fade)
            p.drawPixmap(cx - 20, self.height() // 2 - 62, glyph("logo", size=40))
            p.setPen(QColor(FAINT))
            p.setFont(font(13))
            p.drawText(
                self.rect().translated(cx - self.width() // 2, -3),
                Qt.AlignCenter,
                "拖入视频、图片或音频",
            )
        elif self.transitionImage is not None:
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawImage(r, self.transitionImage)
        elif self.gradeImage is not None and not self.w.playing:
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            size=self.gradeImage.size().scaled(self.width()-20,self.height()-20,Qt.KeepAspectRatio)
            rect=QRect(0,0,size.width(),size.height())
            rect.moveCenter(self.rect().center())
            p.fillRect(self.rect(),QColor(BASE))
            p.drawImage(rect,self.gradeImage)
        elif self.img is not None:
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            size = self.img.size().scaled(r.size(), Qt.KeepAspectRatio)
            target = QRect(0, 0, size.width(), size.height())
            target.moveCenter(r.center())
            p.drawImage(target, getattr(self, "hover_fx", None) or self.img)
        if self.guides():
            handles.draw(self, p, self.w.d[self.w.i])
        elif self.origin:
            p.setPen(QPen(QColor(SKY), 1, Qt.DashLine))
            p.drawRect(r.adjusted(0, 0, -1, -1))

    def guides(self):
        w = self.w
        return (
            self.gradeImage is None
            and w.guides.isChecked()
            and w.guides.isEnabled()
            and not w.playing
            and w.d
            and w.d[w.i]["start"] <= w.f < w.d[w.i]["start"] + w.d[w.i]["length"]
        )

    def mousePressEvent(self, e):
        w = self.w
        if (
            e.button() != Qt.LeftButton
            or self.gradeImage is not None
            or not w.d
            or len(w.selection()) > 1
            or (
                not self.guides() and not self.canvas().contains(e.position().toPoint())
            )
        ):
            return
        c = w.d[w.i]
        if (
            c["track"] in w.line.locked
            or c["kind"] in ("audio", "sound")
            or not c["start"] <= w.f < c["start"] + c["length"]
        ):
            return
        if w.playing:
            w.seek(w.f)
        self.handle = handles.hit(self, c, e.position()) if self.guides() else None
        self.draft = {}
        self.origin = (e.position(), c)
        self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, e):
        if not self.origin:
            if self.guides():
                op = handles.hit(self, self.w.d[self.w.i], e.position())
                self.setCursor(
                    {
                        "scale": Qt.SizeFDiagCursor,
                        "angle": Qt.CrossCursor,
                        "motion": Qt.OpenHandCursor,
                    }[op]
                )
            else:
                self.unsetCursor()
            return
        if self.handle:
            self.draft = handles.drag(self, e.position())
            self.update()
            return
        pos, c = self.origin
        delta = (e.position() - pos) * (
            canvas.dimensions(self.w.d, 1080)[1] / self.canvas().height()
        )
        x, y = position(c, self.w.f)
        self.w.moveClip(
            merge=c,
            x=max(-4000, min(4000, round(x + delta.x()))),
            y=max(-4000, min(4000, round(y + delta.y()))),
        )

    def cancel_gesture(self):
        self.origin = self.handle = None
        self.draft = {}
        self.unsetCursor()
        self.update()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape and self.handle:
            self.cancel_gesture()
            return
        super().keyPressEvent(e)

    def focusOutEvent(self, e):
        if self.handle:
            self.cancel_gesture()
        super().focusOutEvent(e)

    def mouseReleaseEvent(self, e):
        patch = (
            self.draft
            if (
                self.handle
                and self.origin
                and self.w.d
                and self.w.d[self.w.i] is self.origin[1]
                and self.guides()
            )
            else {}
        )
        self.cancel_gesture()
        if patch:
            self.w.moveClip(**patch)


class GlassBar(QToolBar):
    def paintEvent(self, event):
        if self.objectName() in ("main", "transport"):
            with QPainter(self) as p:
                frost(p, self.rect(), self.objectName())
        super().paintEvent(event)


class ProjectTitle(QLabel):
    """Center on the window axis, bounded by the actual command groups."""

    def __init__(self):
        super().__init__()
        self.setObjectName("section")
        self.setTextFormat(Qt.PlainText)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.setMinimumWidth(1)

    def paintEvent(self, event):
        metrics = self.fontMetrics()
        title = metrics.elidedText(
            self.text(), Qt.ElideMiddle, max(0, self.width() - 16)
        )
        width = metrics.horizontalAdvance(title)
        axis = self.parentWidget().width() // 2 - self.x()
        x = max(8, min(axis - width // 2, self.width() - width - 8))
        with QPainter(self) as p:
            p.setPen(QColor(TEXT))
            p.drawText(
                self.rect().adjusted(x, 0, 0, 0), Qt.AlignVCenter | Qt.AlignLeft, title
            )


class GlassPanel(QWidget):
    def __init__(self, layer):
        super().__init__()
        self.layer = layer
        self.setProperty("glass", True)

    def paintEvent(self, event):
        with QPainter(self) as p:
            frost(p, self.rect(), self.layer)


def toolbar():
    bar = GlassBar()
    bar.setIconSize(QSize(16, 16))
    bar.setMovable(False)
    return bar


def tool(bar, symbol, name, key, fn, with_text=False, primary=False):
    a = action(bar, name, key, fn)
    a.setIcon(
        icon(
            symbol,
            DARK
            if primary
            else FAINT
            if bar.objectName() in ("main", "transport")
            else TEXT,
        )
    )
    b = bar.widgetForAction(a)
    b.setAccessibleName(name)
    b.setFocusPolicy(Qt.StrongFocus)
    if with_text:
        b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
    if primary:
        b.setObjectName("primary")
    return a


def stack(layer=None):
    box = GlassPanel(layer) if layer else QWidget()
    layout = QVBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)
    return box, layout


def button(symbol, name, fn):
    b = QToolButton()
    b.setIcon(icon(symbol))
    b.setAccessibleName(name)
    b.setToolTip(name)
    b.clicked.connect(lambda: fn())
    b.setFocusPolicy(Qt.StrongFocus)
    return b


def picture(symbol, color=FOCUS, size=16):
    pix = QLabel()
    pix.setPixmap(glyph(symbol, color, size))
    pix.setAttribute(Qt.WA_TransparentForMouseEvents)
    return pix


class Header(GlassPanel):
    """Let Qt handle dock dragging and double-clicks in the unused title area."""

    def __init__(self, title, symbol, dock=None, tools=None):
        super().__init__("header")
        self.setObjectName("header")
        self.setAttribute(Qt.WA_StyledBackground)
        row = QHBoxLayout(self)
        row.setContentsMargins(9, 0, 3, 0)
        row.setSpacing(4)
        row.addWidget(picture(symbol))
        text = label(title, "title")
        text.setAttribute(Qt.WA_TransparentForMouseEvents)
        row.addWidget(text)
        self.setFixedHeight(32 if tools else 28)
        if tools:
            row.addSpacing(8)
            row.addWidget(tools, 1)
        else:
            row.addStretch()
        if dock:
            row.addWidget(
                button(
                    "float",
                    "切换浮动与停靠",
                    lambda: dock.setFloating(not dock.isFloating()),
                )
            )
            row.addWidget(button("close", "隐藏" + title, dock.close))
            dock.setTitleBarWidget(self)
        else:
            self.formatInfo = label("16:9     /     30 fps", "data")
            row.addWidget(self.formatInfo)


class Choice(QComboBox):
    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        p.drawPixmap(
            self.width() - 17, (self.height() - 14) // 2, glyph("down", MUTED, 14)
        )


class Check(QCheckBox):
    def event(self, event):
        if event.type() == QEvent.ShortcutOverride and event.key() == Qt.Key_Space:
            event.accept()
            return True
        return super().event(event)

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.isChecked():
            option = QStyleOptionButton()
            self.initStyleOption(option)
            r = self.style().subElementRect(QStyle.SE_CheckBoxIndicator, option, self)
            p = QPainter(self)
            p.drawPixmap(r, glyph("check", DARK, 14))


class FocusedButton(QPushButton):
    def event(self, event):
        # A focused button owns Space before the window's playback shortcut.
        if event.type() == QEvent.ShortcutOverride and event.key() == Qt.Key_Space:
            event.accept()
            return True
        return super().event(event)


class KeyButton(QToolButton):
    def __init__(self, w, channel):
        super().__init__()
        self.setFocusPolicy(Qt.StrongFocus)
        self.setFixedSize(26, 26)
        self.setAccessibleName(CHANNELS[channel] + "关键帧")
        self.setIcon(icon("key", FOCUS))

        def toggle():
            w.choose_channel(channel)
            w.toggleKey()

        def menu_at(pos):
            if w.playing:
                w.seek(w.f)
            w.choose_channel(channel)
            menu = QMenu(self)
            w.line.key_commands(menu)
            menu.exec(
                self.mapToGlobal(
                    pos if self.rect().contains(pos) else self.rect().center()
                )
            )
            menu.deleteLater()

        self.clicked.connect(toggle)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(menu_at)

    def event(self, event):
        if event.type() == QEvent.ShortcutOverride and event.key() == Qt.Key_Space:
            event.accept()
            return True
        return super().event(event)


class Number(QSpinBox):
    """Keep the unit visible and out of the editable, selectable digits."""

    def __init__(self):
        super().__init__()
        self.dragStart = None
        self.setFocusPolicy(Qt.StrongFocus)
        self.setKeyboardTracking(False)
        self.setAlignment(Qt.AlignRight)
        self.setFixedHeight(24)

    def compact(self):
        self.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.setProperty("compact", True)

    def set_unit(self, unit):
        self.setProperty("unit", unit)
        self.lineEdit().setTextMargins(0, 0, 17, 0)
        self.setAccessibleDescription(
            "单位 " + unit + "。方向键或滚轮微调，Shift 加方向键调整 10 个单位。"
        )

    def paintEvent(self, event):
        super().paintEvent(event)
        opt = QStyleOptionSpinBox()
        self.initStyleOption(opt)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        compact = self.buttonSymbols() == QAbstractSpinBox.NoButtons
        unit_right = self.width() - 3
        for control, flag, direction in (
            (QStyle.SC_SpinBoxUp, QAbstractSpinBox.StepEnabledFlag.StepUpEnabled, -1),
            (
                QStyle.SC_SpinBoxDown,
                QAbstractSpinBox.StepEnabledFlag.StepDownEnabled,
                1,
            ),
        ):
            if compact:
                break
            rect = self.style().subControlRect(QStyle.CC_SpinBox, opt, control, self)
            unit_right = rect.left()
            enabled = self.isEnabled() and bool(opt.stepEnabled & flag)
            color = (
                LIGHT
                if enabled and opt.activeSubControls & control
                else MUTED
                if enabled
                else EDGE_COLOR
            )
            if (
                enabled
                and opt.activeSubControls & control
                and opt.state & QStyle.State_Sunken
            ):
                color = DARK
            p.setPen(QPen(QColor(color), 1.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            x, y = rect.center().x(), rect.center().y()
            p.drawLine(x - 3, y - direction, x, y + direction * 2)
            p.drawLine(x, y + direction * 2, x + 3, y - direction)
        if unit := self.property("unit"):
            p.setFont(font(12))
            p.setPen(QColor(MUTED if self.isEnabled() else DISABLED))
            p.drawText(
                QRect(unit_right - 17, 0, 16, self.height()), Qt.AlignCenter, unit
            )

    def event(self, event):
        if event.type() == QEvent.ShortcutOverride and event.key() in (
            Qt.Key_Delete,
            Qt.Key_Up,
            Qt.Key_Down,
            Qt.Key_Left,
            Qt.Key_Right,
            Qt.Key_Home,
            Qt.Key_End,
            Qt.Key_Minus,
            Qt.Key_Equal,
            Qt.Key_Escape,
            Qt.Key_Space,
            Qt.Key_S,
            Qt.Key_F,
            Qt.Key_N,
            Qt.Key_BracketLeft,
            Qt.Key_BracketRight,
        ):
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event):
        if event.key() in (
            Qt.Key_Left,
            Qt.Key_Right,
            Qt.Key_Up,
            Qt.Key_Down,
        ) and event.modifiers() in (Qt.NoModifier, Qt.ShiftModifier):
            delta = 1 if event.key() in (Qt.Key_Up, Qt.Key_Right) else -1
            self.stepBy(delta * (10 if event.modifiers() == Qt.ShiftModifier else 1))
            self.selectAll()
            return
        if event.key() == Qt.Key_Escape:
            self.lineEdit().setText(
                self.prefix() + self.textFromValue(self.value()) + self.suffix()
            )
            self.selectAll()
            return
        super().keyPressEvent(event)

    def wheelEvent(self, event):
        # QAbstractSpinBox accumulates partial wheel detents for touchpads.
        if not event.angleDelta().y() or event.modifiers() & Qt.ControlModifier:
            event.ignore()
            return
        self.setFocus(Qt.MouseFocusReason)
        super().wheelEvent(event)
        event.accept()


class ParameterSlider(QSlider):
    """Use the number field as the only edit path, even for a continuous drag."""

    def __init__(self, w, field):
        super().__init__(Qt.Horizontal)
        self.w, self.field = w, field
        self.setAccessibleName(field.accessibleName())
        self.setRange(field.minimum(), field.maximum())
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumWidth(42)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.valueChanged.connect(field.setValue)
        self.sliderPressed.connect(self.begin)
        self.sliderReleased.connect(self.end)
        # The editor blocks field signals while restoring a frame or history.
        field.installEventFilter(self)
        field.valueChanged.connect(self.sync)
        self.sync()

    def sync(self):
        with QSignalBlocker(self):
            self.setValue(self.field.value())
        self.setEnabled(self.field.isEnabled())

    def begin(self):
        if self.w.d:
            self.field.dragStart = self.w.d[self.w.i]

    def end(self):
        self.field.dragStart = None

    def eventFilter(self, obj, event):
        if event.type() == QEvent.EnabledChange:
            self.setEnabled(obj.isEnabled())
        return False

    def event(self, event):
        if event.type() == QEvent.ShortcutOverride and event.key() in (
            Qt.Key_Left,
            Qt.Key_Right,
            Qt.Key_Up,
            Qt.Key_Down,
            Qt.Key_Home,
            Qt.Key_End,
        ):
            event.accept()
            return True
        return super().event(event)


def group(form, symbol, title, extra=None):
    row = QWidget()
    row.setObjectName("group")
    layout = QHBoxLayout(row)
    layout.setContentsMargins(8, 0, 4, 0)
    layout.setSpacing(6)
    layout.addWidget(picture(symbol))
    layout.addWidget(label(title, "section"))
    rule = QFrame()
    rule.setObjectName("groupRule")
    rule.setFixedHeight(1)
    layout.addWidget(rule, 1)
    if extra:
        layout.addWidget(extra)
    row.setFixedHeight(26)
    form.addWidget(row)
    return row


def trim_group(w):
    from core import edit

    if not w.trimGroupBtn.isEnabled() or w.line.drag:
        return
    if w.playing:
        w.seek(w.f)
    ids = sorted(w.selection())
    current = w.d[w.i]
    dlg = QDialog(w)
    dlg.setWindowTitle("整组裁边")
    dlg.setObjectName("trimGroup")
    dlg.setMinimumWidth(344)
    layout = QVBoxLayout(dlg)
    layout.setContentsMargins(16, 16, 16, 16)
    layout.setSpacing(8)
    layout.addWidget(label(f"组 {current['group']}   ·   {len(ids)} 段", "section"))
    layout.addWidget(QLabel("每段边缘移动相同帧数。正数向后，负数向前。"))
    form = QFormLayout()
    form.setSpacing(8)
    fields = {}
    for key, name in (("left_delta", "左边缘"), ("right_delta", "右边缘")):
        field = Number()
        field.setKeyboardTracking(True)
        field.setRange(-9999999, 9999999)
        field.setObjectName(key)
        field.setSuffix(" 帧")
        field.setAccessibleName("整组" + name + "偏移帧数")
        field.setAlignment(Qt.AlignRight)
        form.addRow(name, field)
        fields[key] = field
    layout.addLayout(form)
    status = label("", "section")
    status.setObjectName("trimStatus")
    status.setMinimumHeight(42)
    status.setWordWrap(True)
    layout.addWidget(status)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    ok = buttons.button(QDialogButtonBox.Ok)
    ok.setText("应用裁边")
    ok.setObjectName("trimApply")
    buttons.button(QDialogButtonBox.Cancel).setText("取消")
    buttons.accepted.connect(dlg.accept)
    buttons.rejected.connect(dlg.reject)
    layout.addWidget(buttons)

    def values():
        return {k: field.value() for k, field in fields.items()}

    def update():
        enabled = False
        try:
            args = values()
            after = edit(w.d, "batch", indices=ids, action="trim", **args)[w.i]
            start, length = after["start"], after["length"]
            status.setText(
                f"当前段    {tc(start, w.d)}  –  {tc(start + length - 1, w.d)}\n时长    {current['length']} → {length} 帧"
            )
            enabled = any(args.values())
        except ValueError as e:
            status.setText("无法裁边 · " + str(e))
        ok.setEnabled(enabled)
        for field in fields.values():
            field.setAccessibleDescription(status.text())

    for field in fields.values():
        field.valueChanged.connect(update)
    update()
    fields["left_delta"].setFocus()
    fields["left_delta"].selectAll()
    if dlg.exec() and ok.isEnabled():
        w.apply("trim", **values())
    dlg.deleteLater()


class PasteCheck(Check):
    def hitButton(self, pos):
        return self.rect().contains(pos)


def effect_paste_list(source, rows, enabled, instances):
    import effects
    from core import anchors

    scroll = QScrollArea()
    scroll.setAccessibleName("来源效果，按处理顺序排列")
    scroll.setWidgetResizable(True)
    scroll.setFocusPolicy(Qt.NoFocus)
    content, items = stack()
    items.setContentsMargins(4, 0, 4, 0)
    scroll.setWidget(content)
    for index, row in enumerate(rows):
        spec = effects.BY_ID[row["type"]]
        details = []
        for p in spec.parameters:
            points = anchors(source, effects.channel(row, p))
            if points:
                details.append(f"{len(points)} 个关键帧")
            else:
                details.append(f"{row['params'].get(p.key, p.default)}{p.unit}")
        if not row["enabled"]:
            details.append("已关闭")
        box = PasteCheck("  ·  ".join([f"{index + 1:02}   {spec.name}", *details]))
        box.setObjectName(f"pasteEffect_{index}")
        box.setAccessibleName(box.text())
        box.setMinimumHeight(28)
        box.setEnabled(enabled)
        box.setChecked(enabled)
        if not enabled:
            box.setToolTip("目标包含音频片段，无法粘贴画面效果")
        instances[row["id"]] = box
        items.addWidget(box)
    items.addStretch()
    scroll.setMinimumWidth(content.minimumSizeHint().width() + 24)
    scroll.setFixedHeight(140)
    return scroll


def choose_attributes(w, source, targets):
    import effects
    from core import anchors, attribute_active, supports_attribute

    dialog = QDialog(w)
    dialog.setWindowTitle("粘贴属性")
    dialog.setMinimumWidth(362)
    dialog.setObjectName("pasteAttributes")
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(16, 16, 16, 16)
    layout.setSpacing(8)
    filename = Path(source["path"]).name
    rows = effects.instances(source)
    head = label("", "section")
    width = 376 if rows else 188
    head.setText(
        "来源   " + head.fontMetrics().elidedText(filename, Qt.ElideMiddle, width)
    )
    head.setToolTip(filename)
    top = QHBoxLayout()
    top.setSpacing(24)
    top.addWidget(head, 1)
    top.addWidget(QLabel(f"目标   {len(targets)} 个片段"))
    layout.addLayout(top)
    body = QHBoxLayout()
    body.setSpacing(16)
    layout.addLayout(body)
    left = QVBoxLayout()
    body.addLayout(left)
    checks = {}
    instances = {}

    def toggle_all(boxes):
        checked = not any(b.isChecked() for b in boxes.values())
        for b in boxes.values():
            if b.isEnabled():
                with QSignalBlocker(b):
                    b.setChecked(checked)
        update()

    def selector(boxes):
        button = FocusedButton()
        button.setAutoDefault(False)
        button.setMinimumWidth(64)
        button.clicked.connect(lambda: toggle_all(boxes))
        return button

    def compatible(k):
        return supports_attribute(source, k) and all(
            supports_attribute(c, k) for c in targets
        )

    reset_attrs = selector(checks)
    group(left, "props", "片段属性", reset_attrs)
    grid = QGridLayout()
    grid.setHorizontalSpacing(12)
    grid.setVerticalSpacing(0)
    grid.setContentsMargins(4, 0, 4, 0)
    for j, (k, name) in enumerate(CHANNELS.items()):
        box = PasteCheck(name + (" · 动画" if anchors(source, k) else ""))
        box.setObjectName("attr_" + k)
        box.setMinimumHeight(28)
        box.setAccessibleName(box.text())
        enabled = compatible(k)
        box.setEnabled(enabled)
        box.setChecked(enabled and attribute_active(source, k))
        box.setToolTip("替换目标的" + name if enabled else "源或部分目标不支持" + name)
        checks[k] = box
        grid.addWidget(box, j // 2, j % 2)
    left.addLayout(grid)
    left.addStretch()
    existing = sum(len(c["fx"]) for c in targets)
    fx_enabled = compatible("fx")
    clear = PasteCheck("清空目标效果", dialog)
    clear.setObjectName("attr_fx")
    clear.setMinimumHeight(28)
    clear.setEnabled(not rows and fx_enabled and bool(existing))
    clear.setVisible(False)
    if clear.isEnabled():
        grid.addWidget(clear, 4, 1)
        clear.setVisible(True)

    if rows:
        right = QVBoxLayout()
        body.addLayout(right)
        header = QWidget()
        controls = QHBoxLayout(header)
        controls.setContentsMargins(0, 0, 0, 0)
        mode = Choice()
        mode.setObjectName("pasteEffectMode")
        mode.setAccessibleName("效果粘贴方式")
        mode.addItem("替换已有效果", "replace")
        mode.addItem("追加到末尾", "append")
        controls.addWidget(mode)
        reset_fx = selector(instances)
        reset_fx.setEnabled(fx_enabled)
        controls.addWidget(reset_fx)
        group(right, "fx", "效果", header)
        right.addWidget(effect_paste_list(source, rows, fx_enabled, instances))

    hint = QLabel()
    hint.setObjectName("pasteSummary")
    layout.addWidget(hint)
    layout.addWidget(QLabel("动画按片段起点对齐，保持原帧距。"))
    buttons = QDialogButtonBox(QDialogButtonBox.Cancel | QDialogButtonBox.Ok)
    ok = buttons.button(QDialogButtonBox.Ok)
    ok.setText("粘贴")
    ok.setObjectName("confirm")
    ok.setDefault(True)
    buttons.button(QDialogButtonBox.Cancel).setText("取消")
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)

    def selection():
        channels = [k for k, b in checks.items() if b.isChecked()]
        ids = [uid for uid, b in instances.items() if b.isChecked()]
        if ids:
            return {
                "channels": channels + ["fx"],
                "effect_ids": ids,
                "effect_mode": mode.currentData(),
            }
        return {"channels": channels + (["fx"] if clear.isChecked() else [])}

    def update():
        attrs = sum(b.isChecked() for b in checks.values())
        count = sum(b.isChecked() for b in instances.values())
        reset_attrs.setText("全不选" if attrs else "全选")
        reset_attrs.setAccessibleName(reset_attrs.text() + "片段属性")
        if rows:
            reset_fx.setText("全不选" if count else "全选")
            reset_fx.setAccessibleName(reset_fx.text() + "效果")
            mode.setEnabled(bool(count))
        summary = [f"替换 {attrs} 项属性"] if attrs else []
        if clear.isChecked():
            summary.append(f"清空目标效果（共 {existing} 个）")
        elif count:
            if mode.currentData() == "append":
                summary.append(f"保留已有效果，每段追加 {count} 个效果")
            else:
                summary.append(f"每段应用 {count} 个效果")
                if existing:
                    summary.append(f"将替换原有效果（共 {existing} 个）")
        elif rows and not fx_enabled:
            summary.append("目标包含音频片段，无法粘贴画面效果")
        ok.setEnabled(bool(attrs or count or clear.isChecked()))
        if clear.isChecked() or (
            count and existing and mode.currentData() == "replace"
        ):
            summary[-1] = f'<span style="color:{WARN}">{summary[-1]}</span>'
        hint.setText("  ·  ".join(summary) or "请选择要粘贴的内容")

    if rows:
        mode.currentIndexChanged.connect(update)
    for b in [*checks.values(), *instances.values(), clear]:
        b.toggled.connect(update)
    update()
    next(b for b in checks.values() if b.isEnabled()).setFocus()
    selected = selection() if dialog.exec() and ok.isEnabled() else None
    dialog.deleteLater()
    return selected


def inspector(w):
    w.fields = {}
    panel, outer_panel = stack("inspector")
    w.inspector = QStackedWidget()
    outer_panel.addWidget(w.inspector)
    empty, col = stack()
    group(col, "panel", "工程信息")
    info = QFormLayout()
    info.setContentsMargins(12, 12, 12, 12)
    info.setHorizontalSpacing(28)
    info.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
    info.setVerticalSpacing(10)
    for text, value in [
        ("画幅", "16 : 9"),
        ("帧率", "30 fps"),
        ("轨道", "5"),
        ("时间码", "HH:MM:SS:FF"),
    ]:
        field = label(value, "projectData")
        field.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        field.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        if text == "轨道":
            w.trackInfo = field
        elif text == "帧率":
            w.fpsInfo = field
        elif text == "画幅":
            w.ratioInfo = field
        info.addRow(QLabel(text), field)
    col.addLayout(info)
    col.addStretch()
    hint = label("选择时间轴片段以编辑属性", "count")
    hint.setMargin(8)
    col.addWidget(hint)
    w.inspector.addWidget(empty)
    box, form = stack()
    form.setSpacing(4)
    w.cliptitle = label("", "section")
    w.cliptitle.setMargin(7)
    w.cliptitle.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    page, content = stack()
    content.addWidget(w.cliptitle)
    names = [
        "轨道",
        "起点",
        "源入点",
        "时长",
        "位置 X",
        "位置 Y",
        "缩放",
        "旋转",
        "不透明度",
        "音量",
        *(CHANNELS[k] for k in COLOR_DEFAULTS),
    ]
    for k, name in zip(LIMIT, names):
        s = Number()
        s.setAccessibleName(name)
        a, b = LIMIT[k]
        shift = int(k == "track")
        s.setRange(a + shift, b + shift)
        s.setToolTip(f"{name}    {a + shift} … {b + shift}    Esc 还原")
        s.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        if shift:
            s.setPrefix("T")
        if k in ("x", "y"):
            s.set_unit("px")
        if k in ("length", "src", "start"):
            s.set_unit("帧")
        if k in ("opacity", "scale", "gain", "brightness", "contrast", "saturation"):
            s.set_unit("%")
        if k in ("angle", "hue"):
            s.set_unit("°")
        s.valueChanged.connect(
            lambda v, k=k, shift=shift: (
                w.moveClip(merge=w.fields[k].dragStart, **{k: v})
                if k in ("x", "y") or k in CHANNELS
                else w.apply("set", **{k: v - shift})
            )
        )
        w.fields[k] = s

    w.speed = Number()
    w.speed.setAccessibleName("速度")
    w.speed.setToolTip("速度 25% … 400% · 保持音高，改变时长")
    w.speed.setRange(25, 400)
    w.speed.set_unit("%")
    w.speed.valueChanged.connect(lambda v: w.apply("speed", value=v))
    w.speed.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)

    w.resetSpeed = FocusedButton(icon("reset"), "恢复原速")
    w.resetSpeed.setAccessibleName("恢复片段原速 100%")
    w.resetSpeed.setToolTip("恢复到 100% · 保留源素材范围，片段时长随之变化")

    def reset_speed():
        if w.apply("speed", value=100):
            w.line.setFocus()
            w.note("已恢复原速 100% · " + w.hint("undo", "撤销"))

    w.resetSpeed.clicked.connect(reset_speed)

    w.keyChannel = "motion"
    w.keyButtons = {}

    def add_key(row, channel):
        control = KeyButton(w, channel)
        w.keyButtons[channel] = control
        row.addWidget(control)

    def pair(first, second):
        row = QHBoxLayout()
        row.setContentsMargins(8, 0, 8, 0)
        row.setSpacing(8)
        for key in (first, second):
            if isinstance(key, QWidget):
                row.addWidget(key, 1)
                continue
            field = w.speed if key == "speed" else w.fields[key]
            short = {"src": "入点", "x": "位置 X", "y": "Y"}
            text = QLabel(short.get(key, field.accessibleName()))
            text.setToolTip(field.accessibleName())
            text.setFixedWidth(40 if key == "x" else 12 if key == "y" else 28)
            text.setBuddy(field)
            if first in ("x", "scale"):
                field.compact()
            if first == "x":
                row.addWidget(text)
                row.addWidget(field, 1)
            else:
                cell = QHBoxLayout()
                cell.setSpacing(4)
                cell.addWidget(text)
                cell.addWidget(field, 1)
                if first == "scale":
                    add_key(cell, key)
                row.addLayout(cell, 1)
        if first == "x":
            add_key(row, "motion")
        form.addLayout(row)

    w.timeButton = FocusedButton("时间调整…")
    w.timeButton.clicked.connect(w.timeAction.trigger)
    group(form, "timeline", "片段", w.timeButton)
    pair("track", "start")
    pair("src", "length")
    pair("speed", w.resetSpeed)
    w.resetBtn = button(
        "reset",
        "重置位置、锚点、缩放、旋转和不透明度及其关键帧",
        lambda: w.apply("clear_motion", x=0, y=0, scale=100, angle=0, opacity=100),
    )
    actions = QWidget()
    bar = QHBoxLayout(actions)
    bar.setContentsMargins(0, 0, 0, 0)
    bar.setSpacing(4)
    w.frameButton = FocusedButton("裁剪与翻转…")
    w.frameButton.clicked.connect(w.frameAction.trigger)
    bar.addWidget(w.frameButton)
    bar.addWidget(w.resetBtn)
    group(form, "transform", "变换", actions)
    w.parameters, params = stack()
    outer = form
    form = params
    form.setSpacing(4)
    pair("x", "y")
    pair("scale", "angle")
    w.pivot = []
    for axis in ("X", "Y"):
        field = Number()
        field.compact()
        field.setRange(-4000, 4000)
        field.set_unit("px")
        field.setAccessibleName("锚点 " + axis)
        field.setToolTip("相对未变换画面中心的锚点 " + axis + " · 影响缩放与旋转")
        field.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        field.valueChanged.connect(
            lambda _: w.apply("anchor", x=w.pivot[0].value(), y=w.pivot[1].value())
        )
        w.pivot.append(field)
    row = QHBoxLayout()
    row.setContentsMargins(8, 0, 8, 0)
    row.setSpacing(8)
    for field in w.pivot:
        cell = QHBoxLayout()
        cell.setSpacing(4)
        name = QLabel(field.accessibleName())
        name.setFixedWidth(40)
        name.setBuddy(field)
        cell.addWidget(name)
        cell.addWidget(field, 1)
        row.addLayout(cell, 1)
    form.addLayout(row)

    def level(key):
        row = QHBoxLayout()
        row.setContentsMargins(8, 0, 8, 0)
        row.setSpacing(8)
        field = w.fields[key]
        name = QLabel(field.accessibleName())
        name.setFixedWidth(54)
        name.setBuddy(field)
        row.addWidget(name)
        field.slider = ParameterSlider(w, field)
        row.addWidget(field.slider, 1)
        field.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        field.compact()
        field.setFixedWidth(76)
        row.addWidget(field)
        add_key(row, key)
        form.addLayout(row)

    level("opacity")
    form = outer
    form.addWidget(w.parameters)
    w.maskStudio = FocusedButton("蒙版与抠像…")
    group(form, "matte", "蒙版", w.maskStudio)

    def move_key():
        c = w.d[w.i]
        if w.playing:
            w.seek(w.f)
        if w.keySet:
            delta, ok = QInputDialog.getInt(
                w,
                "平移关键帧",
                f"{w.key_description()} · 平移帧数",
                0,
                c["start"] - min(w.keySet),
                c["start"] + c["length"] - 1 - max(w.keySet),
            )
            if ok:
                w.shift_keys(delta)
            return
        frame = w.f
        target, ok = QInputDialog.getInt(
            w,
            "移动关键帧",
            "全部属性的目标工程帧" if w.linkKeys.isChecked() else "目标工程帧",
            frame,
            c["start"],
            c["start"] + c["length"] - 1,
        )
        if not ok:
            return
        if w.linkKeys.isChecked():
            moved = w.apply(
                "key_bundle", action="move", frames=[frame], delta=target - frame
            )
        else:
            moved = w.apply("move_key", frame=frame, to=target, channel=w.keyChannel)
        if moved:
            w.seek(target)
            w.line.follow()

    w.move_key = move_key
    w.fadeButton = FocusedButton("音频淡化…")
    w.fadeButton.clicked.connect(w.fadeAction.trigger)
    w.processButton = FocusedButton("音频处理…")
    w.processButton.clicked.connect(w.processAction.trigger)
    w.stemButton = FocusedButton("人声分离…")
    w.stemButton.clicked.connect(w.stemAction.trigger)
    group(form, "audio", "声音", w.fadeButton)
    processors = QHBoxLayout()
    processors.addWidget(w.processButton)
    processors.addWidget(w.stemButton)
    form.addLayout(processors)
    level("gain")
    form.addStretch()
    w.props = box
    sc = QScrollArea()
    w.propScroll = sc
    w.propsIndex = None
    sc.setWidget(box)
    sc.setWidgetResizable(True)
    content.addWidget(sc, 1)
    content.addSpacing(6)
    w.inspector.addWidget(page)
    w.inspector.setMinimumWidth(282)
    right = w.dock("属性", panel, Qt.RightDockWidgetArea)
    Header("属性", "props", right)
    return right


def add_asset(w, clip):
    path = clip["path"]
    kind = clip["kind"]
    item = QListWidgetItem()
    item.setToolTip(path)
    name = Path(path).name
    desc = {"image": "图片", "audio": "音频", "video": "视频"}[kind]
    if kind != "image":
        desc += "    " + tc(clip["total"], w.d)
    item.setText(name + "\n" + desc)
    item.setIcon(icon(kind, SKY))
    item.setSizeHint(QSize(100, 54))
    w.bin.addItem(item)
    item.setHidden(w.search.text().casefold() not in name.casefold())
    if kind != "audio":
        w.thumbqueue.append((path, item))
        thumbnail(w)


def thumbnail(w):
    if not w.thumbqueue or "thumb" in w.jobs:
        return
    path, item = w.thumbqueue.pop(0)

    def ready(data):
        px = QPixmap()
        if px.loadFromData(data):
            w.thumbs[path] = px
            item.setIcon(QIcon(px))
            w.line.update()
        thumbnail(w)

    w.job(
        "thumb",
        [
            "ffmpeg",
            "-v",
            "error",
            "-threads",
            "1",
            "-i",
            path,
            "-an",
            "-frames:v",
            "1",
            "-vf",
            "scale=160:90:force_original_aspect_ratio=decrease,pad=160:90:(ow-iw)/2:(oh-ih)/2",
            "-f",
            "image2pipe",
            "-vcodec",
            "png",
            "-",
        ],
        ready,
        lambda _: thumbnail(w),
    )


class MediaList(QListWidget):
    def startDrag(self, actions):
        item = self.currentItem()
        if not item:
            return
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(item.toolTip())])
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.setPixmap(item.icon().pixmap(80, 45))
        drag.exec(Qt.CopyAction)


class MediaRow(QStyledItemDelegate):
    def paint(self, p, option, index):
        from theme import HOVER, DIV

        p.save()
        r = option.rect
        selected = option.state & QStyle.State_Selected
        if selected or option.state & QStyle.State_MouseOver:
            p.fillRect(r, QColor(INK if selected else HOVER))
        if selected:
            p.fillRect(r.left(), r.top(), 3, r.height(), QColor(SKY))
        p.setPen(QColor(DIV))
        p.drawLine(r.bottomLeft(), r.bottomRight())
        art = QRect(r.x() + 6, r.y() + 6, 72, 41)
        p.fillRect(art, QColor(BASE))
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        index.data(Qt.DecorationRole).paint(p, art)
        title, desc = index.data().split("\n", 1)
        x = art.right() + 9
        for text, offset, size, color in [
            (title, 22, 13, LIGHT if selected else TEXT),
            (desc, 40, 12, FAINT if selected else MUTED),
        ]:
            p.setPen(QColor(color))
            p.setFont(font(size))
            p.drawText(
                x,
                r.top() + offset,
                p.fontMetrics().elidedText(
                    text, Qt.ElideMiddle, max(0, r.right() - x - 4)
                ),
            )
        p.restore()


def library(w):
    w.thumbs = {}
    w.thumbqueue = []
    box, col = stack("library")
    w.bin = MediaList()
    w.bin.setDragEnabled(True)
    w.bin.setItemDelegate(MediaRow(w.bin))
    w.bin.setMouseTracking(True)
    w.bin.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    w.bin.setAccessibleName("工程素材")
    w.bin.setIconSize(QSize(72, 41))
    w.bin.setTextElideMode(Qt.ElideMiddle)
    w.bin.itemActivated.connect(lambda item: w.add(item.toolTip()))
    w.search = QLineEdit()
    w.search.setAccessibleName("搜索素材")
    w.search.setPlaceholderText("搜索素材")
    w.search.setClearButtonEnabled(True)
    w.search.addAction(icon("search"), QLineEdit.LeadingPosition)

    def filter_assets(text):
        for j, path in enumerate(w.assets):
            w.bin.item(j).setHidden(text.casefold() not in Path(path).name.casefold())

        w.mediaStack.setCurrentIndex(
            0
            if not w.assets
            else 1
            if any(not w.bin.item(i).isHidden() for i in range(w.bin.count()))
            else 2
        )

    w.filterAssets = filter_assets
    w.search.textChanged.connect(filter_assets)
    row = QHBoxLayout()
    row.setContentsMargins(8, 6, 8, 6)
    row.addWidget(w.search)
    w.importButton = button("add", "导入素材", w.load)
    row.addWidget(w.importButton)
    col.addLayout(row)
    w.mediaStack = QStackedWidget()
    blank, bl = stack()
    bl.addStretch()
    bl.addWidget(QLabel("暂无素材"), 0, Qt.AlignHCenter)
    bl.addStretch()
    w.mediaStack.addWidget(blank)
    w.mediaStack.addWidget(w.bin)
    noMatches = QLabel("没有匹配的素材")
    noMatches.setAlignment(Qt.AlignCenter)
    w.mediaStack.addWidget(noMatches)
    col.addWidget(w.mediaStack, 1)
    w.assetCount = label("", "count")
    w.assetCount.setMargin(8)
    col.addWidget(w.assetCount)
    box.setMinimumWidth(176)
    left = w.dock("素材库", box, Qt.LeftDockWidgetArea)
    left.setObjectName("素材")
    Header("素材库", "bin", left)
    return left


def transport(w, layout):
    bar = toolbar()
    bar.setObjectName("transport")
    w.transportBar = bar
    layout.addWidget(bar)
    w.clock = label("00:00:00:00", "time")
    bar.addWidget(w.clock)
    flex(bar)
    w.transport = []
    for symbol, text, key, fn in [
        ("start", "跳至开头", "start", lambda: w.seek(0)),
        ("prev", "上一帧", "prev_frame", lambda: w.seek(w.f - 1)),
        ("play", "播放", "play", w.play),
        ("next", "下一帧", "next_frame", lambda: w.seek(w.f + 1)),
        ("end", "跳至结尾", "end", lambda: w.seek(duration_of(w) - 1)),
    ]:
        a = tool(bar, symbol, text, key, fn)
        w.transport.append(a)
        if symbol == "play":
            bar.widgetForAction(a).setObjectName("play")
            a.setIcon(icon("play", SKY))
            w.playBtn = a
    flex(bar)
    w.res = Choice()
    for h in (360, 540, 720):
        w.res.addItem(f"{h}p", h)
    w.res.setCurrentIndex(1)
    w.res.setToolTip("合成预览分辨率")
    w.res.setAccessibleName("预览分辨率")
    w.res.setMinimumWidth(68)
    w.proxy = Check("自动代理")
    w.proxy.setChecked(True)
    w.proxy.setToolTip(
        "360p / 540p 使用 540p 代理，720p 使用 720p 代理 · 导出始终使用原片"
    )
    w.proxy.toggled.connect(w.proxies.toggle)
    bar.addWidget(w.proxy)
    bar.addWidget(w.res)
    bar.setFixedHeight(36)


def playback(w, playing):
    text = "暂停" if playing else "播放"
    if w.playBtn.text() == text:
        return
    w.playBtn.setIcon(icon("pause" if playing else "play", SKY))
    w.playBtn.setText(text)
    w.playBtn.setToolTip(tip(w.playBtn))
    for obj in w.playBtn.associatedObjects():
        if isinstance(obj, QToolButton):
            obj.setAccessibleName(text)


def sync_zoom(w):
    with QSignalBlocker(w.zoomSlider):
        w.zoomSlider.setValue(round(100 * math.log(w.z / 0.04, 600)))


EDIT_HINT = "空白处拖动框选   ·   拖动标尺定位   ·   拖边裁剪   ·   Alt 临时关闭吸附   ·   Ctrl + 滚轮缩放"


def build(w):
    palette = w.palette()
    for role, tint in [
        (QPalette.Window, PANEL),
        (QPalette.WindowText, TEXT),
        (QPalette.Base, FIELD),
        (QPalette.Text, TEXT),
        (QPalette.Button, RAISED),
        (QPalette.ButtonText, TEXT),
        (QPalette.Highlight, INK),
        (QPalette.HighlightedText, LIGHT),
        (QPalette.PlaceholderText, MUTED),
    ]:
        palette.setColor(role, QColor(tint))
    w.setFont(font(13))
    w.setPalette(palette)
    w.setStyleSheet(STYLE)
    w.setWindowIcon(QIcon(glyph("logo", size=32)))
    w.resize(1400, 880)
    w.setDockNestingEnabled(True)
    w.setAcceptDrops(True)
    w.setAnimated(QApplication.style().styleHint(QStyle.SH_Widget_Animate) != 0)
    top = toolbar()
    top.setObjectName("main")
    top.setFixedHeight(40)
    w.setMenuWidget(top)
    top.addWidget(picture("logo", size=24))
    top.addWidget(label("Lilier Cut", "brand"))
    menu = QMenuBar()
    menu.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
    w.fileMenu = menu.addMenu("文件")
    w.editMenu = menu.addMenu("编辑")
    w.effectMenu = menu.addMenu("效果")
    w.panels = menu.addMenu("工作区")
    top.addWidget(menu)
    action(w.fileMenu, "新建工程", "new", w.new)
    for symbol, title, key, fn in [
        ("open", "打开", "open", w.open),
        ("save", "保存", "save", w.write),
    ]:
        w.fileMenu.addAction(tool(top, symbol, title, key, fn))
    action(w.fileMenu, "另存为…", "save_as", lambda: w.write(True))
    w.relinkAction = action(w.fileMenu, "重新链接选中素材…", None, w.relink)
    action(w.fileMenu, "恢复自动保存…", None, w.recover)
    top.addSeparator()
    w.undoBtn = tool(top, "undo", "撤销", "undo", lambda: w.history(w.undo, w.redo))
    w.redoBtn = tool(top, "redo", "重做", "redo", lambda: w.history(w.redo, w.undo))
    w.editMenu.addActions([w.undoBtn, w.redoBtn])
    from basics_ui import open_time, open_captions, choose_canvas
    from framing_ui import open_framing
    from sound_ui import open_fade, open_points

    from audio_ui import open_audio

    w.processAction = action(w.editMenu, "音频处理…", None, lambda: open_audio(w))
    w.stemAction = action(w.editMenu, "人声分离…", None, lambda: open_audio(w, True))
    w.fadeAction = action(w.editMenu, "音频淡化…", "fade", lambda: open_fade(w))

    w.frameAction = action(
        w.editMenu, "裁剪与翻转…", "framing", lambda: open_framing(w)
    )
    w.gapAction = action(
        w.editMenu,
        "消除当前轨全部空隙…",
        "close_gaps",
        lambda: w.line.close_gaps(w.d[w.i]["track"]),
    )

    w.aspectAction = action(
        w.fileMenu, "工程画幅与帧率…", None, lambda: choose_canvas(w)
    )
    w.timeAction = action(
        w.editMenu, "倒放、定格与曲线变速…", "time", lambda: open_time(w)
    )
    w.captionAction = action(
        w.editMenu, "字幕轨道…", "captions", lambda: open_captions(w)
    )
    from ai_ui import open_assistant

    top.addSeparator()
    w.aiAction = tool(top, "aiEdit", "AI 剪辑", "ai", lambda: open_assistant(w), True)
    w.editMenu.addAction(w.aiAction)
    if not w.nested:
        from live_ui import Bridge

        w.bridge = Bridge(w)
        w.agentAction = action(w.editMenu, "本机 Agent 连接…", None, w.bridge.settings)
    from dialogue_ui import open_dialogue

    w.dialogueAction = action(
        w.editMenu, "对白剪辑…", "dialogue", lambda: open_dialogue(w)
    )
    w.name = ProjectTitle()
    top.addWidget(w.name)
    w.importAction = tool(top, "import", "导入", "import_media", w.load, True)
    w.fileMenu.addAction(w.importAction)
    top.addSeparator()
    w.exportBtn = tool(top, "export", "导出", "export", w.export, True, True)
    w.fileMenu.addAction(w.exportBtn)
    stage, layout = stack()
    w.monitorHeader = Header("节目监视器", "monitor")
    layout.addWidget(w.monitorHeader)
    w.view = Monitor(w)
    w.guides = QToolButton()
    w.guides.setIcon(icon("transform", SKY))
    w.guides.setCheckable(True)
    w.guides.setText("变换框")
    w.guides.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
    w.guides.setAccessibleName("显示画幅变换框")
    w.guides.setToolTip("画幅变换框 · 拖角缩放，拖圆点旋转，拖画面移动 · Esc 取消")
    w.guides.toggled.connect(lambda _: w.view.update())
    w.monitorHeader.layout().insertWidget(3, w.guides)
    layout.addWidget(w.view, 1)
    transport(w, layout)
    w.setCentralWidget(stage)
    w.setTabPosition(Qt.RightDockWidgetArea, QTabWidget.North)
    right = inspector(w)
    left = library(w)
    from effect_ui import EffectPanel

    w.effectPanel = EffectPanel(w, right)
    action(w.effectMenu, "滤镜", None, lambda: w.filters.reveal())
    action(w.effectMenu, "画面特效", None, lambda: w.visuals.reveal())
    from grade_ui import GradePanel
    from transition_ui import open_transition, TransitionPanel

    w.gradePanel = GradePanel(w, right)

    w.effectMenu.addSeparator()
    w.transitionAction = action(
        w.effectMenu, "视频转场", "transition", lambda: open_transition(w)
    )
    w.transitionPanel = TransitionPanel(w, right)
    from title_ui import TitlePanel

    from tool_rail import ToolRail
    w.rail = ToolRail(w, right)
    w.titlePanel = TitlePanel(w, right)
    right.raise_()
    from plugin_ui import PluginCheck
    from aex_ui import edit_current
    from adobe_ui import HostDialog

    w.pluginCheck = action(
        w.effectMenu, "插件检查…", None, lambda: PluginCheck(w).open()
    )
    w.aexAction = action(
        w.effectMenu, "AEX 原生效果与转场…", None, lambda: edit_current(w)
    )
    w.adobeHost = action(
        w.effectMenu, "Adobe 外部宿主…", None, lambda: HostDialog(w).open()
    )
    bottom, stacked = stack()
    tools = toolbar()
    w.line = Timeline(w)
    nav = w.editMenu.addMenu("选择相邻片段")
    for command, title, direction, extend in (
        ("prev_clip", "上一个片段", -1, False),
        ("next_clip", "下一个片段", 1, False),
        ("extend_prev", "向前扩选片段", -1, True),
        ("extend_next", "向后扩选片段", 1, True),
    ):
        cmd = action(
            nav, title, command, lambda d=direction, e=extend: w.line.step_clip(d, e)
        )
        cmd.setShortcutContext(Qt.WidgetShortcut)
        w.line.addAction(cmd)
    lanes = QHBoxLayout()
    lanes.setSpacing(0)
    lanes.addWidget(w.line, 1)
    w.vertical = QScrollBar(Qt.Vertical)
    w.vertical.setAccessibleName("轨道垂直滚动")
    w.vertical.setRange(0, 0)
    w.vertical.setInvertedAppearance(True)
    w.vertical.setInvertedControls(True)
    w.vertical.valueChanged.connect(w.line.update)
    lanes.addWidget(w.vertical)
    stacked.addLayout(lanes, 1)
    w.scroll = QScrollBar(Qt.Horizontal)
    w.scroll.setAccessibleName("时间轴水平滚动")
    stacked.addWidget(w.scroll)
    w.scroll.valueChanged.connect(w.line.update)
    w.editBtns = []
    for symbol, name, key, op in [
        ("split", "分割", "split", "split"),
        ("copy", "复制到轨尾", "duplicate", "duplicate"),
        ("delete", "删除", "delete", "delete"),
        ("ripple", "波纹删除", "ripple", "ripple"),
    ]:
        a = tool(
            tools,
            symbol,
            name,
            key,
            lambda op=op: (
                w.delete_selection()
                if op == "delete"
                else w.apply(op, **({"frame": w.f} if op == "split" else {}))
            ),
        )
        w.editBtns.append(a)
        w.editMenu.addAction(a)
    tools.addSeparator()
    w.editBtns[2].setAutoRepeat(False)
    w.editBtns[3].setAutoRepeat(False)
    w.editBtns[3].setShortcutContext(Qt.WidgetShortcut)
    w.line.addAction(w.editBtns[3])
    from cut_ui import install as install_cut_modes

    install_cut_modes(w, tools)
    import layer_ui

    layer_ui.install(w, menu)
    from resource_ui import Browser

    w.filters = Browser(w, left, True)
    w.visuals = Browser(w, left, False)
    left.raise_()
    from studio_ui import install

    install(w)
    tools.addSeparator()
    w.addTrack = tool(
        tools, "add", "添加轨道", "add_track", lambda: w.apply("add_track"), True
    )
    w.removeTrack = tool(
        tools,
        "minus",
        "删除顶部空轨",
        None,
        lambda: w.apply("remove_track", track=track_count(w.d) - 1),
    )
    w.editMenu.addActions([w.addTrack, w.removeTrack])
    action(w.editMenu, "全选片段", "select_all", w.selectAllClips)
    w.groupBtn = action(w.editMenu, "编组片段", "group", lambda: w.apply("group"))
    w.ungroupBtn = action(w.editMenu, "取消编组", "ungroup", lambda: w.apply("ungroup"))
    w.trimGroupBtn = action(
        w.editMenu, "整组裁边…", "trim_group", lambda: trim_group(w)
    )
    marks = w.editMenu.addMenu("入出点")
    points = w.editMenu.addMenu("时间轴标记")
    w.line.pointActions = {}
    for key, name, shortcut, callback in [
        ("add", "添加或编辑当前标记", "marker", w.line.quick_point),
        ("list", "标记列表与备注…", "markers", lambda: open_points(w)),
        ("prev", "上一个标记", "prev_marker", lambda: w.line.jump_point(-1)),
        ("next", "下一个标记", "next_marker", lambda: w.line.jump_point(1)),
    ]:
        cmd = action(points, name, shortcut, callback)
        cmd.setShortcutContext(Qt.WidgetShortcut)
        cmd.setAutoRepeat(False)
        w.line.addAction(cmd)
        w.line.pointActions[key] = cmd
    from sound_ui import PointPage
    w.rail.tools["标记"] = (w.line.pointActions["list"], PointPage)
    w.rail.tabs.addTab("标记")
    w.line.markActions = {}
    for side, title, key in [
        ("in", "设置入点", "mark_in"),
        ("out", "设置出点（含）", "mark_out"),
        ("jumpIn", "转到入点", "jump_in"),
        ("jumpOut", "转到出点", "jump_out"),
        ("clear", "清除入出点", "clear_range"),
    ]:
        cmd = action(marks, title, key, lambda side=side: w.line.mark(side))
        cmd.setAutoRepeat(False)
        cmd.setShortcutContext(Qt.WidgetShortcut)
        w.line.addAction(cmd)
        w.line.markActions[side] = cmd
    for cmd in (w.groupBtn, w.ungroupBtn, w.trimGroupBtn):
        cmd.setAutoRepeat(False)
        cmd.setShortcutContext(Qt.WidgetShortcut)
        w.line.addAction(cmd)
    w.detachBtn = tool(tools, "audio", "分离音频", "detach", w.detach, True)
    w.joinBtn = action(w.editMenu, "重新合并音画", None, w.join)
    w.editMenu.addAction(w.detachBtn)
    w.copyAttrs = action(w.editMenu, "复制属性", "copy_attrs", w.copy_attributes)
    w.pasteAttrs = action(w.editMenu, "粘贴属性…", "paste_attrs", w.paste_attributes)
    tools.addSeparator()
    w.channelMenu = w.editMenu.addMenu("关键帧属性")
    w.channelMenu.aboutToShow.connect(lambda: w.fill_channels(w.channelMenu))
    w.moveKey = action(w.editMenu, "移动到帧…", None, w.move_key)
    w.interval = action(w.editMenu, "分段曲线…", None, lambda: edit_interval(w))
    w.prevKey = action(w.editMenu, "上一个关键帧", "prev_key", lambda: w.jumpKey(-1))
    w.nextKey = action(w.editMenu, "下一个关键帧", "next_key", lambda: w.jumpKey(1))
    action(w.editMenu, "清除位置动画", None, lambda: w.apply("clear_motion"))
    w.clearKeys = action(
        w.editMenu,
        "清除当前属性关键帧",
        None,
        lambda: w.apply("clear_keys", channel=w.keyChannel, frame=w.f),
    )
    w.markKeyBtn = action(
        w.editMenu,
        "切换当前关键帧选择",
        "toggle_key",
        lambda: w.select_keys(w.keySet ^ {w.f}),
    )
    w.selectKeysBtn = action(
        w.editMenu, "全选当前属性关键帧", "select_keys", w.select_all_keys
    )
    w.copyKey = action(w.editMenu, "复制当前关键帧", "copy_key", w.copy_key)
    w.pasteKey = action(w.editMenu, "粘贴关键帧", "paste_key", w.paste_key)
    snap = tool(tools, "snap", "吸附", "snap", lambda: None, True)
    snap.setCheckable(True)
    snap.setChecked(True)
    snap.toggled.connect(lambda state: setattr(w.line, "snap", state))
    w.editMenu.addAction(snap)
    w.linkKeys = tool(tools, "key", "跨属性", "link_keys", w.change_key_scope, True)
    w.linkKeys.setCheckable(True)
    w.editMenu.addAction(w.linkKeys)
    w.keyShift = tool(tools, "key", "平移关键帧…", None, w.moveKey.trigger, True)
    w.keyClear = tool(tools, "close", "取消选择关键帧    Esc", None, w.select_keys)
    flex(tools)
    w.total = label("", "data")
    tools.addWidget(w.total)
    tools.addSeparator()
    tool(tools, "minus", "缩小", "zoom_out", lambda: w.zoom(-1))
    w.zoomSlider = QSlider(Qt.Horizontal)
    w.zoomSlider.setAccessibleName("时间轴缩放")
    w.zoomSlider.setFixedWidth(100)
    w.zoomSlider.setRange(0, 100)
    sync_zoom(w)
    w.zoomSlider.valueChanged.connect(
        lambda v: w.zoom(math.log(0.04 * 600 ** (v / 100) / w.z, 1.4))
    )
    tools.addWidget(w.zoomSlider)
    tool(tools, "add", "放大", "zoom_in", lambda: w.zoom(1))
    tool(tools, "fit", "适应全部片段", "fit", w.fit)
    timeline = w.dock("时间轴", bottom, Qt.BottomDockWidgetArea)
    Header("时间轴", "timeline", timeline, tools)
    w.setCorner(Qt.BottomLeftCorner, Qt.BottomDockWidgetArea)
    w.setCorner(Qt.BottomRightCorner, Qt.BottomDockWidgetArea)
    w.resizeDocks([left, right], [250, 300], Qt.Horizontal)
    w.resizeDocks([timeline], [270 if w.nested else 310], Qt.Vertical)
    w.defaultLayout = w.saveState()
    w.panels.addSeparator()
    from launch_ui import ArtworkDialog

    w.artworkAction = action(
        w.panels, "启动画面鉴赏…", None, lambda: ArtworkDialog(w).open()
    )
    w.panels.addSeparator()
    action(w.panels, "保存当前布局", None, w.saveLayout)
    action(w.panels, "加载我的布局", None, w.loadLayout)
    action(w.panels, "恢复默认布局", None, w.resetLayout)
    w.cacheInfo = label("", "cacheInfo")
    w.cacheInfo.setAccessibleName("预览缓存占用")
    w.cacheInfo.setToolTip(
        "上排 RAM 为可直接回看的画面，下排 DISK 为已合成片段。\n统计含可供撤销复用的缓存，不计代理文件和音视频队列。"
    )
    w.statusBar().setFixedHeight(31)
    w.statusBar().addPermanentWidget(w.cacheInfo)
    w.progress = QProgressBar()
    w.progress.setMaximumWidth(200)
    w.statusBar().addPermanentWidget(w.progress)
    w.progress.hide()
    w.abort = QPushButton("取消导出")
    w.abort.clicked.connect(w.cancelExport)
    w.statusBar().addPermanentWidget(w.abort)
    w.abort.hide()
    w.res.currentIndexChanged.connect(w.proxies.toggle)
    w.line.setFocus()
    if not w.nested:
        w.fileMenu.addSeparator()
        preferences = w.fileMenu.addMenu("首选项")
        w.shortcutAction = action(
            preferences, "快捷键…", None, lambda: ShortcutDialog(w).exec()
        )
    w.shortcuts = Shortcuts(w)
    w.note(w.shortcuts.warning or w.empty_hint())


def duration_of(w):
    return w.preview.end


def export_settings(w):
    from core import duration, marked_range
    from PySide6.QtGui import QIntValidator

    dlg = QDialog(w)
    dlg.setWindowTitle("导出 · 利莉尔")
    dlg.setMinimumWidth(438)
    form = QFormLayout(dlg)
    form.setContentsMargins(24, 20, 24, 20)
    form.setSpacing(12)
    form.addRow(
        label(
            f"工程画幅 {canvas.aspect(w.d)}     /     {canvas.rate(w.d)} fps", "section"
        )
    )
    output = Choice()
    output.setAccessibleName("导出类型")
    for name, key in [
        ("视频 · MP4 / H.264", "mp4"),
        ("混音 · WAV / 48 kHz", "wav"),
        ("当前帧 · PNG", "png"),
    ]:
        output.addItem(name, key)
    form.addRow("类型", output)
    size = Choice()
    for h in (720, 1080, 2160):
        x, y = canvas.dimensions(w.d, h)
        size.addItem(f"{x} × {y}", h)
    size.addItem("自定义宽高…", 0)
    size.setCurrentIndex(1)
    size.setAccessibleName("导出分辨率")
    form.addRow("分辨率", size)
    custom = QWidget()
    dimensions = QHBoxLayout(custom)
    dimensions.setContentsMargins(0, 0, 0, 0)
    dimensions.setSpacing(6)
    fields = []
    for title, value in zip(("宽", "高"), canvas.dimensions(w.d, 1080)):
        field = QLineEdit(str(value))
        field.setMaxLength(4)
        field.setValidator(QIntValidator(0, 9999, field))
        field.setAccessibleName("导出" + title + "度")
        field.setToolTip("64–4096 像素，输入偶数")
        name = QLabel(title)
        name.setBuddy(field)
        dimensions.addWidget(name)
        dimensions.addWidget(field, 1)
        fields.append(field)
    form.addRow("尺寸 (px)", custom)
    sizeInfo = label("", "data")
    sizeInfo.setWordWrap(True)
    form.addRow(sizeInfo)
    codec = Choice()
    codec.addItem("CPU  ·  x264", "libx264")
    if w.nvenc:
        codec.addItem("NVIDIA  ·  NVENC", "h264_nvenc")
    if w.qsv:
        codec.addItem("Intel  ·  QSV", "h264_qsv")
    codec.setAccessibleName("视频编码")
    form.addRow("视频编码", codec)
    q = Choice()
    for name, val in (("高画质", 16), ("均衡", 19), ("小文件", 23)):
        q.addItem(name, val)
    q.setCurrentIndex(1)
    q.setAccessibleName("导出质量")
    form.addRow("质量", q)
    total = duration(w.d)
    scope = Choice()
    scope.setAccessibleName("导出范围")
    scope.addItems(["整个工程", "选中片段的时间范围", "手动指定帧范围"])
    marked = marked_range(w.d)
    if marked or getattr(w.d, "marks", [None, None]) != [None, None]:
        scope.addItem(
            "时间轴入出点（含出点）" if marked else "入点超出工程，请重选范围"
        )
        scope.setCurrentIndex(3)
    form.addRow("范围", scope)
    start = QSpinBox()
    end = QSpinBox()
    for field, name in [(start, "起始帧"), (end, "结束帧（含）")]:
        field.setAccessibleName(name)
        field.setRange(0, total - 1)
        form.addRow(name, field)
    span = label("", "time")
    form.addRow("导出时长", span)
    form.addRow(QLabel("按时间范围合成所有轨道，使用原片，不使用代理。"))
    b = QDialogButtonBox(QDialogButtonBox.Cancel | QDialogButtonBox.Ok)
    b.button(QDialogButtonBox.Ok).setObjectName("confirm")
    b.button(QDialogButtonBox.Ok).setText("选择文件位置…")
    b.button(QDialogButtonBox.Cancel).setText("取消")
    b.accepted.connect(dlg.accept)
    b.rejected.connect(dlg.reject)
    form.addRow(b)

    def update():
        valid = end.value() >= start.value()
        use_custom = size.currentData() == 0 and output.currentData() != "wav"
        form.setRowVisible(custom, use_custom)
        form.setRowVisible(sizeInfo, use_custom)
        span.setText(
            tc(end.value() - start.value() + 1, w.d)
            if valid
            else "结束帧不能早于起始帧"
        )
        if not marked and scope.currentIndex() == 3 and output.currentData() != "png":
            valid = False
            span.setText("入点已越界")
        if use_custom:
            try:
                width, height = canvas.output_dimensions(
                    [
                        int(f.text())
                        if f.text().isascii() and f.text().isdigit()
                        else 0
                        for f in fields
                    ]
                )
                x, y = canvas.ASPECTS[canvas.aspect(w.d)]
                sizeInfo.setText(
                    "输出比例与工程一致"
                    if width * y == height * x
                    else "比例与工程不同，等比缩放并补黑边，不裁切。"
                )
            except ValueError as exc:
                valid = False
                sizeInfo.setText(str(exc))
        b.button(QDialogButtonBox.Ok).setEnabled(valid)

    def sync():
        key = output.currentData()
        png = key == "png"
        size.setEnabled(key != "wav")
        codec.setEnabled(key == "mp4")
        q.setEnabled(key == "mp4")
        scope.setEnabled(not png)
        start.setEnabled(not png and scope.currentIndex() == 2)
        end.setEnabled(start.isEnabled())
        if png:
            start.setValue(w.f)
            end.setValue(w.f)
        elif scope.currentIndex() == 1:
            selected = [w.d[i] for i in w.selection()]
            start.setValue(min(c["start"] for c in selected))
            end.setValue(max(c["start"] + c["length"] for c in selected) - 1)
        elif scope.currentIndex() == 3 and marked:
            start.setValue(marked[0])
            end.setValue(marked[1])
        else:
            start.setValue(0)
            end.setValue(total - 1)
        update()

    output.currentIndexChanged.connect(sync)
    size.currentIndexChanged.connect(update)
    for field in fields:
        field.textChanged.connect(update)
    scope.currentIndexChanged.connect(sync)
    start.valueChanged.connect(update)
    end.valueChanged.connect(update)
    sync()
    result = None
    if dlg.exec() and b.button(QDialogButtonBox.Ok).isEnabled():
        result = dict(
            height=size.currentData() or 1080,
            encoder=codec.currentData()
            if output.currentData() == "mp4"
            else output.currentData(),
            quality=q.currentData(),
            start=start.value(),
            count=end.value() - start.value() + 1,
        )
        if size.currentData() == 0 and output.currentData() != "wav":
            result["resolution"] = tuple(int(f.text()) for f in fields)
    dlg.deleteLater()
    return result
