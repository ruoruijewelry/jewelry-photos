"""These tests use a fake client and never contact OpenAI."""

import base64
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import httpx2 as httpx
import openai

from pipeline import edit

USAGE = {
    "input_tokens_details": {"image_tokens": 1_000, "text_tokens": 400},
    "output_tokens": 2_000,
}
SETTINGS = {"model": {"name": "m", "quality": "high"}, "budget": {"max_total_usd": 5.0}}


class FakeClient:
    def __init__(self, error=None):
        self.calls, self.error = [], error
        self.images = SimpleNamespace(edit=self.edit)

    def edit(self, **options):
        self.calls.append(options)
        if self.error:
            raise self.error
        return SimpleNamespace(
            usage=SimpleNamespace(model_dump=lambda: USAGE),
            model="m",
            data=[SimpleNamespace(b64_json=base64.b64encode(b"picture").decode())],
        )


class Edit(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)
        (self.work / "prepared").mkdir()
        (self.work / "prepared" / "ring.png").write_bytes(b"x")
        (self.work / "prepared" / "ring.json").write_text('{"output_size": [3000, 2000]}')
        self.ledger = self.work / "spending.jsonl"

    def run_edit(self, client):
        return edit.edit_photo(client, "ring", "prompt", SETTINGS, self.work)

    def test_saves_versions_and_records_cost(self):
        client = FakeClient()
        self.run_edit(client)
        details = self.run_edit(client)
        self.assertEqual(client.calls[0]["size"], "3008x2000")
        self.assertTrue(details["result"].endswith("v2.png"))
        self.assertEqual((self.work / "edited/ring/v1.png").read_bytes(), b"picture")
        self.assertAlmostEqual(details["usd"], 0.008 + 0.002 + 0.06)
        self.assertAlmostEqual(edit.spent(self.ledger), 0.14)

    def test_budget_blocks_before_sending(self):
        self.ledger.write_text(json.dumps({"usd": 4.5}) + "\n")
        client = FakeClient()
        with self.assertRaises(RuntimeError):
            self.run_edit(client)
        self.assertEqual(client.calls, [])

    def test_timeout_counts_toward_budget(self):
        error = openai.APITimeoutError(request=httpx.Request("POST", "https://example.com"))
        with self.assertRaises(openai.APITimeoutError):
            self.run_edit(FakeClient(error))
        self.assertEqual(edit.spent(self.ledger), edit.RESERVE_USD)

    def test_key_formats(self):
        path = self.work / "key"
        for text in ("sk-test", "OPENAI_API_KEY=sk-test\n", 'export KEY="sk-test"'):
            path.write_text(text)
            self.assertEqual(edit.read_key(path), "sk-test")


if __name__ == "__main__":
    unittest.main()
