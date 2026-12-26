import unittest

import numpy as np
from PIL import Image

from pipeline import standardize


def photo(width, height, *boxes):
    """A noisy 253-255 background with gray rectangles as jewelry."""
    noise = np.random.default_rng(1).integers(253, 256, (height, width, 1))
    pixels = np.repeat(noise, 3, axis=2).astype(np.uint8)
    for left, top, right, bottom in boxes:
        pixels[top:bottom, left:right] = 120
    return pixels


class Whiten(unittest.TestCase):
    def test_background_is_pure_white_and_jewelry_unchanged(self):
        result = standardize.whiten(photo(400, 400, (100, 100, 200, 200)))
        self.assertTrue((result[:80] == 255).all())
        self.assertTrue((result[100:200, 100:200] == 120).all())

    def test_shadow_stays_and_fades_evenly(self):
        ramp = np.linspace(200, 254, 400).astype(np.uint8)
        pixels = np.repeat(np.tile(ramp, (50, 1))[..., None], 3, axis=2)
        row = standardize.whiten(pixels)[25, :, 0].astype(int)
        self.assertTrue((np.diff(row) >= 0).all())
        self.assertLessEqual(np.diff(row).max(), 2)
        self.assertLessEqual((row - ramp).max(), standardize.LIFT)


class Placement(unittest.TestCase):
    def finish(self, pixels, size):
        result, details, _ = standardize.standardize(Image.fromarray(pixels), size)
        self.assertEqual(result.size, size)
        return standardize.find_box(np.asarray(result)), details

    def test_centers_without_resizing(self):
        box, details = self.finish(photo(400, 400, (50, 60, 150, 160)), (400, 400))
        self.assertEqual(box, (150, 150, 250, 250))
        self.assertEqual(details["scale"], 1)

    def test_large_piece_shrinks_to_margin(self):
        box, details = self.finish(photo(400, 400, (15, 100, 385, 200)), (400, 400))
        self.assertLess(details["scale"], 1)
        self.assertAlmostEqual(box[0], 40, delta=2)
        self.assertAlmostEqual(box[2], 360, delta=2)

    def test_chain_still_reaches_top_edge(self):
        pixels = photo(400, 608, (100, 0, 104, 300), (80, 300, 130, 400))
        box, _ = self.finish(pixels, (400, 600))
        self.assertEqual((box[1], box[3]), (0, 400))
        self.assertEqual(box[0] + box[2], 400)

    def test_chain_still_reaches_right_edge_after_trimming(self):
        box, _ = self.finish(photo(608, 400, (200, 180, 608, 200)), (600, 400))
        self.assertEqual((box[0], box[2]), (192, 600))

    def test_speck_does_not_affect_centering(self):
        pixels = photo(400, 400, (50, 50, 150, 150), (380, 380, 383, 383))
        self.assertEqual(standardize.find_box(pixels), (50, 50, 150, 150))
