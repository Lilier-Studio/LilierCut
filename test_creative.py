import tempfile, sys, json, subprocess as sp
import os
import unittest
from pathlib import Path
from unittest.mock import patch
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QInputDialog,
    QScrollArea,
    QTabBar,
    QComboBox,
    QPushButton,
    QToolButton,
)
from PySide6.QtTest import QTest
from test_v031 import EditorFixture
from test_workspace import capture, hover
from bench_seek import wait
import core
import creative_ui
import creative

REF = Path(__file__).parent / ".agents/skills/lilier-cut/references"
PACK = REF / "studio.lilierpack"


class CreativeWindow(EditorFixture, unittest.TestCase):
    def shot(self, w, stage, obj):
        QTest.qWait(120)
        capture(
            obj,
            f"v17-{os.getenv('REVIEW', 'final')}-{w.width()}-{w.devicePixelRatio()}-{stage}",
        )

    def scene(self, doc):
        w = self.window(doc)
        w.setFixedSize(*map(int, os.getenv("STUDIO_SIZE", "1366x768").split("x")))
        w.activateWindow()
        w.fit()
        QTest.qWait(110)
        return w

    def test_title(self):
        w = self.scene([])
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(PACK), "")):
            w.packAction.trigger()
        self.assertIn("冷光片名", w.templates)
        w.titleLayer.trigger()
        panel = w.titlePanel
        page = panel.pages["style"]
        self.assertIsNone(QApplication.activeModalWidget())
        self.assertFalse(page.applyBtn.isEnabled())
        panel.text.setText("初夏 · Lilier Cut")
        gallery = panel.galleries["style"]
        wait(lambda: all(not b.icon().isNull() for b in gallery.tiles.values()), 5000)
        QTest.mouseClick(gallery.tiles["冷光片名"], Qt.LeftButton)
        demo = page.demo
        wait(lambda: demo.frame.pixmap() and not demo.frame.pixmap().isNull(), 5000)
        self.shot(w, "title", page.dock)
        page = panel.pages["entrance"]
        page.dock.raise_()
        demo = page.demo
        wait(lambda: "冷光片名" in panel.galleries["entrance"].tiles)
        QTest.mouseClick(panel.galleries["entrance"].tiles["冷光片名"], Qt.LeftButton)
        self.assertEqual(panel.codes["style"], "ice")
        QTest.mouseClick(demo.play, Qt.LeftButton)
        wait(lambda: demo.timer.isActive(), 5000)
        self.shot(w, "motion", page.dock)
        wait(lambda: not demo.timer.isActive(), 5000)
        self.assertTrue(page.applyBtn.isEnabled())
        QTest.mouseClick(page.applyBtn, Qt.LeftButton)
        self.assertEqual(w.d[0]["entrance"], "rise")
        self.assertEqual(w.d[0]["style"], "ice")
        w.fit()
        w.seek(9)
        wait(lambda: w.currentKey in w.ram)
        self.shot(w, "edit", w)
        w.history(w.undo, w.redo)
        self.assertFalse(w.d)

    def test_title_inspector(self):
        doc = core.edit(
            self.d,
            "layer",
            kind="title",
            start=0,
            track=1,
            length=90,
            text="初夏 · こんにちは",
        )
        w = self.scene(doc)
        p = w.titlePanel
        style = p.pages["style"]
        self.assertTrue(p.dock.isHidden())
        p.right.raise_()
        line = w.line
        w.seek(9)
        point = line.bounds(doc[1]).center()
        QTest.mouseClick(line, Qt.LeftButton, pos=point)
        wait(lambda: style.demo.frame.original is not None)
        self.assertEqual(p.text.text(), doc[1]["text"])
        self.assertTrue(p.dock in w.tabifiedDockWidgets(p.right))
        self.assertFalse(style.applyBtn.isEnabled())
        self.shot(w, "selected", w)
        QTest.mouseDClick(line, Qt.LeftButton, pos=point)
        self.assertTrue(p.text.hasFocus())
        QTest.keyClicks(p.text, "S F test")
        self.assertEqual(p.text.text(), "S F test")
        self.assertFalse(w.playing)
        QTest.keyClick(p.text, Qt.Key_Escape)
        self.assertEqual(p.text.text(), doc[1]["text"])
        p.color.setText("#ZZ9")
        self.assertFalse(style.applyBtn.isEnabled())
        self.assertIn("颜色", style.demo.frame.text())
        self.shot(w, "invalid", p.dock)
        QTest.mouseClick(style.cancelBtn, Qt.LeftButton)
        self.assertEqual(w.d, doc)
        intro = p.pages["entrance"]
        intro.dock.raise_()
        QTest.mouseClick(intro.gallery.tiles["上浮"], Qt.LeftButton)
        intro.number.setFocus()
        QTest.keyClick(intro.number, Qt.Key_Up)
        self.shot(w, "intro", intro.dock)
        p.dock.raise_()
        QTest.mouseClick(style.gallery.tiles["深色描边"], Qt.LeftButton)
        style.number.setValue(144)
        hover(style.applyBtn)
        self.shot(w, "hover", p.dock)
        QTest.mousePress(style.applyBtn, Qt.LeftButton)
        self.shot(w, "pressed", p.dock)
        QTest.mouseRelease(style.applyBtn, Qt.LeftButton)
        self.assertEqual(w.d[1]["size"], 144)
        self.assertEqual(w.d[1]["intro"], 17)
        self.assertEqual(w.d[1]["style"], "outline")
        self.assertEqual(len(w.undo), 1)
        QTest.keyClick(line, Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(w.d, doc)
        self.assertEqual(style.number.value(), 96)
        QTest.keyClick(line, Qt.Key_Y, Qt.ControlModifier)
        self.assertEqual(style.number.value(), 144)
        line.lockTrack(1)
        self.assertFalse(
            p.text.isEnabled()
            or any(page.isEnabled() for page in p.pages.values())
            or style.applyBtn.isEnabled()
        )
        self.shot(w, "locked", p.dock)
        line.lockTrack(1)
        p.dock.setFloating(True)
        p.dock.resize(282, 320)
        p.dock.move(-20000, -20000)
        w.recoverFloatingPanels()
        self.assertTrue(
            w.screen().availableGeometry().intersects(p.dock.frameGeometry())
        )
        p.dock.raise_()
        wait(lambda: len(p.galleries["style"].icons) >= 5)
        wait(lambda: style.demo.frame.original is not None)
        self.shot(w, "floating", p.dock)
        for sc in style.findChildren(QScrollArea):
            self.assertEqual(sc.horizontalScrollBar().maximum(), 0)
        p.dock.setFloating(False)
        w.resetLayout()
        self.assertTrue(p.dock.isVisible())
        p.dock.close()
        self.assertTrue(p.dock.isHidden())
        w.editLayer.trigger()
        self.assertFalse(p.dock.isHidden())
        p.text.setText("未提交的另一段")
        w.selectAllClips()
        self.assertTrue(p.dock.isHidden())
        QTest.mouseClick(
            line, Qt.LeftButton, Qt.ControlModifier, line.bounds(w.d[0]).center()
        )
        self.assertEqual(p.text.text(), doc[1]["text"])
        self.assertEqual(w.d[1]["text"], doc[1]["text"])
        QTest.mouseClick(line, Qt.LeftButton, pos=line.bounds(w.d[0]).center())
        self.assertTrue(p.dock.isHidden())
        self.shot(w, "video", w)
        self.assertFalse(p.right.visibleRegion().isEmpty())

    def test_title_presets(self):
        w = self.scene([])
        self.shot(w, "empty", w)
        w.titleLayer.trigger()
        p = w.titlePanel
        style = p.pages["style"]
        QTest.keyClick(p.text, Qt.Key_Escape)
        self.assertTrue(p.dock.isHidden())
        self.assertFalse(w.d or w.undo)
        w.titleLayer.trigger()
        p.text.setText("预设不保存这行文字")
        style.number.setValue(135)
        p.color.setText("#FFCD89")
        p.dock.raise_()
        g = p.galleries["style"]
        wait(lambda: all(not tile.icon().isNull() for tile in g.tiles.values()))
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(PACK), "")):
            QTest.mouseClick(g.importBtn, Qt.LeftButton)
            g.scroll.verticalScrollBar().setValue(0)
            self.assertTrue(g.importBtn.isVisible())
            QTest.mouseClick(g.importBtn, Qt.LeftButton)
        self.assertNotIn("冷光片名 (2)", g.tiles)
        QTest.mouseClick(g.tiles["冷光片名"], Qt.LeftButton)
        self.assertEqual(style.number.value(), 135)
        self.assertEqual(p.color.text(), "#FFCD89")
        self.assertEqual(p.text.text(), "预设不保存这行文字")
        with patch.object(QInputDialog, "getText", return_value=("夜空", True)):
            QTest.mouseClick(g.save, Qt.LeftButton)
        path = self.root / "saved.lilierpack"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "")):
            QTest.mouseClick(g.export, Qt.LeftButton)
        self.assertEqual(creative.load_pack(path), {"夜空": p.preset("style")})
        self.assertNotIn("text", path.read_text("utf8"))
        wait(lambda: all(not tile.icon().isNull() for tile in g.tiles.values()))
        wait(lambda: style.demo.frame.original is not None)
        self.shot(w, "saved", p.dock)
        bad = self.root / "invalid.lilierpack"
        before = g.path.read_bytes()
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(bad), "")):
            for change in [dict(size=True), dict(color="red"), dict(path="bad")]:
                bad.write_text(
                    json.dumps(
                        dict(version=1, templates={"bad": p.preset("style") | change})
                    )
                )
                QTest.mouseClick(g.importBtn, Qt.LeftButton)
                self.assertEqual(g.path.read_bytes(), before)
        g.store({"夜空": p.preset("style") | dict(size=140)})
        self.assertIn("夜空 (2)", g.tiles)
        path.unlink()
        p.reset()
        self.assertTrue(w.close())
        doc = core.edit(
            self.d, "layer", kind="title", track=1, start=0, length=120, text="山间来信"
        )
        w = self.scene(doc)
        w.seek(9)
        QTest.mouseClick(w.line, Qt.LeftButton, pos=w.line.bounds(doc[1]).center())
        p = w.titlePanel
        style = p.pages["style"]
        p.dock.raise_()
        g = p.galleries["style"]
        wait(lambda: all(not tile.icon().isNull() for tile in g.tiles.values()))
        self.assertEqual(g.rows["夜空"]["size"], 135)
        self.assertEqual(g.rows["夜空 (2)"]["size"], 140)
        g.scroll.ensureWidgetVisible(g.tiles["夜空"])
        g.tiles["夜空"].setFocus()
        QTest.keyClick(g.tiles["夜空"], Qt.Key_Space)
        self.assertEqual(style.number.value(), 135)
        self.assertFalse(w.playing)
        self.assertEqual(w.d, doc)
        wait(lambda: style.demo.frame.original is not None)
        self.shot(w, "gallery", w)
        QTest.mouseClick(style.applyBtn, Qt.LeftButton)
        self.assertEqual(w.d[1]["text"], "山间来信")
        self.assertEqual(w.d[1]["color"], "#FFCD89")
        self.assertEqual(w.d[1]["style"], "ice")
        self.assertEqual(len(w.undo), 1)
        w.history(w.undo, w.redo)
        self.assertEqual(w.d, doc)

    def test_independent_title_libraries(self):
        from title_presets import read_library

        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            old = {"以前": dict(kind="title", style="plate", entrance="fade", intro=17)}
            (folder / "title-presets.json").write_text(json.dumps(old), "utf-8")
            categories = read_library(folder / "title-libraries.json")
            self.assertEqual(
                categories["style"]["以前"], dict(kind="title", style="plate")
            )
            self.assertEqual(categories["entrance"]["以前"]["intro"], 17)
            self.assertEqual(categories["exit"], {})
        doc = core.edit(
            [], "layer", kind="title", track=0, start=0, length=90, text="海风来信"
        )
        w = self.scene(doc)
        p = w.titlePanel
        w.seek(45)
        records = {}
        bar = next(
            bar
            for bar in w.findChildren(QTabBar)
            if bar.isVisible()
            and "文字" in [bar.tabText(i) for i in range(bar.count())]
        )
        tabs = {bar.tabText(i): i for i in range(bar.count())}
        self.assertEqual(
            set(tabs),
            {"属性", "调色", "转场", "剪辑工具", "入场动画", "出场动画", "文字"},
        )
        for scope, tile_name, keys in (
            ("style", "暖金投影", {"kind", "style", "size", "color"}),
            ("entrance", "上浮", {"kind", "entrance", "intro"}),
            ("exit", "向右滑出", {"kind", "exit", "outro"}),
        ):
            page = p.pages[scope]
            self.assertIn(page.dock, w.tabifiedDockWidgets(p.right))
            self.assertFalse(page.findChildren(QComboBox))
            i = tabs[page.dock.windowTitle()]
            QTest.mouseClick(bar, Qt.LeftButton, pos=bar.tabRect(i).center())
            self.assertTrue(page.active)
            g = page.gallery
            wait(
                lambda: g.tiles and all(not t.icon().isNull() for t in g.tiles.values())
            )
            self.assertEqual(g.scroll.horizontalScrollBar().maximum(), 0)
            tile = g.tiles[tile_name]
            g.scroll.ensureWidgetVisible(tile, 0, 0)
            QTest.mouseClick(tile, Qt.LeftButton)
            if scope != "style":
                wait(lambda: page.demo.timer.isActive())
                self.assertNotEqual(
                    tile.frames[0].pixmap(160, 80).toImage(),
                    tile.frames[-1].pixmap(160, 80).toImage(),
                )
                wait(lambda: not page.demo.timer.isActive())
                self.assertFalse(
                    {"存为预设", "导出所选"}
                    & {b.text() for b in page.findChildren(QPushButton)}
                )
            self.assertEqual(w.f, 45)
            for key, row in records.items():
                self.assertEqual(p.preset(key), row)
            records[scope] = p.preset(scope)
            self.assertEqual(set(records[scope]), keys)
            dest = self.root / f"{scope}.lilierpack"
            if scope == "style":
                with patch.object(
                    QInputDialog, "getText", return_value=("同名测试", True)
                ):
                    QTest.mouseClick(g.save, Qt.LeftButton)
                with patch.object(
                    QFileDialog, "getSaveFileName", return_value=(str(dest), "")
                ):
                    QTest.mouseClick(g.export, Qt.LeftButton)
            else:
                dest.write_text(
                    json.dumps(dict(version=1, templates={"同名测试": records[scope]})),
                    "utf8",
                )
                with patch.object(
                    QFileDialog, "getOpenFileName", return_value=(str(dest), "")
                ):
                    QTest.mouseClick(g.importBtn, Qt.LeftButton)
                self.assertIn("同名测试", g.tiles)
            self.assertEqual(creative.load_pack(dest), {"同名测试": records[scope]})
            self.assertEqual(w.d, doc)
        self.assertEqual(
            {k: rows["同名测试"] for k, rows in read_library(g.path).items()}, records
        )
        with patch.object(
            QFileDialog,
            "getOpenFileName",
            return_value=(str(self.root / "style.lilierpack"), ""),
        ):
            QTest.mouseClick(g.importBtn, Qt.LeftButton)
        self.assertIn("没有出场动画预设", w.statusBar().currentMessage())
        QTest.mouseClick(page.applyBtn, Qt.LeftButton)
        self.assertEqual(len(w.undo), 1)
        self.assertEqual(w.d[0]["exit"], "slide")
        self.assertEqual(w.d[0]["entrance"], "rise")
        self.assertEqual(w.d[0]["color"], "#FFD28B")
        self.assertEqual(w.d[0]["text"], "海风来信")
        p.galleries["exit"].use("无动画")
        QTest.mouseClick(page.applyBtn, Qt.LeftButton)
        self.assertNotIn("exit", w.d[0])
        self.assertEqual(w.d[0]["entrance"], "rise")
        w.history(w.undo, w.redo)
        self.assertEqual(p.codes["exit"], "slide")
        w.history(w.undo, w.redo)
        self.assertEqual(w.d, doc)

    def test_top_level_title_docks(self):
        doc = core.edit(
            [], "layer", kind="title", track=0, start=0, length=90, text="夏日 · 夕暮れ"
        )
        # A title with an effect must retain the seventh tab and all text tools.
        doc = core.edit(doc, "effect_add", type_id="ffmpeg.mono")
        w = self.scene(doc)
        self.assertFalse(w.effectPanel.dock.isHidden())
        w.seek(45)
        p = w.titlePanel
        style, intro, outro = (p.pages[k] for k in ("style", "entrance", "exit"))
        self.assertEqual(
            {r["style"] for r in style.gallery.rows.values()}, set(creative.STYLES)
        )
        bar = next(
            b for b in w.findChildren(QTabBar) if b.isVisible() and b.count() == 8 and "文字" in [b.tabText(i) for i in range(b.count())]
        )
        left = bar.findChild(QToolButton, "ScrollLeftButton")
        bar.setFocus()
        QTest.keyClick(bar, Qt.Key_Left)
        self.assertEqual(w.f, 45)
        self.assertTrue(outro.active)
        QTest.keyClick(bar, Qt.Key_Right)
        self.assertTrue(style.active)
        if left.isVisible():
            old = bar.tabRect(0).x()
            QTest.mouseClick(left, Qt.LeftButton)
            self.assertGreater(bar.tabRect(0).x(), old)
            QTest.mouseClick(
                bar.findChild(QToolButton, "ScrollRightButton"), Qt.LeftButton
            )
        for scope in ("style", "entrance", "exit"):
            page = p.pages[scope]
            page.dock.raise_()
            wait(
                lambda: (
                    page.demo.frame.original is not None
                    and len(page.gallery.icons) >= 6
                )
            )
            self.assertEqual(page.gallery.scroll.horizontalScrollBar().maximum(), 0)
            self.assertTrue(page.gallery.importBtn.isVisible())
            if page is not style:
                self.assertFalse(page.number.isEnabled())
            self.shot(w, "tabs-" + scope, w)
        intro.dock.raise_()
        tile = intro.gallery.tiles["弹落"]
        tile.setFocus()
        QTest.keyClick(tile, Qt.Key_Space)
        self.assertTrue(intro.number.isEnabled())
        self.assertFalse(w.playing)
        intro.number.setValue(23)
        self.assertEqual(intro.gallery.selected, "弹落")
        outro.dock.raise_()
        self.assertFalse(intro.demo.timer.isActive())
        QTest.mouseClick(outro.gallery.tiles["下沉"], Qt.LeftButton)
        self.assertEqual(p.preset("entrance")["intro"], 23)
        self.assertEqual(w.f, 45)
        QTest.keyClick(outro.gallery.tiles["下沉"], Qt.Key_Escape)
        self.assertFalse(w.undo)
        self.assertEqual(p.codes, dict(entrance="none", exit="none", style="plain"))
        for page in (intro, outro):
            page.dock.setFloating(True)
            page.dock.resize(282, 320)
            page.dock.move(-20000, -20000)
            w.recoverFloatingPanels()
            self.assertTrue(
                w.screen().availableGeometry().intersects(page.dock.frameGeometry())
            )
            wait(lambda: page.demo.frame.original is not None)
            self.shot(w, "float-" + page.scope, page.dock)
            self.assertEqual(page.gallery.scroll.horizontalScrollBar().maximum(), 0)
            page.dock.setFloating(False)
        w.resetLayout()
        for page in p.pages.values():
            self.assertIn(page.dock, w.tabifiedDockWidgets(p.right))
        p.restore(1)
        self.assertTrue(
            all(
                page.dock in w.tabifiedDockWidgets(p.right) for page in p.pages.values()
            )
        )
        w.replace([], None, [])
        self.assertTrue(
            all(
                page.dock.isHidden() and not page.dock.toggleViewAction().isEnabled()
                for page in p.pages.values()
            )
        )
        w.titleLayer.trigger()
        p.text.setText("未保存")
        for page in p.pages.values():
            page.dock.close()
        self.assertIsNone(p.insert)
        self.assertFalse(w.d)

    def test_desktop_title_pack(self):
        doc = core.edit(
            [], "layer", kind="title", track=0, start=0, length=90, text="原文"
        )
        w = self.scene(doc)
        p = w.titlePanel
        with patch.object(
            QFileDialog,
            "getOpenFileName",
            return_value=(str(REF / "titles.lilierpack"), ""),
        ):
            w.packAction.trigger()
        self.assertEqual(set(w.templates), {"暮金", "轻盈入场", "轻柔退场"})
        for scope, name in (
            ("style", "暮金"),
            ("entrance", "轻盈入场"),
            ("exit", "轻柔退场"),
        ):
            page = p.pages[scope]
            page.dock.raise_()
            tile = page.gallery.tiles[name]
            page.gallery.scroll.ensureWidgetVisible(tile)
            QTest.mouseClick(tile, Qt.LeftButton)
            self.assertEqual(p.preset(scope), w.templates[name])
            self.assertEqual(w.d, doc)
        QTest.mouseClick(page.applyBtn, Qt.LeftButton)
        self.assertEqual(len(w.undo), 1)
        self.assertEqual(w.d[0]["text"], "原文")
        self.assertEqual((w.d[0]["intro"], w.d[0]["outro"]), (22, 26))

    def test_sound(self):
        w = self.scene([])
        w.soundLayer.trigger()
        dlg = QApplication.activeModalWidget()
        self.assertIsInstance(dlg, creative_ui.SoundDialog)
        dlg.sound.setCurrentIndex(dlg.sound.findData("impact"))
        dlg.pitch.setValue(-5)
        dlg.length.setValue(15)
        dlg.pitch.setFocus()
        self.shot(w, "sound", dlg)
        with patch.object(dlg.player, "output") as recv:
            QTest.mouseClick(dlg.listen, Qt.LeftButton)
            wait(lambda: recv.called, 5000)
            self.assertEqual(len(recv.call_args.args[0]), 15 * 1600 * 4)
        QTest.mouseClick(dlg.applyBtn, Qt.LeftButton)
        self.assertEqual(w.d[0]["pitch"], -5)
        self.assertFalse(w.assets)
        self.assertFalse(w.effectPanel.available)
        w.editLayer.trigger()
        dlg = QApplication.activeModalWidget()
        dlg.pitch.setValue(4)
        QTest.keyClick(dlg, Qt.Key_Escape)
        self.assertEqual(w.d[0]["pitch"], -5)
        self.assertTrue(w.apply("split", frame=7))
        w.history(w.undo, w.redo)
        self.assertEqual(len(w.d), 1)
        self.shot(w, "sound-line", w)

    def test_look(self):
        w = self.scene([dict(self.clip, look=dict(id="teal", strength=75))])
        w.effectPanel.reveal()
        self.assertFalse(w.effectPanel.legacy.isHidden())
        w.seek(12)
        w.effectPanel.legacy.click()
        dlg = QApplication.activeModalWidget()
        dlg.look.setCurrentIndex(dlg.look.findData("ink"))
        dlg.strength.setValue(90)
        wait(dlg.applyBtn.isEnabled, 5000)
        hover(dlg.compare)
        self.shot(w, "look", dlg)
        QTest.mousePress(dlg.compare, Qt.LeftButton)
        wait(lambda: "未套用" in dlg.status.text(), 5000)
        self.shot(w, "original", dlg)
        QTest.mouseRelease(dlg.compare, Qt.LeftButton)
        wait(dlg.applyBtn.isEnabled, 5000)
        QTest.mouseClick(dlg.applyBtn, Qt.LeftButton)
        self.assertFalse(w.direct())
        self.assertEqual(w.d[0]["look"], {"id": "ink", "strength": 90})
        w.effectPanel.legacy.click()
        dlg = QApplication.activeModalWidget()
        QTest.mouseClick(dlg.remove, Qt.LeftButton)
        self.assertNotIn("look", w.d[0])
        w.line.lockTrack(0)
        self.assertFalse(w.effectPanel.available)


class CreativeEngine(unittest.TestCase):
    def render(self, d, at=0, n=1, audio=False):
        return sp.check_output(
            core.command(d, "-", 270, at, n, loop_frames=not audio, audition=audio),
            **core.hidden(),
        )

    def layer(self, kind="title", **opts):
        return core.edit([], "layer", kind=kind, track=0, start=0, length=24, **opts)

    def test_motions_and_styles(self):
        frames = set()
        for motion in creative.MOTIONS:
            d = self.layer(text="Title", entrance=motion, intro=18, size=180)
            frames.add(self.render(d, 5))
            split = core.edit(d, "split", 0, frame=4)
            self.assertEqual(self.render(split, 5), self.render(d, 5))
        self.assertEqual(len(frames), len(creative.MOTIONS))
        shots = {
            self.render(
                self.layer(text="Title", style=style, color="#FFEECC", size=180)
            )
            for style in creative.STYLES
        }
        self.assertGreaterEqual(len(shots), 4)
        d = self.layer(text="初夏", entrance="slide", intro=14, style="plate")
        chunk = self.render(d, 0, 9)
        self.assertEqual(chunk[-480 * 270 * 3 :], self.render(d, 8))
        self.assertEqual(core.format_version(d), 13)
        self.assertLess(core.format_version(self.layer(text="old")), 13)

    def test_exit_render_seek_split_and_cache(self):
        from preview import key_for

        frame = 480 * 270 * 3
        samples = set()
        for end in creative.EXITS:
            doc = self.layer(
                text="Test", size=180, entrance="rise", intro=6, exit=end, outro=10
            )
            data = self.render(doc, 0, 24)
            samples.add(data[18 * frame : 19 * frame])
            self.assertEqual(self.render(doc, 18), data[18 * frame : 19 * frame])
            if end != "none":
                self.assertFalse(any(data[-frame:]))
                self.assertEqual(core.format_version(doc), 16)
                self.assertEqual(core.unpack(core.pack(doc)), doc)
        self.assertEqual(len(samples), len(creative.EXITS))
        for at in (7, 19):
            split = core.edit(doc, "split", frame=at)
            self.assertEqual(self.render(split, 0, 24), data)
        shorter = core.edit(doc, "trim", right=20)
        self.assertNotEqual(
            key_for(doc, 18, 1, 270, {}), key_for(shorter, 18, 1, 270, {})
        )
        self.assertFalse(any(self.render(shorter, 19)))
        for bad in [dict(exit="unknown"), dict(outro=True), dict(outro=601)]:
            with self.assertRaises(ValueError):
                core.edit(doc, "layer_style", **bad)

    def test_looks(self):
        d = self.layer("shape", color="#98653A")
        frames = set()
        for key in creative.LOOKS:
            f = core.edit(d, "look", 0, value=dict(id=key, strength=100))
            frames.add(self.render(f))
            self.assertEqual(core.edit(f, "look", 0, value=None), d)
        self.assertEqual(len(frames), 8)
        self.assertEqual(
            self.render(core.edit(d, "look", value=dict(id="ink", strength=0))),
            self.render(d),
        )
        for strength in [101, -1, False, 4.2]:
            with self.assertRaises(ValueError):
                core.edit(d, "look", value=dict(id="ink", strength=strength))

    def test_sounds(self):
        tracks = set()
        for key in creative.SOUNDS:
            d = self.layer("sound", sound=key, pitch=-4)
            data = self.render(d, 0, 24, True)
            self.assertEqual(len(data), 24 * 1600 * 4)
            self.assertTrue(any(data))
            tracks.add(data)
        self.assertEqual(len(tracks), 8)
        self.assertEqual(
            data, self.render(core.edit(d, "split", frame=10), 0, 24, True)
        )
        self.assertEqual(
            data[10 * 1600 * 4 : 16 * 1600 * 4], self.render(d, 10, 6, True)
        )
        with self.assertRaises(ValueError):
            core.edit(d, "look", value=dict(id="film", strength=30))
        with self.assertRaises(ValueError):
            self.layer("sound", pitch=25)

    def test_planner(self):
        import ai_edit

        d = core.edit([], "aspect", fps=25)
        d = core.edit(
            d, "layer", kind="title", text="Private", track=0, start=0, length=24
        )
        d = core.edit(d, "layer", kind="sound", track=1, start=0, length=24)
        indices = ai_edit.targets(d, [0, 1], set())
        p = ai_edit.propose(
            d,
            indices,
            dict(
                steps=[
                    dict(
                        op="title_style",
                        clip=1,
                        entrance="rise",
                        intro=10,
                        style="echo",
                    ),
                    dict(op="look", clip=1, id="arctic", strength=54),
                    dict(op="sound_style", clip=2, sound="chime", pitch=3),
                ]
            ),
        )
        summary = ai_edit.summary(p.document, indices, 0, {})
        self.assertEqual(summary["fps"], 25)
        self.assertNotIn("Private", json.dumps(summary))
        self.assertEqual(summary["clips"][1]["pitch"], 3)
        self.assertEqual(len(self.render(p.document, 0, 24, True)), 24 * 1920 * 4)
        self.assertEqual(
            core.format_version(core.edit(p.document, "nest", indices=[0, 1])), 13
        )
        self.assertNotIn("entrance", d[0])
        with self.assertRaises(ValueError):
            ai_edit.propose(
                d,
                indices,
                dict(steps=[dict(op="sound_style", clip=1, sound="click", pitch=1)]),
            )

    def test_pack_and_session(self):
        from agent_api import Session

        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "demo.lilier"
            core.save(file, self.layer(text="Private"))
            with self.assertRaises(ValueError):
                Session(file, packs=[PACK, PACK])
            a = Session(file, packs=[PACK], allow_edit=True)
            self.assertNotIn("Private", json.dumps(a.inspect()))
            steps = [dict(op="template", i=0, name="冷光片名")]
            a.transaction(0, steps)
            self.assertNotIn("style", a.doc[0])
            with self.assertRaises(ValueError):
                a.transaction(0, steps + [dict(op="look", i=0)], False)
            self.assertEqual(a.revision, 0)
            a.transaction(0, steps, False)
            self.assertEqual(a.doc[0]["style"], "ice")
            self.assertEqual(a.history(1), 2)
            bad = Path(tmp) / "bad.lilierpack"
            rows = creative.load_pack(PACK)
            rows["冷光片名"]["dll"] = "unexpected"
            bad.write_text(json.dumps(dict(version=1, templates=rows)))
            with self.assertRaises(ValueError):
                creative.load_pack(bad)

    def test_agent_title_preset_recipe(self):
        from agent_api import Session

        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "title.lilier"
            core.save(project, self.layer(text="保留原文"))
            recipe = Session(project).catalog()["title_presets"]
            self.assertEqual(
                recipe["example_pack"]["templates"],
                creative.load_pack(REF / "titles.lilierpack"),
            )
            path = Path(tmp) / "titles.lilierpack"
            path.write_text(
                json.dumps(recipe["example_pack"], ensure_ascii=False), "utf8"
            )
            session = Session(project, packs=[path], allow_edit=True)
            self.assertEqual(
                session.catalog()["templates"], recipe["example_pack"]["templates"]
            )
            session.transaction(0, recipe["example_steps"])
            self.assertEqual(session.revision, 0)
            session.transaction(0, recipe["example_steps"], False)
            self.assertEqual(session.doc[0]["text"], "保留原文")
            for row in recipe["example_pack"]["templates"].values():
                self.assertEqual({k: session.doc[0][k] for k in row}, row)

    def test_shortcut(self):
        from agent_api import load_project

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "result"
            cmd = [
                sys.executable,
                "-X",
                "utf8",
                "lilier_agent.py",
                "run",
                "--plan",
                str(REF / "example.json"),
                "--pack",
                str(PACK),
            ]

            def run(*args):
                return json.loads(
                    sp.run(
                        cmd + list(args), capture_output=True, **core.hidden()
                    ).stdout
                )

            self.assertTrue(run()["result"]["dry_run"])
            self.assertFalse(run("--preview", "90", "--out", str(out))["ok"])
            self.assertFalse(out.exists())
            self.assertTrue(run("--preview", "12", "--out", str(out))["ok"])
            self.assertTrue((out / "preview.png").read_bytes().startswith(b"\x89PNG"))
            d, _ = load_project(out / "project.lilier")
            self.assertEqual(core.duration(d), 90)
            self.assertEqual(d[1]["entrance"], "rise")
            self.assertFalse(run("--out", str(out))["ok"])


if __name__ == "__main__":
    unittest.main()
