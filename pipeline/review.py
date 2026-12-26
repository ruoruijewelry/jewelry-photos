"""Step 7: check finished photos in the browser and approve them. Free and only on this Mac.

    .venv/bin/python -m pipeline.review        # opens the page; press Control-C to stop

Shows each prepared photo beside its finished version, most suspicious first. Approving
copies the finished photo to final/. Choosing anything else takes that copy out again.
Choices are kept in work/decisions.json and count only for the version that was shown.
"""

import argparse
import hashlib
import json
import math
import threading
import tomllib
import webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from PIL import Image

from pipeline.compare import WORK_SIZE
from pipeline.standardize import newest

ROOT = Path(__file__).resolve().parent.parent
PAGE = Path(__file__).with_name("review.html")
CHOICES = ("approve", "redo", "reject", "undecided")


def read_json(path):
    return json.loads(path.read_text()) if path.exists() else None


def lay_over(placement, center, grow):
    """CSS matrix that lays the prepared photo over the edit, undoing move() in compare.py.

    `grow` converts the comparison's pixels to the page's.
    """
    growth, turn, down, right = placement
    cos, sin = (1 + growth) * math.cos(turn), (1 + growth) * math.sin(turn)
    y, x = center
    from_y, from_x = y + down, x + right
    shift_x = x - (cos * from_x - sin * from_y)
    shift_y = y - (sin * from_x + cos * from_y)
    return [cos, sin, -sin, cos, shift_x * grow, shift_y * grow]


class Store:
    """The photos, their flags and the user's decisions."""

    def __init__(self, root, work, final):
        self.root, self.work, self.final = root, work, final
        self.lock = threading.Lock()

    def decisions(self):
        return read_json(self.work / "decisions.json") or {}

    def photo(self, name, decisions):
        """Everything the page needs to know about one photo."""
        source = str(newest(self.work / "edited" / name).relative_to(self.root))
        finished = read_json(self.work / "standardized" / f"{name}.json")
        flags = read_json(self.work / "compared" / f"{name}.json")
        entry = {"name": name, "source": source, "version": Path(source).stem, "problems": []}
        if not finished or finished["source"] != source:
            entry["problems"].append("Not finished yet")
            return entry | {"ready": False, "score": 0, "spots": [], "choice": "undecided", "note": ""}

        with Image.open(self.root / source) as raw:
            raw_size = raw.size
        with Image.open(self.work / "standardized" / f"{name}.png") as image:
            size = image.size
        scale, (x, y) = finished["scale"], finished["moved"]
        # Where the prepared photo goes so that it lines up with the finished one.
        entry["before"] = [x, y, raw_size[0] * scale, raw_size[1] * scale]
        entry["lay_over"] = [1, 0, 0, 1, 0, 0]
        entry["size"] = size
        spots = []
        if flags and flags["source"] == source:
            grow = max(raw_size) / WORK_SIZE * scale
            for spot in flags["spots"]:
                left, top, right, bottom = (value * grow for value in spot["box"])
                spots.append({"kind": spot["kind"], "box": [left + x, top + y, right + x, bottom + y]})
            entry["growth"] = flags["growth"]
            if "placement" in flags:
                entry["lay_over"] = lay_over(flags["placement"], flags["center"], grow)
        else:
            entry["problems"].append("Not checked for changes, so look extra carefully.")
        decision = decisions.get(name, {})
        current = decision.get("source") == source
        return entry | {
            "ready": True,
            "score": flags["score"] if entry.get("growth") is not None else 0,
            "spots": spots,
            "choice": decision["choice"] if current else "undecided",
            "note": decision.get("note", "") if current else "",
        }

    def photos(self):
        folders = (self.work / "edited").glob("*")
        names = sorted(p.name for p in folders if p.is_dir() and newest(p))
        decisions = self.decisions()
        return sorted((self.photo(n, decisions) for n in names), key=lambda p: -p["score"])

    def decide(self, name, source, choice, note=""):
        """Record a choice and make final/ agree with it."""
        with self.lock:
            decisions = self.decisions()
            photo = next((p for p in self.photos() if p["name"] == name), None)
            if photo is None or choice not in CHOICES:
                raise ValueError("unknown photo or choice")
            if not photo["ready"] or photo["source"] != source:
                raise ValueError("this photo has a newer version; reload the page")
            self.take_back(name, decisions.get(name, {}))
            saved = self.save_approved(name) if choice == "approve" else {}
            time = datetime.now(timezone.utc).isoformat(timespec="seconds")
            decisions[name] = {"choice": choice, "source": source, "note": note, "time": time, **saved}
            partial = self.work / "decisions.json.tmp"
            partial.write_text(json.dumps(decisions, indent=2))
            partial.replace(self.work / "decisions.json")

    def save_approved(self, name):
        """Copy a finished photo to the final folder without replacing anyone's file."""
        self.final.mkdir(parents=True, exist_ok=True)
        picture, number = (self.work / "standardized" / f"{name}.png").read_bytes(), 1
        while True:
            copy = self.final / (f"{name}.png" if number == 1 else f"{name} ({number}).png")
            try:
                with copy.open("xb") as file:
                    file.write(picture)
                return {"copy": str(copy), "hash": hashlib.sha256(picture).hexdigest()}
            except FileExistsError:
                number += 1

    def take_back(self, name, decision):
        """Remove an approved copy, unless someone has changed that file since."""
        if decision.get("choice") != "approve":
            return
        copy = Path(decision.get("copy", self.final / f"{name}.png"))
        if not copy.exists():
            return
        known = decision.get("hash")
        if known is None:  # approved before hashes were kept
            known = hashlib.sha256((self.work / "standardized" / f"{name}.png").read_bytes()).hexdigest()
        if hashlib.sha256(copy.read_bytes()).hexdigest() == known:
            copy.unlink()  # the finished photo stays in work/standardized/

    def image(self, kind, name):
        """Return the path of a photo the page may show, or None."""
        folder = {"before": "prepared", "after": "standardized"}.get(kind)
        known = {p.name for p in (self.work / "edited").glob("*")}
        path = self.work / folder / f"{name}.png" if folder and name in known else None
        return path if path and path.exists() else None


def make_handler(store):
    class Handler(BaseHTTPRequestHandler):
        def reply(self, status, body, kind="application/json"):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def allowed(self):
            """Refuse requests that other websites open in this browser could make."""
            host = f"127.0.0.1:{self.server.server_port}"
            origin = self.headers.get("Origin")
            return self.headers.get("Host") == host and origin in (None, f"http://{host}")

        def do_GET(self):
            url = urlsplit(self.path)
            query = parse_qs(url.query)
            if not self.allowed():
                self.reply(403, b"{}")
            elif url.path == "/":
                self.reply(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            elif url.path == "/photos":
                self.reply(200, json.dumps(store.photos()).encode())
            elif url.path == "/image":
                path = store.image(query.get("kind", [""])[0], query.get("name", [""])[0])
                if path:
                    self.reply(200, path.read_bytes(), "image/png")
                else:
                    self.reply(404, b"{}")
            else:
                self.reply(404, b"{}")

        def do_POST(self):
            if not self.allowed() or self.headers.get("Content-Type") != "application/json":
                return self.reply(403, b"{}")
            try:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                store.decide(body["name"], body["source"], body["choice"], str(body.get("note", "")))
            except (ValueError, KeyError, TypeError) as error:
                return self.reply(400, json.dumps({"error": str(error)}).encode())
            self.reply(200, b"{}")

        def log_message(self, *args):
            pass

    return Handler


def main():
    parser = argparse.ArgumentParser(description="Review finished photos in the browser.")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-open", action="store_true", help="do not open the browser")
    args = parser.parse_args()
    folders = tomllib.loads((ROOT / "settings.toml").read_text())["folders"]
    store = Store(ROOT, ROOT / folders["work"], ROOT / folders["final"])
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(store))
    address = f"http://127.0.0.1:{server.server_port}/"
    print(f"Review page: {address}  (Control-C to stop)", flush=True)
    if not args.no_open:
        webbrowser.open(address)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped. Your choices are saved.")


if __name__ == "__main__":
    main()
