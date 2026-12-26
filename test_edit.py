import json, tempfile, subprocess as sp, unittest
from pathlib import Path
from PySide6.QtGui import QImage, QColor
from core import probe, edit, save, position, command
from preview import FrameCache, extract, extract_range, decode, PCM


class FrameMemory(unittest.TestCase):
    def test_byte_limit_recency_and_ruler(self):
        img = QImage(9, 4, QImage.Format_RGB888)
        img.fill(QColor("red"))
        size = img.sizeInBytes()
        ram = FrameCache(3 * size)
        for offset in [0, 1, 3]:
            ram.put(("a", offset), img)
        self.assertEqual(list(ram.ranges("a")), [(0, 2), (3, 4)])
        self.assertEqual(ram["a", 0], img)
        ram.put(("b", 1), img)
        self.assertNotIn(("a", 1), ram)
        self.assertIn(("a", 0), ram)
        ram.put(("a", 0), img)
        self.assertEqual(ram.used, 3 * size)
        ram.put(("c", 0), QImage(100, 100, QImage.Format_RGB888))
        self.assertNotIn(("c", 0), ram)
        self.assertEqual(ram.used, 3 * size)
        ram.clear()
        self.assertEqual((ram.used, len(ram), ram.offsets), (0, 0, {}))


class Editing(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.file = self.root / "动画素材 #1.png"
        image = QImage(320, 180, QImage.Format_RGBA8888)
        image.fill(QColor(255, 0, 0, 180))
        self.assertTrue(image.save(str(self.file)))
        self.doc = edit([], "add", path=str(self.file), scale=20, length=90)

    def test_audio(self):
        p = self.root / "和音.wav"
        sp.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=f=330:d=1", str(p)],
            check=True,
        )
        d = edit(self.doc, "add", path=str(p), start=30, track=2, gain=75)
        self.assertEqual(d[1]["kind"], "audio")
        out = self.root / "sound.mkv"
        sp.run(command(d, out, 360, 15, 60, preview=True), check=True)
        frames = list(decode(out, 0, 60))
        self.assertEqual(len(frames), 60)
        self.assertTrue(all(len(a) == PCM for _, a in frames))
        self.assertFalse(any(frames[8][1]))
        self.assertTrue(any(frames[25][1]))
        self.assertFalse(any(frames[52][1]))
        muted = edit(d, "set", i=1, gain=0)
        sp.run(
            command(muted, self.root / "mute.mkv", 360, 30, 2, preview=True), check=True
        )
        self.assertFalse(any(next(decode(self.root / "mute.mkv", 0, 2))[1]))

    def test_motion(self):
        d = edit(self.doc, "key", frame=0, x=-600, y=0)
        d = edit(d, "key", frame=60, x=600, y=0)
        d = edit(d, "split", frame=45)
        self.assertEqual(position(d[1], 50), (400, 0))
        p = self.root / "motion.mkv"
        sp.run(command(d, p, 360, 15, 60, preview=True), check=True)
        sequential = [img for img, _ in decode(p, 0, 60)]
        for lo, hi in [(0, 4), (13, 17), (29, 33), (55, 59)]:
            window = extract_range(p, lo, hi)
            self.assertEqual(list(window), list(range(lo, hi + 1)))
            for offset, img in window.items():
                self.assertEqual(img, sequential[offset])
        for f in (15, 30, 44, 45, 46, 50, 60, 74):
            image = extract(p, f - 15)
            still = QImage.fromData(sp.check_output(command(d, "-", 360, f, 1)))
            left = round(320 + position(d[int(f >= 45)], f)[0] / 3) - 64
            for pic in (image, still):
                self.assertGreater(pic.pixelColor(left + 5, 180).red(), 135, f)
                self.assertLess(pic.pixelColor(left - 5, 180).red(), 35, f)
        self.assertFalse(edit(d, "clear_motion", i=0)[0].get("motion"))
        with self.assertRaises(ValueError):
            edit(d, "key", frame=100, x=3)
        with self.assertRaises(ValueError):
            edit(d, "key", frame=20, x="expr")

    def test_ripple(self):
        d = edit(self.doc, "split", frame=30)
        d = edit(d, "duplicate", i=0)
        d = edit(d, "trim", i=1, left=38, right=85)
        self.assertEqual(d[1]["src"], 38)
        d = edit(d, "ripple", i=1)
        self.assertEqual(d[1]["start"], 43)
        self.assertEqual(d[1]["src"], 0)
        save(self.root / "backup.lilier", d)
        self.assertEqual(json.loads((self.root / "backup.lilier").read_text()), d)
        with self.assertRaises(ValueError):
            edit(d, "trim", i=0, right=60)


if __name__ == "__main__":
    unittest.main()
