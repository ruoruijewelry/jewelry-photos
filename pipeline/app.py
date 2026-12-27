"""The desktop app: add photos, press Start, then review them, all in one window.

    .venv/bin/python -m pipeline.app        (or double-click "Batch AI Photo Editor.command")
    .venv/bin/python -m pipeline.app --check    test that everything it needs is there
    ./build_app.sh                          make the packaged app and its installer

Nothing is sent until the user confirms the expected cost. Only approved photos are saved
to the user's folder. The window shows app.html, served to this Mac only; its Review tab
is the page from review.py. The packaged app keeps its photos and settings in DATA, away
from this project.
"""

import json
import platform
import re
import shutil
import subprocess
import sys
import threading
import tomllib
import traceback
import webbrowser
import zipfile
from datetime import datetime
from http.server import ThreadingHTTPServer
from pathlib import Path
from socketserver import TCPServer
from urllib.parse import urlsplit

import openai
import webview
from PIL import Image, ImageDraw

from pipeline import batch, review
from pipeline.compare import compare
from pipeline.edit import read_key
from pipeline.prepare import ADOBE_RGB, PHOTO_TYPES, find_jewelry
from pipeline.standardize import newest, standardize

VERSION = "0.2"  # shown in problem reports; raise it for every build
ROOT = Path(__file__).resolve().parent.parent
PACKAGED = getattr(sys, "frozen", False)
DATA = Path.home() / "Library/Application Support/Batch AI Photo Editor" if PACKAGED else ROOT
OLD_DATA = Path.home() / "Library/Application Support/Jewelry Photos"  # the name before 0.2
REPORTS = Path.home() / "Pictures/Batch AI Photo Editor reports"
PAGE = Path(__file__).with_name("app.html")
GUIDE = Path(__file__).with_name("guide.html")
KEY_FILE = ROOT / ".api_openai"  # used by the command-line tools
KEYCHAIN_ITEM = "Batch AI Photo Editor OpenAI key"
OLD_KEYCHAIN_ITEM = "Jewelry Photos OpenAI key"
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
    for item in (KEYCHAIN_ITEM, OLD_KEYCHAIN_ITEM):
        command = ["security", "find-generic-password", "-a", "openai", "-s", item]
        if subprocess.run(command, capture_output=True).returncode == 0:
            return True
    return False


def load_key():
    """The key entered in the app, otherwise the command-line tools' key, otherwise None."""
    for item in (KEYCHAIN_ITEM, OLD_KEYCHAIN_ITEM):
        command = ["security", "find-generic-password", "-a", "openai", "-s", item, "-w"]
        found = subprocess.run(command, capture_output=True, text=True)
        if found.returncode == 0:
            return found.stdout.strip()
    return read_key(KEY_FILE) if KEY_FILE.exists() else None


def bring_old_data(old, new):
    """Copy photos, settings and spending saved under the app's old name. The old ones stay."""
    if new.exists() or not old.exists():
        return
    partial = new.with_name(new.name + ".partial")  # so an interrupted copy is not mistaken for a full one
    shutil.rmtree(partial, ignore_errors=True)
    shutil.copytree(old, partial)
    partial.rename(new)


def dollars(text):
    """The amount typed by the user, or 0 if it is not a sensible one."""
    try:
        amount = float(str(text).strip().lstrip("$"))
    except ValueError:
        return 0
    return amount if batch.HOLD_USD <= amount < 1000 else 0


def without_keys(text):
    return re.sub(r"\bsk-[\w*.-]+", "[key removed]", text)


def describe_key():
    if key_in_keychain():
        return "A key is saved in this Mac's keychain."
    if KEY_FILE.exists():
        return "Using the project's key. Enter another one to replace it in this app."
    return "No key yet."


class App:
    """What the window shows and can do. Methods named do_... are called by app.html."""

    def __init__(self, resources, data):
        """`resources` has settings.toml and prompt.md; everything is saved under `data`."""
        self.settings = tomllib.loads((resources / "settings.toml").read_text())
        self.work = data / self.settings["folders"]["work"]
        self.default_prompt = (resources / "prompt.md").read_text().strip()
        self.choices_file = self.work / "app" / "choices.json"
        saved = review.read_json(self.choices_file) or {}
        self.choices = {
            "output": str(Path.home() / "Pictures/Edited jewelry"),
            "limit": "2.00",
            "cap": f"{self.settings['budget']['max_total_usd']:.2f}",
            "model": self.settings["model"]["name"],
        } | saved
        self.library = batch.Library(data, self.work / "app")
        self.store = review.Store(data, self.work / "app", Path(self.choices["output"]))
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
                "cap": dollars(self.choices["cap"]),
                "output": self.choices["output"],
                "limit": self.choices["limit"],
                "model": self.choices["model"],
                "models": [default] + [m for m in MODELS if m != default],
                "prompt": self.choices.get("prompt", self.default_prompt),
                "default_prompt": self.default_prompt,
                "key": self.key,
                "all_photos": sorted(self.library.sources),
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
        """Remember the output folder, spending limits, model or prompt."""
        if "cap" in changes and not dollars(changes["cap"]):
            raise ValueError(f"Enter an overall limit between ${batch.HOLD_USD:.2f} and $999.")
        known = ("output", "limit", "cap", "model", "prompt")
        with self.lock:
            self.choices |= {k: v for k, v in changes.items() if k in known}
            if self.choices.get("prompt", "").strip() in ("", self.default_prompt):
                self.choices.pop("prompt", None)  # follow prompt.md
            self.store.final = Path(self.choices["output"])
            self.choices_file.parent.mkdir(parents=True, exist_ok=True)
            self.choices_file.write_text(json.dumps(self.choices, indent=2))

    def allowed(self):
        """The most this batch may spend."""
        limit = dollars(self.choices["limit"])
        if not limit:
            raise ValueError(f"Enter a spending limit of at least ${batch.HOLD_USD:.2f}.")
        left = dollars(self.choices["cap"]) - batch.total_spent(self.work)
        if left < batch.HOLD_USD:
            raise ValueError("The overall limit is used up. You can raise it in Settings.")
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
        if status == batch.FAILED:
            self.log(f"{name}: {note}")
        with self.lock:
            self.rows[name] = [status if busy else None, note]

    def run(self, names):
        try:
            reason = self.batch.run(names)
        except Exception as error:
            reason = f"{type(error).__name__}: {error}"
            self.log(traceback.format_exc())
        with self.lock:
            self.batch = None
            self.message = reason or "Finished."

    def do_stop(self):
        current = self.batch
        if current:
            current.stop("Stopped.")

    # --- Reporting problems ---

    def log(self, error):
        """Keep errors for a problem report."""
        entry = {"time": datetime.now().isoformat(timespec="seconds"), "error": without_keys(error)}
        with self.lock:
            self.work.joinpath("app").mkdir(parents=True, exist_ok=True)
            with (self.work / "app/errors.jsonl").open("a") as file:
                file.write(json.dumps(entry) + "\n")

    def do_report(self, note, photo=""):
        """Save one file with everything needed to look into a problem, never the key."""
        if photo and photo not in self.library.sources:
            raise ValueError("unknown photo")
        errors = self.work / "app/errors.jsonl"
        recent = errors.read_text().splitlines()[-50:] if errors.exists() else []
        details = {
            "note": note,
            "photo": photo,
            "app": VERSION,
            "macOS": platform.mac_ver()[0],
            "computer": platform.machine(),
            "choices": self.choices,
            "state": {k: v for k, v in self.state().items() if k in ("photos", "message", "spent", "cap")},
            "decision": self.library.decision(photo) if photo else {},
            "errors": [json.loads(line) for line in recent],
        }
        REPORTS.mkdir(parents=True, exist_ok=True)
        report = REPORTS / f"Problem {datetime.now():%Y-%m-%d %H.%M.%S}.zip"
        with zipfile.ZipFile(report, "x") as file:
            file.writestr("report.json", without_keys(json.dumps(details, indent=2, ensure_ascii=False)))
            for path in self.files_of(photo) if photo else ():
                name = f"{path.parent.name}/{path.name}"
                if path.suffix == ".json":
                    file.writestr(name, without_keys(path.read_text()))
                else:
                    file.write(path, name)
        subprocess.run(["open", "-R", report])

    def files_of(self, name):
        """The photo before and after, with the details saved beside each step."""
        work = self.work / "app"
        files = [work / step / f"{name}{end}" for step in ("prepared", "standardized", "compared")
                 for end in (".png", ".json")]
        if edit := newest(work / "edited" / name):
            files += [edit, edit.with_suffix(".json")]
        if not files[0].exists():  # it never got as far as being prepared
            files.append(self.library.sources[name])
        return [file for file in files if file.exists()]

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
            pages = {"/": PAGE, "/review": review.PAGE, "/guide": GUIDE}
            if path not in (*pages, "/state") or not self.allowed():
                super().do_GET()
            elif path == "/state":
                self.reply(200, json.dumps(app.state()).encode())
            else:
                self.reply(200, pages[path].read_bytes(), "text/html; charset=utf-8")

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
                if not isinstance(error, ValueError):  # those only explain what to do
                    app.log(traceback.format_exc())
                return self.reply(400, json.dumps({"error": str(error)}).encode())
            self.reply(200, json.dumps(app.state()).encode())

    return Handler


class Server(ThreadingHTTPServer):
    def server_bind(self):
        """Skip the usual lookup of this Mac's name: it hangs in the packaged app."""
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address


def serve(app):
    server = Server(("127.0.0.1", 0), make_handler(app))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_port}/"


def check():
    """Fail if the packaged app lacks something it needs. Sends no photo and no key."""
    App(ROOT, DATA)
    for file in (PAGE, GUIDE, review.PAGE, ADOBE_RGB):
        file.read_bytes()
    picture = Image.new("RGB", (600, 600), "white")
    ImageDraw.Draw(picture).ellipse((200, 180, 380, 420), fill=(90, 90, 90), outline="black", width=20)
    find_jewelry(picture)
    compare(picture, picture)
    standardize(picture, (600, 600))
    try:  # shows that secure connections work; OpenAI should answer that the key is wrong
        openai.OpenAI(api_key="none", max_retries=0, timeout=20).models.list()
    except openai.AuthenticationError:
        print("Everything is there, and OpenAI can be reached.")


def main():
    if "--check" in sys.argv:
        return check()
    if PACKAGED:
        bring_old_data(OLD_DATA, DATA)
    app = App(ROOT, DATA)
    app.window = webview.create_window("Batch AI Photo Editor", serve(app), width=1200, height=820, min_size=(860, 600))
    app.window.events.closing += app.closing
    webview.start()


if __name__ == "__main__":
    main()
