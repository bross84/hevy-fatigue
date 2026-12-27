"""The inbox import (#192). Every picture here is drawn by the test; no real picture belongs in test fixtures."""
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

try:
    from PIL import Image, ImageDraw
    from tools import import_pictures
except ImportError:   # Pillow is a tool-only dependency; the app and its image do not install it
    import_pictures = None


@unittest.skipIf(import_pictures is None, "Pillow is not installed")
class ImportPictures(unittest.TestCase):

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.bundle = self.tmp / "bundle"
        self.bundle.mkdir()
        self.exercises = [{"id": "tpl", "title": "Squat (Barbell)"}]

    def draw(self, name, box):
        picture = Image.new("RGB", (400, 300), (219, 219, 219))
        ImageDraw.Draw(picture).rectangle(box, fill=(20, 20, 20))
        picture.save(self.tmp / name)
        return str(self.tmp / name)

    def open(self, which):
        return Image.open(io.BytesIO((self.bundle / "squat-barbell" / f"{which}.jpg").read_bytes()))

    def test_import_resizes_crops_lists_and_moves_the_originals(self):
        plan = [{"exercise": "squat (barbell)", "start": self.draw("top.png", (150, 40, 200, 260)),
                 "finish": self.draw("bottom.png", (150, 140, 200, 260))}]
        self.assertEqual(["Squat (Barbell)"], import_pictures.run(plan, self.exercises, self.bundle))
        self.assertEqual((720, 720), self.open("start").size)
        self.assertEqual((720, 720), self.open("finish").size)
        card = self.open("card").convert("RGB")
        self.assertEqual((320, 320), card.size)
        self.assertLess(card.getpixel((160, 160))[0], 60, "the card is cropped around the figure")
        entry, = json.loads((self.bundle / "index.json").read_text())
        self.assertEqual(("tpl", "Squat (Barbell)", True), (entry["id"], entry["title"], entry["loop"]))
        self.assertTrue((self.tmp / "done" / "top.png").exists())
        self.assertFalse((self.tmp / "bottom.png").exists())

    def test_an_unknown_name_imports_nothing(self):
        plan = [{"exercise": "Squat (Barbell)", "finish": self.draw("a.png", (10, 10, 50, 50))},
                {"exercise": "Nope", "finish": self.draw("b.png", (10, 10, 50, 50))}]
        with self.assertRaises(ValueError):
            import_pictures.run(plan, self.exercises, self.bundle)
        self.assertFalse((self.bundle / "index.json").exists())
        self.assertTrue((self.tmp / "a.png").exists())


if __name__ == "__main__":
    unittest.main()
