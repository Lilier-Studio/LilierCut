import os, sys, json, subprocess as sp, unittest
from pathlib import Path
from unittest.mock import patch
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QFileDialog
from test_v031 import EditorFixture
from test_workspace import capture, hover
from test_studio import rgb, still
from bench_seek import wait
import core, frei0r_host as host
from frei0r_ui import open_filter
from live_client import request
from concurrent.futures import ThreadPoolExecutor

PLUGIN = os.environ.get("LILIER_TRUST_INVERT0R")


class Live(EditorFixture, unittest.TestCase):
    def scene(self, doc):
        w = self.window(doc)
        w.setFixedSize(*map(int, os.getenv("STUDIO_SIZE", "1366x768").split("x")))
        w.fit()
        self.pool = ThreadPoolExecutor(2)
        self.addCleanup(self.pool.shutdown, wait=False)
        self.bridge = w.bridge
        return w

    def shot(self, w, stage, obj):
        QTest.qWait(100)
        capture(obj, f"v18-{os.getenv('REVIEW', 'final')}-{stage}")

    def send(self, action, **kw):
        return self.pool.submit(request, self.bridge.code, action, **kw)

    def read(self, task):
        wait(task.done, 6000)
        return task.result()

    def review(self):
        wait(lambda: self.bridge.review is not None, 5000)
        dlg = self.bridge.review
        wait(dlg.allow.isEnabled, 6000)
        return dlg

    def test_live(self):
        w = self.scene([self.clip])
        w.seek(12)
        w.agentAction.trigger()
        dlg = QApplication.activeModalWidget()
        self.assertFalse(dlg.copy.isEnabled())
        self.shot(w, "connect", dlg)
        QTest.mouseClick(dlg.toggle, Qt.LeftButton)
        self.assertTrue(dlg.copy.isEnabled())
        code = dlg.code.text()
        QTest.keyClick(dlg, Qt.Key_Escape)
        self.assertTrue(w.apply("set", scale=98))
        task = self.pool.submit(
            sp.run,
            [
                sys.executable,
                "-X",
                "utf8",
                "lilier_agent.py",
                "inspect",
                "--live",
                code,
            ],
            capture_output=True,
            timeout=7,
            **core.hidden(),
        )
        out = self.read(task)
        self.assertEqual(out.returncode, 0, out.stdout[:170])
        info = json.loads(out.stdout)["result"]
        self.assertEqual(info["playhead"], 12)
        self.assertEqual(info["clips"][0]["scale"], 98)
        self.assertNotIn(self.clip["path"], str(info))
        self.assertEqual(info["selection"], [0])
        rev = info["revision"]
        steps = [
            dict(op="look", i=0, value=dict(id="ink", strength=90)),
            dict(op="set", i=0, scale=90),
        ]
        before = w.d
        n = len(w.undo)
        args = dict(steps=steps, revision=rev)
        self.assertTrue(self.read(self.send("run", dry_run=True, **args))["changed"])
        self.assertIs(w.d, before)
        task = self.send("run", dry_run=False, **args)
        dlg = self.review()
        self.assertIn("98% → 90%", dlg.details.toPlainText())
        self.shot(w, "review", dlg)
        QTest.mouseClick(dlg.switch, Qt.LeftButton)
        self.assertIn("strength", dlg.details.toPlainText())
        QTest.mouseClick(dlg.switch, Qt.LeftButton)
        QTest.mousePress(dlg.compare, Qt.LeftButton)
        wait(lambda: "修改前" in dlg.info.text(), 4000)
        self.shot(w, "compare", dlg)
        QTest.mouseRelease(dlg.compare, Qt.LeftButton)
        QTest.keyClick(dlg, Qt.Key_Escape)
        with self.assertRaisesRegex(ValueError, "拒绝"):
            self.read(task)
        self.assertIs(w.d, before)
        task = self.send("run", dry_run=False, **args)
        dlg = self.review()
        QTest.mouseClick(dlg.allow, Qt.LeftButton)
        result = self.read(task)
        self.assertEqual(w.d[0]["scale"], 90)
        self.assertEqual(len(w.undo), n + 1)
        self.assertIn("look", w.d[0])
        with self.assertRaisesRegex(ValueError, "变化"):
            self.read(self.send("run", dry_run=False, **args))
        task = self.send("undo", revision=result["revision"])
        dlg = self.review()
        QTest.mouseClick(dlg.allow, Qt.LeftButton)
        self.read(task)
        self.assertIs(w.d, before)
        self.assertEqual(len(w.undo), n)
        w.replace([], None, [])
        self.assertFalse(self.bridge.code)
        with self.assertRaises(ValueError):
            request(code, "inspect")

    def test_guards(self):
        w = self.scene([self.clip])
        self.assertTrue(self.bridge.start())

        def rev():
            return self.read(self.send("inspect"))["revision"]

        old = rev()
        w.line.lockTrack(0)
        new = rev()
        self.assertNotEqual(old, new)
        for op in (
            dict(op="set", i=0, angle=4),
            dict(op="delete", i=0),
            dict(op="add", asset=0),
            dict(op="frei0r", i=0, value=None),
        ):
            with self.assertRaises(ValueError):
                self.read(self.send("run", steps=[op], revision=new, dry_run=True))
        self.assertEqual(w.d, [self.clip])
        self.assertFalse(w.undo)
        w.line.lockTrack(0)
        task = self.send(
            "run", revision=rev(), steps=[dict(op="set", i=0, scale=70)], dry_run=False
        )
        dlg = self.review()
        w.seek(11)
        dlg.allow.click()
        with self.assertRaisesRegex(ValueError, "变化"):
            self.read(task)
        self.assertFalse(w.undo)

    def test_live_cli_and_history_guard(self):
        w = self.scene([])
        self.assertTrue(self.bridge.start())
        root = Path(".agents/skills/lilier-cut/references")
        w.templates = core.creative.load_pack(root / "studio.lilierpack")
        revision = self.read(self.send("inspect"))["revision"]

        def invoke(apply):
            args = [
                sys.executable,
                "-X",
                "utf8",
                "lilier_agent.py",
                "run",
                "--live",
                "env",
                "--revision",
                str(revision),
                "--plan",
                str(root / "example.json"),
            ]
            if apply:
                args.append("--apply")
            return self.pool.submit(
                sp.run,
                args,
                capture_output=True,
                env=dict(os.environ, LILIER_CONNECTION=self.bridge.code),
                timeout=20,
                **core.hidden(),
            )

        dry = json.loads(self.read(invoke(False)).stdout)
        self.assertTrue(dry["result"]["dry_run"])
        self.assertFalse(w.d)
        task = invoke(True)
        dlg = self.review()
        self.assertIn("冰蓝外描边", dlg.details.toPlainText())
        dlg.allow.click()
        answer = json.loads(self.read(task).stdout)
        self.assertTrue(answer["ok"])
        self.assertEqual(len(w.d), 4)
        self.assertEqual(len(w.undo), 1)
        self.assertTrue(w.apply("set", opacity=87))
        info = self.read(self.send("inspect"))
        self.assertEqual(info["undo"], 0)
        with self.assertRaises(ValueError):
            self.read(self.send("undo", revision=info["revision"]))
        self.assertEqual(w.d[0]["opacity"], 87)

    def test_empty(self):
        w = self.scene([])
        self.assertTrue(self.bridge.start())
        catalog = self.read(self.send("catalog"))
        self.assertIn("example_pack", catalog["title_presets"])
        rev = catalog["revision"]
        task = self.send(
            "run",
            revision=rev,
            steps=[
                dict(
                    op="layer",
                    kind="title",
                    track=0,
                    start=0,
                    length=60,
                    text="Lilier Cut",
                )
            ],
            dry_run=False,
        )
        dlg = self.review()
        self.assertFalse(dlg.compare.isEnabled())
        self.bridge.stop()
        with self.assertRaises(ValueError):
            self.read(task)
        self.assertFalse(w.d)

    @unittest.skipUnless(PLUGIN, "explicit test DLL required")
    def test_stack(self):
        w = self.scene([self.clip])
        w.seek(12)
        dlg = open_filter(w)
        QTest.qWait(450)
        self.shot(w, "empty", dlg)
        with patch.object(QFileDialog, "getOpenFileName", return_value=(PLUGIN, "")):
            for _ in range(2):
                QTimer.singleShot(
                    100,
                    lambda: (
                        QApplication.activeModalWidget().button(QMessageBox.Yes).click()
                    ),
                )
                dlg.chooseBtn.click()
                wait(dlg.applyBtn.isEnabled, 6000)
        dlg.bypass.click()
        wait(dlg.applyBtn.isEnabled, 6000)
        dlg.up.click()
        wait(dlg.applyBtn.isEnabled, 6000)
        self.assertFalse(dlg.rows[0]["enabled"])
        hover(dlg.bypass)
        self.shot(w, "stack", dlg)
        self.assertGreaterEqual(
            dlg.paramLabel.width(),
            dlg.paramLabel.fontMetrics().horizontalAdvance(dlg.paramLabel.text()),
        )
        dlg.params.setText("9")
        wait(lambda: "参数无效" in dlg.status.text(), 3000)
        self.assertFalse(dlg.applyBtn.isEnabled())
        self.shot(w, "invalid", dlg)
        dlg.params.clear()
        dlg.bypass.click()
        wait(dlg.applyBtn.isEnabled, 6000)
        self.shot(w, "double", dlg)
        dlg.applyBtn.click()
        self.assertEqual(core.format_version(w.d), 14)
        self.assertEqual(
            core.check(core.unpack(json.loads(json.dumps(core.pack(w.d))))), w.d
        )
        x, y = rgb(still([self.clip], 12)), rgb(still(w.d, 12))
        output = self.root / "double-plugin.mp4"
        sp.run(
            core.export_args(w.d, output, 720, count=12),
            capture_output=True,
            check=True,
            **core.hidden(),
        )
        self.assertEqual(core.probe(output)["total"], 12)
        maxstack = core.edit(w.d, "frei0r", value=w.d[0]["frei0r"] * 4)
        eight = rgb(still(maxstack, 12))
        self.assertTrue(all(abs(a - b) < 12 for a, b in zip(x, eight)))
        self.assertTrue(all(abs(a - b) < 12 for a, b in zip(x, y)), (x, y))
        dlg = open_filter(w)
        dlg.removeBtn.click()
        wait(dlg.applyBtn.isEnabled, 6000)
        dlg.applyBtn.click()
        self.assertEqual(core.format_version(w.d), 12)
        w.history(w.undo, w.redo)
        self.assertEqual(len(w.d[0]["frei0r"]), 2)

    @unittest.skipUnless(
        Path(".lab/interop-env/Scripts/python.exe").exists(), "optional MCP environment"
    )
    def test_live_mcp(self):
        w = self.scene([self.clip])
        self.assertTrue(w.apply("set", scale=96))
        self.assertTrue(self.bridge.start())
        task = self.pool.submit(
            sp.run,
            [".lab/interop-env/Scripts/python.exe", "-X", "utf8", "live_mcp_check.py"],
            env=dict(os.environ, LILIER_CONNECTION=self.bridge.code),
            timeout=40,
            capture_output=True,
            **core.hidden(),
        )
        for expected in (87, 96):
            wait(
                lambda: (
                    task.done()
                    or (self.bridge.review and self.bridge.review.allow.isEnabled())
                ),
                25000,
            )
            if task.done():
                break
            dlg = self.bridge.review
            self.assertEqual(dlg.doc[0]["scale"], expected)
            QTest.mouseClick(dlg.allow, Qt.LeftButton)
        wait(task.done, 12000)
        result = task.result()
        self.assertEqual(result.returncode, 0, result.stderr[-1350:])
        self.assertEqual(w.d[0]["scale"], 96)
        self.assertEqual(len(w.undo), 1)

    def test_offline(self):
        fx = dict(sha256="0" * 64, enabled=False, params=[0.5])
        d = core.edit([self.clip], "frei0r", value=[fx])
        self.assertEqual(host.filters(d[0]), [])
        for val in [[fx] * 9, [], [dict(fx, enabled=0)], [dict(fx, params=["ffmpeg"])]]:
            with self.assertRaises(ValueError):
                core.edit(d, "frei0r", value=val)
        self.assertEqual(still([self.clip], 12), still(d, 12))
        with self.assertRaisesRegex(ValueError, "授权"):
            still(core.edit(d, "frei0r", value=[dict(fx, enabled=True)]), 12)


if __name__ == "__main__":
    unittest.main()
