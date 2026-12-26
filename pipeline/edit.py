"""Step 3: edit prepared photos with OpenAI. THIS COSTS MONEY.

    .venv/bin/python -m pipeline.edit "Hammered Silver Open Cuff Ring"          # estimate only
    .venv/bin/python -m pipeline.edit "Hammered Silver Open Cuff Ring" --pay    # really send it

Each result is saved as a new version in work/edited/<photo>/, so nothing is overwritten.
Every paid call is recorded in work/spending.jsonl, and a call is refused if it could take
total spending past the limit in settings.toml.
"""

import argparse
import base64
import hashlib
import json
import sys
import time
import tomllib
from datetime import datetime, timezone
from pathlib import Path

import openai

ROOT = Path(__file__).resolve().parent.parent

# US dollars per million tokens: https://developers.openai.com/api/docs/pricing (Dec 2026)
PRICES = {"image_in": 8.00, "text_in": 5.00, "out": 30.00}
# Held back per call until the real cost is known. Deliberately higher than expected.
RESERVE_USD = 1.00


def read_key(path):
    """Accept a bare key or a NAME=key line. Never print or log the result."""
    for line in path.read_text().splitlines():
        value = line.strip().removeprefix("export ").split("=", 1)[-1].strip().strip("\"'")
        if value.startswith("sk-"):
            return value
    raise ValueError(f"No OpenAI key found in {path.name}")


def request_size(size):
    """Round up to the multiples of 16 the API needs; extra pixels are trimmed later."""
    return tuple(-(-side // 16) * 16 for side in size)


def cost_of(usage):
    details = usage["input_tokens_details"]
    return (
        details["image_tokens"] * PRICES["image_in"]
        + details["text_tokens"] * PRICES["text_in"]
        + usage["output_tokens"] * PRICES["out"]
    ) / 1_000_000


def spent(ledger):
    if not ledger.exists():
        return 0.0
    return sum(json.loads(line)["usd"] for line in ledger.read_text().splitlines() if line)


def app_spent(work):
    """What the desktop app has spent; it keeps its own ledger."""
    return spent(work / "app" / "spending.jsonl")


def record(ledger, **entry):
    entry = {"time": datetime.now(timezone.utc).isoformat(timespec="seconds"), **entry}
    with ledger.open("a") as file:
        file.write(json.dumps(entry) + "\n")


def edit_photo(client, name, prompt, settings, work):
    """Send one prepared photo, save the result and return its details."""
    ledger = work / "spending.jsonl"
    limit = settings["budget"]["max_total_usd"]
    if spent(ledger) + RESERVE_USD > limit:
        raise RuntimeError(f"Stopped: ${spent(ledger):.2f} spent, too close to the ${limit:.2f} limit")

    source = work / "prepared" / f"{name}.png"
    size = json.loads(source.with_suffix(".json").read_text())["output_size"]
    width, height = request_size(size)
    model, quality = settings["model"]["name"], settings["model"]["quality"]
    started = time.monotonic()
    try:
        with source.open("rb") as image:
            response = client.images.edit(
                model=model,
                image=image,
                prompt=prompt,
                size=f"{width}x{height}",
                quality=quality,
                background="opaque",
                output_format="png",
            )
    except (openai.APITimeoutError, openai.APIConnectionError):
        # The request may still have been processed and billed, so count the reserve.
        record(ledger, photo=name, usd=RESERVE_USD, note="no response; cost unknown, reserve counted")
        raise

    usage = response.usage.model_dump() if response.usage else None
    usd = cost_of(usage) if usage else RESERVE_USD
    record(ledger, photo=name, usd=round(usd, 5), note="" if usage else "no usage reported")

    folder = work / "edited" / name
    folder.mkdir(parents=True, exist_ok=True)
    version = 1 + max((int(p.stem[1:]) for p in folder.glob("v*.png")), default=0)
    result = folder / f"v{version}.png"
    result.write_bytes(base64.b64decode(response.data[0].b64_json))
    details = {
        "photo": name,
        "result": str(result.relative_to(work.parent)),
        "model": response.model or model,
        "quality": quality,
        "size": [width, height],
        "seconds": round(time.monotonic() - started),
        "usd": round(usd, 5),
        "usage": usage,
        "prompt_id": hashlib.sha256(prompt.encode()).hexdigest()[:10],
        "prompt": prompt,
    }
    result.with_suffix(".json").write_text(json.dumps(details, indent=2))
    return details


def main():
    parser = argparse.ArgumentParser(description="Edit prepared photos with OpenAI (paid).")
    parser.add_argument("photos", nargs="+", help="photo names without the extension")
    parser.add_argument("--pay", action="store_true", help="really send the photos")
    args = parser.parse_args()

    settings = tomllib.loads((ROOT / "settings.toml").read_text())
    work = ROOT / settings["folders"]["work"]
    prompt = (ROOT / "prompt.md").read_text().strip()
    missing = [n for n in args.photos if not (work / "prepared" / f"{n}.png").exists()]
    if missing:
        sys.exit(f"Not prepared yet: {', '.join(missing)}")

    # The app's spending counts toward the same limit.
    settings["budget"]["max_total_usd"] -= app_spent(work)
    limit = settings["budget"]["max_total_usd"]
    print(f"{len(args.photos)} photo(s); ${spent(work / 'spending.jsonl'):.2f} of ${limit:.2f} spent so far")
    if not args.pay:
        sys.exit("Nothing sent. Add --pay to send.")

    # No automatic retries: a retry after a slow reply could be billed twice.
    client = openai.OpenAI(api_key=read_key(ROOT / ".api_openai"), max_retries=0, timeout=540)
    for name in args.photos:
        try:
            details = edit_photo(client, name, prompt, settings, work)
        except openai.APIStatusError as error:
            sys.exit(f"{name}: OpenAI refused the request ({error.status_code}, {error.code})")
        except (openai.APIConnectionError, RuntimeError) as error:
            sys.exit(f"{name}: {type(error).__name__}: {error}")
        print(f"{name}: {details['result']}  ${details['usd']:.4f}  {details['seconds']}s")
        print(f"  tokens: {details['usage']}")


if __name__ == "__main__":
    main()
