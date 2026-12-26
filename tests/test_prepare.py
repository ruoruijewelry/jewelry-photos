import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from pipeline import prepare

SIZES = [(2000, 2000), (3000, 2000), (2000, 3000)]


class ChooseCrop(unittest.TestCase):
    def check(self, photo, box, expected_size):
        crop, size = prepare.choose_crop(photo, box, SIZES)
        self.assertEqual(size, expected_size)
        self.assertTrue(0 <= crop[0] <= box[0] and 0 <= crop[1] <= box[1])
        self.assertTrue(box[2] <= crop[2] <= photo[0] and box[3] <= crop[3] <= photo[1])
        self.assertAlmostEqual((crop[2] - crop[0]) / (crop[3] - crop[1]), size[0] / size[1], 2)
        return crop

    def test_small_jewelry_is_not_enlarged(self):
        crop = self.check((6240, 4160), (3000, 2000, 3300, 2300), (2000, 2000))
        self.assertEqual(crop[2] - crop[0], 2000)

    def test_wide_jewelry_uses_landscape(self):
        self.check((6240, 4160), (300, 1000, 5900, 2500), (3000, 2000))

    def test_tall_jewelry_uses_portrait(self):
        self.check((4160, 6240), (1000, 0, 2500, 5900), (2000, 3000))

    def test_jewelry_at_corner_stays_inside_photo(self):
        self.check((6240, 4160), (5900, 3900, 6240, 4160), (2000, 2000))


class Files(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)

    def save(self, name, exif):
        Image.new("RGB", (60, 40), (90, 180, 90)).save(self.folder / name, exif=exif, quality=95)
        return self.folder / name

    def test_adobe_rgb_marked_only_in_exif_is_converted(self):
        exif = Image.Exif()
        exif.get_ifd(prepare.EXIF_IFD)[prepare.INTEROP_IFD] = {1: "R03"}
        image, color = prepare.load_upright_srgb(self.save("a.jpg", exif))
        self.assertIn("Adobe RGB", color)
        self.assertLess(image.getpixel((30, 20))[0], 60)  # greens get more saturated

    def test_rotation_is_applied(self):
        exif = Image.Exif()
        exif[0x0112] = 8
        image, _ = prepare.load_upright_srgb(self.save("b.jpg", exif))
        self.assertEqual(image.size, (40, 60))

    def test_largest_format_wins(self):
        (self.folder / "c.webp").write_bytes(b"1")
        (self.folder / "c.JPG").write_bytes(b"123")
        self.assertEqual([p.name for p in prepare.find_photos(self.folder)], ["c.JPG"])


class FindJewelry(unittest.TestCase):
    def test_ignores_card_edge(self):
        image = Image.new("RGB", (1000, 1000), (170, 170, 170))
        draw = ImageDraw.Draw(image)
        draw.rectangle([0, 900, 1000, 1000], fill=(110, 110, 120))
        draw.ellipse([400, 300, 500, 420], fill=(200, 120, 20), outline="white", width=8)
        left, top, right, bottom = prepare.find_jewelry(image)
        self.assertTrue(370 < left <= 400 and 270 < top <= 300)
        self.assertTrue(500 <= right < 530 and 420 <= bottom < 450)


if __name__ == "__main__":
    unittest.main()
