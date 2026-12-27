"""These tests use a fake client and never contact OpenAI or open a window."""

import json
import tempfile
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from pipeline import app, batch
from tests.test_batch import FakeClient, picture


class AppTest(unittest.TestCase):
    load_key = staticmethod(app.load_key)  # the real one; setUp replaces it

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.photo = self.root / "ring.png"
        self.photo.write_bytes(picture())
        self.client = FakeClient()
        for target, name, value in (
            (app, "load_key", lambda: "sk-fake"),
            (app, "describe_key", lambda: ""),
            (app, "REPORTS", self.root / "reports"),
            (app, "openai", SimpleNamespace(OpenAI=lambda **_: self.client)),
            (batch, "compare", lambda *_: ({"score": 0, "growth": 0, "spots": []},)),
        ):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.open()

    def open(self):
        self.app = app.App(app.ROOT, self.root)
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

    def test_data_saved_under_the_old_name_is_copied_once(self):
        old, new = self.root / "old", self.root / "new"
        app.bring_old_data(old, new)  # a new user has nothing to copy
        self.assertFalse(new.exists())
        (old / "work").mkdir(parents=True)
        (old / "work/spending.jsonl").write_text("first")
        app.bring_old_data(old, new)
        self.assertEqual((new / "work/spending.jsonl").read_text(), "first")
        (new / "work/spending.jsonl").write_text("second")
        app.bring_old_data(old, new)
        self.assertEqual((new / "work/spending.jsonl").read_text(), "second")
        self.assertEqual((old / "work/spending.jsonl").read_text(), "first")

    def test_key_saved_under_the_old_name_is_found(self):
        def security(command, **_):
            found = app.OLD_KEYCHAIN_ITEM in command
            return SimpleNamespace(returncode=0 if found else 44, stdout="sk-old\n" if found else "")

        with mock.patch.object(app.subprocess, "run", security):
            self.assertTrue(app.key_in_keychain())
            self.assertEqual(self.load_key(), "sk-old")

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
        self.assertEqual(self.ask("do/save", {"cap": "lots"})[0], 400)
        self.assertEqual(self.ask("do/save", {"cap": "$20"})[1]["cap"], 20)
        self.open()  # the new limit is remembered
        self.app.add_paths([str(self.photo)])
        self.assertEqual(self.finish(), ["To review"])

    def report(self, **details):
        with mock.patch.object(app.subprocess, "run"):  # do not open Finder
            self.assertEqual(self.ask("do/report", details)[0], 200)
        (path,) = (self.root / "reports").iterdir()
        with zipfile.ZipFile(path) as file:
            return {name: file.read(name) for name in file.namelist()}

    def test_report_has_the_photo_and_errors_but_no_key(self):
        self.app.add_paths([str(self.photo)])
        self.finish()
        self.app.update("ring", batch.FAILED, "bad key sk-abc_DEF-123")
        files = self.report(note="Stone changed, sk-proj-456", photo="ring")
        for name in ("prepared/ring.png", "standardized/ring.png", "ring/v1.png", "ring/v1.json"):
            self.assertIn(name, files)
        details = json.loads(files["report.json"])
        self.assertIn("Stone changed", details["note"])
        self.assertIn("bad key", details["errors"][0]["error"])
        self.assertFalse([name for name, data in files.items() if b"sk-" in data and name.endswith("json")])

    def test_report_without_a_photo_or_with_an_unprepared_one(self):
        self.assertEqual(list(self.report(note="It looks odd")), ["report.json"])
        (next((self.root / "reports").iterdir())).unlink()
        self.app.add_paths([str(self.photo)])
        self.assertIn(b"PNG", self.report(note="", photo="ring")[f"{self.root.name}/ring.png"])


if __name__ == "__main__":
    unittest.main()
