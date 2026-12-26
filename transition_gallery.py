"""Small synthetic cut previews, rendered with the same filters as the timeline."""

from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QIcon,
    QImage,
    QLinearGradient,
    QPainter,
    QPixmap,
    QPolygon,
)
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QGridLayout,
    QScrollArea,
    QSizePolicy,
    QWidget,
)

import transitions as tx
from title_presets import PresetTile

WIDTH, HEIGHT, COUNT = 128, 72, 21
# Keep related effects adjacent, in rows of three.
ORDER = (
    "dissolve",
    "blur",
    "glow",
    "zoom_in",
    "zoom_out",
    "swish",
    "spin",
    "shake",
    "glitch",
    "dip_black",
    "dip_white",
    "light_leak",
    "pixelize",
    "tiles",
    "blinds",
    "iris",
    "iris_close",
    "diamond",
    "doors",
    "curtain",
    "clock",
    "soft_wipe",
    "diagonal",
    "wave",
    "slide",
    "push_left",
    "push_right",
    "push_up",
    "push_down",
    "wipe_up",
    "wipe_down",
    "wipe_left",
    "wipe_right",
)


def landscape(path, sunset):
    """Two contrasting silhouettes with landmarks for following camera movement."""
    image = QImage(WIDTH, HEIGHT, QImage.Format_RGB32)
    with QPainter(image) as painter:
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        sky = QLinearGradient(0, 0, 0, 59)
        sky.setColorAt(0, QColor("#eb7463" if sunset else "#327bc4"))
        sky.setColorAt(1, QColor("#ffe7ab" if sunset else "#a4ecfa"))
        painter.fillRect(image.rect(), sky)
        if sunset:
            painter.translate(WIDTH, 0)
            painter.scale(-1, 1)
        painter.setBrush(QColor("#fff4c8" if sunset else "#eefcff"))
        painter.drawEllipse(QPoint(34, 24), 14, 14)
        hills = (
            ("#db6451", "#4086ad", [(0, 40), (46, 31), (61, 40), (91, 12), (128, 44)]),
            ("#a64750", "#22547e", [(0, 31), (52, 50), (97, 35), (128, 49)]),
            ("#602d49", "#142f56", [(0, 51), (54, 61), (128, 40)]),
        )
        for warm, cool, ridge in hills:
            painter.setBrush(QColor(warm if sunset else cool))
            painter.drawPolygon(
                QPolygon([QPoint(*xy) for xy in ridge + [(128, 72), (0, 72)]])
            )
    if not image.save(str(path)):
        raise OSError("无法写入转场示例图")


def thumbnail_args(root, kinds):
    args = ["ffmpeg", "-v", "error", "-filter_complex_threads", "2"]
    graph = []
    for side in (0, 1):
        path = root / f"tx-sample-{side}.png"
        if not path.exists():
            landscape(path, side)
        args.extend(["-loop", "1", "-framerate", "25", "-i", str(path)])
        outputs = "".join(f"[tx{2 * i + side}]" for i in range(len(kinds)))
        graph.append(f"[{side}:v]format=gbrap,split={len(kinds)}{outputs}")
    for i, kind in enumerate(kinds):
        mix = tx.composite(kind, 0, COUNT, "linear", 2 * i + 1, 25, WIDTH, HEIGHT)
        graph.append(f"{mix}[demo{i}]")
    inputs = "".join(f"[demo{i}]" for i in range(len(kinds)))
    graph.append(inputs + (f"vstack=inputs={len(kinds)}" if len(kinds) > 1 else "null"))
    return args + [
        "-filter_complex",
        ";".join(graph),
        "-frames:v",
        str(COUNT),
        "-pix_fmt",
        "rgb24",
        "-f",
        "rawvideo",
        "-",
    ]


class TransitionTile(PresetTile):
    def animate(self):
        if QApplication.isEffectEnabled(Qt.UI_General):
            super().animate()

    def set_demo(self, frames, kind):
        self.frames = frames
        self.first, self.stop = 0, len(frames)
        # Avoid a blank poster for dips and an upside down poster for the spin.
        posters = {
            "dip_white": 7,
            "dip_black": 7,
            "spin": 8,
            "zoom_in": 7,
            "zoom_out": 13,
        }
        self.poster = frames[posters.get(kind, 10)]
        self.show_poster()


class TransitionGallery(QScrollArea):
    currentIndexChanged = Signal(int)
    previewFailed = Signal()

    def __init__(self, w):
        super().__init__()
        self.w = w
        self.setWidgetResizable(True)
        self.setAccessibleName("转场缩略图")
        self.setMinimumHeight(66)
        self.setFocusPolicy(Qt.NoFocus)
        self.verticalScrollBar().setSingleStep(68)
        self.tiles = {}
        self.failed = set()
        self.compact = None
        self.reveal = QTimer(self)
        self.reveal.setSingleShot(True)
        self.reveal.timeout.connect(self.reveal_current)
        self.group = QButtonGroup(self)
        body = QWidget()
        grid = QGridLayout(body)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(4)
        grid.setAlignment(Qt.AlignTop)
        for i, kind in enumerate((*ORDER, "aex")):
            name = tx.KINDS.get(kind, "AEX")
            tile = TransitionTile()
            tile.setObjectName("textPreset")
            tile.setProperty("transition", True)
            tile.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            tile.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            tile.setFixedHeight(64)
            tile.setIconSize(QSize(64, 36))
            tile.setFocusPolicy(Qt.StrongFocus)
            tile.setCheckable(True)
            tile.setText(name)
            tile.setAccessibleName("选择转场 " + name)
            tile.setToolTip(name + " · 悬停预览，单击或空格选用")
            tile.installEventFilter(self)
            self.tiles[kind] = tile
            self.group.addButton(tile, i)
            grid.addWidget(tile, i // 3, i % 3)
        self.tiles["aex"].hide()
        self.setWidget(body)
        self.setCurrentIndex(0)
        self.group.idToggled.connect(self.selected)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        compact = self.viewport().height() < 200
        if compact != self.compact:
            self.compact = compact
            height, size = (56, QSize(54, 30)) if compact else (64, QSize(64, 36))
            for tile in self.tiles.values():
                tile.setFixedHeight(height)
                tile.setIconSize(size)
            self.verticalScrollBar().setSingleStep(height + 4)
        self.reveal.start(0)

    def reveal_current(self):
        target = next(
            (t for t in self.tiles.values() if t.hasFocus()), self.group.checkedButton()
        )
        self.ensureWidgetVisible(target, 0, 2)

    def set_plugin(self, spec):
        tile = self.tiles["aex"]
        tile.setVisible("aex" in spec)
        if "aex" in spec:
            name = tx.title(spec)
            tile.setAccessibleName("选择转场 " + name)
            tile.setToolTip(name + " · 使用预演查看插件效果")

    def findData(self, kind):
        return self.group.id(self.tiles[kind]) if kind in self.tiles else -1

    def currentData(self):
        return (*ORDER, "aex")[self.group.checkedId()]

    def setCurrentIndex(self, index):
        self.group.button(index).setChecked(True)

    def selected(self, index, checked):
        if checked:
            self.ensureWidgetVisible(self.group.button(index), 0, 2)
            self.currentIndexChanged.emit(index)

    def eventFilter(self, tile, event):
        if not isinstance(tile, TransitionTile):
            return super().eventFilter(tile, event)
        if event.type() == QEvent.FocusIn:
            self.ensureWidgetVisible(tile, 0, 2)
        if event.type() in (QEvent.ShortcutOverride, QEvent.KeyPress):
            delta = {Qt.Key_Left: -1, Qt.Key_Right: 1, Qt.Key_Up: -3, Qt.Key_Down: 3}
            if event.key() in delta and not event.modifiers():
                event.accept()
                if event.type() == QEvent.KeyPress:
                    target = self.group.button(self.group.id(tile) + delta[event.key()])
                    if target and target.isVisible():
                        target.setFocus(Qt.TabFocusReason)
                return True
        return super().eventFilter(tile, event)

    def visibility(self, visible):
        if not visible:
            self.w.cancel("txThumbs")
            for tile in self.tiles.values():
                if tile.timer.isActive():
                    tile.timer.stop()
                    tile.setIcon(tile.poster)
            return
        self.reveal.start(0)
        self.retry()

    def retry(self):
        self.failed.clear()
        self.render_icons()

    def render_icons(self):
        kinds = [k for k in ORDER if not self.tiles[k].frames and k not in self.failed][
            :9
        ]
        if not kinds or "txThumbs" in self.w.jobs:
            return

        def failed(_):
            self.failed.update(kinds)
            self.previewFailed.emit()
            self.render_icons()

        def ready(data):
            rows = HEIGHT * len(kinds)
            if len(data) != WIDTH * rows * COUNT * 3:
                failed("")
                return
            sheet = QImage(data, WIDTH, rows * COUNT, QImage.Format_RGB888)
            for i, kind in enumerate(kinds):
                frames = [
                    QIcon(
                        QPixmap.fromImage(
                            sheet.copy(0, f * rows + i * HEIGHT, WIDTH, HEIGHT)
                        )
                    )
                    for f in range(COUNT)
                ]
                self.tiles[kind].set_demo(frames, kind)
            self.render_icons()

        try:
            args = thumbnail_args(Path(self.w.tmp.name), kinds)
            self.w.job("txThumbs", args, ready, failed)
        except (OSError, ValueError):
            failed("")
