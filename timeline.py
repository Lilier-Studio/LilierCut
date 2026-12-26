from pathlib import Path
from bisect import bisect_right
import layers
from PySide6.QtCore import Qt, QRect, QPoint, QEvent
from PySide6.QtWidgets import QWidget, QMenu, QApplication
from PySide6.QtGui import QPainter, QColor, QPen, QPolygon
from core import (
    CURVES,
    interval_curve,
    offset,
    duration,
    expand_selection,
    gaps,
    marked_range,
    edit,
    track_count,
    keyframes,
    source_tick,
    available,
    anchors,
    value_at,
    channels,
)

import theme as ui
from shortcuts import tip
import effects
import transitions
import retime
import canvas
import cue_points
import fades
from html import escape

EDGE = ui.TRACK_WIDTH
RULER = ui.RULER_HEIGHT


def tc(f, doc=None):
    fps = canvas.rate(doc)
    seconds, frame = divmod(f, fps)
    return f"{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02}:{frame:0{3 if fps > 100 else 2}}"


class Timeline(QWidget):
    def __init__(self, w):
        super().__init__()
        self.w = w
        self.setMinimumHeight(208)
        self.setAccessibleName("时间轴")
        self.hoverMode = None
        self.hover = None
        self.hoverTransition = None
        self.invalid = None
        self.setMouseTracking(True)
        self.keyTarget = None
        self.drag = None
        self.cutOrigin = None
        self.cutRequest = None
        self.captionLane = 0
        self.captionHint = None
        self.ghosts = []
        self.hint = None
        self.locked = set()
        self.boxEnd = None
        self.marquee = None
        self.waveLines = {}
        self.snap = True
        self.setFocusPolicy(Qt.StrongFocus)

    @property
    def track_top(self):
        return RULER + (26 * len(canvas.lanes(self.w.d)))

    @property
    def visible(self):
        return (
            min(track_count(self.w.d), max(1, (self.height() - self.track_top) // 40))
            if track_count(self.w.d) > 5
            or self.track_top > RULER
            and self.height() - self.track_top < 36 * track_count(self.w.d)
            else track_count(self.w.d)
        )

    @property
    def row(self):
        return min(64, (self.height() - self.track_top) // self.visible)

    def y(self, t):
        return (
            self.track_top + (self.w.vertical.value() + self.visible - 1 - t) * self.row
        )

    def track(self, y):
        return self.w.vertical.value() + max(
            0,
            min(self.visible - 1, self.visible - 1 - (y - self.track_top) // self.row),
        )

    def reveal(self, t):
        bar = self.w.vertical
        bar.setValue(max(t - self.visible + 1, min(t, bar.value())))

    def x(self, f):
        return EDGE + round(f * self.w.z) - self.w.scroll.value()

    def frame(self, x):
        return max(0, round((x - self.x(0)) / self.w.z))

    def bounds(self, c):
        return QRect(
            self.x(c["start"]),
            self.y(c["track"]) + 2,
            max(2, round(c["length"] * self.w.z)),
            self.row - 4,
        )

    def updateRange(self):
        if not hasattr(self.w, "scroll"):
            return
        bar = self.w.vertical
        bar.setRange(0, track_count(self.w.d) - self.visible)
        bar.setPageStep(self.visible)
        bar.setVisible(bar.maximum() > 0)
        self.w.scroll.setPageStep(self.width() - EDGE)
        self.w.scroll.setRange(
            0, max(0, round(duration(self.w.d) * self.w.z) + EDGE + 180 - self.width())
        )

    def resizeEvent(self, e):
        self.updateRange()

    def follow(self):
        x = self.x(self.w.f)
        if x < EDGE or x > self.width() - 22:
            self.w.scroll.setValue(round(self.w.f * self.w.z) - 60)

    def advance_head(self, previous, frame):
        """Only the two heads, current key and changed subtitle bands vary on playback."""
        for pos in (previous, frame):
            self.update(self.x(pos) - 10, 0, 21, self.height())
        for lane in canvas.lanes(self.w.d):
            rows = canvas.captions(self.w.d, lane)

            def active(pos):
                i = bisect_right(rows, [pos + 1]) - 1
                return i if i >= 0 and pos < rows[i][1] else -1

            if active(previous) != active(frame):
                self.update(EDGE, RULER + 26 * lane, self.width() - EDGE, 26)

    def paintEvent(self, e):
        p = QPainter(self)
        w = self.w
        p.fillRect(self.rect(), QColor(ui.RULER))
        active = w.d[w.i]["track"] if w.d else None
        base = w.vertical.value()
        visible = self.visible
        top = self.track_top
        dirty = (
            e.region()
            .intersected(QRect(0, top, self.width(), self.height() - top))
            .boundingRect()
        )
        dirty_from = self.frame(dirty.left() - 3)
        dirty_to = self.frame(dirty.right() + 3) + 1
        for t in range(base, base + visible):
            y = self.y(t)
            mid = y + self.row // 2
            locked = t in self.locked
            selected = active == t
            p.fillRect(
                0,
                y,
                EDGE - 1,
                self.row - 1,
                QColor(
                    ui.INK if selected else ui.HOVER if self.hover == t else ui.HEADER
                ),
            )
            if selected:
                p.fillRect(0, y, 3, self.row - 1, QColor(ui.FOCUS))
            p.fillRect(
                EDGE,
                y,
                self.width() - EDGE,
                self.row - 1,
                QColor(ui.TRACK if t % 2 else ui.ALT),
            )
            p.setPen(QColor(ui.LIGHT if selected else ui.FAINT))
            p.setFont(ui.font(13, True, True))
            p.drawText(7, mid + 4, "T" + str(t + 1))
            for mode, x, symbol, tone in (
                ("mute", 34, "M", ui.WARN),
                ("solo", 58, "S", ui.READY),
            ):
                active_mode = t in getattr(w.d, mode, [])
                rect = QRect(x + 1, mid - 11, 22, 22)
                if active_mode:
                    p.fillRect(rect, QColor(tone))
                elif self.hover == t and self.hoverMode == mode:
                    p.fillRect(rect, QColor(ui.HOVER))
                    p.setPen(QColor(ui.SKY))
                    p.drawRect(rect.adjusted(0, 0, -1, -1))
                p.setFont(ui.font(12, True))
                p.setPen(
                    QColor(
                        ui.DARK
                        if active_mode
                        else ui.LIGHT
                        if selected
                        else ui.MUTED
                        if not w.nested
                        else ui.DISABLED
                    )
                )
                p.drawText(rect, Qt.AlignCenter, symbol)
            p.drawPixmap(
                EDGE - 22,
                mid - 8,
                ui.glyph(
                    "lock" if locked else "unlock",
                    ui.WARN if locked else ui.LIGHT if selected else ui.MUTED,
                ),
            )
        p.setFont(ui.font(12, True))
        p.setPen(QColor(ui.FAINT))
        p.drawText(6, 21, f"{canvas.rate(w.d)} fps")
        p.setFont(ui.font(10, True))
        for label, y, color in [("RAM", 12, ui.SKY), ("DISK", 26, ui.READY)]:
            p.setPen(QColor(color))
            p.drawText(58, y, label)
            p.fillRect(87, y - 5, 14, 3, QColor(color))
        p.setClipRect(EDGE, 0, self.width() - EDGE, self.height())
        marked = marked_range(w.d)
        if marked:
            a, b = marked
            x0, x1 = self.x(a), self.x(b + 1)
            p.fillRect(x0, 0, max(1, x1 - x0), 18, QColor(ui.INK))
            p.fillRect(x0, 16, max(1, x1 - x0), 2, QColor(ui.SKY))
        left = self.frame(EDGE)
        right = self.frame(self.width()) + 1
        step = next(
            x
            for x in [
                5,
                10,
                15,
                *(canvas.rate(w.d) * s for s in (1, 2, 5, 10, 60, 120, 600)),
            ]
            if x * w.z >= 70
        )
        p.setFont(ui.font(11, True))
        next_label = EDGE
        for f in range(left // step * step, right + step, step):
            x = self.x(f)
            p.setPen(QColor(ui.GRID))
            p.drawLine(x, 18, x, self.height())
            p.setPen(QColor(ui.MUTED))
            stamp = tc(f, self.w.d)
            end = x + 6 + p.fontMetrics().horizontalAdvance(stamp)
            if next_label <= x + 6 and end <= self.width() - 2:
                p.drawText(x + 6, 14, stamp)
                next_label = end + 8
            p.setPen(QColor(ui.EDGE_COLOR))
            for j in range(1, 5):
                a = x + round(step * w.z * j / 5)
                p.drawLine(a, 20, a, 23)
        if marked:
            for x, sign, mark in ((x0, 1, w.d.marks[0]), (x1, -1, w.d.marks[1])):
                if mark is not None:
                    p.setPen(QPen(QColor(ui.SKY), 2))
                    p.drawLine(x, 1, x, 17)
                    p.drawLine(x, 1, x + sign * 7, 1)
        colors = {"sky": ui.SKY, "mint": ui.READY, "gold": ui.WARN, "rose": ui.ERROR}
        current = None
        for at, _, color in cue_points.rows(w.d):
            if at >= right or at >= w.preview.end:
                break
            if at < left:
                continue
            if at == w.f:
                current = color
            x = self.x(at)
            p.setPen(QPen(QColor(ui.DARK), 1))
            p.setBrush(QColor(colors[color]))
            p.drawPolygon(
                QPolygon(
                    [
                        QPoint(x - 5, 15),
                        QPoint(x + 5, 15),
                        QPoint(x + 5, 20),
                        QPoint(x, 24),
                        QPoint(x - 5, 20),
                    ]
                )
            )
        p.setBrush(Qt.NoBrush)
        pv = w.preview
        # Painting a zoomed-out ruler must not compute thousands of cache keys.
        windows = (
            pv.windows(left, right)
            if right - left <= 3600
            else (
                entry
                for entry in pv.ranges.values()
                if entry[1] < right and entry[1] + entry[2] > left
            )
        )
        for key, start, n in windows:
            for lo, hi in w.ram.ranges(key):
                x0 = self.x(start + lo)
                p.fillRect(
                    x0, RULER - 9, max(1, self.x(start + hi) - x0), 3, QColor(ui.SKY)
                )
            if key in pv.ready or key == pv.busy:
                p.fillRect(
                    self.x(start),
                    RULER - 4,
                    max(1, round(n * w.z) - 1),
                    3,
                    QColor(ui.READY if key in pv.ready else ui.WARN),
                )
        for lane in canvas.lanes(w.d):
            band = RULER + 26 * lane
            p.setClipping(False)
            p.fillRect(0, band, EDGE, 25, QColor(ui.HEADER))
            p.setPen(QColor(ui.TEXT))
            p.setFont(ui.font(12))
            p.drawText(
                QRect(0, band, EDGE, 25), Qt.AlignCenter, f"字幕  ·  CC{lane + 1}"
            )
            p.setClipRect(EDGE, band, self.width() - EDGE, 26)
            band_rect = (
                e.region()
                .intersected(QRect(EDGE, band, self.width() - EDGE, 26))
                .boundingRect()
            )
            if band_rect.isEmpty():
                continue
            start_frame = max(left, self.frame(band_rect.left() - 2))
            last_frame = min(right, self.frame(band_rect.right() + 2) + 1)
            rows = canvas.captions(w.d, lane)
            for idx in range(
                max(0, bisect_right(rows, [start_frame + 1]) - 1), len(rows)
            ):
                a, b, body = rows[idx]
                if a >= last_frame:
                    break
                if b <= start_frame:
                    continue
                rect = QRect(self.x(a), band + 1, max(1, self.x(b) - self.x(a) - 1), 23)
                p.fillRect(rect, QColor(ui.INK if a <= w.f < b else ui.RAISED))
                p.fillRect(rect.x(), rect.y(), rect.width(), 2, QColor(ui.SKY))
                if rect.width() > 20:
                    p.drawText(
                        rect.adjusted(5, 0, -3, 0),
                        Qt.AlignVCenter | Qt.AlignLeft,
                        p.fontMetrics().elidedText(
                            " ".join(body.splitlines()), Qt.ElideRight, rect.width() - 8
                        ),
                    )
            if self.captionHint and self.captionLane == lane:
                a, b = self.captionHint
                p.setPen(QPen(QColor(ui.SKY), 2, Qt.DashLine))
                p.setBrush(Qt.NoBrush)
                p.drawRect(self.x(a), band + 2, max(1, self.x(b) - self.x(a) - 1), 21)
        p.setClipRect(
            EDGE, self.track_top, self.width() - EDGE, self.height() - self.track_top
        )
        next_lines = {} if dirty.width() >= self.width() - EDGE else self.waveLines
        selected_ids = (
            self.marquee[1] if self.marquee and self.marquee[1] else w.selection()
        )
        if self.marquee:
            tint = QColor(ui.SKY)
            tint.setAlpha(48)
            p.fillRect(self.marquee[0], tint)
        strips = {
            c[transitions.OUT]["id"]: self.transition_rect(c)
            for c in w.d
            if transitions.OUT in c and base <= c["track"] < base + visible
        }
        for i, c in enumerate(w.d):
            if (
                dirty.isEmpty()
                or c["start"] >= dirty_to
                or c["start"] + c["length"] <= dirty_from
                or not base <= c["track"] < base + visible
            ):
                continue
            r = self.bounds(c)
            if r.right() < EDGE or r.left() >= self.width():
                continue
            p.save()
            p.setClipRect(r, Qt.IntersectClip)
            kind = c["kind"]
            tone = {
                "video": ui.VIDEO,
                "audio": ui.AUDIO,
                "image": ui.IMAGE,
                "null": ui.RAISED,
                "adjustment": ui.RAISED,
                "shape": ui.IMAGE,
                "title": ui.IMAGE,
                "sound": ui.AUDIO,
                "compound": ui.VIDEO,
            }[kind]
            active = i in selected_ids
            p.fillRect(
                r.adjusted(0, 0, -1, 0) if r.width() > 2 else r,
                QColor(ui.INK if active else tone),
            )
            if c["track"] in self.locked:
                p.fillRect(r, QColor(20, 29, 45, 95))
            if self.marquee:
                p.fillRect(self.marquee[0], tint)
            x0 = max(r.left(), EDGE)
            right = min(r.right(), self.width())
            thumb = w.thumbs.get(c["path"])
            if kind in layers.KINDS and right - x0 > 86:
                p.drawPixmap(
                    x0 + 6,
                    r.center().y() - 8,
                    ui.glyph("audio" if kind == "sound" else kind, ui.LIGHT),
                )
                x0 += 18
            if kind != "audio" and thumb and right - x0 > 156:
                h = min(r.height() - 4, 52)
                width = h * 16 // 9
                p.setRenderHint(QPainter.SmoothPixmapTransform)
                p.drawPixmap(QRect(x0 + 2, r.y() + 2, width, h), thumb)
                x0 += width + 2
            p.setFont(ui.font(13))
            p.setPen(QColor(ui.LIGHT))
            label = Path(c["path"]).name
            if retime.special(c):
                mode = (
                    "倒放"
                    if c.get("reverse")
                    else "定格"
                    if c.get("hold")
                    else "曲线变速"
                )
                label = mode + "  ·  " + label
            if "look" in c:
                from creative import LOOKS

                label = LOOKS[c["look"]["id"]][0] + "   " + label
            if "aex" in c:
                label = "AEX   " + label
            if "frei0r" in c:
                label = "frei0r   " + label
            if c.get("speed", 100) != 100:
                label = f"{c['speed']}%   " + label
            if "matte" in c:
                label += (
                    "   ·   色度键" if c["matte"]["type"] == "key" else "   ·   遮罩"
                )
            if c["fx"]:
                label += "   ·   FX" if effects.active(c) else "   ·   FX 已关闭"
            if c["audio"] and not c["gain"] and not anchors(c, "gain"):
                label += "   ·   静音"
            label_left = x0 + 8
            label_right = right - 8
            if transitions.IN in c:
                label_left = max(label_left, strips[c[transitions.IN]].right() + 6)
            if transitions.OUT in c:
                label_right = min(
                    label_right, strips[c[transitions.OUT]["id"]].left() - 6
                )
            baseline = (
                r.y() + 16
                if c.get("motion") or c.get("keys") or c["audio"]
                else r.center().y() + 5
            )
            if "group" in c:
                badge = f"组 {c['group']}"
                p.setFont(ui.font(11, True))
                width = p.fontMetrics().horizontalAdvance(badge) + 10
                if right - label_left >= width + 5:
                    rect = QRect(label_left, baseline - 13, width, 16)
                    p.fillRect(rect, QColor(ui.MIST))
                    p.setPen(QColor(ui.DARK))
                    p.drawText(rect, Qt.AlignCenter, badge)
                    label_left += width + 6
                p.setFont(ui.font(13))
                p.setPen(QColor(ui.LIGHT))
            p.drawText(
                label_left,
                baseline,
                p.fontMetrics().elidedText(
                    label, Qt.ElideMiddle, max(0, label_right - label_left)
                ),
            )
            wave = w.waves.get(c["path"]) if layers.audible(w.d, c["track"]) else None
            if wave and c["audio"] and (c["gain"] or anchors(c, "gain")):
                center = r.bottom() - (r.height() - 19) // 2 - 1
                p.fillRect(
                    x0, r.y() + 19, right - x0, r.height() - 19, QColor(0, 0, 0, 42)
                )
                p.setPen(QColor(ui.WAVE))
                # Clip dictionaries are replaced by core.edit. Keep only the last
                # visible geometry so playback does not resample the waveform.
                key = (i, w.z, r.x(), r.y(), r.height(), x0, right)
                entry = self.waveLines.get(key)
                if entry and entry[0] is c and entry[1] is wave:
                    lines = entry[2]
                else:
                    lines = []
                    for x in range(x0 + 3, right - 2, 2):
                        delta = (x - r.x()) / w.z
                        a = int(source_tick(c, delta) * 3 / canvas.rate(w.d))
                        b = int(
                            source_tick(c, min(c["length"], delta + 2 / w.z))
                            * 3
                            / canvas.rate(w.d)
                        )
                        if c.get("reverse"):
                            per_frame = round(300 / canvas.rate(w.d))
                            a, b = b + per_frame, a + per_frame
                        a = max(0, a)
                        gain = value_at(c, c["start"] + int(delta), "gain")
                        if "fades" in c:
                            gain *= fades.gain(c, delta)
                        level = (
                            max(
                                wave[a : max(a + 1, b)],
                                default=128,
                            )
                            - 128
                        )
                        amp = max(
                            1,
                            round(min(1, level * gain / 3000) * (r.height() - 23) / 2),
                        )
                        lines.extend([QPoint(x, center - amp), QPoint(x, center + amp)])
                next_lines[key] = (c, wave, lines)
                if lines:
                    p.drawLines(lines)
            if "fades" in c and r.width() > 12:
                p.save()
                p.setClipRect(r, Qt.IntersectClip)
                for side, edge in enumerate(fades.edges(c)):
                    if not edge:
                        continue
                    polygon = QPolygon()
                    for step in range(25):
                        delta = edge[0] * step / 24
                        px = self.x(
                            c["start"] + (c["length"] - delta if side else delta)
                        )
                        py = (
                            r.bottom()
                            - 2
                            - round(
                                (r.height() - 20)
                                * fades.factor(
                                    edge, delta if step < 24 else delta - 1e-6
                                )
                            )
                        )
                        polygon.append(QPoint(px, py))
                    for color, width in ((ui.DARK, 3), (ui.READY, 1)):
                        p.setPen(QPen(QColor(color), width))
                        p.drawPolyline(polygon)
                p.restore()
            if c.get("motion") or c.get("keys"):
                y = r.bottom() - 9
                p.setPen(QColor(ui.MIST))
                p.drawLine(x0 + 6, y, right - 6, y)
                if (
                    self.drag
                    and self.drag[0] == "box"
                    and i == w.i
                    and self.boxEnd is not None
                ):
                    left, right_edge = sorted((self.drag[1].x(), self.boxEnd))
                    box = QRect(left, y - 8, right_edge - left + 1, 17)
                    tint = QColor(ui.SKY)
                    tint.setAlpha(65)
                    p.fillRect(box, tint)
                    p.setPen(QPen(QColor(ui.LIGHT), 1, Qt.DashLine))
                    p.drawRect(box)
                for x, at in self.markers(c, r):
                    chosen = i == w.i and at in w.keySet
                    if chosen:
                        p.setPen(QPen(QColor(ui.LIGHT), 1))
                        p.setBrush(QColor(ui.DARK))
                        p.drawRect(x - 7, y - 7, 14, 14)
                    p.setPen(QPen(QColor(ui.DARK), 1))
                    p.setBrush(
                        QColor(ui.HEAD if chosen else ui.LIGHT if at == w.f else ui.SKY)
                    )
                    p.drawPolygon(
                        QPolygon(
                            [
                                QPoint(x - 5, y),
                                QPoint(x, y - 5),
                                QPoint(x + 5, y),
                                QPoint(x, y + 5),
                            ]
                        )
                    )
                p.setBrush(Qt.NoBrush)
            if active:
                p.setPen(QPen(QColor(ui.SKY), 2))
                p.drawRect(r.adjusted(1, 1, -1, -1))
                for x in (r.left() + 2, r.right() - 3):
                    p.fillRect(x, r.center().y() - 5, 2, 11, QColor(ui.LIGHT))
            p.restore()
        self.waveLines = next_lines
        # The strip occupies the title row. The lower edge remains a trim handle.
        for c in w.d:
            if transitions.OUT not in c or not base <= c["track"] < base + self.visible:
                continue
            bar = strips[c[transitions.OUT]["id"]]
            if bar.right() < EDGE or bar.left() >= self.width():
                continue
            spec = c[transitions.OUT]
            active = spec["id"] == w.activeTransition
            hover = spec["id"] == self.hoverTransition
            p.fillRect(bar.adjusted(-1, -1, 1, 1), QColor(ui.DARK))
            p.fillRect(bar, QColor(ui.SKY if active else ui.INK if hover else ui.DARK))
            p.setPen(QPen(QColor(ui.LIGHT if active or hover else ui.SKY), 1))
            p.setBrush(Qt.NoBrush)
            p.drawRect(bar.adjusted(0, 0, -1, -1))
            if active:
                p.setPen(QColor(ui.DARK))
            p.setFont(ui.font(12))
            title = f"{transitions.title(spec)}  {spec['frames']} 帧"
            room = bar.intersected(
                QRect(EDGE, bar.y(), self.width() - EDGE, bar.height())
            )
            # Keep text stationary during partial playback repaints. Leave the
            # cut clear for the playhead when parked on the edit point.
            cut = self.x(c["start"] + c["length"])
            if room.left() <= cut <= room.right() and room.width() >= 28:
                if cut < room.center().x():
                    room.setLeft(cut + 2)
                else:
                    room.setRight(cut - 2)
            if room.width() >= 12:
                if room.width() <= p.fontMetrics().horizontalAdvance(title) + 20:
                    title = transitions.title(spec)
                show_name = room.width() > p.fontMetrics().horizontalAdvance(title) + 20
                x = room.left() + 3 if show_name else room.center().x() - 4
                p.drawLine(x, bar.bottom() - 3, x + 8, bar.top() + 3)
                p.drawLine(x, bar.top() + 3, x + 8, bar.bottom() - 3)
                if show_name:
                    p.drawText(room.adjusted(14, 0, -2, 0), Qt.AlignCenter, title)
        for hint in self.ghosts or (
            [self.hint or self.invalid] if self.hint or self.invalid else []
        ):
            r = self.bounds(hint)
            color = QColor(ui.ERROR if self.invalid else ui.SKY)
            p.setPen(QPen(QColor(ui.DARK), 3))
            p.drawRect(r.adjusted(1, 1, -1, -1))
            p.setPen(QPen(color, 2, Qt.DashLine))
            color.setAlpha(44 if self.cutRequest and hint is not self.hint else 80)
            p.fillRect(r, color)
            p.drawRect(r.adjusted(1, 1, -1, -1))
        if self.cutRequest and self.hint:
            op, args = self.cutRequest
            r = self.bounds(self.hint)
            moving = op == "magnetic_move"
            # A ripple head changes the source in-point but moves the far edge.
            x = (
                r.left()
                if moving or (op == "roll" and args["side"] == "left")
                else r.right()
            )
            p.save()
            p.setPen(QPen(QColor(ui.DARK), 5))
            p.drawLine(x, r.top(), x, r.bottom())
            p.setPen(QPen(QColor(ui.GLINT), 3))
            p.drawLine(x, r.top(), x, r.bottom())
            p.setPen(QPen(QColor(ui.DARK), 1))
            p.setBrush(QColor(ui.GLINT))
            top = r.top()
            p.drawPolygon(
                QPolygon([QPoint(x - 6, top), QPoint(x + 6, top), QPoint(x, top + 9)])
            )
            if moving and r.width() > 52:
                badge = QRect(r.left() + 7, top + 3, 36, 18)
                p.fillRect(badge, QColor(ui.SKY))
                p.setFont(ui.font(12))
                p.drawText(badge, Qt.AlignCenter, "插入")
            p.restore()
        p.setClipRect(EDGE, 0, self.width() - EDGE, self.height())
        if self.keyTarget is not None:
            targets = [self.keyTarget]
            if w.keySet and self.drag:
                targets = [at + self.keyTarget - self.drag[2] for at in w.keySet]
            p.setPen(QPen(QColor(ui.SKY), 2, Qt.DashLine))
            for target in targets:
                x = self.x(target)
                p.drawLine(x, RULER, x, self.height())
        if self.marquee:
            rect, _ = self.marquee
            p.setPen(QPen(QColor(ui.LIGHT), 1, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRect(rect.adjusted(0, 0, -1, -1))
        x = self.x(w.f)
        # The edge keeps the playhead legible over pale clips and images.
        p.setPen(QPen(QColor(ui.DARK), 3))
        p.drawLine(x, 25, x, self.height())
        p.setPen(QPen(QColor(ui.HEAD), 1))
        p.drawLine(x, 23, x, self.height())
        p.setClipping(False)
        if x >= EDGE:
            p.setBrush(QColor(ui.HEAD))
            p.drawPolygon(
                QPolygon(
                    [
                        QPoint(x - 5, 16),
                        QPoint(x + 5, 16),
                        QPoint(x + 5, 21),
                        QPoint(x, 27),
                        QPoint(x - 5, 21),
                    ]
                )
            )
            if current:
                p.setPen(QPen(QColor(ui.DARK), 1))
                p.setBrush(QColor(colors[current]))
                p.drawRect(x - 3, 17, 6, 5)
        if self.hasFocus():
            p.fillRect(0, 0, EDGE, 2, QColor(ui.SKY))

    def lockTrack(self, t):
        self.locked.symmetric_difference_update([t])
        self.w.refresh()
        self.w.note(f"T{t + 1} 已锁定" if t in self.locked else f"T{t + 1} 已解锁")

    def transition_rect(self, clip):
        a, b = transitions.span(clip)
        x = self.x(a)
        width = self.x(b) - x
        # Below icon size, centre the marker on the true time span.
        x -= max(0, 12 - width) // 2
        return QRect(
            x, self.bounds(clip).top() + 2, max(12, width), min(18, self.row - 18)
        )

    def transition_at(self, point):
        if point.x() < EDGE or point.y() < self.track_top:
            return None
        track = self.track(point.y())
        if not self.y(track) <= point.y() < self.y(track) + min(24, self.row - 10):
            return None
        # At low zoom, give short strips a wider target without distorting time.
        # The closest visible strip wins when neighbouring targets intersect.
        best = None
        for i, c in enumerate(self.w.d):
            if transitions.OUT not in c or c["track"] != track:
                continue
            bar = self.transition_rect(c)
            if bar.right() < EDGE or bar.left() >= self.width():
                continue
            distance = max(0, bar.left() - point.x(), point.x() - bar.right())
            if distance <= max(0, (25 - bar.width()) // 2):
                candidate = (distance, abs(bar.center().x() - point.x()), i)
                if best is None or candidate < best:
                    best = candidate
        if best is None:
            return None
        if point.y() >= self.y(track) + self.row - 18:
            hit, _ = self.hit(point)
            if hit is not None and self.markerAt(self.w.d[hit], point) is not None:
                return None
        i = best[2]
        uid = self.w.d[i][transitions.OUT]["id"]
        other = next(j for j, c in enumerate(self.w.d) if c.get(transitions.IN) == uid)
        return i, other

    def select_transition(self, pair):
        w = self.w
        if w.playing:
            w.seek(w.f)
        w.i = pair[0]
        w.multi = set(pair)
        w.keySet.clear()
        spec = w.d[w.i][transitions.OUT]
        w.activeTransition = spec["id"]
        w.refresh()
        dock = w.transitionPanel.dock
        dock.show()
        dock.raise_()
        w.note(w.transitionPanel.status.text())

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            point = self.point_at(event.position().toPoint())
            if point:
                from sound_ui import open_points

                self.drag = None
                open_points(self.w, point[0])
                return
            if RULER <= event.position().y() < self.track_top:
                self.drag = None
                if event.position().x() >= EDGE:
                    self.w.seek(self.frame(event.position().x()))
                self.captionLane = int((event.position().y() - RULER) // 26)
                self.w.captionAction.trigger()
                return
            pair = self.transition_at(event.position().toPoint())
            if pair:
                if self.drag:
                    self.cancel_drag()
                self.select_transition(pair)
                self.w.transitionPanel.start_preview(loop=True)
                event.accept()
                return
            i, mode = self.hit(event.position().toPoint())
            if (
                i is not None
                and mode == "move"
                and self.w.d[i]["kind"] in ("compound", "title", "shape")
            ):
                self.cancel_drag()
                self.w.i = i
                self.w.multi.clear()
                self.w.refresh()
                self.w.editLayer.trigger()
                return
        super().mouseDoubleClickEvent(event)

    def point_at(self, pt):
        if pt.x() < EDGE or not 12 <= pt.y() <= 24:
            return None
        candidates = (
            p
            for p in cue_points.rows(self.w.d)
            if p[0] < self.w.preview.end and abs(self.x(p[0]) - pt.x()) <= 6
        )
        return min(candidates, key=lambda p: abs(self.x(p[0]) - pt.x()), default=None)

    def quick_point(self):
        from sound_ui import open_points

        w = self.w
        if self.drag or w.view.origin or not w.d:
            return
        if any(at == w.f for at, _, _ in cue_points.rows(w.d)):
            open_points(w)
            return
        if w.apply("point", action="add", frame=w.f):
            w.note(
                f"已标记 {tc(w.f, self.w.d)} · "
                + w.hint("marker", "添加备注")
                + " · "
                + w.hint("markers", "查看全部")
            )

    def jump_point(self, direction):
        w = self.w
        if self.drag or w.view.origin:
            return
        points = [row for row in cue_points.rows(w.d) if row[0] < w.preview.end]
        if not points:
            return
        if direction < 0:
            points.reverse()
        at, note, _ = next(
            (p for p in points if (p[0] - w.f) * direction > 0), points[0]
        )
        w.seek(at)
        self.follow()
        w.note(f"标记 {tc(at, self.w.d)} · {note or '未命名'}")

    def sync_marks(self):
        d = self.w.d
        points = cue_points.rows(d)
        self.pointActions["add"].setEnabled(bool(d))
        self.pointActions["list"].setEnabled(bool(d or points))
        for key in ("prev", "next"):
            self.pointActions[key].setEnabled(
                bool(points and points[0][0] < duration(d))
            )
        a, b = getattr(d, "marks", (None, None))
        for side in ("in", "out"):
            self.markActions[side].setEnabled(bool(d))
        self.markActions["clear"].setEnabled(a is not None or b is not None)
        self.markActions["jumpIn"].setEnabled(a is not None and a < duration(d))
        self.markActions["jumpOut"].setEnabled(b is not None and b < duration(d))

    def mark(self, side, frame=None):
        w = self.w
        if self.drag or w.view.origin:
            return
        if side in ("jumpIn", "jumpOut"):
            f = getattr(w.d, "marks", (None, None))[0 if side == "jumpIn" else 1]
            if f is not None and f < duration(w.d):
                w.seek(f)
                self.follow()
            return
        opts = {} if side == "clear" else {"frame": w.f if frame is None else frame}
        if w.apply("mark", side=side, **opts):
            w.note(self.range_text() or "已清除入出点")

    def range_text(self):
        marked = marked_range(self.w.d)
        if marked:
            a, b = marked
            return (
                f"导出范围 {tc(a, self.w.d)} – {tc(b, self.w.d)}（含） · {b - a + 1} 帧"
            )
        if getattr(self.w.d, "marks", [None, None]) != [None, None]:
            return "入点已超出工程，请清除或调整"
        return ""

    def close_gaps(self, track, frame=None):
        from PySide6.QtWidgets import QMessageBox

        w = self.w
        if w.line.drag or w.view.origin or track in self.locked:
            w.note("请先结束拖动并解锁目标轨道")
            return
        doc = w.d
        spans = [(a, b) for a, b in gaps(doc, track) if frame is None or a <= frame < b]
        try:
            edit(doc, "close_gaps", track=track, frame=frame)
        except (ValueError, OSError) as exc:
            w.note(str(exc))
            return
        if w.playing:
            w.seek(w.f)
        count = sum(b - a for a, b in spans)
        if frame is None:
            detail = "包含片头空隙。" if spans[0][0] == 0 else ""
            box = QMessageBox(
                QMessageBox.Question,
                "消除全部空隙",
                f"消除 T{track + 1} 的 {len(spans)} 处空隙，共 {count} 帧？",
                parent=w,
            )
            box.setInformativeText(
                detail + "只移动此轨片段，其他轨道、字幕和入出点保持原位。"
            )
            submit = box.addButton("消除空隙", QMessageBox.AcceptRole)
            cancel = box.addButton("取消", QMessageBox.RejectRole)
            box.setDefaultButton(cancel)
            box.exec()
            confirmed = box.clickedButton() is submit
            box.deleteLater()
            if not confirmed:
                return
        if doc is not w.d:
            w.note("工程已变化，请重新选择空隙")
            return
        if w.apply("close_gaps", track=track, frame=frame):
            w.note(
                f"T{track + 1} 已消除 {len(spans)} 处空隙 · {count} 帧 · "
                + w.hint("undo", "撤销")
            )

    def key_commands(self, menu):
        """One scope for the timeline, the parameter diamond and Shift+F10."""
        w = self.w
        c, at, key = w.d[w.i], w.f, w.keyChannel
        name = channels(c)[key]
        if c["track"] in self.locked:
            menu.addAction("轨道已锁定").setEnabled(False)
            menu.addAction(
                f"解锁 T{c['track'] + 1}", lambda: self.lockTrack(c["track"])
            )
            return
        selected = bool(w.keySet)
        times = keyframes(c, key)
        linked = w.linkKeys.isChecked()
        if selected:
            title = w.key_description()
        else:
            value = value_at(c, at, key)
            if key == "motion":
                value = f"{value[0]}, {value[1]} px"
            elif key in w.fields:
                value = f"{value}{w.fields[key].property('unit') or ''}"
            elif key.startswith("fx:"):
                value = f"{value}{effects.bindings(c)[key][2].unit}"
            title = f"{value} · {tc(at, w.d)}"
        menu.addAction(f"{name}关键帧 · {title}").setEnabled(False)
        menu.addSeparator()
        if not selected or w.keySet == {at}:
            peers = [k for k in channels(c) if at in keyframes(c, k)]
            if len(peers) > 1:
                w.fill_channels(menu.addMenu("同帧属性"), peers)
            if at in times:
                segment = menu.addMenu("到下一点的插值")
                segment.setEnabled(at != times[-1])
                mode = interval_curve(c, key, offset(c) + at - c["start"])
                for code, text in CURVES.items():
                    cmd = segment.addAction(
                        text,
                        lambda checked=False, m=code: w.apply(
                            "interval", channel=key, frame=at, mode=m
                        ),
                    )
                    cmd.setCheckable(True)
                    cmd.setChecked(mode == code)
                segment.addSeparator()
                segment.addAction(w.interval)
            if times:
                curves = menu.addMenu("整条属性插值")
                curves.setToolTipsVisible(True)
                for code, text in CURVES.items():
                    cmd = curves.addAction(
                        text,
                        lambda checked=False, m=code: w.apply(
                            "curve", channel=key, mode=m
                        ),
                    )
                    cmd.setToolTip(f"替换{name}的所有分段曲线")
            if at not in times:
                menu.addAction("添加" + name + "关键帧", w.toggleKey)
        if times or linked:
            menu.addActions([w.prevKey, w.nextKey])
            menu.addSeparator()
        if selected:
            menu.addActions(
                [w.keyShift, w.copyKey, w.pasteKey, w.editBtns[2], w.keyClear]
            )
        elif at in times:
            menu.addActions([w.moveKey, w.copyKey, w.pasteKey])
            if linked:
                menu.addAction(
                    "删除同帧所有属性关键帧",
                    lambda: w.apply("key_bundle", action="delete", frames=[at]),
                )
            else:
                menu.addAction(
                    "删除关键帧", lambda: w.apply("unkey", frame=at, channel=key)
                )
        else:
            menu.addAction(w.pasteKey)
        menu.addSeparator()
        menu.addActions([w.selectKeysBtn, w.clearKeys])

    def context(self, pt, *, keyboard=False):
        w = self.w
        t = self.track(pt.y())
        i = w.i if keyboard and w.d else self.hit(pt)[0]
        menu = QMenu(self)
        pair = None if keyboard else self.transition_at(pt)
        if pair or (keyboard and w.activeTransition):
            if pair:
                self.select_transition(pair)
            if w.d[w.i]["track"] in self.locked:
                track = w.d[w.i]["track"]
                menu.addAction(f"解锁 T{track + 1}", lambda: self.lockTrack(track))
            else:
                menu.addActions([w.transitionAction, w.editBtns[2]])
            menu.exec(self.mapToGlobal(pt))
            menu.deleteLater()
            return
        if i is not None:
            if w.activeTransition:
                w.activeTransition = None
                w.multi.clear()
            clip = w.d[i]
            at = None
            if "group" not in clip and not keyboard:
                at = self.markerAt(clip, pt)
            elif (
                keyboard
                and len(w.selection()) == 1
                and "group" not in clip
                and w.f in keyframes(clip)
            ):
                at = w.f
            if at is not None or i not in w.selection():
                w.multi.clear()
            w.i = i
            w.refresh()
            if at is not None:
                if at not in keyframes(clip, w.keyChannel):
                    w.choose_channel(
                        next(k for k in channels(clip) if at in keyframes(clip, k))
                    )
                if w.keySet and at not in w.keySet:
                    w.select_keys()
                w.seek(at)
                self.key_commands(menu)
                menu.exec(self.mapToGlobal(pt))
                menu.deleteLater()
                return
            if w.keySet:
                menu.addActions(
                    [w.keyShift, w.copyKey, w.pasteKey, w.editBtns[2], w.keyClear]
                )
            else:
                menu.addActions(
                    w.editBtns
                    + [
                        w.cutMenu.menuAction(),
                        w.cutAction,
                        w.layerMenu.menuAction(),
                        w.groupBtn,
                        w.ungroupBtn,
                        w.trimGroupBtn,
                        w.transitionAction,
                        w.timeAction,
                        w.processAction,
                        w.stemAction,
                        w.fadeAction,
                        w.frameAction,
                        w.gapAction,
                        w.captionAction,
                        w.detachBtn,
                        w.joinBtn,
                        w.copyAttrs,
                        w.pasteAttrs,
                        w.selectKeysBtn,
                        w.copyKey,
                        w.pasteKey,
                    ]
                )
            menu.addSeparator()
        elif pt.x() >= EDGE:
            frame = self.frame(pt.x())
            menu.addAction("定位至 " + tc(frame, self.w.d), lambda: w.seek(frame))
            menu.addAction("适应全部片段", w.fit)
            if pt.y() < RULER and frame < duration(w.d):
                from sound_ui import open_points

                point = self.point_at(pt)
                at = point[0] if point else frame
                menu.addAction(
                    "编辑标记…" if point else "在此添加标记…",
                    lambda: open_points(w, at),
                )
                menu.addAction(self.pointActions["list"])
                menu.addAction("在此设入点", lambda: self.mark("in", frame))
                menu.addAction("在此设出点（含）", lambda: self.mark("out", frame))
                menu.addAction(self.markActions["clear"])
        if pt.y() >= RULER:
            if i is None:
                spans = list(gaps(w.d, t))
                if pt.x() >= EDGE:
                    for a, b in spans:
                        if a <= frame < b:
                            single = menu.addAction(
                                f"消除此空隙（{b - a} 帧）",
                                lambda: self.close_gaps(t, frame),
                            )
                            single.setEnabled(t not in self.locked)
                            break
                compact = menu.addAction(
                    f"消除 T{t + 1} 全部空隙…", lambda: self.close_gaps(t)
                )
                compact.setEnabled(bool(spans) and t not in self.locked)
            if i is None:
                menu.addMenu(w.layerMenu)
            if not w.nested:
                for name, mode in (("静音", "mute"), ("独奏", "solo")):
                    cmd = menu.addAction(
                        f"{name} T{t + 1}",
                        lambda _=False, m=mode: w.apply("track_audio", mode=m, track=t),
                    )
                    cmd.setCheckable(True)
                    cmd.setChecked(t in getattr(w.d, mode, []))
            menu.addAction(
                ("解锁" if t in self.locked else "锁定") + f" T{t + 1}",
                lambda: self.lockTrack(t),
            )
            remove = menu.addAction(
                f"删除空轨 T{t + 1}", lambda: w.apply("remove_track", track=t)
            )
            remove.setEnabled(w.canRemove(t))
        menu.addAction(w.addTrack)
        if not menu.isEmpty():
            menu.exec(self.mapToGlobal(pt))
        menu.deleteLater()

    def step_clip(self, direction, extend):
        w = self.w
        if not w.d or self.drag:
            return
        w.activeTransition = None
        i = (w.i + direction) % len(w.d)
        w.multi = w.selection() | {i} if extend else set()
        w.i = i
        w.refresh()
        w.seek(w.d[i]["start"])
        self.reveal(w.d[i]["track"])
        self.follow()

    def event(self, event):
        if (
            event.type() == QEvent.ShortcutOverride
            and self.drag
            and self.drag[0] == "clips"
        ):
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape and not self.drag:
            self.w.multi.clear()
            self.w.select_keys()
            self.w.note("已取消选择")
        elif e.key() == Qt.Key_Escape and self.drag:
            self.cancel_drag()
        elif e.key() == Qt.Key_Menu or (
            e.key() == Qt.Key_F10 and e.modifiers() & Qt.ShiftModifier
        ):
            pt = (
                self.bounds(self.w.d[self.w.i]).center()
                if self.w.d
                else QPoint(EDGE + 1, 10)
            )
            self.context(pt, keyboard=True)
        else:
            super().keyPressEvent(e)

    def cancel_drag(self):
        self.marquee = None
        self.cutOrigin = self.cutRequest = None
        self.captionHint = None
        self.boxEnd = None
        self.ghosts = []
        self.keyTarget = None
        self.drag = self.hint = self.invalid = None
        self.unsetCursor()
        self.w.note("已取消拖动")
        self.update()

    def focusOutEvent(self, event):
        if self.drag:
            self.cancel_drag()
        super().focusOutEvent(event)

    def leaveEvent(self, e):
        self.hoverMode = None
        self.hover = None
        self.hoverTransition = None
        self.update()

    def markers(self, c, r):
        if r.width() < 24:
            return
        for at in keyframes(c):
            yield max(r.left() + 10, min(r.right() - 10, self.x(at))), at

    def markerAt(self, c, pt):
        r = self.bounds(c)
        if abs(pt.y() - (r.bottom() - 9)) <= 6:
            # At low zoom several hit areas overlap. Prefer the closest diamond.
            hits = (
                (abs(pt.x() - x), at)
                for x, at in self.markers(c, r)
                if abs(pt.x() - x) <= 5
            )
            return min(hits, default=(0, None))[1]

    def hit(self, pt):
        if pt.x() < EDGE or pt.y() < self.track_top:
            return None, "seek"
        base = self.w.vertical.value()
        end = base + self.visible
        for i, c in enumerate(self.w.d):
            if not base <= c["track"] < end:
                continue
            r = self.bounds(c)
            if r.contains(pt):
                if r.width() >= 15:
                    if pt.x() - r.left() < 6:
                        return i, "left"
                    if r.right() - pt.x() < 6:
                        return i, "right"
                return i, "move"
        return None, "seek"

    def caption_hit(self, x, lane=0):
        if x < EDGE:
            return None
        for i, (a, b, _) in enumerate(canvas.captions(self.w.d, lane)):
            left, right = self.x(a), self.x(b)
            if left <= x < right:
                if right - left >= 16:
                    if x - left < 6:
                        return i, "left"
                    if right - x <= 6:
                        return i, "right"
                return i, "move"
        return None

    def drag_caption(self, x, modifiers):
        _, press, (doc, i, mode) = self.drag
        if self.w.d is not doc:
            self.cancel_drag()
            return
        rows = canvas.captions(doc, self.captionLane)
        a, b, _ = rows[i]
        lo = rows[i - 1][1] if i else 0
        hi = rows[i + 1][0] if i + 1 < len(rows) else duration(doc)
        delta = round((x - press.x()) / self.w.z)
        if self.snap and not modifiers & Qt.AltModifier and delta:
            marks = {lo, hi, self.w.f}
            for c in doc:
                marks.update((c["start"], c["start"] + c["length"]))
            edges = (a, b) if mode == "move" else (a,) if mode == "left" else (b,)
            shift = min(
                (target - edge - delta for target in marks for edge in edges), key=abs
            )
            if abs(shift * self.w.z) <= 7:
                delta += shift
        if mode == "move":
            delta = max(lo - a, min(hi - b, delta))
            a += delta
            b += delta
        elif mode == "left":
            a = max(lo, min(b - 1, a + delta))
        else:
            b = min(hi, max(a + 1, b + delta))
        self.captionHint = (a, b)
        self.w.note(
            f"字幕 {i + 1} · {tc(a, self.w.d)} – {tc(b - 1, self.w.d)} · {b - a} 帧 · Esc 取消"
        )
        self.update()

    def preview_marquee(self, pt):
        _, start, (doc, base) = self.drag
        if (
            self.marquee is None
            and (pt - start).manhattanLength() < QApplication.startDragDistance()
        ):
            return
        area = QRect(EDGE, self.track_top, self.width() - EDGE, self.visible * self.row)
        rect = QRect(start, pt).normalized().intersected(area)
        locked_groups = {
            c["group"] for c in doc if "group" in c and c["track"] in self.locked
        }
        hits = expand_selection(
            doc,
            (
                i
                for i, c in enumerate(doc)
                if c["track"] not in self.locked
                and c.get("group") not in locked_groups
                and rect.intersects(self.bounds(c))
            ),
        )
        selected = base | hits if hits else set()
        if not self.marquee or len(self.marquee[1]) != len(selected):
            self.w.note(f"框选 {len(selected)} 段 · Esc 取消")
        self.marquee = rect, selected
        self.setCursor(Qt.CrossCursor)
        self.update()

    def mousePressEvent(self, e):
        w = self.w
        self.marquee = None
        pt = e.position().toPoint()
        t = self.track(pt.y())
        self.boxEnd = None
        self.keyTarget = None
        self.drag = None
        self.cutOrigin = self.cutRequest = None
        self.ghosts = []
        self.hint = None
        self.invalid = None
        if RULER <= pt.y() < self.track_top:
            self.captionLane = (pt.y() - RULER) // 26
            hit = self.caption_hit(pt.x(), self.captionLane)
            if e.button() == Qt.LeftButton and hit:
                if w.playing:
                    w.seek(w.f)
                self.captionHint = None
                self.drag = ("caption", pt, (w.d, *hit))
                return
            if pt.x() >= EDGE:
                w.seek(self.frame(pt.x()))
            if e.button() == Qt.RightButton or pt.x() < EDGE:
                w.captionAction.trigger()
            return
        if e.button() == Qt.RightButton:
            self.context(pt)
            return
        if e.button() != Qt.LeftButton:
            return
        point = self.point_at(pt)
        if point:
            w.seek(point[0])
            w.note(f"标记 {tc(point[0], self.w.d)} · {point[1] or '未命名'}")
            return
        if pt.x() < EDGE:
            if pt.y() >= RULER:
                if 34 <= pt.x() < 82:
                    w.apply(
                        "track_audio", mode="mute" if pt.x() < 58 else "solo", track=t
                    )
                else:
                    self.lockTrack(t)
            return
        i, mode = self.hit(pt)
        if not e.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier):
            pair = self.transition_at(pt)
            if pair:
                self.select_transition(pair)
                return
        if w.activeTransition and i is not None:
            w.activeTransition = None
            w.multi.clear()
        if i is not None:
            selected = w.selection()
            if (
                e.modifiers() & Qt.ShiftModifier
                and t not in self.locked
                and "group" not in w.d[i]
            ):
                w.multi.clear()
                w.i = i
                w.refresh()
                if w.playing:
                    w.seek(w.f)
                self.drag = ("box", pt, w.f)
                self.boxEnd = pt.x()
                w.note("框选" + w.key_scope_name() + "关键帧 · Esc 取消")
                return
            if e.modifiers() & Qt.ControlModifier:
                w.keySet.clear()
                selected.symmetric_difference_update(expand_selection(w.d, [i]))
                w.multi = selected
                w.i = i if i in selected or not selected else min(selected)
                w.refresh()
                return
            if i not in selected or mode != "move":
                w.multi.clear()
            w.i = i
            w.refresh()
            if w.titlePanel.source is w.d[i] and mode == "move":
                w.titlePanel.reveal()
        elif pt.y() >= self.track_top:
            # Defer the click until release. A drag must never scrub or discard
            # the previous selection before the user commits it.
            if w.playing:
                w.seek(w.f)
            base = w.selection() if e.modifiers() & Qt.ControlModifier else set()
            self.drag = ("clips", pt, (w.d, base))
            return
        f = self.frame(pt.x())
        anchor = w.f
        if i is not None:
            c = w.d[i]
            key = None if "group" in c else self.markerAt(c, pt)
            if key is not None:
                w.multi.clear()
                w.refresh()
                if key not in keyframes(c, w.keyChannel):
                    w.choose_channel(
                        next(k for k in channels(c) if key in keyframes(c, k))
                    )
                if (
                    w.linkKeys.isChecked()
                    and key not in w.keySet
                    and t not in self.locked
                ):
                    w.select_keys([key])
                elif w.keySet and key not in w.keySet:
                    w.select_keys()
                w.seek(key)
                if t not in self.locked:
                    self.drag = ("key", pt, key)
                return
            if w.keySet:
                w.select_keys()
            f = max(c["start"], min(f, c["start"] + c["length"] - 1))
            if any(w.d[j]["track"] in self.locked for j in w.selection()):
                mode = "seek"
        self.drag = (mode, pt, anchor)
        tool = w.cutMode.currentData()
        if (mode in ("left", "right") and tool != "normal") or (
            mode == "move" and tool == "magnetic"
        ):
            if w.playing:
                w.seek(anchor)
            if len(w.selection()) != 1 or "group" in w.d[i]:
                self.drag = None
                w.note(
                    "此模式需要未编组的单个片段 · " + w.hint("normal", "恢复常规剪辑")
                )
                return
            self.cutOrigin = (w.d, i, tool)
            return
        if mode in ("left", "right") and "group" in w.d[i]:
            # Keep the original playhead for cancellation and undo.
            if w.playing:
                w.seek(anchor)
            return
        w.seek(f)

    def preview_cut(self, pt, modifiers):
        w = self.w
        doc, i, tool = self.cutOrigin
        if w.d is not doc or w.i != i or w.selection() != {i}:
            self.cancel_drag()
            return
        side, press, anchor = self.drag
        self.cutRequest = self.hint = self.invalid = None
        self.ghosts = []
        if (pt - press).manhattanLength() < 3:
            self.update()
            return
        clip = doc[i]
        start, length = clip["start"], clip["length"]
        if side == "move":
            op = "magnetic_move"
            args = {"track": self.track(pt.y()), "frame": self.frame(pt.x())}
            invalid = dict(clip, start=args["frame"], track=args["track"])
            title = "磁性插入"
        else:
            op = "roll" if tool == "roll" else "ripple_trim"
            delta = round((pt.x() - press.x()) / w.z)
            edge = start if side == "left" else start + length
            if self.snap and not modifiers & Qt.AltModifier:
                marks = [0, anchor]
                marks.extend(
                    at for at, _, _ in cue_points.rows(doc) if at < w.preview.end
                )
                for other in doc:
                    if other is not clip:
                        marks.extend([other["start"], other["start"] + other["length"]])
                adjust = min((at - edge - delta for at in marks), key=abs)
                if abs(adjust * w.z) <= 7:
                    delta += adjust
            args = {"side": side, "delta": delta}
            invalid = dict(
                clip, length=max(1, length + (delta if side == "right" else -delta))
            )
            if side == "left" and op == "roll":
                invalid["start"] = max(0, start + delta)
            title = ("滚动切点" if op == "roll" else "波纹裁剪") + f" {delta:+d} 帧"
        try:
            if clip["track"] in self.locked or args.get("track") in self.locked:
                raise ValueError("轨道已锁定，请先解锁")
            after = edit(doc, op, i, **args)
            self.ghosts = [b for a, b in zip(doc, after) if a != b]
            self.setCursor(Qt.ClosedHandCursor if side == "move" else Qt.SizeHorCursor)
            if self.ghosts:
                self.cutRequest = (op, args)
                self.hint = c = after[i]
                w.note(
                    f"{title}   T{c['track'] + 1}   {tc(c['start'], self.w.d)}   "
                    f"时长 {c['length']} 帧 · 影响 {len(self.ghosts)} 段 · Esc 取消"
                )
            else:
                w.note("位置未改变")
        except ValueError as exc:
            self.invalid = invalid
            self.setCursor(Qt.ForbiddenCursor)
            w.note(str(exc))
        self.update()

    def mouseMoveEvent(self, e):
        pt = e.position().toPoint()
        w = self.w
        if self.drag and self.cutOrigin:
            self.preview_cut(pt, e.modifiers())
            return
        if self.drag and self.drag[0] == "caption":
            self.drag_caption(pt.x(), e.modifiers())
            return
        if not self.drag:
            i, mode = self.hit(pt)
            pair = self.transition_at(pt)
            spec = w.d[pair[0]][transitions.OUT] if pair else None
            uid = spec["id"] if spec else None
            if uid != self.hoverTransition:
                self.hoverTransition = uid
                self.update()
            if RULER <= pt.y() < self.track_top:
                hit = self.caption_hit(pt.x(), (pt.y() - RULER) // 26)
                self.setCursor(
                    Qt.SizeHorCursor
                    if hit and hit[1] != "move"
                    else Qt.OpenHandCursor
                    if hit
                    else Qt.PointingHandCursor
                )
                self.setToolTip(
                    tip(
                        w.captionAction,
                        "拖动调整字幕位置或边缘 · Alt 临时关闭吸附 · 双击编辑",
                    )
                )
                return
            if pt.y() < RULER:
                if self.hover is not None:
                    self.hoverMode = None
                    self.hover = None
                    self.update()
                self.unsetCursor()
                point = self.point_at(pt)
                if point:
                    self.setCursor(Qt.PointingHandCursor)
                    self.setToolTip(
                        f"<b>标记 {tc(point[0], self.w.d)}</b><br>{escape(point[1] or '未命名')}<br>双击编辑 · "
                        + escape(w.hint("markers", "查看全部"))
                    )
                    return
                state = "上排浅蓝为内存帧，下排绿色为磁盘缓存，黄色为合成中"
                frame = self.frame(pt.x())
                if pt.x() >= EDGE and frame < w.preview.end:
                    key = w.preview.frame_key(frame)
                    flags = []
                    if key in w.ram:
                        flags.append("内存命中")
                    if key[0] in w.preview.ready:
                        flags.append("磁盘就绪")
                    elif key[0] == w.preview.busy:
                        flags.append("合成中")
                    state = (
                        tc(frame, self.w.d)
                        + "   "
                        + (" · ".join(flags) or "未缓存")
                        + "\n"
                        + state
                    )
                self.setToolTip((self.range_text() + "\n" + state).strip())
                return
            hover = self.track(pt.y()) if pt.x() < EDGE and pt.y() >= RULER else None
            audio_mode = (
                ("mute" if pt.x() < 58 else "solo") if 34 <= pt.x() < 82 else None
            )
            if hover != self.hover or audio_mode != self.hoverMode:
                self.hoverMode = audio_mode
                self.hover = hover
                self.update()
            if hover is not None:
                self.setToolTip(
                    (
                        "子序列使用主轨混音"
                        if w.nested
                        else ("静音" if audio_mode == "mute" else "独奏")
                        + f" T{hover + 1} · 影响预览和导出"
                    )
                    if audio_mode
                    else ("解锁" if hover in self.locked else "锁定") + f" T{hover + 1}"
                )
                self.setCursor(Qt.PointingHandCursor)
                return
            if spec:
                hint = (
                    "轨道已锁定，单击查看"
                    if w.d[pair[0]]["track"] in self.locked
                    else tip(w.transitionAction, "单击调整属性 · 双击预演")
                )
                self.setToolTip(
                    f"{transitions.title(spec)} · {spec['frames']} 帧\n{hint}"
                )
                self.setCursor(Qt.PointingHandCursor)
                return
            if i is not None and "group" in w.d[i]:
                locked = any(
                    w.d[j]["track"] in self.locked for j in expand_selection(w.d, [i])
                )
                edge = mode in ("left", "right")
                tool = w.cutMode.currentData()
                if tool == "magnetic" or (edge and tool != "normal"):
                    self.setCursor(Qt.ForbiddenCursor)
                    self.setToolTip(
                        "编组移动与同步裁边 · " + w.hint("normal", "恢复常规剪辑")
                    )
                    return
                self.setCursor(
                    Qt.ForbiddenCursor
                    if locked
                    else Qt.SizeHorCursor
                    if edge
                    else Qt.OpenHandCursor
                )
                info = (
                    "组内有锁定轨道"
                    if locked
                    else "拖动同步裁边 · "
                    + w.hint("trim_group", "精确输入")
                    + " · Alt 临时关闭吸附"
                    if edge
                    else "拖动整组 · " + w.hint("ungroup", "取消编组后可单独编辑")
                )
                self.setToolTip(f"组 {w.d[i]['group']} · {info}")
                return
            if i is not None and self.markerAt(w.d[i], pt) is not None:
                self.setCursor(Qt.PointingHandCursor)
                self.setToolTip(
                    "右键编辑关键帧 · 拖动改时间 · Shift 单击增减选择或拖动框选 · Esc 取消"
                )
                return
            if i is not None and self.w.d[i]["track"] in self.locked:
                self.setToolTip("已锁定 · 点击轨头解锁")
                self.setCursor(Qt.ForbiddenCursor)
                return
            tool = w.cutMode.currentData()
            if i is not None and (
                tool == "magnetic" or (tool != "normal" and mode in ("left", "right"))
            ):
                self.setToolTip(
                    w.cutMode.currentText()
                    + " · "
                    + w.cutMode.currentData(Qt.ToolTipRole)
                )
                self.setCursor(
                    Qt.OpenHandCursor if mode == "move" else Qt.SizeHorCursor
                )
                return
            self.setToolTip(
                "拖动裁剪边缘"
                if mode in ("left", "right")
                else "拖动移动片段 · Alt 临时关闭吸附"
                if i is not None
                else "单击定位 · 拖动框选片段 · Ctrl 拖动追加 · 拖动标尺定位"
            )
            self.setCursor(
                Qt.SizeHorCursor
                if mode in ("left", "right")
                else Qt.OpenHandCursor
                if mode == "move"
                else Qt.ArrowCursor
            )
            return
        mode, pt0, anchor = self.drag
        if mode == "clips":
            self.preview_marquee(pt)
            return
        if mode == "box":
            self.boxEnd = pt.x()
            self.update()
            return
        if mode == "key":
            c = w.d[w.i]
            target = anchor + round((pt.x() - pt0.x()) / w.z)
            moving = w.keySet or {anchor}
            occupied = set(keyframes(c, w.key_scope())) - moving
            if target == anchor:
                self.keyTarget = None
                self.unsetCursor()
            elif any(
                not c["start"] <= at + target - anchor < c["start"] + c["length"]
                or at + target - anchor in occupied
                for at in moving
            ):
                self.keyTarget = None
                self.setCursor(Qt.ForbiddenCursor)
                w.note(
                    "请选择片段内没有关键帧的位置"
                    if w.linkKeys.isChecked()
                    else "请选择片段内没有同属性关键帧的位置"
                )
            else:
                self.keyTarget = target
                self.setCursor(Qt.ClosedHandCursor)
                w.note(w.key_scope_name() + "关键帧   " + tc(target, self.w.d))
            self.update()
            return
        if mode == "seek":
            w.seek(self.frame(pt.x()))
            return
        self.hint = self.invalid = None
        self.ghosts = []
        if (pt - pt0).manhattanLength() < 3:
            self.update()
            return
        c = w.d[w.i]
        t = c["track"]
        a = c["start"]
        b = a + c["length"]
        delta = round((pt.x() - pt0.x()) / w.z)
        marks = [0, anchor]
        marks.extend(at for at, _, _ in cue_points.rows(w.d) if at < w.preview.end)
        selected = w.selection()
        for i, s in enumerate(w.d):
            if i not in selected:
                marks.extend([s["start"], s["start"] + s["length"]])
        if self.snap and not e.modifiers() & Qt.AltModifier:
            targets = [a, b] if mode == "move" else [a if mode == "left" else b]
            adjust = min((x - y - delta for x in marks for y in targets), key=abs)
            if abs(adjust * w.z) <= 7:
                delta += adjust
        grouped_edge = mode in ("left", "right") and "group" in c
        if grouped_edge:
            kw = dict(
                action="trim",
                indices=sorted(selected),
                left_delta=delta if mode == "left" else 0,
                right_delta=delta if mode == "right" else 0,
            )
            op = "batch"
            for j in selected:
                other = w.d[j]
                left = max(0, other["start"] + kw["left_delta"])
                right = other["start"] + other["length"] + kw["right_delta"]
                self.ghosts.append(dict(other, start=left, length=max(1, right - left)))
        elif mode == "move":
            kw = dict(start=max(0, a + delta), track=self.track(pt.y()))
            op = "set"
        else:
            kw = (
                {
                    "left": min(
                        b - 1,
                        max(0, a - retime.left_room(c), a + delta),
                    )
                }
                if mode == "left"
                else {"right": min(a + available(c), max(a + 1, b + delta))}
            )
            op = "trim"
        self.hint = None
        try:
            if grouped_edge and any(w.d[j]["track"] in self.locked for j in selected):
                raise ValueError("组内有锁定轨道")
            if mode == "move" and len(selected) > 1:
                dt = kw["start"] - a
                dy = kw["track"] - t
                self.ghosts = [
                    dict(w.d[j], start=w.d[j]["start"] + dt, track=w.d[j]["track"] + dy)
                    for j in selected
                ]
                if any(
                    x["track"] in self.locked
                    for x in self.ghosts + [w.d[j] for j in selected]
                ):
                    raise ValueError("选择或目标中有锁定轨道")
                op = "batch"
                kw = dict(indices=sorted(selected), action="move", frames=dt, tracks=dy)
            if kw.get("track") in self.locked:
                raise ValueError("目标轨道已锁定")
            self.setCursor(Qt.ClosedHandCursor if mode == "move" else Qt.SizeHorCursor)
            self.hint = edit(w.d, op, w.i, **kw)[w.i]
            prefix = (
                f"整组 {len(selected)} 段   {'左' if mode == 'left' else '右'}边缘 {delta:+d} 帧     "
                if grouped_edge
                else ""
            )
            w.note(
                prefix
                + f"起点 {tc(self.hint['start'], self.w.d)}     时长 {self.hint['length']} 帧"
            )
        except ValueError as exc:
            self.invalid = (
                dict(c, start=max(0, a + delta), track=self.track(pt.y()))
                if mode == "move"
                else dict(
                    c,
                    start=kw.get("left", a),
                    length=kw.get("right", b) - kw.get("left", a),
                )
            )
            self.setCursor(Qt.ForbiddenCursor)
            w.note(str(exc))
        self.update()

    def mouseReleaseEvent(self, e):
        w = self.w
        if self.drag and self.drag[0] == "clips":
            _, start, (doc, _) = self.drag
            if e.button() != Qt.LeftButton or doc is not w.d:
                self.cancel_drag()
                return
            self.preview_marquee(e.position().toPoint())
            box = self.marquee
            self.drag = self.marquee = None
            self.unsetCursor()
            self.update()
            if box and not box[1]:
                w.note("未框到可选片段，已保留原选择")
                return
            w.activeTransition = None
            w.keySet.clear()
            w.keyOwner = None
            w.multi = box[1] if box else set()
            if box and w.i not in w.multi:
                w.i = min(w.multi, key=lambda i: (doc[i]["start"], doc[i]["track"], i))
            w.refresh()
            if box:
                w.note(f"已选 {len(w.multi)} 段")
            else:
                w.seek(self.frame(start.x()))
            return
        c = self.hint
        drag = self.drag
        invalid = self.invalid
        self.drag = self.hint = self.invalid = None
        self.ghosts = []
        self.unsetCursor()
        if self.cutOrigin:
            doc, i, _ = self.cutOrigin
            request = self.cutRequest
            self.cutOrigin = self.cutRequest = None
            if (
                e.button() == Qt.LeftButton
                and w.d is doc
                and w.i == i
                and w.selection() == {i}
            ):
                if request:
                    op, args = request
                    if w.apply(op, **args):
                        w.note(
                            "已应用"
                            + w.cutMode.currentText()
                            + " · "
                            + w.hint("undo", "撤销")
                        )
                elif (
                    not invalid
                    and (e.position().toPoint() - drag[1]).manhattanLength() < 3
                ):
                    w.seek(
                        min(
                            self.frame(e.position().x()),
                            doc[i]["start"] + doc[i]["length"] - 1,
                        )
                    )
        elif drag and drag[0] == "caption":
            doc, i, _ = drag[2]
            hint, self.captionHint = self.captionHint, None
            if w.d is doc and hint is not None and e.button() == Qt.LeftButton:
                rows = list(canvas.captions(doc, self.captionLane))
                rows[i] = [*hint, rows[i][2]]
                if w.apply(
                    "captions",
                    lane=self.captionLane,
                    rows=rows,
                    style=canvas.style(doc, self.captionLane),
                ):
                    w.seek(hint[0])
                    self.follow()
            elif w.d is doc and hint is None:
                w.seek(self.frame(e.position().x()))
        elif drag and drag[0] == "box":
            clip = w.d[w.i]
            pt = e.position().toPoint()
            times = set(keyframes(clip, w.key_scope()))
            if abs(pt.x() - drag[1].x()) < 3:
                at = self.markerAt(clip, drag[1])
                if at is not None:
                    if at not in times:
                        w.choose_channel(
                            next(k for k in channels(clip) if at in keyframes(clip, k))
                        )
                    w.select_keys(w.keySet ^ {at})
                    w.seek(at)
            else:
                left, right = sorted((pt.x(), drag[1].x()))
                w.select_keys(
                    at
                    for x, at in self.markers(clip, self.bounds(clip))
                    if at in times and left <= x <= right
                )
            self.boxEnd = None
        elif drag and drag[0] == "key":
            target = self.keyTarget
            self.keyTarget = None
            if target is not None and w.keySet:
                w.shift_keys(target - drag[2], drag[2])
            elif target is not None and w.apply(
                "move_key", channel=w.keyChannel, frame=drag[2], to=target
            ):
                w.seek(target)
                self.follow()
        elif c:
            if drag[0] in ("left", "right") and "group" in c:
                original = w.d[w.i]
                w.apply(
                    "trim",
                    left_delta=c["start"] - original["start"],
                    right_delta=c["start"]
                    + c["length"]
                    - original["start"]
                    - original["length"],
                )
                self.update()
                return
            if drag[0] == "move":
                ok = w.apply("set", track=c["track"], start=c["start"])
            else:
                ok = w.apply("trim", left=c["start"], right=c["start"] + c["length"])
            if ok:
                w.seek(c["start"])
        elif drag and drag[0] == "move" and not invalid and len(w.selection()) > 1:
            w.multi.clear()
            w.refresh()
        self.update()

    def wheelEvent(self, e):
        if self.drag and self.drag[0] == "clips":
            return
        if e.modifiers() & Qt.ControlModifier:
            self.w.zoom(1 if e.angleDelta().y() > 0 else -1)
        elif (
            self.w.vertical.isVisible()
            and not e.modifiers() & Qt.ShiftModifier
            and e.angleDelta().y()
        ):
            self.w.vertical.setValue(
                self.w.vertical.value() + (1 if e.angleDelta().y() > 0 else -1)
            )
        else:
            self.w.scroll.setValue(
                self.w.scroll.value() - e.angleDelta().y() - e.angleDelta().x()
            )
