"""Test the final local portable ZIP in a neutral working directory on Windows."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from portable_build import EXCLUDE, ROOT, VC_HELPER, VERSION, archive_path, sha256

EDITION = "Community"
SYSTEM_VC = False


class PortableTest(unittest.TestCase):
    def test_archive(self):
        # Plugin discovery ignores .lab and dist. Keep the synthetic project
        # in a regular Windows temporary directory, outside the build tree.
        with tempfile.TemporaryDirectory(prefix="试用 解压 ") as tmp:
            work = Path(tmp)
            with zipfile.ZipFile(archive_path(EDITION, SYSTEM_VC)) as package:
                for entry in package.namelist():
                    self.assertTrue(entry.startswith("LilierCut/"))
                    self.assertNotIn("..", Path(entry).parts)
                    self.assertNotIn(Path(entry).name.lower(), EXCLUDE)
                self.assertEqual(len(set(package.namelist())), len(package.namelist()))
                package.extractall(work / "dist")
            folder = work / "dist" / "LilierCut"
            sums = folder / "SHA256SUMS.txt"
            expected = {}
            for row in sums.read_text(encoding="utf-8").splitlines():
                digest, name = row.split("  ", 1)
                expected[name] = digest
            actual = {
                p.relative_to(folder).as_posix(): sha256(p)
                for p in folder.rglob("*")
                if p.is_file() and p != sums
            }
            self.assertEqual(expected, actual)
            self.assertEqual(VC_HELPER.name in actual, SYSTEM_VC)
            if SYSTEM_VC:
                helper = folder / VC_HELPER
                self.assertEqual(
                    helper.read_text("utf8"),
                    (ROOT / "install_vc.cmd").read_text("utf8"),
                )
                self.assertIn(VC_HELPER.name, (folder / "README.txt").read_text("utf8"))
                check = subprocess.run(
                    [os.environ["COMSPEC"], "/d", "/c", VC_HELPER.name, "--check"],
                    cwd=folder,
                    check=False,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    timeout=30,
                )
                self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
                print("SystemVC offline dependency check OK", flush=True)
            detectors = list((folder / "_internal/cv2/data").glob("*.xml"))
            self.assertEqual(
                [p.name for p in detectors], ["haarcascade_frontalface_default.xml"]
            )
            # Exercise the XML from the unpacked edition, including Unicode paths.
            import cv2
            import numpy as np

            store = cv2.FileStorage(
                detectors[0].read_text(encoding="utf-8"),
                cv2.FILE_STORAGE_READ | cv2.FILE_STORAGE_MEMORY,
            )
            detector = cv2.CascadeClassifier()
            detector.read(store.getFirstTopLevelNode())
            store.release()
            self.assertFalse(detector.empty())
            self.assertEqual(
                len(detector.detectMultiScale(np.zeros((96, 96), np.uint8))), 0
            )
            print("Verified file hashes", len(actual), flush=True)
            for name in (
                "LICENSE",
                "BRAND.md",
                "THIRD_PARTY_NOTICES.md",
                "THIRD_PARTY_FEEDBACK.md",
                "licenses/bwlame-LICENSE.txt",
                "licenses/bwlame-copyright.txt",
                "licenses/opencv-face-notice.txt",
                "licenses/GCC-exception-3.1.txt",
                "DISTRIBUTION.md",
                "licenses/DirectML-LICENSE.txt",
                "licenses/DirectML-ThirdPartyNotices.txt",
                "licenses/sources.json",
                "licenses/upstream-notices.txt",
                "licenses/FFmpeg-buildconf.txt",
                "_internal/assets/credits/lilier.svg",
                "licenses/COPYING.LGPLv3",
                "licenses/FFmpeg-LICENSE",
                "licenses/FFmpeg-README.txt",
                "_internal/onnxruntime/ThirdPartyNotices.txt",
            ):
                self.assertIn(name, actual)
            self.assertFalse(
                any(
                    Path(n).suffix.lower()
                    in {".ttf", ".otf", ".ttc", ".woff", ".woff2"}
                    for n in actual
                )
            )
            self.assertEqual(
                actual["_internal/assets/launch/portrait.jpg"],
                sha256(ROOT / "assets/launch/portrait.jpg"),
            )
            self.assertEqual(
                "_internal/assets/launch/company.png" in actual, EDITION == "Official"
            )
            shipped = json.loads(
                (folder / "licenses/windows-x64.json").read_text("utf-8")
            )
            original = json.loads((ROOT / "legal/windows-x64.json").read_text("utf-8"))
            omitted = {
                n
                for n, v in original.items()
                if SYSTEM_VC and v["component"] == "Microsoft runtime"
            }
            self.assertEqual(shipped.keys(), original.keys() - omitted)
            if SYSTEM_VC:
                self.assertEqual(len(omitted), 57)
                self.assertFalse(omitted.intersection(actual))
                self.assertFalse(
                    any(
                        Path(n)
                        .name.lower()
                        .startswith(("msvcp", "vcruntime", "ucrtbase", "api-ms-win-"))
                        for n in actual
                    )
                )
                self.assertEqual(sum("wheel_sha256" in v for v in shipped.values()), 2)
            for name, record in shipped.items():
                self.assertEqual(actual[name], record["sha256"])
                self.assertEqual(
                    original[name]["sha256"],
                    record.get("wheel_sha256", record["sha256"]),
                )
            system = Path(os.environ["SystemRoot"])
            path = os.pathsep.join(map(str, (system / "System32", system)))
            for tool in ("ffmpeg.exe", "ffprobe.exe", "python.exe"):
                self.assertIsNone(shutil.which(tool, path=path))
            env = {
                key: os.environ[key]
                for key in (
                    "SystemRoot",
                    "WINDIR",
                    "COMSPEC",
                    "PATHEXT",
                    "SystemDrive",
                    "ProgramData",
                )
            }
            env.update(
                PATH=path,
                TEMP=tmp,
                TMP=tmp,
                USERPROFILE=tmp,
                APPDATA=tmp,
                LOCALAPPDATA=tmp,
            )
            exe = folder / "LilierCut.exe"
            log = work / "lilier-selftest.log"

            def run():
                info = subprocess.STARTUPINFO()
                info.dwFlags = subprocess.STARTF_USESHOWWINDOW
                info.wShowWindow = subprocess.SW_HIDE
                result = subprocess.run(
                    [exe, "--self-test"],
                    cwd=work,
                    env=env,
                    startupinfo=info,
                    timeout=120,
                    check=False,
                )
                output = log.read_text(encoding="utf-8")
                print(output, flush=True)
                return result.returncode, output

            code, output = run()
            self.assertEqual(code, 0)
            for tool in ("ffmpeg", "ffprobe"):
                self.assertIn(str(folder / (tool + ".exe")).lower(), output.lower())
            self.assertIn("720p export OK", output)
            self.assertIn("GUI smoke OK · " + VERSION, output)
            log.unlink()
            # A replacement with an identical ABI and a different digest must work.
            dll = folder / "_internal/PySide6/Qt6Core.dll"
            old = dll.rename(dll.with_suffix(".original"))
            shutil.copyfile(old, dll)
            with dll.open("ab") as f:
                f.write(b"\0local replacement test")
            self.assertNotEqual(sha256(dll), sha256(old))
            code, output = run()
            self.assertEqual(code, 0)
            self.assertIn("720p export OK", output)
            log.unlink()
            (folder / "ffprobe.exe").rename(folder / "ffprobe.disabled")
            code, output = run()
            self.assertEqual(code, 1)
            self.assertIn("Missing ffmpeg or ffprobe", output)


if __name__ == "__main__":
    if "--system-vc" in sys.argv:
        SYSTEM_VC = True
        sys.argv.remove("--system-vc")
    if len(sys.argv) > 1 and sys.argv[1] in ("Community", "Official"):
        EDITION = sys.argv.pop(1)
    unittest.main()
