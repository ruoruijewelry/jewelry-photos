"""These tests use a fake client and never contact OpenAI or open a window."""

import json
import shutil
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from pipeline import app, batch
from tests.test_batch import FakeClient, picture


class AppTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for name in ("settings.toml", "prompt.md"):
            shutil.copy(app.ROOT / name, self.root / name)
        self.photo = self.root / "ring.png"
        self.photo.write_bytes(picture())
        self.client = FakeClient()
        for target, name, value in (
            (app, "load_key", lambda: "sk-fake"),
            (app, "describe_key", lambda: ""),
            (app, "openai", SimpleNamespace(OpenAI=lambda **_: self.client)),
            (batch, "compare", lambda *_: ({"score": 0, "growth": 0, "spots": []},)),
        ):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.open()

    def open(self):
        self.app = app.App(self.root)
        self.app.do_save(output=str(self.root / "out"))
        self.address = app.serve(self.app)

    def ask(self, path, body=None, **headers):
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(
            self.address + path, data, {"Content-Type": "application/json", **headers}
        )
        try:
            with urllib.request.urlopen(request) as reply:
                return reply.status, json.loads(reply.read())
        except urllib.error.HTTPError as error:
            with error:
                return error.code, json.loads(error.read())

    def finish(self):
        self.ask("do/start", {})
        deadline = time.time() + 20
        while self.app.batch and time.time() < deadline:
            time.sleep(0.02)
        return [photo["status"] for photo in self.ask("state")[1]["photos"]]

    def test_add_start_review_and_reopen(self):
        self.app.add_paths([str(self.photo)])
        self.assertEqual(self.ask("state")[1]["to_send"], 1)
        self.assertEqual(self.finish(), ["To review"])
        source = self.app.library.edited("ring")
        decision = {"name": "ring", "source": source, "choice": "redo", "note": "chain"}
        self.assertEqual(self.ask("decide", decision)[0], 200)
        self.open()  # close and reopen
        self.assertEqual(self.ask("state")[1]["photos"][0]["status"], "Redo")
        self.assertEqual(self.finish(), ["To review"])
        decision |= {"source": self.app.library.edited("ring"), "choice": "approve"}
        self.ask("decide", decision)
        self.assertTrue((self.root / "out/ring.png").exists())
        self.assertEqual(self.finish(), ["Approved"])  # nothing left, so nothing is sent
        self.assertEqual(self.client.calls, 2)

    def test_other_websites_cannot_start_paid_work(self):
        self.app.add_paths([str(self.photo)])
        self.assertEqual(self.ask("do/start", {}, Origin="https://a.example")[0], 403)
        self.assertEqual(self.ask("state", Host="a.example")[0], 403)
        self.assertEqual(self.client.calls, 0)

    def test_problems_are_explained(self):
        self.app.add_paths([str(self.photo)])
        self.ask("do/save", {"limit": "abc"})
        status, answer = self.ask("do/start", {})
        self.assertEqual(status, 400)
        self.assertIn("spending limit", answer["error"])

    def test_overall_limit_counts_command_line_spending(self):
        self.app.add_paths([str(self.photo)])
        (self.root / "work/spending.jsonl").write_text('{"usd": 4.95}\n')
        self.assertIn("overall limit", self.ask("do/start", {})[1]["error"])
        self.assertEqual(self.client.calls, 0)


if __name__ == "__main__":
    unittest.main()
