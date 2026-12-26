"""These tests use a fake client and never contact OpenAI."""

import base64
import io
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import httpx2 as httpx
import openai
from PIL import Image, ImageDraw

from pipeline import batch, review
from pipeline.edit import spent


def picture(size=(400, 400)):
    image = Image.new("RGB", size, "white")
    ImageDraw.Draw(image).ellipse((120, 120, 280, 280), fill=(90, 90, 90))
    data = io.BytesIO()
    image.save(data, "PNG")
    return data.getvalue()


class FakeClient:
    """Each edit costs $0.12 unless an error is given."""

    def __init__(self, error=None):
        self.calls, self.error, self.lock = 0, error, threading.Lock()
        self.prompts = []
        self.images = SimpleNamespace(edit=self.edit)

    def edit(self, **options):
        with self.lock:
            self.calls += 1
            self.prompts.append(options["prompt"])
        if self.error:
            raise self.error
        usage = {"input_tokens_details": {"image_tokens": 0, "text_tokens": 0}, "output_tokens": 4000}
        return SimpleNamespace(
            usage=SimpleNamespace(model_dump=lambda: usage),
            model="m",
            data=[SimpleNamespace(b64_json=base64.b64encode(picture()).decode())],
        )


def refusal(status, code):
    response = httpx.Response(status, request=httpx.Request("POST", "https://example.com"))
    return openai.APIStatusError("no", response=response, body={"code": code})


class BatchTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.output = self.folder / "out"
        self.output.mkdir()
        self.reopen()
        self.last = {}
        # The change check is slow and has its own tests; one test below uses the real one.
        self.check = mock.patch.object(batch, "compare", return_value=({"score": 0, "growth": 0, "spots": []},))
        self.check.start()
        self.addCleanup(mock.patch.stopall)

    def reopen(self):
        self.library = batch.Library(self.folder, self.folder / "work")
        self.store = review.Store(self.folder, self.folder / "work", self.output)

    def photos(self, count):
        names = []
        for index in range(count):
            path = self.folder / f"camera{index}" / "ring.png"  # same name every time
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(picture())
            names.append(self.library.add(path))
        return names

    def run_batch(self, client, names, limit=5.0):
        def update(name, status, note):
            self.last[name] = (status, note)

        current = batch.Batch(client, self.library, "prompt", "m", "high", [[400, 400]], limit, update)
        return current.run(names)

    def decide(self, name, choice, note=""):
        self.store.decide(name, self.library.edited(name), choice, note)

    def test_approved_photos_reach_the_folder_without_replacing_files(self):
        (self.output / "ring.png").write_bytes(b"mine")
        names = self.photos(2)
        self.assertEqual(names, ["ring", "ring 2"])
        self.assertIsNone(self.run_batch(FakeClient(), names))
        self.assertEqual({status for status, _ in self.last.values()}, {batch.TO_REVIEW})
        self.assertEqual(len(list(self.output.iterdir())), 1)  # nothing before approval
        self.decide("ring", "approve")
        self.assertEqual((self.output / "ring.png").read_bytes(), b"mine")
        self.assertTrue((self.output / "ring (2).png").exists())
        self.decide("ring", "reject")
        self.assertEqual([p.name for p in self.output.iterdir()], ["ring.png"])

    def test_change_check_reaches_the_review_page(self):
        self.check.stop()
        self.run_batch(FakeClient(), self.photos(1))
        (photo,) = self.store.photos()
        self.assertEqual((photo["ready"], photo["problems"]), (True, []))
        self.assertIn("growth", photo)

    def test_redo_sends_the_note_and_needs_a_new_decision(self):
        client = FakeClient()
        (name,) = self.photos(1)
        self.run_batch(client, [name])
        self.decide(name, "redo", "extra chain")
        self.assertEqual(self.library.state(name), "Redo")
        self.run_batch(client, [name])
        self.assertIn("extra chain", client.prompts[1])
        self.assertTrue(self.library.edited(name).endswith("v2.png"))
        self.assertEqual(self.library.state(name), batch.TO_REVIEW)

    def test_picks_up_after_closing_without_paying_twice(self):
        client = FakeClient()
        (name,) = self.photos(1)
        self.run_batch(client, [name])
        (self.folder / "work/standardized/ring.json").unlink()  # closed before it was finished
        self.reopen()
        self.assertEqual(list(self.library.sources), [name])
        self.assertEqual(self.library.add(self.folder / "camera0/ring.png"), name)
        self.assertEqual(self.library.state(name), batch.WAITING)
        self.run_batch(client, [name])
        self.assertEqual((client.calls, self.library.state(name)), (1, batch.TO_REVIEW))

    def test_stops_before_the_limit_of_each_batch(self):
        client = FakeClient()
        names = self.photos(6)
        self.assertIn("limit", self.run_batch(client, names, limit=0.50))
        self.assertEqual(client.calls, 3)  # a fourth could pass $0.50 with the amount held
        self.run_batch(client, names, limit=0.50)  # earlier batches do not use up this one
        self.assertEqual(client.calls, 6)
        self.assertAlmostEqual(spent(self.folder / "work/spending.jsonl"), 0.72)

    def test_account_problem_stops_the_batch(self):
        client = FakeClient(refusal(429, "insufficient_quota"))
        self.assertIn("out of credit", self.run_batch(client, self.photos(8)))
        self.assertLessEqual(client.calls, batch.AT_ONCE)

    def test_one_refused_photo_does_not_stop_the_rest(self):
        client = FakeClient(refusal(400, "moderation_blocked"))
        self.assertIsNone(self.run_batch(client, self.photos(4)))
        self.assertEqual(client.calls, 4)

    def test_unreadable_photo_costs_nothing(self):
        path = self.folder / "broken.jpg"
        path.write_bytes(b"not a photo")
        client = FakeClient()
        name = self.library.add(path)
        self.run_batch(client, [name])
        self.assertEqual((client.calls, self.last[name][0]), (0, batch.FAILED))

    def test_total_includes_the_app_and_the_command_line(self):
        (self.folder / "app").mkdir()
        (self.folder / "spending.jsonl").write_text('{"usd": 1.0}\n')
        (self.folder / "app/spending.jsonl").write_text('{"usd": 0.5}\n')
        self.assertEqual(batch.total_spent(self.folder), 1.5)


if __name__ == "__main__":
    unittest.main()
