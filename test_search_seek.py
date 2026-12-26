"""Native regressions for directory selection and scrubbing without personal media."""

import os
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import core
import plugin_probe
from adobe_ui import HostDialog
from bench_seek import wait
from plugin_ui import PluginCheck
from preview import ScrubDecoder, extract_range
from test_v031 import EditorFixture
from test_v039 import header
from test_workspace import capture, hover


class SearchAndSeek(EditorFixture, unittest.TestCase):
    def scene(self, doc):
        w = self.window(doc)
        w.setFixedSize(*map(int, os.getenv("STUDIO_SIZE", "1366x768").split("x")))
        w.fit()
        return w

    def shot(self, dlg, stage):
        QTest.qWait(100)
        capture(dlg, "v19-" + os.getenv("REVIEW", "final") + "-" + stage)

    def test_directory(self):
        w = self.scene([])
        w.settings.remove("probe")
        root = self.root / "安装目录"
        root.mkdir()
        other = self.root / "另一个目录"
        other.mkdir()
        nested = root / "PlugIns" / "套件" / "Effects" / "Win" / "Contents" / "Win64"
        nested.mkdir(parents=True)
        for i in range(300):
            (root / f"runtime-{i}.dll").write_bytes(b"x")
        (root / "直接效果.prm").write_bytes(header())
        (nested / "远景模糊.aex").write_bytes(header(marker=False))
        (nested / "雪景.ofx").write_bytes(header())
        (other / "不可混入.prm").write_bytes(header())
        dlg = PluginCheck(w)
        dlg.open()
        self.assertFalse(dlg.run.isEnabled())
        with patch(
            "plugin_ui.QFileDialog.getExistingDirectory",
            side_effect=[str(other), str(root)],
        ):
            dlg.add.click()
            dlg.add.click()
        hover(dlg.run)
        self.shot(dlg, "start")
        QTest.mouseClick(dlg.run, Qt.LeftButton)
        wait(lambda: dlg.process is None, 10000)
        self.assertEqual(dlg.table.topLevelItemCount(), 303, dlg.status.text())
        dlg.table.setCurrentItem(dlg.table.topLevelItem(0))
        self.shot(dlg, "found")
        dlg.search.setFocus()
        dlg.search.setText("Win64")
        self.assertIn("2 / 303", dlg.count.text())
        self.shot(dlg, "filtered")
        QTest.mouseClick(dlg.clearFilter, Qt.LeftButton)
        self.assertTrue(dlg.search.text() == "")
        self.assertIn("303 / 303", dlg.count.text())
        dlg.search.setText("不存在")
        self.assertIn("0 / 303", dlg.count.text())
        dlg.paths.setCurrentRow(0)
        dlg.run.click()
        wait(lambda: dlg.process is None, 5000)
        self.assertEqual(dlg.table.topLevelItemCount(), 1)
        self.assertEqual(dlg.table.topLevelItem(0).text(0), "不可混入.prm")
        dlg.run.click()
        dlg.stop.click()
        self.assertIsNone(dlg.process)
        QTest.keyClick(dlg, Qt.Key_Escape)
        self.assertFalse(w.undo)

    def test_limits(self):
        root = self.root / "候选数量"
        root.mkdir()
        (root / "a.dll").write_bytes(b"x")
        (root / "z.prm").write_bytes(header())
        with patch("plugin_probe.MAX_FILES", 1):
            report = plugin_probe.inventory([str(root)])
        self.assertTrue(report["limited"])
        self.assertEqual(len(report["items"]), 1)
        self.assertTrue(report["items"][0]["path"].endswith("z.prm"))

    def test_plugin_report_reopen_and_refresh(self):
        w = self.scene([self.clip])
        w.settings.remove("probe")
        dirs = [self.root / name for name in ("测试 A", "测试 B")]
        for folder in dirs:
            folder.mkdir()
        sample = dirs[0] / "测试.prm"
        sample.write_bytes(header())
        w.settings.setValue("probe/roots", list(map(str, dirs)))
        dlg = PluginCheck(w)
        dlg.open()
        dlg.run.click()
        wait(lambda: dlg.process is None, 5000)
        record = dlg.report_path()
        self.assertTrue(record.exists())
        dlg.reject()
        (dirs[0] / "新.aex").write_bytes(header())
        dlg = PluginCheck(w)
        dlg.open()
        QTest.qWait(80)
        self.assertIsNone(dlg.process)
        self.assertEqual(dlg.table.topLevelItemCount(), 1)
        self.assertIn("上次搜索", dlg.status.text())
        dlg.paths.setCurrentRow(1)
        self.assertEqual(dlg.table.topLevelItemCount(), 0)
        dlg.paths.setCurrentRow(0)
        dlg.run.click()
        dlg.stop.click()
        self.assertEqual(dlg.table.topLevelItemCount(), 1)
        dlg.run.click()
        wait(lambda: dlg.process is None, 5000)
        self.assertEqual(dlg.table.topLevelItemCount(), 2)
        dlg.table.setCurrentItem(dlg.table.topLevelItem(1))
        dlg.bridge.click()
        host = QApplication.activeModalWidget()
        self.assertIsInstance(host, HostDialog)
        self.assertEqual(host.target, "Premiere Pro")
        host.reject()
        record.write_bytes(b"bad data")
        dlg = PluginCheck(w)
        dlg.open()
        self.assertIn("重新搜索", dlg.status.text())
        dlg.remove.click()
        self.assertFalse(record.exists())
        self.assertTrue(sample.exists())
        dlg.reject()

    def test_adobe_export_and_return(self):
        doc = [dict(self.clip, start=7 + 12 * i, length=12) for i in range(2)]
        w = self.scene(doc)
        w.selectAllClips()
        w.adobeHost.trigger()
        dlg = QApplication.activeModalWidget()
        self.assertIsInstance(dlg, HostDialog)
        with patch(
            "adobe_ui.QFileDialog.getExistingDirectory", return_value=str(self.root)
        ):
            dlg.prepare.click()
            wait(lambda: not dlg.busy, 12000)
            self.assertIn("app.effects", dlg.handoff.read_text("utf-8-sig"))
            self.assertEqual(len(dlg.files), 2)
            for path in dlg.files:
                clip = core.probe(path)
                self.assertFalse(clip["audio"])
                self.assertEqual(clip["length"], 12)
            dlg.handoff.write_text("modified")
            with patch("adobe_ui.QProcess.startDetached") as launch:
                dlg.start_host()
                launch.assert_not_called()
            self.assertIn("更改", dlg.status.text())
            dlg.host.setCurrentIndex(1)
            self.assertFalse(dlg.launch.isEnabled())
            dlg.prepare.click()
            wait(lambda: not dlg.busy, 12000)
        xml = ET.parse(dlg.handoff)
        self.assertEqual(xml.findtext("sequence/duration"), "24")
        self.assertEqual(
            [
                (c.findtext("start"), c.findtext("end"))
                for c in xml.findall(".//clipitem")
            ],
            [("0", "12"), ("12", "24")],
        )
        with patch(
            "adobe_ui.QFileDialog.getOpenFileName", return_value=(str(dlg.files[0]), "")
        ):
            dlg.receive.click()
        self.assertIn("24 帧", dlg.status.text())
        self.assertFalse(w.undo)
        out = self.root / "合成回导.mp4"
        import subprocess

        subprocess.run(
            core.export_args(doc, out, height=720, start=7, count=24), check=True
        )
        w.line.lockTrack(1)
        with patch("adobe_ui.QFileDialog.getOpenFileName", return_value=(str(out), "")):
            dlg.receive.click()
        self.assertEqual(w.d[:2], doc)
        self.assertEqual(len(w.d), 3)
        result = w.d[-1]
        self.assertEqual((result["start"], result["track"], result["gain"]), (7, 2, 0))
        w.history(w.undo, w.redo)
        self.assertEqual(w.d, doc)

    def test_scrub(self):
        w = self.scene([dict(self.clip, opacity=91)])
        w.res.setCurrentIndex(w.res.findData(720))
        w.seek(0)
        wait(lambda: w.currentKey in w.ram, 8000)
        w.preview.plan(0, 1)
        wait(lambda: w.preview.segment(0)[0] in w.preview.ready, 15000)
        k, _, _ = w.preview.segment(0)
        path = w.preview.path(k)
        reader = ScrubDecoder()
        try:
            for a, b in [(9, 11), (12, 14), (0, 3), (48, 51), (19, 22), (58, 59)]:
                self.assertEqual(
                    reader.read(path, k, a, b, 30), extract_range(path, a, b)
                )
        finally:
            reader.close()
        w.ram.clear()
        w.z = 8
        w.line.update()
        QTest.qWait(130)

        def point(i):
            return QPoint(w.line.x(i), 19)

        QTest.mousePress(w.line, Qt.LeftButton, pos=point(2))
        for i in [6, 10, 15, 21, 34, 47, 50, 40, 32, 19]:
            QTest.mouseMove(w.line, point(i), delay=5)
        QTest.mouseRelease(w.line, Qt.LeftButton, pos=point(19))
        self.assertEqual(w.f, 19)
        wait(lambda: w.currentKey in w.ram and w.view.img == w.ram[w.currentKey], 5000)
        self.assertEqual(w.view.img, extract_range(path, 19, 19)[19])
        self.shot(w, "timeline")
        w.seek(56)
        w.seek(8)
        w.seek(28)
        wait(lambda: w.currentKey in w.ram and w.view.img == w.ram[w.currentKey], 5000)
        self.assertEqual(w.view.img, extract_range(path, 28, 28)[28])
        self.assertTrue(w.apply("set", opacity=86))
        wait(lambda: w.currentKey in w.ram, 5000)
        self.assertNotEqual(w.currentKey[0], k)

    def test_proxy_edit_list_tail(self):
        # Emulate a source whose decoded final packet extends one frame
        # beyond the presentation duration recorded in the project.
        w = self.scene([])
        c = dict(self.clip, proxy_ok=True, total=149, length=149)
        w.proxy.setChecked(True)
        w.replace([c], None, [c])
        wait(lambda: w.proxies.pending is None, 15000)
        proxy = w.proxies.document()[0]["path"]
        self.assertNotEqual(proxy, c["path"], w.statusBar().currentMessage())
        self.assertEqual(core.probe(proxy)["total"], 149)
        self.assertIn(148, extract_range(proxy, 148, 148))
        self.assertEqual(core.probe(c["path"])["total"], 150)

    def test_proxy(self):
        w = self.scene([])
        w.res.setCurrentIndex(w.res.findData(720))
        c = dict(self.clip, proxy_ok=True)
        w.proxy.setChecked(True)
        w.replace([c], None, [c])
        wait(lambda: w.proxies.pending is None, 15000)
        proxy = w.proxies.document()[0]["path"]
        self.assertNotEqual(proxy, self.clip["path"])
        self.assertEqual(w.d[0]["path"], self.clip["path"])
        self.assertTrue(w.simple_source(w.preview.d))
        w.seek(73)
        wait(lambda: w.currentKey in w.ram, 6000)
        self.assertEqual(w.view.img.width(), 1280)
        self.assertEqual(w.view.img, extract_range(proxy, 73, 73)[73])
        self.assertTrue(w.apply("look", value=dict(id="teal", strength=55)))
        self.assertFalse(w.simple_source(w.preview.d))
        w.proxy.setChecked(False)
        self.assertEqual(w.proxies.document()[0]["path"], self.clip["path"])


if __name__ == "__main__":
    unittest.main()
