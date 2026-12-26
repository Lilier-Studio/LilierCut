from core import *
import tempfile, unittest, math
from PySide6.QtGui import QImage


class Pipeline(unittest.TestCase):
    def test_pipeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            def make(name, color, tone):
                p = root / (name + ".mp4")
                sp.run(
                    [
                        "ffmpeg",
                        "-v",
                        "error",
                        "-f",
                        "lavfi",
                        "-i",
                        f"color={color}:s=320x180:r=30:d=2",
                        "-f",
                        "lavfi",
                        "-i",
                        f"sine=frequency={tone}:duration=2",
                        "-c:v",
                        "libx264",
                        "-c:a",
                        "aac",
                        str(p),
                    ],
                    check=True,
                )
                return str(p)

            a = make("红い A", "red", 440)
            b = make("蓝 B", "blue", 880)
            original = Path(a).read_bytes()
            d = edit([], "add", path=a, length=30)
            d = edit(d, "add", path=b, start=30, length=30)
            d = edit(d, "split", frame=12)
            self.assertEqual(d[1]["src"], 12)
            with self.assertRaises(ValueError):
                edit(d, "set", start=5)

            def pixel(doc, f):
                img = QImage.fromData(sp.check_output(command(doc, "-", 360, f, 1)))
                self.assertEqual(img.width(), 640)
                return img.pixelColor(320, 180).getRgb()[:3]

            self.assertGreater(pixel(d, 29)[0], 220)
            self.assertGreater(pixel(d, 30)[2], 220)
            for fx in FX:
                altered = edit(d, "set", fx=[fx], angle=30, scale=70, x=10)
                self.assertEqual(len(pixel(altered, 0)), 3)
            self.assertGreater(pixel(edit(d, "set", fx=["反色"]), 0)[1], 210)
            d = edit(d, "add", path=b, track=1, opacity=50, length=15)
            r, g, blue = pixel(d, 0)
            self.assertTrue(105 < r < 150 and 105 < blue < 150)
            save(root / "p.lilier", d)
            self.assertEqual(json.loads((root / "p.lilier").read_text()), d)
            out = root / "out.mp4"
            args = command(d, out)
            idx = args.index("-filter_complex") + 1
            args[idx] += (
                ";[b4]drawtext=fontfile='C\\:/Windows/Fonts/arial.ttf':text=Lilier:fontsize=48:fontcolor=white:x=10:y=10[title]"
            )
            args[args.index("[b4]")] = "[title]"
            sp.run(args, check=True)
            self.assertEqual(probe(out)["total"], 60)
            pcm = sp.check_output(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-i",
                    str(out),
                    "-t",
                    "0.4",
                    "-ac",
                    "1",
                    "-ar",
                    "8000",
                    "-f",
                    "s16le",
                    "-",
                ]
            )
            import array, cmath

            vals = array.array("h", pcm)
            for hz in (440, 880):
                self.assertGreater(
                    abs(
                        sum(
                            x * cmath.exp(-2j * math.pi * hz * i / 8000)
                            for i, x in enumerate(vals)
                        )
                    )
                    / len(vals),
                    500,
                )
            self.assertEqual(Path(a).read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
