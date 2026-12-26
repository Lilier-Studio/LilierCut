"""Dockable filter/effect browsers. Only an explicit click or drop edits the stack."""

from pathlib import Path
import hashlib
from PySide6.QtCore import Qt, QSize, QMimeData, QTimer, QEvent
from PySide6.QtGui import QIcon, QImage, QPixmap, QDrag, QColor, QPen
from PySide6.QtWidgets import QStyledItemDelegate, QStyle
import theme
from PySide6.QtWidgets import (
    QListWidget,
    QListWidgetItem,
    QLineEdit,
    QVBoxLayout,
    QHBoxLayout,
    QFileDialog,
    QWidget,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
)
import core
import effects
from workspace import Header, Choice, Check, FocusedButton, Number


MIME = "application/x-lilier-effect"


class TilePainter(QStyledItemDelegate):
    def paint(self, p, option, index):
        rect = option.rect.adjusted(1, 1, -1, -1)
        active = option.state & QStyle.State_Selected
        hover = option.state & QStyle.State_MouseOver
        p.save()
        p.fillRect(
            rect, QColor(theme.INK if active else theme.HOVER if hover else theme.PANEL)
        )
        icon = index.data(Qt.DecorationRole)
        if icon:
            icon.paint(p, rect.adjusted(4, 2, -4, -22))
        p.setPen(QColor(theme.LIGHT if active else theme.TEXT))
        p.drawText(
            rect.adjusted(2, 55, -2, 0),
            Qt.AlignCenter,
            option.fontMetrics.elidedText(
                index.data(), Qt.ElideRight, rect.width() - 4
            ),
        )
        if index.data(Qt.UserRole + 1):
            badge = rect.adjusted(4, 3, 0, 0)
            badge.setSize(QSize(17, 17))
            p.fillRect(badge, QColor(theme.SKY))
            theme.icon("check", theme.DARK).paint(p, badge)
        if active or hover:
            p.setPen(QPen(QColor(theme.SKY), 2 if active else 1))
            p.drawRect(rect.adjusted(0, 0, -1, -1))
        p.restore()


class Tiles(QListWidget):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.setItemDelegate(TilePainter(self))
        self.setViewMode(QListWidget.IconMode)
        self.setMovement(QListWidget.Static)
        self.setItemAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.setUniformItemSizes(True)
        self.setResizeMode(QListWidget.Adjust)
        self.setIconSize(QSize(96, 54))
        self.setGridSize(QSize(110, 80))
        self.setMouseTracking(True)
        self.setDragEnabled(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.setAccessibleName(owner.title + "列表")
        self.itemEntered.connect(owner.hover)
        self.viewportEntered.connect(owner.cancel)
        self.itemClicked.connect(owner.apply)
        self.setSpacing(0)

    def event(self, e):
        if e.type() == QEvent.ShortcutOverride and e.key() in (
            Qt.Key_Space,
            Qt.Key_Return,
            Qt.Key_Enter,
            Qt.Key_Escape,
        ):
            e.accept()
            return True
        return super().event(e)

    def leaveEvent(self, e):
        self.owner.cancel()
        super().leaveEvent(e)

    def keyPressEvent(self, e):
        if (
            e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space)
            and self.currentItem()
        ):
            self.owner.apply(self.currentItem())
        elif e.key() == Qt.Key_Escape:
            self.owner.cancel()
            self.owner.search.setFocus()
        else:
            super().keyPressEvent(e)

    def startDrag(self, _):
        self.owner.cancel()
        item = self.currentItem()
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(MIME, item.data(Qt.UserRole).encode())
        drag.setMimeData(mime)
        drag.setPixmap(item.icon().pixmap(96, 54))
        drag.exec(Qt.CopyAction)


class Browser(QWidget):
    def __init__(self, w, left, looks):
        super().__init__()
        self.w = w
        self.looks = looks
        self.title = "滤镜" if looks else "画面特效"
        self.specs = {
            s.id: s
            for s in effects.STUDIO + effects.BUILTINS
            if s.id.startswith("look.") == looks and s.id != "look.cube"
        }
        self.applied = frozenset()
        self.templates = {}
        self.custom = {}
        self.favs = set(w.settings.value(self.title + "/favorites", [], type=list))
        if looks:
            for path in (w.root / "LUT").glob("*.lut"):
                try:
                    name, data = path.read_text(encoding="utf8").split("\n", 1)
                    self.custom[path.stem] = (name, data)
                except (ValueError, OSError):
                    pass
        self.setMinimumWidth(170)
        col = QVBoxLayout(self)
        col.setContentsMargins(6, 6, 6, 6)
        col.setSpacing(6)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索" + self.title + "或类别")
        self.search.setAccessibleName(self.search.placeholderText())
        self.search.setClearButtonEnabled(True)
        col.addWidget(self.search)
        self.finishing=FocusedButton("人像美容" if looks else "画质增强")
        self.finishing.setToolTip("在右侧调色面板打开"+self.finishing.text())
        self.finishing.clicked.connect(lambda:w.gradePanel.show_tool(3 if looks else 2))
        col.addWidget(self.finishing)
        row = QHBoxLayout()
        self.groups = Choice()
        self.groups.setAccessibleName(self.title + "分类")
        self.groups.addItems(
            ["全部分类", *dict.fromkeys(self.category(s) for s in self.specs.values())]
        )
        if looks:
            self.groups.addItem("自定义滤镜")
        row.addWidget(self.groups, 1)
        self.only = Check("仅收藏")
        row.addWidget(self.only)
        col.addLayout(row)
        from workspace import label

        self.empty = label("", "")
        self.empty.setWordWrap(True)
        self.empty.hide()
        col.addWidget(self.empty)
        self.tiles = Tiles(self)
        col.addWidget(self.tiles, 1)
        row = QHBoxLayout()
        self.fav = FocusedButton("收藏")
        self.fav.clicked.connect(self.favorite)
        row.addWidget(self.fav)
        if looks:
            btn = FocusedButton("导入 .cube…")
            btn.clicked.connect(self.load)
            row.addWidget(btn)
        col.addLayout(row)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.preview)
        self.icons = {}
        self.target = None
        self.dock = w.dock(self.title, self, Qt.LeftDockWidgetArea)
        Header(self.title, "fx", self.dock)
        w.tabifyDockWidget(left, self.dock)
        self.search.textChanged.connect(self.populate)
        self.groups.currentIndexChanged.connect(self.populate)
        self.only.toggled.connect(self.populate)
        self.tiles.currentItemChanged.connect(self.status)
        self.search.returnPressed.connect(lambda: self.apply(self.tiles.currentItem()))
        self.search.installEventFilter(self)
        self.refresh = QTimer(self)
        self.refresh.setSingleShot(True)
        self.refresh.timeout.connect(self.thumbnails)
        self.dock.visibilityChanged.connect(self.visibility_changed)

    def visibility_changed(self, visible):
        # Switching a tabified dock does not always send QWidget.showEvent.
        if visible:
            self.refresh.start(60)
        else:
            self.refresh.stop()
            self.cancel()

    def frame_changed(self):
        if not self.dock.visibleRegion().isEmpty():
            self.refresh.start(160)

    def eventFilter(self, obj, e):
        if e.type() == QEvent.KeyPress and e.key() == Qt.Key_Escape:
            self.cancel()
            self.search.clear()
            self.w.line.setFocus()
            return True
        if (
            e.type() == QEvent.KeyPress
            and e.key() == Qt.Key_Down
            and self.tiles.count()
        ):
            self.tiles.setFocus()
            self.tiles.setCurrentRow(0)
            return True
        return False

    def showEvent(self, e):
        self.populate()
        self.refresh.start(60)

    def hideEvent(self, e):
        self.cancel()
        self.refresh.stop()

    def reveal(self):
        self.dock.show()
        self.dock.raise_()
        self.search.setFocus()

    def reload_templates(self):
        self.templates = {
            "pack." + name: row
            for name, row in self.w.templates.items()
            if row["kind"] == "look"
        }
        if self.templates and self.groups.findText("模板包") < 0:
            self.groups.addItem("模板包")
        elif not self.templates and self.groups.findText("模板包") >= 0:
            self.groups.removeItem(self.groups.findText("模板包"))
        self.populate()
        if self.isVisible():
            self.refresh.start(0)

    def thumbnails(self):
        if self.dock.visibleRegion().isEmpty():
            return
        import numpy as np
        from frame_ops import apply

        img = self.w.view.img
        if self.w.d and img and not img.isNull():
            small = img.scaled(
                96, 54, Qt.IgnoreAspectRatio, Qt.SmoothTransformation
            ).convertToFormat(QImage.Format_RGBA8888)
            a = np.frombuffer(small.bits(), np.uint8).reshape(54, 96, 4)
        else:
            y, x = np.indices((54, 96), dtype="f")
            a = np.stack(
                [x * 2.68, y * 4.8, 255 - x * 2.68, np.full_like(x, 255)], 2
            ).astype("uint8")
            a[15:39, 33:65, :3] = [234, 162, 111]
        self.icons = {}
        for key in [*self.specs, *self.templates, *self.custom]:
            try:
                kwargs = self.args(key)
                row = dict(type=kwargs.pop("type_id"), **kwargs)
                if "strength" in row:
                    row["params"] = {"mix": row.pop("strength")}
                pix = np.ascontiguousarray(apply(a, row, 13))
                self.icons[key] = QIcon(
                    QPixmap.fromImage(QImage(pix.data, 96, 54, QImage.Format_RGBA8888))
                )
            except ValueError:
                continue
        for index in range(self.tiles.count()):
            item = self.tiles.item(index)
            item.setIcon(self.icons.get(item.data(Qt.UserRole), QIcon()))

    def status(self):
        item = self.tiles.currentItem()
        self.fav.setEnabled(bool(item))
        self.fav.setText(
            "取消收藏" if item and item.data(Qt.UserRole) in self.favs else "收藏"
        )

    def favorite(self):
        self.favs.symmetric_difference_update(
            [self.tiles.currentItem().data(Qt.UserRole)]
        )
        self.w.settings.setValue(self.title + "/favorites", sorted(self.favs))
        if self.only.isChecked():
            self.populate()
        self.status()

    @staticmethod
    def category(spec):
        return "基础效果" if spec in effects.BUILTINS else spec.category

    def sync_applied(self, rows):
        present = frozenset((r["type"], r.get("cube")) for r in rows)
        if self.applied != present:
            self.applied = present
            for i in range(self.tiles.count()):
                self.mark(self.tiles.item(i))

    def mark(self, item):
        key = item.data(Qt.UserRole)
        if key in self.templates:
            return
        args = self.args(key)
        applied = (args["type_id"], args.get("cube")) in self.applied
        item.setData(Qt.UserRole + 1, applied)
        item.setData(
            Qt.AccessibleTextRole, item.text() + ("，已添加" if applied else "")
        )

    def populate(self):
        self.cancel()
        self.tiles.clear()
        q = self.search.text().casefold().replace(" ", "")
        for key in [*self.specs, *self.templates, *self.custom]:
            spec = self.specs.get(key) or effects.BY_ID["look.cube"]
            name = self.custom[key][0] if key in self.custom else spec.name
            category = self.category(spec)
            if key in self.templates:
                name = key.removeprefix("pack.")
                category = "模板包"
                spec = self.specs["look.classic." + self.templates[key]["id"]]
            if self.groups.currentIndex() > 0 and self.groups.currentText() != category:
                continue
            if self.only.isChecked() and key not in self.favs:
                continue
            if q not in (
                name + spec.alias + category + spec.category + spec.id
            ).casefold().replace(" ", ""):
                continue
            item = QListWidgetItem(self.icons.get(key, QIcon()), name)
            item.setSizeHint(QSize(108, 79))
            item.setToolTip(name + " · " + category + " · 单击添加或拖到片段")
            item.setData(Qt.UserRole, key)
            self.mark(item)
            self.tiles.addItem(item)
        self.tiles.setCurrentRow(0)
        self.empty.setText(
            "暂无收藏"
            if self.only.isChecked() and not self.favs
            else "没有匹配项，请更换关键词或分类。"
        )
        self.empty.setVisible(not self.tiles.count())
        self.tiles.doItemsLayout()
        self.status()

    def load(self):
        import color_lut

        path = QFileDialog.getOpenFileName(self, "导入 3D LUT", "", "3D LUT (*.cube)")[
            0
        ]
        if not path:
            return
        try:
            p = Path(path)
            if p.stat().st_size > 33554432:
                raise ValueError("LUT 文件过大")
            data = color_lut.parse(p.read_text(encoding="utf-8-sig"))
            key = hashlib.sha256(data.encode()).hexdigest()
            folder = self.w.root / "LUT"
            folder.mkdir(exist_ok=True)
            (folder / (key + ".lut")).write_text(p.stem + "\n" + data, encoding="utf8")
            self.custom[key] = (p.stem, data)
            self.search.clear()
            self.groups.setCurrentText("自定义滤镜")
            self.only.setChecked(False)
            self.populate()
            self.thumbnails()
        except (ValueError, OSError) as e:
            self.w.note(str(e))

    def args(self, key):
        if key in self.templates:
            row = self.templates[key]
            return dict(type_id="look.classic." + row["id"], strength=row["strength"])
        if key in self.custom:
            return dict(type_id="look.cube", cube=self.custom[key][1])
        return dict(type_id=key)

    def cancel(self):
        self.target = None
        self.timer.stop()
        self.w.cancel("hoverFx")
        self.w.view.hover_fx = None
        self.w.view.update()

    def hover(self, item):
        self.cancel()
        if self.w.effectPanel.available and not self.w.playing:
            self.target = item.data(Qt.UserRole)
            self.timer.start(140)

    def preview(self):
        w = self.w
        if not self.target or w.playing or not w.d:
            return
        at, doc, i = w.f, w.d, w.i
        if not doc[i]["start"] <= at < doc[i]["start"] + doc[i]["length"]:
            return
        try:
            draft = core.edit(doc, "effect_add", i, **self.args(self.target))

            def show(data):
                if w.d is doc and w.f == at and w.i == i and not w.playing:
                    w.view.hover_fx = QImage.fromData(data)
                    w.view.update()

            w.job("hoverFx", core.command(draft, "-", 270, at, 1), show)
        except ValueError as e:
            w.note(str(e))

    def apply(self, item):
        if not item:
            return
        self.put(item.data(Qt.UserRole))

    def put(self, key):
        self.cancel()
        args = self.args(key)
        key = args.pop("type_id")
        self.w.effectPanel.append(key, **args)


def period(row):
    w = row.panel.w
    c = w.d[w.i]
    base = core.offset(c)
    a, b = row.span or [base, base + c["length"]]
    dlg = QDialog(w)
    dlg.setWindowTitle("效果区间 · 片段内帧号")
    form = QFormLayout(dlg)
    fields = []
    for title, value in (("起始帧", a - base), ("末帧（含）", b - base - 1)):
        field = Number()
        field.setRange(0, c["length"] - 1)
        field.setValue(value)
        field.setAccessibleName(title)
        form.addRow(title, field)
        fields.append(field)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    buttons.accepted.connect(dlg.accept)
    buttons.rejected.connect(dlg.reject)
    form.addRow(buttons)
    if dlg.exec():
        a, b = [x.value() for x in fields]
        row.edit(
            "effect_span",
            span=None if (a, b) == (0, c["length"] - 1) else [a + base, b + base + 1],
        )
