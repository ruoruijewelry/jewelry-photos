"""Step 5: pure white background, exact size, centered. Free: nothing is sent anywhere.

    .venv/bin/python -m pipeline.standardize                 # newest edit of every photo
    .venv/bin/python -m pipeline.standardize "_MG_8434"      # only these photos

Reads work/edited/ and never changes it. Results go to work/standardized/, and a sheet
comparing raw and finished photos goes to review/standardized.jpg.
"""

import argparse
import json
import sys
import tomllib
from pathlib import Path

import numpy as np
from PIL import Image, ImageCms, ImageDraw
from scipy import ndimage

ROOT = Path(__file__).resolve().parent.parent

LIFT = 3  # raw backgrounds are 253-255, so this makes them white
WHITE_FROM = 252  # smooth areas at least this bright are background
JEWELRY_BELOW = 225  # darker than nearly all of the faint shadow
MARGIN = 0.10  # smallest space around the jewelry, as a fraction of the shorter side
TOUCHING = 10  # jewelry this close to an edge (pixels) runs out of the photo there


def whiten(pixels):
    """Make the background exactly 255 without a visible edge around the shadow.

    Light tones rise by at most LIFT levels, so highlights and shadow keep their shape.
    Darker areas are left alone, apart from bright edges beside them.
    """
    darkest = pixels.min(axis=2).astype(float)
    smooth = ndimage.gaussian_filter(darkest, 2)
    lift = LIFT * np.clip((smooth - 225) / 20, 0, 1)
    result = np.clip(np.rint(pixels + lift[..., None]), 0, 255).astype(np.uint8)

    # Clear leftover noise, but only in large areas: small ones are highlights on silver.
    areas, count = ndimage.label(smooth >= WHITE_FROM)
    if count:
        sizes = np.bincount(areas.ravel())
        large = sizes >= 0.0005 * areas.size
        large[0] = False
        result[large[areas]] = 255
    return result


def find_box(pixels):
    """Return the jewelry's left, top, right, bottom without its shadow, or None."""
    dark = pixels.min(axis=2) < JEWELRY_BELOW
    # Join chain links and nearby parts, then ignore specks far from the jewelry.
    groups, count = ndimage.label(ndimage.binary_dilation(dark, iterations=8))
    if count == 0:
        return None
    amounts = np.bincount(groups[dark], minlength=count + 1)
    rows, columns = np.where(dark & (amounts >= 0.005 * amounts.max())[groups])
    return tuple(int(v) for v in (columns.min(), rows.min(), columns.max() + 1, rows.max() + 1))


def place_axis(start, end, raw, out, margin, scale):
    """Return where the raw photo begins on the output, along one direction."""
    at_start, at_end = start <= TOUCHING, end >= raw - TOUCHING
    centered = round(out / 2 - (start + end) / 2 * scale)
    if at_start and at_end:
        return round((out - raw * scale) / 2)
    # A chain leaving the photo must still reach the edge. Moving toward that edge is
    # safe, and is only done when the other side needs more margin.
    if at_start:
        return min(0, round(out - margin - end * scale))
    if at_end:
        return max(round(out - raw * scale), round(margin - start * scale))
    return centered


def choose_placement(raw_size, box, out_size):
    """Return (scale, x, y). Scale is 1 unless the jewelry is too big for its margins."""
    margin = MARGIN * min(out_size)
    scale = 1.0
    for low, high, raw, out in zip(box[:2], box[2:], raw_size, out_size):
        if low > TOUCHING and high < raw - TOUCHING:
            scale = min(scale, (out - 2 * margin) / (high - low))
    # Shrinking would pull a chain off its far edge when it crosses the whole photo.
    if any(
        low <= TOUCHING and high >= raw - TOUCHING
        for low, high, raw in zip(box[:2], box[2:], raw_size)
    ):
        scale = 1.0
    x, y = (
        place_axis(box[i], box[i + 2], raw_size[i], out_size[i], margin, scale) for i in (0, 1)
    )
    return scale, x, y


def standardize(image, out_size):
    """Return (finished image, details, problems)."""
    problems = []
    clean = whiten(np.asarray(image.convert("RGB")))
    box = find_box(clean)
    if box is None:
        raise ValueError("no jewelry found")
    scale, x, y = choose_placement(image.size, box, out_size)
    photo = Image.fromarray(clean)
    if scale < 1:
        photo = photo.resize([round(v * scale) for v in image.size], Image.Resampling.LANCZOS)
    result = Image.new("RGB", tuple(out_size), "white")
    result.paste(photo, (x, y))

    # Beyond the shadow everything should be white; anything else needs a look.
    pixels = np.asarray(result)
    near = ndimage.binary_dilation(pixels.min(axis=2) < JEWELRY_BELOW, iterations=150)
    stray = float((pixels.min(axis=2) < 255)[~near].mean()) if not near.all() else 0.0
    if stray > 0.001:
        problems.append(f"{stray:.1%} of the background is not pure white")
    details = {"scale": round(scale, 4), "moved": [x, y], "jewelry": box, "stray": round(stray, 5)}
    return result, details, problems


def newest(folder):
    return max(folder.glob("v*.png"), key=lambda p: int(p.stem[1:]), default=None)


def overview(entries, path):
    """Save a sheet with each raw edit above its finished photo, on gray to show edges."""
    cell, gap = 640, 20
    sheet = Image.new("RGB", (len(entries) * (cell + gap) + gap, 2 * (cell + 50)), (150, 150, 150))
    draw = ImageDraw.Draw(sheet)
    for index, (name, raw, finished) in enumerate(entries):
        x = gap + index * (cell + gap)
        for row, (label, image) in enumerate((("raw", raw), ("finished", finished))):
            y = row * (cell + 50)
            draw.text((x, y + 10), f"{name}: {label}", fill="black", font_size=20)
            small = image.copy()
            small.thumbnail((cell, cell))
            sheet.paste(small, (x, y + 40))
    path.parent.mkdir(exist_ok=True)
    sheet.save(path, quality=92)


def main():
    parser = argparse.ArgumentParser(description="White background, exact size, centered.")
    parser.add_argument("photos", nargs="*", help="photo names; default is every edited photo")
    names = parser.parse_args().photos
    settings = tomllib.loads((ROOT / "settings.toml").read_text())
    work = ROOT / settings["folders"]["work"]
    names = names or sorted(p.name for p in (work / "edited").glob("*") if p.is_dir())
    if not names:
        sys.exit("No edited photos yet.")

    target = work / "standardized"
    target.mkdir(exist_ok=True)
    srgb = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    entries, problems = [], []
    for name in names:
        try:
            source = newest(work / "edited" / name)
            if source is None:
                raise ValueError("not edited yet")
            size = json.loads((work / "prepared" / f"{name}.json").read_text())["output_size"]
            with Image.open(source) as raw:
                raw = raw.convert("RGB")
            result, details, found = standardize(raw, size)
        except Exception as error:  # one bad file must not stop hundreds of others
            problems.append(f"{name}: {type(error).__name__}: {error}")
            continue
        problems += [f"{name}: {problem}" for problem in found]
        result.save(target / f"{name}.png", icc_profile=srgb)
        details = {"source": str(source.relative_to(ROOT)), **details}
        (target / f"{name}.json").write_text(json.dumps(details, indent=2))
        entries.append((name, raw, result))
        print(f"{name} {source.stem}: {size[0]}x{size[1]}, scale {details['scale']}, moved {details['moved']}")

    if entries:
        overview(entries, ROOT / settings["folders"]["review"] / "standardized.jpg")
    print(f"\nStandardized {len(entries)} of {len(names)} photos.")
    for problem in problems:
        print("CHECK", problem)


if __name__ == "__main__":
    main()
