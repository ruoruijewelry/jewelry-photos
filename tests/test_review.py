import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

from pipeline import compare, review


class Review(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.work, self.final = self.root / "work", self.root / "final"
        for folder in ("edited/ring", "prepared", "standardized", "compared"):
            (self.work / folder).mkdir(parents=True)
        image = Image.new("RGB", (3008, 2000), "white")
        image.save(self.work / "edited/ring/v1.png")
        image.save(self.work / "prepared/ring.png")
        image.crop((0, 0, 3000, 2000)).save(self.work / "standardized/ring.png")
        self.source = "work/edited/ring/v1.png"
        self.write("standardized", {"source": self.source, "scale": 1.0, "moved": [-8, 0]})
        spot = {"kind": "moved", "score": 2, "box": [0, 0, 1500, 100]}
        self.write("compared", {"source": self.source, "score": 2, "growth": 0.0, "spots": [spot]})
        self.store = review.Store(self.root, self.work, self.final)

    def write(self, folder, details):
        (self.work / folder / "ring.json").write_text(json.dumps(details))

    def choice(self):
        return self.store.photos()[0]["choice"]

    def test_spots_line_up_with_the_finished_photo(self):
        left, _, right, _ = self.store.photos()[0]["spots"][0]["box"]
        self.assertAlmostEqual(left, -8)
        self.assertAlmostEqual(right, 3000)

    def test_original_is_laid_over_the_edit(self):
        """The page must undo exactly what compare.move does."""
        placement, center = (0.06, 0.02, 7.0, -4.0), np.array([400.0, 300.0])
        original = np.zeros((900, 700))
        original[500:505, 200:205] = 1  # middle at y 502, x 202
        moved = compare.move(original, placement, center)
        y, x = ndimage.center_of_mass(moved)
        a, b, c, d, e, f = review.lay_over(placement, center, 2.0)
        self.assertAlmostEqual(a * 404 + c * 1004 + e, 2 * x, delta=0.5)
        self.assertAlmostEqual(b * 404 + d * 1004 + f, 2 * y, delta=0.5)

    def test_only_approved_photos_are_in_final(self):
        self.store.decide("ring", self.source, "approve")
        finished = (self.work / "standardized/ring.png").read_bytes()
        self.assertEqual((self.final / "ring.png").read_bytes(), finished)
        self.store.decide("ring", self.source, "redo", "chain")
        self.assertFalse((self.final / "ring.png").exists())
        self.assertEqual(self.store.photos()[0]["note"], "chain")

    def test_new_version_needs_a_new_decision(self):
        self.store.decide("ring", self.source, "approve")
        Image.new("RGB", (3008, 2000)).save(self.work / "edited/ring/v2.png")
        self.assertFalse(self.store.photos()[0]["ready"])
        self.assertEqual(self.choice(), "undecided")
        with self.assertRaises(ValueError):
            self.store.decide("ring", self.source, "approve")

    def test_server_only_answers_its_own_page(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), review.make_handler(self.store))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        address = f"http://127.0.0.1:{server.server_port}"
        body = json.dumps({"name": "ring", "source": self.source, "choice": "approve"}).encode()

        def status(path, data=None, **headers):
            headers = {name.replace("_", "-"): value for name, value in headers.items()}
            request = urllib.request.Request(address + path, data, headers)
            try:
                with urllib.request.urlopen(request) as reply:
                    return reply.status
            except urllib.error.HTTPError as error:
                error.close()
                return error.code

        self.assertEqual(status("/decide", body, Content_Type="application/json", Origin="https://a.example"), 403)
        self.assertEqual(status("/photos", Host="a.example"), 403)
        self.assertEqual(status("/image?kind=after&name=../../secret"), 404)
        self.assertEqual(self.choice(), "undecided")
        self.assertEqual(status("/decide", body, Content_Type="application/json"), 200)
        self.assertEqual(self.choice(), "approve")
