"""Offline first run checks. No installation and no changes to the user's settings."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import gpu_probe
import launch_source
import source_ui


class FirstRunTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_cpu_never_probes(self):
        dialog = source_ui.DeviceDialog()
        dialog.show()
        QTest.qWait(30)
        with patch.object(dialog, "start") as start:
            QTest.keyClick(dialog.cpu, Qt.Key_Return)
            start.assert_not_called()
        self.assertEqual(dialog.device, "cpu")
        self.assertFalse(dialog.isVisible())

    def test_cancel_and_failure(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(source_ui, "PY", Path(tmp) / "missing.exe"),
        ):
            dialog = source_ui.DeviceDialog()
            dialog.show()
            QTest.mouseClick(dialog.gpu, Qt.LeftButton)
            for _ in range(80):
                if dialog.cpu.isEnabled():
                    break
                QTest.qWait(25)
            self.assertTrue(dialog.cpu.isEnabled())
            self.assertIn("无法启动", dialog.status.text())
            QTest.keyClick(dialog, Qt.Key_Escape)
            self.assertIsNone(dialog.device)
            self.assertFalse(dialog.isVisible())

    def test_probe_before_download(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(gpu_probe, "TARGET", Path(tmp) / "gpu"),
            patch.object(gpu_probe, "fetch") as download,
            patch.object(gpu_probe, "supported") as supported,
        ):
            supported.return_value = False
            self.assertEqual(gpu_probe.run(True), 1)
            supported.return_value = True
            self.assertEqual(gpu_probe.run(False), 1)
            download.assert_not_called()
            gpu_probe.TARGET.mkdir()
            with patch.object(gpu_probe, "probe") as check:
                self.assertEqual(gpu_probe.run(True), 0)
                check.assert_called_once_with(gpu_probe.TARGET)
            download.assert_not_called()

    def test_choice_and_runtime_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            choice = Path(tmp) / "device"
            mark = Path(tmp) / "ready"
            mark.write_text(json.dumps({"media": tmp}), encoding="utf8")
            with (
                patch.object(source_ui, "CHOICE", choice),
                patch.object(source_ui, "MARK", mark),
                patch.dict(os.environ, {"PYTHONPATH": "old"}),
            ):
                self.assertIsNone(source_ui.saved())
                for mode in ("cpu", "gpu"):
                    choice.write_text(mode, encoding="utf8")
                    self.assertEqual(source_ui.saved(), mode)
                self.assertNotIn("PYTHONPATH", source_ui.environment("cpu"))
                self.assertEqual(
                    source_ui.environment("gpu")["PYTHONPATH"], str(gpu_probe.TARGET)
                )
                self.assertEqual(os.environ["PYTHONPATH"], "old")

    def test_reject_bad_hash(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("urllib.request.urlopen") as get,
        ):
            response = get.return_value.__enter__.return_value
            response.geturl.return_value = "https://example.com/file"
            response.read.side_effect = [b"invalid", b""]
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                launch_source.fetch(
                    {"url": "https://example.com/file", "sha256": "0" * 64},
                    Path(tmp) / "temp",
                    lambda _: None,
                )

    def test_cpu_lock(self):
        entries = launch_source.LOCK.read_text("utf8").splitlines()
        self.assertTrue(any(row.startswith("onnxruntime @ ") for row in entries))
        self.assertFalse(any("directml" in row.lower() for row in entries))
        for line in entries:
            if line and not line.startswith("#"):
                self.assertRegex(
                    line,
                    r" @ https://files\.pythonhosted\.org/.*\.whl --hash=sha256:[0-9a-f]{64}$",
                )


if __name__ == "__main__":
    unittest.main()
