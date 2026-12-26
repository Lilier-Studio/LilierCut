"""Local text styles. The library stores only validated parameters, never clip text."""

import json
from html import escape
from pathlib import Path

from PySide6.QtCore import QEvent, QIODevice, QLockFile, QSaveFile, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

import creative
import layers
import theme
from workspace import FocusedButton

TITLES = {"style": "文字样式", "entrance": "入场动画", "exit": "出场动画"}
FIELDS = {
    "style": ("style", "size", "color"),
    "entrance": ("entrance", "intro"),
    "exit": ("exit", "outro"),
}
BUILTINS = {
    "style": {
        name: dict(kind="title", style=style, size=size, color=color)
        for name, style, size, color in (
            ("简白", "plain", 96, "#FFFFFF"),
            ("冰蓝描边", "ice", 120, "#D9F4FF"),
            ("暖金投影", "shadow", 108, "#FFD28B"),
            ("墨色底板", "plate", 88, "#FFFFFF"),
            ("双色错位", "echo", 128, "#FFF3DD"),
            ("深色描边", "outline", 96, "#FFFFFF"),
        )
    },
    "entrance": {
        name: dict(kind="title", entrance=motion, intro=frames)
        for (motion, name), frames in zip(
            creative.MOTIONS.items(), (15, 24, 16, 18, 20, 30)
        )
    },
    "exit": {
        name: dict(kind="title", exit=motion, outro=frames)
        for (motion, name), frames in zip(
            creative.EXITS.items(), (15, 24, 16, 18, 20, 30)
        )
    },
}
FILTER = "文字预设 (*.lilierpack)"


def split_templates(rows):
    """Old packs combined appearance and entrance under one title name."""
    creative.validate_templates(rows)
    return {
        key: {
            name: {"kind": "title", **{k: r[k] for k in fields if k in r}}
            for name, r in rows.items()
            if r["kind"] == "title" and key in r
        }
        for key, fields in FIELDS.items()
    }


def merge_rows(rows, additions, builtins):
    names = []
    for name, row in additions.items():
        original = name
        number = 1
        while name in builtins or name in rows:
            if rows.get(name, builtins.get(name)) == row:
                break
            number += 1
            suffix = f" ({number})"
            name = original[: 48 - len(suffix)] + suffix
        else:
            rows[name] = row
        names.append(name)
    return names


def read_library(path):
    if not path.exists():
        legacy = path.with_name("title-presets.json")
        rows = json.loads(legacy.read_text("utf-8")) if legacy.exists() else {}
        if not isinstance(rows, dict):
            raise ValueError("本机文字预设库无效")
        library = {key: {} for key in FIELDS}
        for key, additions in split_templates(rows).items():
            merge_rows(library[key], additions, BUILTINS[key])
        return library
    library = json.loads(path.read_text("utf-8"))
    if not isinstance(library, dict) or library.keys() != FIELDS.keys():
        raise ValueError("本机文字预设库无效")
    for key, rows in library.items():
        if not isinstance(rows, dict) or split_templates(rows)[key] != rows:
            raise ValueError("本机文字预设类型错误")
    return library


def store_library(path, additions):
    lock = QLockFile(str(path) + ".lock")
    if not lock.tryLock(500):
        raise OSError("预设库正在使用或不可写，请重试")
    try:
        library = read_library(path)
        names = {}
        for key, rows in additions.items():
            if split_templates(rows)[key] != rows:
                raise ValueError("预设分类不匹配")
            names[key] = merge_rows(library[key], rows, BUILTINS[key])
        out = QSaveFile(str(path))
        data = json.dumps(library, ensure_ascii=False).encode("utf-8")
        if (
            not out.open(QIODevice.WriteOnly)
            or out.write(data) != len(data)
            or not out.commit()
        ):
            raise OSError(out.errorString())
        return library, names
    finally:
        lock.unlock()


def export_preset(path, name, row):
    creative.validate_templates({name: row})
    path = Path(path)
    if path.suffix.lower() != ".lilierpack":
        path = Path(str(path) + ".lilierpack")
    with path.open("x", encoding="utf-8") as f:
        json.dump(
            dict(version=1, templates={name: row}), f, ensure_ascii=False, indent=2
        )
    return path


def thumbnail_args(keys, scope, count):
    # One transparent contact sheet per batch. Normalize sample size for legibility.
    parts = []
    for i, (code, color) in enumerate(keys):
        sample = dict(
            kind="title",
            text="Aa 字" if scope == "style" else "Aa",
            color=color,
            size=600,
            src=0,
            length=count,
        )
        sample[scope] = code
        if scope != "style":
            sample[FIELDS[scope][1]] = count - 1
        parts.append(layers.graphic(sample, 160, 80, count, 30) + f"[p{i}]")
    inputs = "".join(f"[p{i}]" for i in range(len(keys)))
    parts.append(inputs + (f"vstack=inputs={len(keys)}" if len(keys) > 1 else "null"))
    return [
        "ffmpeg",
        "-v",
        "error",
        "-filter_complex",
        ";".join(parts),
        "-frames:v",
        str(count),
        "-pix_fmt",
        "rgba",
        "-f",
        "rawvideo",
        "-",
    ]


class PresetTile(QToolButton):
    def __init__(self):
        super().__init__()
        self.frames = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.step)

    def set_frames(self, frames, scope, code):
        if frames is self.frames:
            return
        self.frames = frames
        # Keep the thumbnail readable at the transparent end of a fade.
        # The large preview still plays the complete animation.
        self.first = 5 if scope == "entrance" else 0
        self.stop = len(frames) - (5 if scope == "exit" else 0)
        self.poster = frames[0 if scope == "exit" else -1]
        if scope != "style" and code != "none":
            # Show the path of the rendered letters, even before hover playback.
            poster = QPixmap(160, 80)
            poster.fill(Qt.transparent)
            with QPainter(poster) as painter:
                sample = frames[::-1] if scope == "exit" else frames
                if code == "fade":
                    for i, x in enumerate((5, 55, 105)):
                        frame = sample[4 + i * 6 if scope == "entrance" else 16 - i * 6]
                        painter.drawPixmap(x - 30, 12, frame.pixmap(110, 55))
                elif code in ("rise", "sink", "bounce"):
                    arrow = {
                        "rise": "moveUp",
                        "sink": "moveDown",
                        "bounce": "bounceIn" if scope == "entrance" else "bounceOut",
                    }[code]
                    painter.drawPixmap(-20, 0, sample[-1].pixmap(160, 80))
                    painter.drawPixmap(100, 18, theme.glyph(arrow, theme.SKY, 44))
                else:
                    for i in (4, 6, 8, 16):
                        painter.drawPixmap(0, 0, sample[i].pixmap(160, 80))
            self.poster = QIcon(poster)
        self.show_poster()

    def show_poster(self):
        self.setIcon(self.poster)
        if self.underMouse() or self.hasFocus():
            self.animate()

    def animate(self):
        if (
            self.isEnabled()
            and self.frames
            and len(self.frames) > 1
            and not self.timer.isActive()
        ):
            self.index = self.first
            self.timer.start(40)

    def step(self):
        if self.index >= self.stop or not self.isVisible() or not self.isEnabled():
            self.timer.stop()
            self.setIcon(self.poster)
            return
        self.setIcon(self.frames[self.index])
        self.index += 1

    def event(self, event):
        if event.type() in (QEvent.Enter, QEvent.FocusIn):
            self.animate()
        elif (
            event.type() in (QEvent.Leave, QEvent.FocusOut, QEvent.Hide) and self.frames
        ):
            self.timer.stop()
            self.setIcon(self.poster)
        if event.type() == QEvent.ShortcutOverride and event.key() == Qt.Key_Space:
            event.accept()
            return True
        return super().event(event)


class PresetGallery(QWidget):
    def __init__(self, panel, scope):
        super().__init__()
        self.panel = panel
        self.w = panel.w
        self.scope = scope
        self.title = TITLES[scope]
        self.path = self.w.preset_root / "title-libraries.json"
        self.job = "titleThumbs" + scope
        self.rows = {}
        self.tiles = {}
        self.icons = {}
        self.selected = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.importBtn = FocusedButton("导入预设")
        self.importBtn.setIcon(theme.icon("add"))
        self.importBtn.setAccessibleName(f"导入{self.title}预设")
        self.importBtn.setToolTip(f"从 .lilierpack 导入{self.title}预设")
        self.importBtn.clicked.connect(self.import_file)
        if scope == "style":
            actions = QHBoxLayout()
            actions.setSpacing(4)
            self.save = FocusedButton("存为预设")
            self.save.clicked.connect(self.save_current)
            self.save.setToolTip("仅保存当前文字样式，不含文字内容")
            self.export = FocusedButton("导出所选")
            self.export.clicked.connect(self.export_selected)
            self.export.setEnabled(False)
            actions.addWidget(self.importBtn)
            actions.addStretch()
            actions.addWidget(self.save)
            actions.addWidget(self.export)
            layout.addLayout(actions)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setAccessibleName(f"{self.title}预设缩略图")
        layout.addWidget(self.scroll)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_tiles()

    def fit_tiles(self):
        if not self.tiles:
            return
        compact = self.scroll.viewport().height() < 112
        if next(iter(self.tiles.values())).property("compact") == compact:
            return
        for tile in self.tiles.values():
            tile.setProperty("compact", compact)
            tile.style().unpolish(tile)
            tile.style().polish(tile)
            tile.setFixedHeight(44 if compact else 54)
            tile.setIconSize(QSize(40, 20) if compact else QSize(52, 26))
        self.scroll.verticalScrollBar().setSingleStep(48 if compact else 58)

    def reload(self):
        try:
            self.populate(read_library(self.path)[self.scope])
        except (ValueError, OSError, RecursionError) as exc:
            self.populate({})
            self.w.note(f"无法读取本机文字预设 · {exc}")

    def store(self, additions):
        library, names = store_library(self.path, {self.scope: additions})
        self.populate(library[self.scope])
        return names[self.scope]

    def populate(self, rows):
        combined = BUILTINS[self.scope] | rows
        if combined == self.rows:
            return
        self.rows = combined
        self.tiles.clear()
        self.select(None)
        body = QWidget()
        grid = QGridLayout(body)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(4)
        grid.setAlignment(Qt.AlignTop)
        for col in range(3):
            grid.setColumnStretch(col, 1)
        for i, (name, row) in enumerate(self.rows.items()):
            tile = PresetTile()
            tile.setObjectName("textPreset")
            tile.setFocusPolicy(Qt.StrongFocus)
            tile.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            tile.setFixedHeight(54)
            tile.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            tile.setIconSize(QSize(56, 28))
            tile.setCheckable(True)
            tile.setText(
                tile.fontMetrics()
                .elidedText(name, Qt.ElideRight, 68)
                .replace("&", "&&")
            )
            if self.scope == "style":
                detail = f"{name} · {creative.STYLES[row['style']]}"
                if "size" in row:
                    detail += f" · {row['size']} px · {row['color']}"
            else:
                motions = (
                    creative.MOTIONS if self.scope == "entrance" else creative.EXITS
                )
                detail = f"{name} · {motions[row[self.scope]]}"
                if row[self.scope] != "none":
                    detail += f" · {row[FIELDS[self.scope][1]]} 帧"
            tile.setToolTip("<qt>" + escape(detail) + "</qt>")
            tile.setAccessibleName("套用 " + detail)
            tile.clicked.connect(lambda _, n=name: self.use(n))
            self.tiles[name] = tile
            grid.addWidget(tile, i // 3, i % 3)
        self.scroll.setWidget(body)
        self.fit_tiles()
        self.match()
        self.render_icons()

    def render_icons(self):
        missing = {}
        for name, tile in self.tiles.items():
            row = self.rows[name]
            key = row[self.scope], row.get("color", "#FFFFFF")
            if key in self.icons:
                tile.set_frames(self.icons[key], self.scope, key[0])
            else:
                missing[key] = None
        if (
            not missing
            or not self.isVisible()
            or not self.panel.pages[self.scope].active
        ):
            return
        keys = list(missing)[:16]
        count = 1 if self.scope == "style" else 17

        def ready(data):
            if len(data) != 160 * 80 * 4 * len(keys) * count:
                failed("")
                return
            sheet = QImage(data, 160, 80 * len(keys) * count, QImage.Format_RGBA8888)
            for i, key in enumerate(keys):
                sample = sheet.copy(0, i * 80, 160, 80)
                if QColor(key[1]).lightness() < 110 or key[0] == "outline":
                    background = QImage(sample.size(), QImage.Format_RGB32)
                    background.fill(
                        QColor(
                            theme.ICE
                            if QColor(key[1]).lightness() < 110
                            else theme.MIST
                        )
                    )
                    with QPainter(background) as painter:
                        painter.drawImage(0, 0, sample)
                    sample = background
                frames = [QIcon(QPixmap.fromImage(sample))]
                for frame in range(1, count):
                    part = sheet.copy(0, (frame * len(keys) + i) * 80, 160, 80)
                    frames.append(QIcon(QPixmap.fromImage(part)))
                self.icons[key] = frames
            self.render_icons()

        def failed(_):
            self.w.note("文字预设缩略图生成失败，请检查字体与 FFmpeg")

        try:
            self.w.job(self.job, thumbnail_args(keys, self.scope, count), ready, failed)
        except ValueError:
            failed("")

    def showEvent(self, event):
        super().showEvent(event)
        self.reload()
        self.match()
        if self.job not in self.w.jobs:
            self.render_icons()

    def match(self):
        if self.selected is None:
            values = self.panel.preset(self.scope)
            # Custom duration/size still uses the same animation or style.
            exact = next(
                (name for name, row in self.rows.items() if row == values), None
            )
            self.select(
                exact
                or next(
                    (
                        name
                        for name, row in self.rows.items()
                        if row[self.scope] == values[self.scope]
                    ),
                    None,
                )
            )

    def select(self, name):
        if self.selected in self.tiles:
            self.tiles[self.selected].setChecked(False)
        self.selected = name
        if self.scope == "style":
            self.export.setEnabled(
                name is not None and self.rows[name] == self.panel.preset("style")
            )
        if name is not None:
            self.tiles[name].setChecked(True)
            self.scroll.ensureWidgetVisible(self.tiles[name], 0, 0)

    def use(self, name):
        self.panel.use_preset(self.scope, self.rows[name])
        self.select(name)

    def save_current(self):
        name, ok = QInputDialog.getText(
            self, f"存为{self.title}预设", "预设名称（1–48 字）"
        )
        if not ok:
            return
        try:
            names = self.store({name.strip(): self.panel.preset(self.scope)})
            self.select(names[0])
            self.w.note("已保存文字预设 · " + names[0])
        except (OSError, ValueError, RecursionError) as exc:
            self.w.note(f"保存预设失败 · {exc}")

    def import_file(self):
        path = QFileDialog.getOpenFileName(self, f"导入{self.title}预设", "", FILTER)[0]
        if not path:
            return
        try:
            rows = split_templates(creative.load_pack(path))[self.scope]
            if not rows:
                raise ValueError(f"模板包内没有{self.title}预设，请切换分类再导入")
            names = self.store(rows)
            self.scroll.ensureWidgetVisible(self.tiles[names[0]], 0, 0)
            self.w.note(
                f"已导入 {len(names)} 个{self.title}预设 · 点击缩略图预览，应用后写入片段"
            )
        except (ValueError, OSError, RecursionError) as exc:
            self.w.note(f"导入文字预设失败 · {exc}")

    def export_selected(self):
        name = self.selected
        if name is None:
            return
        row = self.rows[name]
        path = QFileDialog.getSaveFileName(
            self, f"导出{self.title}预设", f"{self.title}预设.lilierpack", FILTER
        )[0]
        if not path:
            return
        try:
            dest = export_preset(path, name, row)
            self.w.note("已导出文字预设 · " + dest.name)
        except FileExistsError:
            self.w.note("预设文件已存在，请另选文件名")
        except (ValueError, OSError) as exc:
            self.w.note(f"导出文字预设失败 · {exc}")
