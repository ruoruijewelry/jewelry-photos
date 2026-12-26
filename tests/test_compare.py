import unittest

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

from pipeline import compare


def piece(background, stone=(20, 60, 190), gap=False):
    """A textured ring shape with a colored stone and a straight chain above it."""
    image = Image.new("RGB", (900, 900), (background,) * 3)
    draw = ImageDraw.Draw(image)
    draw.ellipse((250, 350, 650, 750), outline=(110, 110, 110), width=50)
    rng = np.random.default_rng(3)
    for angle, radius in zip(rng.uniform(0, 6.28, 150), rng.uniform(160, 192, 150)):
        x, y = 450 + radius * np.cos(angle), 550 + radius * np.sin(angle)
        draw.ellipse((x - 6, y - 6, x + 6, y + 6), fill=(int(rng.integers(30, 220)),) * 3)
    draw.ellipse((400, 500, 500, 600), fill=stone)
    for y in range(60, 350, 24):
        if not (gap and 150 < y < 230):
            draw.ellipse((440, y, 460, y + 28), outline=(90, 90, 90), width=5)
    return image


class Compare(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = piece(190)

    def kinds(self, after):
        details, *_ = compare.compare(self.before, after)
        return details, {spot["kind"] for spot in details["spots"]}

    def test_only_background_changed(self):
        details, kinds = self.kinds(piece(254))
        self.assertEqual(kinds, set())
        self.assertAlmostEqual(details["growth"], 0, delta=0.005)

    def test_enlarged_piece_is_measured_without_false_spots(self):
        after = piece(254).resize((945, 945), Image.Resampling.BICUBIC).crop((22, 22, 922, 922))
        details, kinds = self.kinds(after)
        self.assertAlmostEqual(details["growth"], 0.05, delta=0.01)
        self.assertEqual(kinds, set())

    def test_stone_color(self):
        self.assertIn("color", self.kinds(piece(254, stone=(20, 150, 60)))[1])

    def test_missing_chain(self):
        self.assertIn("missing", self.kinds(piece(254, gap=True))[1])

    def test_smoothed_texture(self):
        pixels = np.array(piece(254)).astype(float)
        pixels[550:, 450:] = ndimage.gaussian_filter(pixels[550:, 450:], (12, 12, 0))
        kinds = self.kinds(Image.fromarray(pixels.astype(np.uint8)))[1]
        self.assertTrue(kinds & {"different", "moved"})


if __name__ == "__main__":
    unittest.main()
