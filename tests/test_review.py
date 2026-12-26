import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from PIL import Image

from pipeline import review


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
