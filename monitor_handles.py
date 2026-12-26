"""Interactive project-frame transform guides, never baked into media."""

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF, QTransform

import core
import theme


def geometry(view, clip, draft):
    r = QRectF(view.canvas())
    k = r.height() / core.canvas.dimensions(view.w.d, 1080)[1]
    px, py = clip.get("pivot", (0, 0))
    frame = view.w.f
    x, y = core.position(clip, frame)
    x, y = draft.get("x", x), draft.get("y", y)
    angle = draft.get("angle", core.value_at(clip, frame, "angle"))
    scale = draft.get("scale", core.value_at(clip, frame, "scale"))
    pivot = r.center() + QPointF((x + px) * k, (y + py) * k)
    tr = (
        QTransform()
        .translate(pivot.x(), pivot.y())
        .rotate(angle)
        .scale(scale / 100, scale / 100)
        .translate(-px * k, -py * k)
    )
    width, height = r.width(), r.height()
    if clip["kind"] == "shape":
        width *= clip["width"] / 100
        height *= clip["height"] / 100
    rect = QRectF(-width / 2, -height / 2, width, height)
    corners = [
        tr.map(p)
        for p in (
            rect.topLeft(),
            rect.topRight(),
            rect.bottomRight(),
            rect.bottomLeft(),
        )
    ]
    top = (corners[0] + corners[1]) / 2
    normal = QPointF(math.sin(math.radians(angle)), -math.cos(math.radians(angle)))
    spin = top + normal * 24
    if not QRectF(view.rect()).adjusted(8, 8, -8, -8).contains(spin):
        spin = top - normal * 22
    return pivot, corners, spin


def hit(view, clip, pos):
    pivot, corners, spin = geometry(view, clip, {})
    if (pos - spin).manhattanLength() <= 12:
        return "angle"
    if any(
        (pos - p).manhattanLength() <= 13 and (p - pivot).manhattanLength() > 8
        for p in corners
    ):
        return "scale"
    return "motion"


def draw(view, p, c):
    pivot, corners, spin = geometry(view, c, view.draft)
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    if view.draft:
        _, original, _ = geometry(view, c, {})
        p.setPen(QPen(QColor(theme.DARK), 2, Qt.DashLine))
        p.drawPolygon(QPolygonF(original))
        p.setPen(QPen(QColor(theme.LIGHT), 1, Qt.DashLine))
        p.drawPolygon(QPolygonF(original))
        if view.handle == "scale":
            value = f"缩放 {view.draft['scale']}%"
        elif view.handle == "angle":
            value = f"旋转 {view.draft['angle']}°"
        else:
            value = f"位置 {view.draft['x']}, {view.draft['y']}"
        p.setFont(theme.font(12))
        caption = f"目标{value}    松开应用 · Esc 取消"
        box = QRectF(8, 8, p.fontMetrics().horizontalAdvance(caption) + 16, 24)
        p.fillRect(box, QColor(theme.DARK))
        p.setPen(QColor(theme.LIGHT))
        p.drawText(box, Qt.AlignCenter, caption)
    poly = QPolygonF(corners)
    for color, width in ((theme.DARK, 3), (theme.SKY, 1)):
        p.setPen(QPen(QColor(color), width))
        p.drawPolygon(poly)
        p.drawLine((corners[0] + corners[1]) / 2, spin)
    p.setPen(QPen(QColor(theme.DARK), 1))
    p.setBrush(QColor(theme.SKY))
    for corner in corners:
        p.drawRect(QRectF(corner.x() - 4, corner.y() - 4, 8, 8))
    p.drawEllipse(spin, 5, 5)
    p.setBrush(QColor(theme.HEAD))
    p.drawEllipse(pivot, 4, 4)
    p.restore()


def drag(view, pos):
    start, c = view.origin
    pivot, _, _ = geometry(view, c, {})
    a, b = start - pivot, pos - pivot
    f = view.w.f
    if view.handle == "scale":
        scale = (
            core.value_at(c, f, "scale")
            * math.hypot(b.x(), b.y())
            / max(1, math.hypot(a.x(), a.y()))
        )
        return {"scale": min(200, max(5, round(scale)))}
    if view.handle == "angle":
        change = math.degrees(math.atan2(b.y(), b.x()) - math.atan2(a.y(), a.x()))
        return {
            "angle": (round(core.value_at(c, f, "angle") + change) + 180) % 360 - 180
        }
    delta = (pos - start) * (
        core.canvas.dimensions(view.w.d, 1080)[1] / view.canvas().height()
    )
    x, y = core.position(c, f)
    return {
        "x": max(-4000, min(4000, round(x + delta.x()))),
        "y": max(-4000, min(4000, round(y + delta.y()))),
    }
