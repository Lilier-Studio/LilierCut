"""Effect stack migration, rendering and native editor interactions on synthetic media."""

from copy import deepcopy
import json
import subprocess
import unittest
from unittest.mock import patch

import av
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest

import effects
from bench_seek import wait
from core import check, command, edit, export_args, pack, preview_layers, save, unpack
from preview import decode, key_for, versions_for
from test_v031 import EditorFixture
from test_workspace import capture


BLUR = "ffmpeg.gblur"
SIGMA = BLUR + ".sigma"


class Stack(EditorFixture, unittest.TestCase):
    def pair(self):
        old = edit([self.clip], "set", fx=["柔焦"])
        old = edit(old, "effect_param", key=SIGMA, value=12)
        new = edit(old, "effect_add", type_id=BLUR)
        second = new[0]["fx"][1]["id"]
        return edit(new, "effect_param", instance=second, key="sigma", value=15)

    def test_round_trip(self):
        old = edit([self.clip], "set", fx=["柔焦", "反色", "柔焦"])
        old = edit(old, "effect_param", key=SIGMA, value=9)
        for doc in (old, edit(old, "add_track")):
            raw = pack(doc)
            self.assertTrue(isinstance(raw, list) or raw["version"] == 3)
            migrated = edit(
                unpack(raw), "effect_enable", instance="legacy-1", enabled=False
            )
            self.assertNotIn("fx_params", migrated[0])
            self.assertEqual(list(effects.filters(migrated[0])), ["gblur=sigma=9"] * 2)
            path = self.root / "stack.lilier"
            save(path, migrated)
            stored = json.loads(path.read_text())
            self.assertEqual(stored["version"], 4)
            self.assertEqual(check(unpack(stored)), migrated)
            self.assertEqual(doc[0]["fx_params"], {SIGMA: 9})
            self.assertEqual(doc[0]["fx"], ["柔焦", "反色", "柔焦"])

    def test_transactions(self):
        doc = self.pair()
        first, second = [r["id"] for r in doc[0]["fx"]]
        self.assertNotEqual(first, second)
        moved = edit(doc, "effect_move", instance=second, index=0)
        self.assertEqual(
            list(effects.filters(moved[0])), ["gblur=sigma=15", "gblur=sigma=12"]
        )
        off = edit(moved, "effect_enable", instance=first, enabled=False)
        self.assertEqual(list(effects.filters(off[0])), ["gblur=sigma=15"])
        self.assertEqual(
            edit(off, "effect_enable", instance=first, enabled=True), moved
        )
        reset = edit(off, "effect_reset", instance=second)
        removed = edit(reset, "effect_remove", instance=first)
        self.assertEqual(list(effects.filters(removed[0])), ["gblur=sigma=5"])
        self.assertEqual(edit(removed, "effect_remove", instance=second), [self.clip])
        self.assertEqual(
            list(effects.filters(doc[0])), ["gblur=sigma=12", "gblur=sigma=15"]
        )

    def test_reject_invalid(self):
        doc = self.pair()
        before = deepcopy(doc)
        uid = doc[0]["fx"][0]["id"]
        for op, args in [
            ("effect_add", dict(type_id="unknown")),
            ("effect_remove", dict(instance="missing")),
            ("effect_move", dict(instance=uid, index=True)),
            ("effect_move", dict(instance=uid, index=-1)),
            ("effect_enable", dict(instance=uid, enabled=0)),
            ("effect_param", dict(key=SIGMA, value=3)),
            ("effect_param", dict(instance=uid, key="sigma", value=21)),
            ("effect_param", dict(instance=uid, key="unknown", value=3)),
            ("effect_reset", dict(instance=uid, extra=True)),
            ("set", dict(fx=["反色"])),
        ]:
            with self.assertRaises(ValueError, msg=op):
                edit(doc, op, **args)
        for invalid in [
            dict(id=uid),
            dict(type="unknown"),
            dict(enabled=1),
            dict(version=True),
            dict(params={"sigma": "8"}),
            dict(template="test"),
        ]:
            bad = deepcopy(doc)
            bad[0]["fx"][1].update(invalid)
            with self.assertRaises(ValueError):
                check(bad)
        with self.assertRaises(ValueError):
            edit(edit(doc, "detach", track=1), "effect_add", 1, type_id=BLUR)
        self.assertEqual(doc, before)

    def test_copy_split_detach(self):
        doc = self.pair()
        sound = edit(doc, "detach", track=1)
        self.assertEqual(sound[1]["fx"], [])
        self.assertEqual(sound[0]["fx"], doc[0]["fx"])
        pasted = edit(
            doc + [dict(self.clip, track=1)],
            "batch",
            action="attributes",
            source=0,
            indices=[1],
            channels=["fx"],
        )
        shared = [doc[0], dict(doc[0], track=1)]
        for pair in (
            edit(doc, "duplicate"),
            edit(doc, "split", frame=45),
            pasted,
            shared,
        ):
            self.assertEqual(pair[0]["fx"], pair[1]["fx"])
            changed = edit(pair, "effect_reset", 1, instance=pair[1]["fx"][0]["id"])
            self.assertEqual(changed[0]["fx"], doc[0]["fx"])
            self.assertNotEqual(changed[0]["fx"], changed[1]["fx"])
            self.assertEqual(edit(changed, "clear_motion", 1, fx=[])[1]["fx"], [])

    def test_cache_and_splice(self):
        src = [dict(self.clip, proxy_ok=True, cut_30=True)]
        versions = versions_for(src)

        def digest(d):
            return key_for(d, 0, 15, 540, versions)

        a, b = [edit(src, "effect_add", type_id=BLUR) for _ in range(2)]
        uid = a[0]["fx"][0]["id"]
        self.assertNotEqual(a, b)
        self.assertEqual(digest(a), digest(b))
        self.assertEqual(digest(a), digest(edit(src, "set", fx=["柔焦"])))
        self.assertEqual(
            digest(src), digest(edit(a, "effect_enable", instance=uid, enabled=False))
        )
        changed = edit(a, "effect_param", instance=uid, key="sigma", value=11)
        self.assertNotEqual(digest(a), digest(changed))
        cuts = [dict(a[0], length=30), dict(b[0], start=30, src=30, length=30)]
        self.assertEqual(len(list(preview_layers(cuts, 0, 60))), 1)
        cuts[0] = dict(changed[0], length=30)
        self.assertEqual(len(list(preview_layers(cuts, 0, 60))), 2)

    def test_render_order(self):
        doc = edit([dict(self.clip, length=3)], "effect_add", type_id="ffmpeg.negate")
        doc = edit(doc, "effect_add", type_id="ffmpeg.brighten")
        moved = edit(doc, "effect_move", instance=doc[0]["fx"][1]["id"], index=0)

        def still(d):
            return QImage.fromData(subprocess.check_output(command(d, "-", 720, 0, 1)))

        ref = still(moved)
        self.assertNotEqual(ref, still(doc))
        cache = self.root / "stack.mkv"
        out = self.root / "stack.mp4"
        for args in (
            command(moved, cache, 720, 0, 3, preview=True),
            export_args(moved, out, 720),
        ):
            self.assertIn(
                "eq=brightness=0.12,negate", args[args.index("-filter_complex") + 1]
            )
            subprocess.run(args, check=True)
        with av.open(str(out)) as video:
            rgb = next(video.decode(video=0)).to_rgb()
            exported = QImage(
                bytes(rgb.planes[0]),
                rgb.width,
                rgb.height,
                rgb.planes[0].line_size,
                QImage.Format_RGB888,
            ).copy()
        for im in (exported, next(iter(decode(cache, 0, 3)))[0]):
            self.assertEqual(im.size(), ref.size())
            errors = [
                abs(im.pixelColor(x, y).red() - ref.pixelColor(x, y).red())
                for x in range(9, 1280, 37)
                for y in range(5, 720, 31)
            ]
            self.assertLess(sum(errors) / len(errors), 6)

    def test_resource_inspector_lifecycle(self):
        w = self.window([])
        p = w.effectPanel
        self.assertTrue(p.dock.isHidden())
        self.assertFalse(p.available)
        self.assertFalse(
            any(a.text() in ("滤镜模板…", "搜索效果…") for a in w.effectMenu.actions())
        )
        w.replace([self.clip], None, [self.clip])
        w.visuals.reveal()
        w.visuals.groups.setCurrentText("基础效果")
        self.assertEqual(w.visuals.tiles.count(), 4)
        self.assertTrue(p.dock.isHidden())
        w.visuals.groups.setCurrentIndex(0)
        w.visuals.search.setText("色散")
        QTest.keyClick(w.visuals.search, Qt.Key_Return)
        wait(lambda: not p.dock.visibleRegion().isEmpty())
        self.assertEqual(p.rows[0].spec.id, "studio.dispersion")
        self.assertTrue(w.visuals.tiles.item(0).data(Qt.UserRole + 1))
        w.history(w.undo, w.redo)
        self.assertTrue(p.dock.isHidden())
        self.assertNotIn("已添加", w.statusBar().currentMessage())
        self.assertFalse(w.visuals.tiles.item(0).data(Qt.UserRole + 1))
        w.history(w.redo, w.undo)
        wait(lambda: not p.dock.visibleRegion().isEmpty())
        p.rows[0].remove.click()
        self.assertTrue(p.dock.isHidden())
        w.filters.reveal()
        w.filters.groups.setCurrentText("经典滤镜")
        self.assertEqual(w.filters.tiles.count(), 8)
        w.templates = {"回忆": dict(kind="look", id="film", strength=35)}
        w.filters.reload_templates()
        w.filters.groups.setCurrentText("模板包")
        QTest.keyClick(w.filters.search, Qt.Key_Return)
        self.assertEqual(p.rows[0].spec.id, "look.classic.film")
        self.assertEqual(p.rows[0].fields[0].field.value(), 35)
        self.assertEqual(unpack(pack(w.d)), w.d)
        w.saveLayout()
        w.replace([self.clip], None, [self.clip])
        w.loadLayout()
        self.assertTrue(p.dock.isHidden())

    def test_native_stack(self):
        w = self.window([self.clip])
        w.seek(36)
        panel = w.effectPanel
        w.visuals.reveal()
        w.visuals.groups.setCurrentText("基础效果")
        w.visuals.search.setText("柔焦")
        QTest.keyClick(w.visuals.search, Qt.Key_Return)
        QTest.qWait(90)
        row = panel.rows[0]
        field = row.fields[0].field
        field.setFocus()
        field.selectAll()
        QTest.keyClicks(field, "12")
        QTest.keyClick(field, Qt.Key_Return)
        self.assertEqual(w.d[0]["fx"][0]["params"], {"sigma": 12})
        self.assertFalse(w.direct())
        row.toggle.setFocus()
        QTest.keyClick(row.toggle, Qt.Key_Space)
        self.assertTrue(w.direct() and not w.playing and not field.isEnabled())
        w.history(w.undo, w.redo)
        self.assertTrue(field.isEnabled() and field.value() == 12)
        w.history(w.redo, w.undo)
        self.assertTrue(w.direct())
        QTest.mouseClick(row.toggle, Qt.LeftButton)
        for cancel in (True, False):
            before = len(w.undo)
            w.visuals.reveal()
            query = w.visuals.search
            query.clear()
            QTest.keyClicks(query, "zzzzz")
            self.assertTrue(w.visuals.empty.isVisible())
            QTest.keyClick(query, Qt.Key_Return)
            self.assertEqual(len(w.undo), before)
            query.selectAll()
            QTest.keyClicks(query, "gauss")
            self.assertEqual(w.visuals.tiles.count(), 1)
            capture(w.visuals.dock, "036-search")
            QTest.keyClick(query, Qt.Key_Escape if cancel else Qt.Key_Return)
            self.assertEqual(len(w.undo), before + int(not cancel))
        second = panel.rows[1]
        second.fields[0].field.setValue(15)
        QTest.mouseClick(second.up, Qt.LeftButton)
        self.assertEqual(panel.rows, [second, row])
        self.assertEqual(
            list(effects.filters(w.d[0])), ["gblur=sigma=15", "gblur=sigma=12"]
        )
        self.assertEqual(w.f, 36)
        wait(lambda: w.currentKey in w.ram)
        QTest.qWait(100)
        capture(w, "036-after")
        capture(panel.dock, "036-panel")
        QTest.mouseClick(second.remove, Qt.LeftButton)
        self.assertEqual(len(panel.rows), 1)
        self.assertEqual(w.fxParams[SIGMA].field.value(), 12)
        w.line.lockTrack(0)
        self.assertFalse(row.isEnabled() or panel.available)
        self.assertFalse(w.apply("effect_remove", instance=row.uid))
        w.line.lockTrack(0)
        self.assertTrue(row.isEnabled())
        w.replace([], None, [])
        self.assertFalse(panel.rows or panel.available)

    def test_target_and_dock(self):
        w = self.window(edit(self.pair(), "detach", track=1))
        panel = w.effectPanel
        panel.reveal()
        w.selectAllClips()
        self.assertFalse(panel.available)
        w.multi.clear()
        w.i = 1
        w.refresh()
        self.assertFalse(panel.available)
        w.i = 0
        w.refresh()
        self.assertTrue(panel.available)
        panel.reveal()
        dock = panel.dock
        dock.setFloating(True)
        dock.resize(282, 290)
        QTest.qWait(120)
        self.assertTrue(dock.isFloating())
        self.assertEqual(panel.scroll.horizontalScrollBar().maximum(), 0)
        capture(dock, "036-floating")
        dock.setFloating(False)
        dock.close()
        w.panels.actions()[-1].trigger()
        panel.reveal()
        QTest.qWait(100)
        self.assertTrue(dock.isVisible() and not dock.isFloating())

    def test_upgrade_copy(self):
        w = self.window([])
        original = self.root / "original.lilier"
        upgraded = self.root / "upgraded.lilier"
        save(original, edit([self.clip], "set", fx=["柔焦"]))
        original_bytes = original.read_bytes()
        w.read(original)
        self.assertFalse(w.changed())
        self.assertTrue(w.apply("effect_add", type_id=BLUR))
        with patch(
            "app.QFileDialog.getSaveFileName",
            side_effect=[("", ""), (str(original), ""), (str(upgraded), "")],
        ):
            self.assertFalse(w.write())
            self.assertFalse(w.write())
            self.assertTrue(w.write())
        self.assertEqual(original.read_bytes(), original_bytes)
        saved = deepcopy(w.d)
        w.read(upgraded)
        self.assertFalse(w.changed())
        self.assertEqual(w.d, saved)
        self.assertEqual(len(w.effectPanel.rows), 2)

    def test_drag_and_focus(self):
        w = self.window(self.pair())
        panel = w.effectPanel
        panel.reveal()
        QTest.qWait(120)
        first, last = panel.rows
        self.assertLess(first.fold.geometry().right(), first.name.x())
        self.assertLess(first.name.geometry().right(), first.up.x())
        QTest.mouseClick(first.fold, Qt.LeftButton)
        self.assertTrue(first.fields[0].isHidden())
        QTest.mouseClick(first.fold, Qt.LeftButton)
        QTest.qWait(60)
        self.assertFalse(first.fields[0].isHidden())
        self.assertFalse(w.undo)
        for cancel in (True, False):
            handle = first.name
            dest = handle.mapFromGlobal(
                last.name.mapToGlobal(last.name.rect().center())
            )
            QTest.mousePress(handle, Qt.LeftButton)
            QTest.mouseMove(handle, dest)
            self.assertIs(panel.target, last)
            capture(panel.dock, "036-drag")
            if cancel:
                QTest.keyClick(handle, Qt.Key_Escape)
            QTest.mouseRelease(handle, Qt.LeftButton, pos=dest)
            self.assertEqual(len(w.undo), int(not cancel))
            self.assertIsNone(panel.drag)
        self.assertEqual(panel.rows, [last, first])
        field = first.fields[0].field
        field.setFocus()
        field.selectAll()
        QTest.keyClick(field, Qt.Key_Delete)
        QTest.keyClick(field, Qt.Key_Escape)
        self.assertEqual(len(w.d[0]["fx"]), 2)
        w.activateWindow()
        first.toggle.setFocus()
        wait(first.toggle.hasFocus, 2000)
        QTest.keyClick(first.toggle, Qt.Key_Delete)
        self.assertEqual(len(w.d), 1)
        self.assertEqual(panel.rows, [last])
        w.history(w.undo, w.redo)
        self.assertEqual(len(panel.rows), 2)

    def test_menu_and_layout(self):
        w = self.window([self.clip])
        w.seek(36)
        panel = w.effectPanel
        ratio = w.devicePixelRatio()
        menu = w.effectMenu
        menu.popup(w.mapToGlobal(w.rect().center()))
        QTest.qWait(110)
        capture(menu, f"036-menu-{ratio}")
        QTest.keyClick(menu, Qt.Key_Escape)
        self.assertFalse(w.undo)
        panel.append(BLUR)
        panel.append("ffmpeg.brighten")
        panel.append(BLUR)
        row = panel.rows[-1]
        row.fields[0].field.setValue(15)
        QTest.mouseClick(row.toggle, Qt.LeftButton)
        self.assertFalse(row.fields[0].field.isEnabled())
        QTest.mouseMove(row.up)
        QTest.qWait(90)
        capture(panel.dock, f"036-hover-{ratio}")
        QTest.mousePress(row.up, Qt.LeftButton)
        capture(panel.dock, f"036-pressed-{ratio}")
        QTest.mouseRelease(row.up, Qt.LeftButton)
        row.toggle.setFocus()
        wait(lambda: w.currentKey in w.ram)
        for width, height in [(1366, 768), (1920, 1080), (2560, 1440)]:
            w.setFixedSize(width, height)
            QTest.qWait(100)
            self.assertEqual(panel.scroll.horizontalScrollBar().maximum(), 0)
            self.assertEqual(w.f, 36)
            capture(panel.dock, f"036-layout-{width}-{ratio}")
        w.saveLayout()
        panel.dock.close()
        w.loadLayout()
        QTest.qWait(100)
        self.assertTrue(panel.dock.isVisible())


if __name__ == "__main__":
    unittest.main()
