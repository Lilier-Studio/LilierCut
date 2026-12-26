"""Lilier startup artwork, shared by the native splash and the read-only artwork viewer."""

from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtGui import (
    QColor,
    QFont,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QGraphicsBlurEffect,
    QGraphicsScene,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

import theme

VERSION = "0.3.23"
W, H, SPLIT = 800, 464, 336
ASSET_ROOT = Path(__file__).resolve().parent / "assets"
ASSETS = ASSET_ROOT / "launch"
CREDIT_ICON = ASSET_ROOT / "credits" / "lilier.svg"
COMPANY = "源码来自利莉尔文化传媒有限公司"
CODE_LICENSE = "源代码许可  ·  GPL-3.0-only"
AUTHOR = "作者：利莉尔Lilier"


def stops(gradient, colors):
    for offset, color in colors:
        gradient.setColorAt(offset, QColor(color))
    return gradient


@lru_cache(maxsize=1)
def artwork():
    """Folded optical film. The caustics are strokes along a family of cubic curves."""
    art = QImage(1600, 928, QImage.Format_RGB32)
    art.fill(QColor("#070C16"))
    with QPainter(art) as p:
        p.scale(2, 2)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(
            0,
            0,
            W,
            H,
            stops(
                QRadialGradient(686, 72, 450),
                [(0, "#C3DEF7"), (0.29, "#6283AC"), (0.62, "#264269"), (1, "#090D17")],
            ),
        )

        def ribbon(a, b, colors, edge):
            # Fill along the warp, then draw the specular lines along the weft.
            def curve(t):
                return [x + t * (y - x) for x, y in zip(a, b)]

            def line(x):
                path = QPainterPath()
                path.moveTo(*x[:2])
                path.cubicTo(*x[2:])
                return path

            p.setBrush(Qt.NoBrush)
            g = stops(QLinearGradient(295, 410, 812, 0), colors)
            path = line(a)
            path.lineTo(*b[6:])
            path.cubicTo(*b[4:6], *b[2:4], *b[0:2])
            path.closeSubpath()
            p.fillPath(path, g)
            # Paired edges give each cut a bright lip and a dark reflected underside.
            for j in range(1, 14):
                p.setPen(QPen(QColor(1, 8, 16, round(44 * (1 - j / 14))), 1.35))
                p.drawPath(line(curve(j / 65)))
            spec = stops(QLinearGradient(320, 0, 820, 0), edge)
            for t, weight, alpha in [
                (0, 1.5, 0.98),
                (0.012, 0.65, 0.8),
                (0.033, 0.55, 0.55),
                (0.1, 0.4, 0.18),
                (0.98, 0.55, 0.42),
                (1, 1.1, 0.85),
            ]:
                p.setPen(QPen(spec, weight))
                p.setOpacity(alpha)
                p.drawPath(line(curve(t)))
            p.setOpacity(1)

        ice = [
            (0, "#456697"),
            (0.23, "#CAFFFF"),
            (0.43, "#FFF5DA"),
            (0.53, "#6992BD"),
            (0.74, "#E0E9FF"),
            (0.97, "#B1DDF9"),
            (1, "#E7FFFF"),
        ]
        ribbon(
            [254, 315, 565, -28, 595, 345, 776, -105],
            [225, 160, 512, -113, 589, 380, 708, -65],
            [
                (0, "#142338"),
                (0.3, "#345279"),
                (0.44, "#8DAEC5"),
                (0.56, "#CAD5EB"),
                (0.67, "#7196C5"),
                (0.89, "#12294A"),
                (1, "#617DA3"),
            ],
            ice,
        )
        ribbon(
            [265, 320, 588, -30, 545, 411, 861, 51],
            [205, 386, 591, 15, 576, 484, 875, 45],
            [
                (0, "#283A56"),
                (0.31, "#0F1B33"),
                (0.49, "#475676"),
                (0.64, "#90BCE6"),
                (0.81, "#E1F4F7"),
                (1, "#44668B"),
            ],
            ice,
        )
        ribbon(
            [315, 541, 340, 86, 683, 462, 760, -110],
            [430, 572, 282, 46, 798, 538, 746, -130],
            [
                (0, "#15263F"),
                (0.22, "#4D698C"),
                (0.32, "#5C89AC"),
                (0.47, "#B8DDE9"),
                (0.507, "#FFEFD6"),
                (0.58, "#A8C8EC"),
                (0.72, "#364A77"),
                (0.91, "#142237"),
                (1, "#3C4D6D"),
            ],
            ice,
        )
        ribbon(
            [386, 549, 447, 201, 731, 392, 739, -71],
            [326, 507, 454, 233, 704, 494, 890, -65],
            [
                (0, "#0A1020"),
                (0.2, "#203861"),
                (0.32, "#537DAC"),
                (0.44, "#DEEFFA"),
                (0.55, "#637CA1"),
                (0.735, "#18304E"),
                (0.89, "#314F7B"),
                (1, "#BADCF0"),
            ],
            ice,
        )
        ribbon(
            [342, 566, 440, 259, 780, 482, 873, -42],
            [460, 595, 488, 137, 782, 535, 880, 191],
            [
                (0, "#102039"),
                (0.32, "#091329"),
                (0.48, "#30496B"),
                (0.62, "#7197BC"),
                (0.67, "#D1C7C8"),
                (0.78, "#B3DDEF"),
                (1, "#547295"),
            ],
            ice,
        )
        ribbon(
            [400, 598, 534, 274, 765, 566, 865, 131],
            [490, 567, 648, 277, 836, 650, 887, 105],
            [
                (0, "#070A11"),
                (0.28, "#111D32"),
                (0.48, "#2F527A"),
                (0.55, "#14233D"),
                (0.74, "#587595"),
                (1, "#92ADC5"),
            ],
            ice,
        )
    return art


@lru_cache(maxsize=2)
def stage_art(side):
    image = artwork()
    square = image.copy(
        image.width() - image.height(), 0, image.height(), image.height()
    )
    return square.scaled(side, side, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)


@lru_cache(maxsize=1)
def surface():
    """Keep the full portrait on the right. Only diffuse its reflection on the left."""
    portrait = QImage(str(ASSETS / "portrait.jpg"))
    if portrait.isNull():
        portrait = stage_art(2 * H)
    else:
        portrait = portrait.scaled(
            2 * H, 2 * H, Qt.KeepAspectRatio, Qt.SmoothTransformation
        )
    image = QImage(W * 2, H * 2, QImage.Format_RGB32)
    image.fill(QColor(theme.BASE))
    with QPainter(image) as p:
        p.drawImage(2 * SPLIT, 0, portrait)
        p.translate(2 * SPLIT, 0)
        p.scale(-1, 1)
        p.drawImage(0, 0, portrait)
    scene = QGraphicsScene()
    item = scene.addPixmap(
        QPixmap.fromImage(
            image.scaled(200, 116, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        )
    )
    blur = QGraphicsBlurEffect()
    blur.setBlurRadius(14)
    item.setGraphicsEffect(blur)
    with QPainter(image) as p:
        p.scale(2, 2)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setClipRect(0, 0, SPLIT, H)
        p.fillRect(0, 0, SPLIT, H, QColor(theme.BASE))
        scene.render(p, QRectF(0, 0, W, H), QRectF(0, 0, 200, 116))
        p.fillRect(
            0,
            0,
            SPLIT,
            H,
            stops(
                QLinearGradient(0, H, SPLIT, 0),
                [(0, "#ED0B0C10"), (0.62, "#CD0B0D12"), (1, "#BA12161D")],
            ),
        )
        p.fillRect(SPLIT - 1, 0, 1, H, QColor(255, 255, 255, 45))
    return image


class Cover(QWidget):
    def __init__(self, *, splash=False):
        super().__init__(
            None, Qt.SplashScreen | Qt.FramelessWindowHint if splash else Qt.Widget
        )
        self.setWindowTitle("Lilier Cut")
        name = f"Lilier Cut {VERSION} 启动画面"
        self.setAccessibleName(name if splash else f"{name}，{COMPANY}，{CODE_LICENSE}")
        self.splash = splash
        self.status = ""
        self.back = surface()
        self.mark = QImage()
        if not splash:
            logo = QImage(str(ASSETS / "company.png"))
            if not logo.isNull():
                self.mark = logo.scaledToHeight(96, Qt.SmoothTransformation)
            elif CREDIT_ICON.is_file():
                svg = QSvgRenderer(str(CREDIT_ICON))
                if svg.isValid():
                    self.mark = QImage(220, 96, QImage.Format_ARGB32_Premultiplied)
                    self.mark.fill(Qt.transparent)
                    with QPainter(self.mark) as painter:
                        svg.render(painter)
        self.setFixedSize(W, H)
        if splash:
            area = QApplication.primaryScreen().availableGeometry()
            self.fitScreen(area, 32)
            self.move(area.center() - self.rect().center())

    def fitScreen(self, area, extra_height):
        scale = min(1, (area.width() - 32) / W, (area.height() - extra_height) / H)
        self.setFixedSize(round(W * scale), round(H * scale))

    def stage(self, message):
        self.status = message
        self.setAccessibleDescription(message)
        self.repaint()
        QApplication.processEvents()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.scale(self.width() / W, self.height() / H)
            p.setRenderHints(
                QPainter.Antialiasing
                | QPainter.SmoothPixmapTransform
                | QPainter.TextAntialiasing
            )
            p.drawImage(QRectF(0, 0, W, H), self.back)
            p.drawPixmap(34, 34, theme.glyph("logo", size=58))
            title = QFont()
            title.setFamilies(["Segoe UI Variable Display", "Segoe UI", *theme.TITLE])
            title.setPixelSize(51)
            title.setWeight(QFont.DemiBold)
            title.setLetterSpacing(QFont.AbsoluteSpacing, -1.55)
            title.setHintingPreference(QFont.PreferNoHinting)
            p.setFont(title)
            p.setPen(QColor(theme.LIGHT))
            letters = QPainterPath()
            letters.addText(37, 164, title, "Lilier Cut")
            p.fillPath(letters, QColor(theme.LIGHT))
            p.setPen(QColor(theme.MUTED))
            p.setFont(theme.font(14, True))
            p.drawText(41, 194, VERSION)
            p.setFont(theme.font(13))
            p.setPen(QColor(theme.ICE))
            if self.splash:
                p.drawText(41, 416, self.status)
            else:
                if not self.mark.isNull():
                    p.drawImage(QRectF(41, 311, self.mark.width() / 2, 48), self.mark)
                p.setFont(theme.font(14, True))
                p.drawText(41, 388, COMPANY)
                p.setPen(QColor(theme.MUTED))
                p.setFont(theme.font(13))
                p.drawText(41, 414, CODE_LICENSE)
            p.setPen(QColor(255, 255, 255, 38))
            p.drawRect(QRectF(0.5, 0.5, W - 1, H - 1))

    def mousePressEvent(self, event):
        if self.splash:
            self.hide()
        else:
            super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if self.splash and event.key() == Qt.Key_Escape:
            self.hide()
        else:
            super().keyPressEvent(event)


def start():
    cover = Cover(splash=True)
    cover.show()
    cover.stage("正在载入剪辑引擎…")
    return cover


class ArtworkDialog(QDialog):
    def __init__(self, w):
        super().__init__(w)
        self.setWindowTitle("启动画面鉴赏")
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.cover = Cover()
        self.cover.fitScreen(w.screen().availableGeometry(), 112)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.cover)
        footer = QHBoxLayout()
        footer.setContentsMargins(round(41 * self.cover.width() / W), 12, 16, 12)
        footer.addWidget(QLabel(AUTHOR))
        footer.addStretch()
        close = QPushButton("关闭")
        close.setMinimumWidth(72)
        close.setDefault(True)
        close.clicked.connect(self.accept)
        footer.addWidget(close)
        layout.addLayout(footer)
        self.setFixedSize(self.sizeHint())
