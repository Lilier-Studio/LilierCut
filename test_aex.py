"""Synthetic AEX regressions. Never run installed third-party code in unit tests."""

import hashlib
import json
import os
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import aex_host as host
import core
import plugin_probe
import transitions as tx
from aex_ui import AexDialog
from bench_seek import wait
from plugin_ui import PluginCheck
from test_v031 import EditorFixture
from test_v039 import header

DIGEST = "a" * 64
FX = {"sha256": DIGEST, "params": {"3": 10}}
LOG = (
    b"LC_PARAM 1 2 0 1 0 436f6d706c6574696f6e\n"
    b"LC_PARAM 3 1 1 20 5 54696c6573\n"
    b"LC_FRAME 3672000 0\nLC_FRAME 1900000 8000\nLC_FRAME 0 14400\n"
)


class Aex(EditorFixture, unittest.TestCase):
    def setUp(self):
        self.pair = [dict(self.clip, length=60), dict(self.clip, start=60, length=60)]
        registry = patch.dict(host._active, {}, clear=True)
        registry.start()
        self.addCleanup(registry.stop)

    def test_effect_on_isolated_layer(self):
        clip = dict(self.clip, start=15, src=7, length=30)
        base = [clip]
        layered = core.edit(base, "aex", value=FX, track=1)
        self.assertEqual(layered[0], clip)
        upper = layered[1]
        self.assertEqual(
            (upper["start"], upper["track"], upper["audio"]), (15, 1, False)
        )
        child = upper["children"][0]
        self.assertEqual((child["src"], child["start"], child["aex"]), (7, 0, FX))
        self.assertFalse(child["audio"])
        other = dict(FX, sha256="b" * 64)
        doc = core.edit(layered, "aex", i=1, value=other)
        reopened = core.unpack(json.loads(json.dumps(core.pack(doc))))
        self.assertEqual(reopened[1]["aex"], other)
        self.assertEqual(reopened[1]["children"][0]["aex"], FX)
        with self.assertRaisesRegex(ValueError, "未授权"):
            core.command(doc, "-", 180, 16, 1)
        for digest in (DIGEST, other["sha256"]):
            host.finish(
                Path(__file__), digest, 0, LOG.replace(b"436f6d706c6574696f6e", b"41")
            )
        graph = " ".join(core.command(doc, "-", 180, 16, 1))
        self.assertEqual(graph.count("lilier_aex"), 2)
        self.assertLess(graph.index(DIGEST), graph.index(other["sha256"]))
        with self.assertRaisesRegex(ValueError, "重叠"):
            core.edit(layered, "aex", value=FX, track=1)

    def test_key_picker_and_locked_upper_track(self):
        entries = [
            (1, 4, "Color Keep"),
            (2, 10, "Threshold"),
            (22, 1, "Number of Colors"),
            (23, 4, "Enable Replace"),
            (24, 4, "Use Color 1"),
            (25, 4, "Use Replace Color 1"),
            (26, 5, "Color 1"),
            (27, 5, "Replace Color 1"),
        ]
        controls = {
            str(i): host.Parameter(
                i, k, 0, 16777215 if k == 5 else 1, int(i in (22, 24)), s
            )
            for i, k, s in entries
        }
        plugin = host.Plugin(Path(__file__), DIGEST, controls, False, True)
        host._active[DIGEST] = plugin
        w = self.window([self.clip])
        w.line.locked.add(1)
        dlg = AexDialog(w, plugin)
        dlg.open()
        wait(lambda: dlg.image.source is not None, 5000)
        self.assertFalse(dlg.applyBtn.isEnabled())
        QTest.keyClick(dlg.image, Qt.Key_Escape)
        self.assertNotIn("26", dlg.params)
        QTest.mouseClick(dlg.eyedrop, Qt.LeftButton)
        wait(lambda: dlg.image.source is not None, 5000)
        QTest.keyClick(dlg.image, Qt.Key_Left)
        QTest.keyClick(dlg.image, Qt.Key_Return)
        self.assertIn("26", dlg.params)
        dlg.replaceColor.setChecked(True)
        self.assertTrue(all(dlg.params[k] for k in ("1", "23", "24", "25")))
        dlg.separate.setChecked(True)
        self.assertIn("锁定", dlg.status.text())
        self.assertFalse(dlg.applyBtn.isEnabled())
        dlg.reject()
        self.assertEqual(w.d, [self.clip])

    def test_project_and_missing(self):
        doc = core.edit([self.clip], "aex", value=FX)
        self.assertNotIn("aex", self.clip)
        raw = json.loads(json.dumps(core.pack(doc)))
        self.assertEqual(raw["version"], 15)
        reopened = core.unpack(raw)
        self.assertEqual(reopened[0]["aex"], FX)
        with self.assertRaisesRegex(ValueError, "未授权"):
            core.command(reopened, "-", 180, 0, 1)
        clean = core.edit(reopened, "aex", value=None)
        self.assertNotIn("aex", clean[0])
        self.assertLess(core.format_version(clean), 15)

    def test_reject_paths_and_filters(self):
        for bad in (
            dict(FX, path="X:/lib.aex"),
            dict(FX, sha256="b" * 63 + ";"),
            dict(FX, params={"1": "a|b"}),
            dict(FX, params={"0": 1}),
            dict(FX, params={"1": float("nan")}),
            dict(FX, params={"1": True}),
        ):
            with self.assertRaises(ValueError):
                core.edit([self.clip], "aex", value=bad)

    def test_native_transition(self):
        host.finish(Path(__file__), DIGEST, 0, LOG)
        doc = core.edit(self.pair, "transition", indices=[0, 1], kind="aex", aex=FX)
        self.assertEqual(core.format_version(doc), 15)
        plan = core.edit(
            doc, "transition", indices=[0, 1], kind="aex", frames=17, ease="in"
        )
        self.assertEqual(plan[0][tx.OUT]["aex"], FX)
        graph = " ".join(core.command(plan, "-", 180, 60, 1))
        self.assertIn("hstack,format=rgba,frei0r=filter_name=lilier_aex", graph)
        self.assertNotIn(str(Path(__file__)), graph)
        clean = core.edit(plan, "transition", indices=[0, 1], kind="iris")
        self.assertNotIn("aex", clean[0][tx.OUT])
        self.assertNotIn("lilier_aex", " ".join(core.command(clean, "-", 180, 60, 1)))
        with self.assertRaises(ValueError):
            host.render(dict(FX, params={"3": 21}), 30, 0, 15, "linear")
        with self.assertRaises(ValueError):
            host.render(dict(FX, params={"1": 1}), 30, 0, 15, "linear")

    def test_incomplete_or_crashed(self):
        for code, log in ((123, LOG), (0, LOG.replace(b"1900000", b"0")), (0, b"")):
            with self.assertRaises(ValueError):
                host.finish(Path(__file__), DIGEST, code, log)
            self.assertIsNone(host.active(FX))

    def test_new_entries_and_message_only_output(self):
        marker = b"MIB8dnik" + bytes(8) + b"TKFeMIB84668" + bytes(8)
        for entry in [b"main", b"PluginMain", b"FilterMain"]:
            self.assertEqual(
                host.ENTRIES[host.entry_index(marker + entry + b"\0")], entry
            )
        with self.assertRaises(ValueError):
            host.entry_index(marker.replace(b"TKFe", b"GPNe") + b"main\0")
        name = b"PluginDataEntryFunction"
        self.assertEqual(host.ENTRIES[host.entry_index(name + b"\0")], name)
        warning = b"LC_MASK f74b6357\nLC_FRAME 3488400 486\n" * 3
        with self.assertRaisesRegex(ValueError, "不支持当前宿主"):
            host.finish(Path(__file__), DIGEST, 0, warning)
        self.assertIsNone(host.active(FX))

    def test_continuum_directory_and_cache(self):
        w = self.window([])
        w.settings.remove("probe")
        for version in ("9", "16"):
            folder = (
                self.root
                / "BorisFX"
                / "ContinuumAE"
                / version
                / "plugins64"
                / "Continuum Plug-ins"
            )
            folder.mkdir(parents=True)
        (folder / "BCCColorBalance.aex").write_bytes(header())
        (folder / "Ambient Light.aex").write_bytes(header(marker=False))
        with patch.dict(os.environ, {"ProgramW6432": str(self.root)}):
            self.assertEqual(plugin_probe.continuum_directory(), folder)
            dlg = PluginCheck(w)
            dlg.open()
            dlg.search.setText("bcc")
            self.assertTrue(dlg.scopeHint.isVisible())
            QTest.mouseClick(dlg.bcc, Qt.LeftButton)
            wait(lambda: dlg.process is None, 5000)
            self.assertEqual(dlg.table.topLevelItemCount(), 2)
            dlg.search.setText("BCC Color Balance")
            self.assertIn("1 / 2", dlg.count.text())
            dlg.search.setText("BCC")
            self.assertIn("2 / 2", dlg.count.text())
            item = dlg.table.topLevelItem(0)
            dlg.failed_trial(item, item.data(0, Qt.UserRole + 1), "试算错误")
            dlg.reject()
            dlg = PluginCheck(w)
            dlg.open()
            dlg.bcc.click()
            self.assertIsNone(dlg.process)
            self.assertEqual(dlg.paths.count(), 1)
            self.assertEqual(dlg.table.topLevelItem(0).toolTip(4), "试算错误")
            dlg.reject()

    def test_points_and_choices(self):
        log = LOG + b"LC_POINT 2 50 50 506f73\nLC_PARAM 4 7 1 2 1 4d6f6465 417c42\n"
        plugin = host.finish(Path(__file__), DIGEST, 0, log)
        self.assertEqual(plugin.controls["4"].choices, ("A", "B"))
        self.assertEqual(plugin.controls["2y"].default, 50)
        host.render(dict(FX, params={"4": 2, "2x": 73, "2y": 0}), 30, 0, 15, "linear")
        with self.assertRaises(ValueError):
            host.render(dict(FX, params={"2y": 101}), 30, 0, 15, "linear")

    def test_return_to_cached_plugin_without_loading(self):
        w = self.window([])
        folder = self.root / "fx"
        folder.mkdir(exist_ok=True)
        path = folder / "sample.aex"
        path.write_bytes(header())
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        w.settings.setValue("probe/roots", [str(folder), str(self.root)])
        w.settings.setValue("probe/row", 0)
        dlg = PluginCheck(w)
        dlg.save_report(plugin_probe.inventory([str(folder)]))
        dlg.paths.setCurrentRow(1)
        dlg.reject()
        w.settings.setValue("probe/aex/" + digest, str(folder))
        with patch("aex_host.probe") as start:
            dlg = PluginCheck(w, digest=digest)
            dlg.open()
            self.assertEqual(dlg.table.currentItem().text(0), path.name)
            self.assertTrue(dlg.native.isEnabled())
            QTimer.singleShot(60, lambda: QApplication.activeModalWidget().reject())
            QTest.mouseClick(dlg.native, Qt.LeftButton)
            start.assert_not_called()
            self.assertIsNone(dlg.process)
            dlg.reject()

    def test_compiled_filter(self):
        compiler = Path(".lab/aex-dev/compiler/ziglang/zig.exe")
        if not compiler.is_file() or not Path("build/native/lilier_aex.dll").is_file():
            self.skipTest("Run ./lilier.ps1 native to test the native adapter")
        path = self.root / "测试转场.aex"
        env = dict(
            os.environ,
            ZIG_LOCAL_CACHE_DIR=str(Path(".lab/aex-dev/zig-cache").resolve()),
            ZIG_GLOBAL_CACHE_DIR=str(Path(".lab/aex-dev/zig-global").resolve()),
        )
        subprocess.run(
            [
                str(compiler),
                "cc",
                "-target",
                "x86_64-windows-gnu",
                "-shared",
                "-O2",
                "-g0",
                "native/test_effect.cpp",
                "-o",
                str(path.with_suffix(".dll")),
            ],
            check=True,
            env=env,
            timeout=120,
        )
        path.with_suffix(".dll").rename(path)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        result = subprocess.run(
            host.probe(path, digest), capture_output=True, timeout=10, check=True
        )
        self.assertTrue(
            host.finish(path, digest, result.returncode, result.stderr).transition
        )
        doc = core.edit(
            self.pair,
            "transition",
            indices=[0, 1],
            kind="aex",
            aex={"sha256": digest, "params": {}},
        )
        args = core.command(doc, "-", 180, 60, 1)
        still = subprocess.run(args, capture_output=True, timeout=10, check=True)
        self.assertTrue(still.stdout)
        # The loader must recheck the authorized bytes even for a queued job.
        with path.open("ab") as file:
            file.write(b"changed")
        result = subprocess.run(args, capture_output=True, timeout=10, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"file changed", result.stderr)

    def test_dialog_cancel_and_lock(self):
        plugin = host.finish(Path(__file__), DIGEST, 0, LOG)
        doc = core.edit(self.pair, "transition", indices=[0, 1], kind="aex", aex=FX)
        w = self.window(doc)
        w.selectAllClips()
        self.assertEqual(w.transitionPanel.kind.currentData(), "aex")
        w.aexAction.trigger()
        dlg = QApplication.activeModalWidget()
        self.assertIsInstance(dlg, AexDialog)
        self.assertEqual(dlg.value.value(), 10)
        QTest.keyClick(dlg.value, Qt.Key_Up)
        self.assertEqual(dlg.options()["aex"]["params"]["3"], 11)
        QTest.keyClick(dlg, Qt.Key_Escape)
        self.assertEqual(w.d[0][tx.OUT]["aex"], FX)
        w.line.locked.add(0)
        dlg = AexDialog(w, plugin)
        dlg.open()
        self.assertFalse(dlg.applyBtn.isEnabled())
        self.assertIn("锁定", dlg.status.text())
        dlg.reject()


if __name__ == "__main__":
    unittest.main()
