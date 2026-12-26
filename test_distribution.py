"""Offline checks for the source and portable release policies."""

import csv
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import distribution_sources as sources
import portable_build as portable


class DistributionTest(unittest.TestCase):
    def test_source_scope(self):
        names = {name for _, name in sources.project_files()}
        self.assertEqual(
            {name for name in names if name.startswith("assets/")},
            {"assets/credits/lilier.svg", "assets/launch/portrait.jpg"},
        )
        self.assertTrue(set(sources.DOCUMENTS).issubset(names))
        for name in (
            "native/aex.cpp",
            "native/frames.cpp",
            "requirements-build.txt",
            "lilier.ps1",
            "install_vc.cmd",
            "启动利莉尔.cmd",
            "AI 加速设置.cmd",
            "requirements-source.txt",
            "gpu_probe.py",
            "launch_source.py",
            "source_ui.py",
            "legal/upstream-notices.txt",
            "legal/sources.json",
        ):
            self.assertIn(name, names)
        self.assertFalse(
            any(
                name.startswith((".lab/", ".venv/", "dist/", "build/"))
                for name in names
            )
        )

    @unittest.skipUnless(os.name == "nt", "Windows command interpreter")
    def test_vc_helper(self):
        # Synthetic DLL tree. Never invoke WinGet or open a browser in a test.
        text = (sources.ROOT / "install_vc.cmd").read_text("utf8")
        self.assertIn(
            "install --id Microsoft.VCRedist.2015+.x64 --exact --source winget --interactive",
            text,
        )
        self.assertNotIn("--accept-", text)
        self.assertIn("https://aka.ms/vc14/vc_redist.x64.exe", text)
        with tempfile.TemporaryDirectory(prefix="依赖 测试 ") as tmp:
            path = Path(tmp) / portable.VC_HELPER
            stub = text.replace(r"%SYS%\%%F", r"%TEMP%\%%F")
            stub = stub.replace('if not exist "%WINGET%"', 'if not exist "mock-winget"')
            stub = stub.replace('"%WINGET%" install', "call :mock_install")
            stub = stub.replace('start "" "%DOWNLOAD%"', "echo BROWSER")
            self.assertNotIn('"%WINGET%"', stub)
            self.assertNotIn('start ""', stub)
            stub += "\n:mock_install\necho INSTALL\nexit /b 1\n"
            path.write_text(stub, encoding="utf8", newline="\r\n")

            def run(args, keys, expected, arch="AMD64"):
                env = dict(os.environ, TEMP=tmp, PROCESSOR_ARCHITECTURE=arch)
                env.pop("PROCESSOR_ARCHITEW6432", None)
                result = subprocess.run(
                    [os.environ["COMSPEC"], "/d", "/c", path.name, *args],
                    cwd=tmp,
                    env=env,
                    check=False,
                    input=keys,
                    capture_output=True,
                    timeout=15,
                )
                self.assertEqual(
                    result.returncode, expected, result.stdout + result.stderr
                )
                return result.stdout

            self.assertNotIn(b"INSTALL", run(["--check"], b"", 1))
            run(["--check"], b"", 3, "x86")
            self.assertNotIn(b"BROWSER", run([], b"N", 2))
            self.assertIn(b"BROWSER", run([], b"Y", 1))
            (Path(tmp) / "mock-winget").touch()
            self.assertNotIn(b"INSTALL", run([], b"N", 2))
            fallback = run([], b"YY", 1)
            self.assertIn(b"INSTALL", fallback)
            self.assertIn(b"BROWSER", fallback)
            # Simulate a successful install, then require a second probe.
            success = stub.replace(
                ":probe\nfor ", ':probe\nif exist "installed" exit /b 0\nfor '
            ).replace("echo INSTALL\nexit /b 1", "echo INSTALL>installed\nexit /b 0")
            path.write_text(success, encoding="utf8", newline="\r\n")
            self.assertNotIn(b"BROWSER", run([], b"Y\n", 0))
            self.assertTrue((Path(tmp) / "installed").is_file())
            run(["--check"], b"", 0)

    def test_untrusted_files(self):
        mark = Path("_internal/assets/credits/lilier.svg")
        portrait = Path("_internal/assets/launch/portrait.jpg")
        community = {mark: mark, portrait: portrait}
        with self.assertRaisesRegex(ValueError, "artwork"):
            portable.validate_files({mark: mark}, "Community")
        for extra in (
            "_internal/assets/launch/company.png",
            "company.png",
            "local.OTF",
            "private.key",
            "model.onnx",
        ):
            with self.subTest(extra), self.assertRaises(ValueError):
                portable.validate_files({**community, Path(extra): mark}, "Community")
        with self.assertRaisesRegex(ValueError, "artwork"):
            portable.validate_files(community, "Official")
        with self.assertRaisesRegex(ValueError, "Review native"):
            portable.validate_files(
                {**community, Path("unknown.dll"): sources.ROOT / "LICENSE"},
                "Community",
            )

    def test_system_vc_does_not_need_local_redist_files(self):
        lock = json.loads((sources.LEGAL / "windows-x64.json").read_text("utf8"))
        included = {
            Path(n) for n, v in lock.items() if v["component"] != "Microsoft runtime"
        }
        for available in (
            set(map(Path, lock)),
            included,
            included | {Path("_internal/MSVCP140.dll")},
        ):
            files = dict.fromkeys(available)
            kept = portable.select_runtime(files, lock, True)
            self.assertEqual(set(files), included)
            self.assertEqual(set(map(Path, kept)), included)
        self.assertEqual(len(kept), 127)
        self.assertEqual(len(lock), 184)
        self.assertIn("_internal/onnxruntime/capi/DirectML.dll", kept)
        self.assertNotEqual(
            portable.archive_path("Community", True), portable.archive_path("Community")
        )

    def test_reference_sources(self):
        archives = json.loads((sources.LEGAL / "sources.json").read_text("utf-8"))
        names = {a["name"] for a in archives}
        self.assertEqual(len(names), len(archives))
        for a in archives:
            self.assertRegex(a["sha256"], r"^[0-9a-f]{64}$")
            self.assertTrue(a["url"].startswith("https://"))
        with (sources.LEGAL / "gyan-libraries.csv").open(encoding="utf-8") as file:
            for row in csv.DictReader(file):
                self.assertIn(row["reference source"], names)
        wanted = json.loads((sources.LEGAL / "pyav-vendor.json").read_text("utf-8"))
        hashes = {a["sha256"] for a in archives}
        unresolved = {a["name"] for a in wanted if a["sha256"] not in hashes}
        self.assertEqual(unresolved, set())

    def test_only_required_opencv_classifier(self):
        folder = Path("_internal/cv2/data")
        self.assertTrue(
            portable.keep_cascade(folder / "haarcascade_frontalface_default.xml")
        )
        self.assertTrue(portable.keep_cascade(folder / "__init__.py"))
        for name in (
            "haarcascade_license_plate_rus_16stages.xml",
            "haarcascade_russian_plate_number.xml",
            "new_classifier.xml",
        ):
            self.assertFalse(portable.keep_cascade(folder / name))

    def test_source_hash_mismatch(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(sources, "CACHE", Path(tmp)),
        ):
            path = Path(tmp) / "example.tar.gz"
            path.write_bytes(b"synthetic")
            entry = {"name": path.name, "sha256": portable.sha256(path)}
            self.assertEqual(sources.verify(entry), path)
            path.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                sources.verify(entry, fetch=True)
            with self.assertRaises(ValueError):
                sources.verify({"name": "../escape.tar.gz"})


if __name__ == "__main__":
    unittest.main()
