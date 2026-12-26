"""The desktop app: add photos, press Start, then review them, all in one window.

    .venv/bin/python -m pipeline.app        (or double-click "Jewelry Photos.command")

Nothing is sent until the user confirms the expected cost. Only approved photos are saved
to the user's folder. The window shows app.html, served to this Mac only; its Review tab
is the page from review.py.
"""

import json
import re
import subprocess
import threading
import tomllib
import webbrowser
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import openai
import webview

from pipeline import batch, review
from pipeline.edit import read_key
from pipeline.prepare import PHOTO_TYPES

ROOT = Path(__file__).resolve().parent.parent
PAGE = Path(__file__).with_name("app.html")
KEY_FILE = ROOT / ".api_openai"  # used by the command-line tools
KEYCHAIN_ITEM = "Jewelry Photos OpenAI key"
BILLING_PAGE = "https://platform.openai.com/settings/organization/billing/overview"
# All of these cost the same per token (OpenAI pricing page, Dec 2026).
MODELS = [
    "gpt-image-2.6-sunburst",
    "gpt-image-2.6-flare",
    "gpt-image-2.5-sunburst",
    "gpt-image-2.5-flare",
]


def save_key(key):
    """Keep the key in the macOS keychain. It is passed on stdin so other programs can't see it."""
    if not re.fullmatch(r"sk-[\w-]+", key):
        raise ValueError("That does not look like an OpenAI key. It should start with sk-")
    command = f'add-generic-password -U -a openai -s "{KEYCHAIN_ITEM}" -w {key}\n'
    subprocess.run(["security", "-i"], input=command, text=True, capture_output=True)
    if load_key() != key:
        raise ValueError("The key could not be saved to the keychain.")


def key_in_keychain():
    command = ["security", "find-generic-password", "-a", "openai", "-s", KEYCHAIN_ITEM]
    return subprocess.run(command, capture_output=True).returncode == 0


def load_key():
    """The key entered in the app, otherwise the command-line tools' key, otherwise None."""
    command = ["security", "find-generic-password", "-a", "openai", "-s", KEYCHAIN_ITEM, "-w"]
    found = subprocess.run(command, capture_output=True, text=True)
    if found.returncode == 0:
        return found.stdout.strip()
    return read_key(KEY_FILE) if KEY_FILE.exists() else None


def describe_key():
    if key_in_keychain():
        return "A key is saved in this Mac's keychain."
    if KEY_FILE.exists():
        return "Using the project's key. Enter another one to replace it in this app."
    return "No key yet."


class App:
    """What the window shows and can do. Methods named do_... are called by app.html."""

    def __init__(self, root):
        self.settings = tomllib.loads((root / "settings.toml").read_text())
        self.work = root / self.settings["folders"]["work"]
        self.default_prompt = (root / "prompt.md").read_text().strip()
        self.choices_file = self.work / "app" / "choices.json"
        saved = review.read_json(self.choices_file) or {}
        self.choices = {
            "output": str(Path.home() / "Pictures/Edited jewelry"),
            "limit": "2.00",
            "model": self.settings["model"]["name"],
        } | saved
        self.library = batch.Library(root, self.work / "app")
        self.store = review.Store(root, self.work / "app", Path(self.choices["output"]))
        self.lock = threading.RLock()
        self.batch = None
        self.window = None
        self.message = ""
        self.key = describe_key()
        # Photo name -> [status while it is being worked on or failed, note]
        self.rows = {}
        for name in self.library.sources:  # pick up where the user left off
            if self.library.state(name) not in ("Approved", "Rejected"):
                self.rows[name] = [None, ""]

    # --- What the page shows ---

    def status(self, name):
        return self.rows[name][0] or self.library.state(name)

    def unfinished(self):
        return [name for name in self.rows if self.status(name) in batch.UNFINISHED]

    def state(self):
        with self.lock:
            unfinished = self.unfinished()
            to_send = sum(map(self.library.needs_edit, unfinished))
            cap = self.settings["budget"]["max_total_usd"]
            total = batch.total_spent(self.work)
            default = self.settings["model"]["name"]
            return {
                "photos": [
                    {"name": name, "status": self.status(name), "note": row[1]}
                    for name, row in self.rows.items()
                ],
                "running": self.batch is not None,
                "stopping": bool(self.batch and self.batch.stop_reason),
                "message": self.message,
                "unfinished": len(unfinished),
                "to_send": to_send,
                "expected": to_send * batch.EXPECTED_USD,
                "spent": total,
                "cap": cap,
                "output": self.choices["output"],
                "limit": self.choices["limit"],
                "model": self.choices["model"],
                "models": [default] + [m for m in MODELS if m != default],
                "prompt": self.choices.get("prompt", self.default_prompt),
                "default_prompt": self.default_prompt,
                "key": self.key,
            }

    # --- What the page can do ---

    def do_add(self):
        kinds = ";".join(f"*{kind}" for kind in sorted(PHOTO_TYPES))
        chosen = self.window.create_file_dialog(
            webview.FileDialog.OPEN, allow_multiple=True, file_types=(f"Photos ({kinds})",)
        )
        self.add_paths(chosen or ())

    def add_paths(self, paths):
        with self.lock:
            for path in paths:
                self.rows.setdefault(self.library.add(Path(path)), [None, ""])
            self.message = ""

    def do_remove(self, name):
        with self.lock:
            if self.batch is None:
                self.rows.pop(name, None)

    def do_choose_output(self):
        chosen = self.window.create_file_dialog(webview.FileDialog.FOLDER)
        if chosen:
            self.do_save(output=chosen[0])

    def do_open_output(self):
        if not Path(self.choices["output"]).is_dir():
            raise ValueError("The folder is created when you approve the first photo.")
        subprocess.run(["open", self.choices["output"]])

    def do_open_billing(self):
        webbrowser.open(BILLING_PAGE)

    def do_save_key(self, key):
        save_key(key.strip())
        self.key = describe_key()

    def do_save(self, **changes):
        """Remember the output folder, spending limit, model or prompt."""
        with self.lock:
            self.choices |= {k: v for k, v in changes.items() if k in ("output", "limit", "model", "prompt")}
            if self.choices.get("prompt", "").strip() in ("", self.default_prompt):
                self.choices.pop("prompt", None)  # follow prompt.md
            self.store.final = Path(self.choices["output"])
            self.choices_file.parent.mkdir(parents=True, exist_ok=True)
            self.choices_file.write_text(json.dumps(self.choices, indent=2))

    def allowed(self):
        """The most this batch may spend."""
        try:
            limit = float(self.choices["limit"].strip().lstrip("$"))
        except ValueError:
            limit = 0
        if not batch.HOLD_USD <= limit < 1000:
            raise ValueError(f"Enter a spending limit of at least ${batch.HOLD_USD:.2f}.")
        left = self.settings["budget"]["max_total_usd"] - batch.total_spent(self.work)
        if left < batch.HOLD_USD:
            raise ValueError("The overall limit is used up. Raise max_total_usd in settings.toml.")
        return min(limit, left)

    def do_start(self):
        """Start the photos that are waiting. The page asks the user to confirm first."""
        with self.lock:
            names = self.unfinished()
            if self.batch or not names:
                return
            allowed, key = self.allowed(), load_key()
            if not key:
                raise ValueError("Enter your OpenAI API key in Settings first.")
            # No automatic retries: a retry after a slow reply could be billed twice.
            client = openai.OpenAI(api_key=key, max_retries=0, timeout=540)
            self.batch = batch.Batch(
                client,
                self.library,
                self.choices.get("prompt", self.default_prompt),
                self.choices["model"],
                self.settings["model"]["quality"],
                self.settings["output"]["sizes"],
                allowed,
                self.update,
            )
            self.message = ""
            for name in names:
                self.rows[name] = [None, ""]
            threading.Thread(target=self.run, args=(names,), daemon=True).start()

    def update(self, name, status, note):
        busy = status in (batch.PREPARING, batch.EDITING, batch.CHECKING, batch.FAILED)
        with self.lock:
            self.rows[name] = [status if busy else None, note]

    def run(self, names):
        try:
            reason = self.batch.run(names)
        except Exception as error:
            reason = f"{type(error).__name__}: {error}"
        with self.lock:
            self.batch = None
            self.message = reason or "Finished."

    def do_stop(self):
        current = self.batch
        if current:
            current.stop("Stopped.")

    def closing(self):
        """Keep the window open until photos already paid for are saved."""
        if self.batch is None:
            return True
        self.do_stop()
        threading.Thread(target=self.close_when_done, daemon=True).start()
        return False

    def close_when_done(self):
        while self.batch is not None:
            threading.Event().wait(0.2)
        self.window.destroy()


def make_handler(app):
    class Handler(review.make_handler(app.store)):
        """Adds the app's own page and buttons to the review page's server."""

        def do_GET(self):
            path = urlsplit(self.path).path
            if path not in ("/", "/review", "/state") or not self.allowed():
                super().do_GET()
            elif path == "/state":
                self.reply(200, json.dumps(app.state()).encode())
            else:
                page = PAGE if path == "/" else review.PAGE
                self.reply(200, page.read_bytes(), "text/html; charset=utf-8")

        def do_POST(self):
            if not self.path.startswith("/do/"):
                return super().do_POST()
            if not self.allowed() or self.headers.get("Content-Type") != "application/json":
                return self.reply(403, b"{}")
            action = getattr(app, f"do_{self.path.removeprefix('/do/')}", None)
            try:
                if action is None:
                    raise ValueError("unknown action")
                action(**json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            except Exception as error:  # shown to the user in the window
                return self.reply(400, json.dumps({"error": str(error)}).encode())
            self.reply(200, json.dumps(app.state()).encode())

    return Handler


def serve(app):
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_port}/"


def main():
    app = App(ROOT)
    app.window = webview.create_window("Jewelry Photos", serve(app), width=1200, height=820, min_size=(860, 600))
    app.window.events.closing += app.closing
    webview.start()


if __name__ == "__main__":
    main()
