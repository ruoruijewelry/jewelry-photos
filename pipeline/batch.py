"""Run chosen photos through every step for the app. EDITING COSTS MONEY.

The app keeps its photos in work/app/, laid out like work/, so the review page can show
them. That folder is also how the app picks up where it left off.
"""

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import openai
from PIL import Image, ImageCms

from pipeline.compare import compare
from pipeline.edit import RESERVE_USD, app_spent, edit_photo, spent
from pipeline.prepare import choose_crop, find_jewelry, load_upright_srgb
from pipeline.review import read_json
from pipeline.standardize import newest, standardize

EXPECTED_USD = 0.12  # usual cost of one photo, for estimates
HOLD_USD = 0.20  # set aside for each photo being edited, so a batch stays under its limit
AT_ONCE = 3

WAITING, PREPARING, EDITING, CHECKING = "Waiting", "Preparing", "Editing", "Checking"
FAILED, TO_REVIEW = "Failed", "To review"
DECIDED = {"approve": "Approved", "redo": "Redo", "reject": "Rejected", "undecided": TO_REVIEW}
UNFINISHED = {WAITING, FAILED, DECIDED["redo"]}

# Problems that would hit every photo, so the batch stops.
STOPPING_ERRORS = {
    401: "OpenAI did not accept the API key.",
    403: "This OpenAI account is not allowed to use this model.",
    404: "This model is not available to this OpenAI account.",
}
NO_CREDIT = {"insufficient_quota", "billing_hard_limit_reached"}


def total_spent(work):
    """Everything spent so far, by the command-line tools and by the app."""
    return spent(work / "spending.jsonl") + app_spent(work)


def srgb_profile():
    return ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()


class Library:
    """The app's photos: a name for each source file, and how far each one has got."""

    def __init__(self, root, work):
        self.root, self.work = root, work
        self.sources, self.known = {}, {}
        for file in sorted((work / "prepared").glob("*.json")):
            details = read_json(file)
            self.sources[file.stem] = Path(details["source"])
            self.known[tuple(details["file"])] = file.stem

    @staticmethod
    def identity(path):
        """Cameras reuse file names, so size and time are needed to tell photos apart."""
        info = path.stat()
        return (str(path), info.st_size, info.st_mtime_ns)

    def add(self, path):
        """Return the photo's name, the same one as before if it was added earlier."""
        identity = self.identity(path)
        if identity not in self.known:
            taken = {name.lower() for name in self.sources}
            name, number = path.stem, 2
            while name.lower() in taken:
                name, number = f"{path.stem} {number}", number + 1
            self.known[identity], self.sources[name] = name, path
        return self.known[identity]

    def edited(self, name):
        """The newest edit as the review page writes it, or None."""
        latest = newest(self.work / "edited" / name)
        return str(latest.relative_to(self.root)) if latest else None

    def decision(self, name):
        """The decision about the newest edit. Decisions about older ones do not count."""
        decision = (read_json(self.work / "decisions.json") or {}).get(name, {})
        return decision if decision.get("source") == self.edited(name) else {}

    def needs_edit(self, name):
        return self.edited(name) is None or self.decision(name).get("choice") == "redo"

    def state(self, name):
        finished = read_json(self.work / "standardized" / f"{name}.json")
        source = self.edited(name)
        if source is None or not finished or finished["source"] != source:
            return WAITING
        return DECIDED[self.decision(name).get("choice", "undecided")]

    def prepare(self, name, sizes):
        """Save an upright, cropped sRGB copy for editing."""
        folder, path = self.work / "prepared", self.sources[name]
        if (folder / f"{name}.json").exists():
            return
        image, color = load_upright_srgb(path)
        box = find_jewelry(image) or (0, 0, *image.size)
        crop, size = choose_crop(image.size, box, sizes)
        result = image.crop(crop)
        if result.width > size[0]:
            result = result.resize(size, Image.Resampling.LANCZOS)
        folder.mkdir(parents=True, exist_ok=True)
        result.save(folder / f"{name}.png", icc_profile=srgb_profile())
        details = {"source": str(path), "file": self.identity(path), "color": color}
        details |= {"crop": crop, "output_size": size}
        (folder / f"{name}.json").write_text(json.dumps(details, indent=2))

    def finish(self, name):
        """Standardize the newest edit and check it for changes. Free."""
        source = self.edited(name)
        prepared = self.work / "prepared" / f"{name}.png"
        size = read_json(prepared.with_suffix(".json"))["output_size"]
        with Image.open(self.root / source) as image:
            raw = image.convert("RGB")
        try:
            with Image.open(prepared) as before:
                flags, *_ = compare(before, raw)
        except Exception:  # the review page says that this photo was not checked
            flags = None
        result, details, _ = standardize(raw, size)
        for folder in ("standardized", "compared"):
            (self.work / folder).mkdir(exist_ok=True)
        if flags:
            text = json.dumps({"source": source, **flags}, indent=2)
            (self.work / "compared" / f"{name}.json").write_text(text)
        result.save(self.work / "standardized" / f"{name}.png", icc_profile=srgb_profile())
        text = json.dumps({"source": source, **details}, indent=2)
        (self.work / "standardized" / f"{name}.json").write_text(text)


class Batch:
    """Edits photos a few at a time and stops before the spending limit."""

    def __init__(self, client, library, prompt, model, quality, sizes, limit, update):
        """`update(name, status, note)` is called from worker threads."""
        self.client, self.library, self.prompt = client, library, prompt
        self.sizes, self.update = sizes, update
        self.ledger = library.work / "spending.jsonl"
        self.limit = spent(self.ledger) + limit
        self.settings = {
            "model": {"name": model, "quality": quality},
            # Backstop inside edit_photo: refuses once spending has passed the limit.
            "budget": {"max_total_usd": self.limit + RESERVE_USD},
        }
        self.editing = 0
        self.stop_reason = None
        self.changed = threading.Condition()

    def stop(self, reason):
        with self.changed:
            self.stop_reason = self.stop_reason or reason
            self.changed.notify_all()

    def run(self, names):
        """Work through the photos. Returns why it stopped early, or None."""
        self.library.work.mkdir(parents=True, exist_ok=True)
        with ThreadPoolExecutor(AT_ONCE) as pool:
            list(pool.map(self.process, names))
        return self.stop_reason

    def reserve(self):
        """Wait for room under the limit. Returns False if the batch is stopping."""
        with self.changed:
            while not self.stop_reason:
                if spent(self.ledger) + (self.editing + 1) * HOLD_USD <= self.limit + 1e-9:
                    self.editing += 1
                    return True
                if self.editing == 0:
                    self.stop_reason = "Spending limit reached."
                    break
                self.changed.wait()  # photos being edited may cost less than was held
            return False

    def release(self):
        with self.changed:
            self.editing -= 1
            self.changed.notify_all()

    def prompt_for(self, name):
        """The prompt, plus what the user wrote when asking for a redo."""
        note = self.library.decision(name).get("note", "").strip()
        if not note:
            return self.prompt
        return f"{self.prompt}\n\nAn earlier attempt at this photo had this problem, so avoid it: {note}"

    def process(self, name):
        if self.stop_reason:
            return
        try:
            cost = ""
            if self.library.needs_edit(name):
                self.update(name, PREPARING, "")
                self.library.prepare(name, self.sizes)
                if not self.reserve():
                    self.update(name, self.library.state(name), "Not sent")
                    return
                try:
                    self.update(name, EDITING, "")
                    prompt = self.prompt_for(name)
                    details = edit_photo(self.client, name, prompt, self.settings, self.library.work)
                    cost = f"${details['usd']:.2f}"
                finally:
                    self.release()
            self.update(name, CHECKING, cost)
            self.library.finish(name)
            self.update(name, self.library.state(name), cost)
        except openai.APIStatusError as error:
            self.update(name, FAILED, self.explain(error))
        except openai.APIConnectionError:  # includes timeouts
            self.update(name, FAILED, "No reply from OpenAI. It may still have been charged.")
        except Exception as error:  # one bad photo must not stop the others
            self.update(name, FAILED, f"{type(error).__name__}: {error}")

    def explain(self, error):
        if error.code in NO_CREDIT:
            message = "The OpenAI account is out of credit."
        elif error.status_code in STOPPING_ERRORS:
            message = STOPPING_ERRORS[error.status_code]
        elif error.status_code == 429:
            return "OpenAI is busy. Press Start to try again."
        else:
            return f"OpenAI refused this photo ({error.status_code}, {error.code})"
        self.stop(message)
        return message
