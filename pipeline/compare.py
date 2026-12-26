"""Step 6: flag edits that may have changed the jewelry. Free: nothing is sent anywhere.

    .venv/bin/python -m pipeline.compare                 # newest edit of every photo
    .venv/bin/python -m pipeline.compare "_MG_8434"      # only these photos

Lines each raw edit up with its prepared photo, then checks small tiles of the jewelry for
parts that moved or no longer match, and compares stone colors. This only decides what to
look at first: it can miss changes, so an unflagged photo still needs a person's approval.
"""

import argparse
import json
import sys
import tomllib
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image, ImageCms, ImageDraw
from scipy import ndimage, optimize

from pipeline.standardize import JEWELRY_BELOW, newest

ROOT = Path(__file__).resolve().parent.parent

WORK_SIZE = 1500  # long side used for comparing
TILE, STEP, REACH = 60, 30, 15  # tile size, spacing and largest shift looked for
WORKERS = 4  # photos compared at the same time

# Limits, set from the pilot edits and from edits damaged on purpose.
MAX_SHIFT = 5  # pixels at WORK_SIZE
MIN_MATCH = 0.5
FLAT = 0.02  # edge variation below this means a smooth surface
MIN_TILES = 3  # neighboring bad tiles that make a spot; single ones are usually noise
MIN_MISSING = 60  # pixels of strong original edges with nothing in the edit
MAX_GROWTH = 0.02
COLORED = 18  # Lab chroma that counts as a stone; warm reflections on silver are weaker


def small_pair(before, after):
    """Return both photos as float arrays of the same size."""
    scale = WORK_SIZE / max(before.size)
    size = tuple(round(v * scale) for v in before.size)
    return tuple(
        np.asarray(i.convert("RGB").resize(size, Image.Resampling.LANCZOS)).astype(float)
        for i in (before, after)
    )


def edge_map(pixels):
    edges = ndimage.gaussian_gradient_magnitude(pixels.mean(axis=2), 1.5)
    return np.clip(edges / max(np.percentile(edges, 99.5), 1e-6), 0, 1)


def move(image, placement, center, order=1):
    """Resample the original so that it lies on top of the edit."""
    growth, turn, down, right = placement
    cos, sin = np.cos(turn), np.sin(turn)
    matrix = np.array([[cos, -sin], [sin, cos]]) / (1 + growth)
    offset = center + [down, right] - matrix @ center
    return ndimage.affine_transform(image, matrix, offset=offset, order=order, mode="nearest")


def similarity(a, b):
    a, b = a - a.mean(), b - b.mean()
    return float((a * b).sum() / np.sqrt((a * a).sum() * (b * b).sum() + 1e-12))


def rough_placement(before, after, area, center, limit):
    """Try a range of sizes, and every shift for each, and return the best placement.

    Without this, fine-tuning can settle on a wrong position along a repeating chain.
    """
    target = np.where(area, after - after[area].mean(), 0)
    height, width = target.shape
    spectrum = np.conj(np.fft.rfft2(target, (2 * height, 2 * width)))
    best = (-2, np.zeros(4))
    for growth in np.linspace(-0.1, 0.1, 21):
        sized = move(before, (growth, 0, 0, 0), center)
        product = np.fft.irfft2(np.fft.rfft2(sized, (2 * height, 2 * width)) * spectrum, (2 * height, 2 * width))
        reach = np.arange(-limit, limit + 1)
        near = product[np.ix_(reach, reach)]  # negative shifts wrap around to the end
        down, right = np.unravel_index(np.argmax(near), near.shape)
        placement = np.array([growth, 0, reach[down] / (1 + growth), reach[right] / (1 + growth)])
        score = similarity(move(before, placement, center)[area], after[area])
        if score > best[0]:
            best = (score, placement)
    return best[1]


def align(before, after, mask):
    """Find the growth, turn and shift that best lay the original over the edit."""
    placement = None
    for shrink, blur, room in ((3, 1.5, (0.015, 0.03, 5, 5)), (1.5, 0.7, (0.006, 0.006, 3, 3))):
        a, b = (ndimage.gaussian_filter(ndimage.zoom(i, 1 / shrink, order=1), blur) for i in (before, after))
        area = ndimage.binary_dilation(ndimage.zoom(mask.astype(float), 1 / shrink, order=1) > 0.3, iterations=6)
        center = np.array(ndimage.center_of_mass(mask)) / shrink
        if placement is None:
            start = rough_placement(a, b, area, center, limit=25)
        else:
            start = placement / [1, 1, shrink, shrink]
        found = optimize.minimize(
            lambda v: -similarity(move(a, v, center)[area], b[area]),
            start,
            method="Powell",
            bounds=[(s - r, s + r) for s, r in zip(start, room)],
            options={"xtol": 1e-4, "ftol": 1e-5},
        )
        placement = found.x * [1, 1, shrink, shrink]
    return placement


def across(mask, down, right):
    """Length of a shift, counting only movement across the piece if it is long and thin.

    Chain links repeat and wires look alike along their length, so movement along them
    cannot be measured.
    """
    points = np.argwhere(mask).astype(float)
    spread, axes = np.linalg.eigh(np.cov(points.T))
    if spread[1] > 9 * spread[0]:
        return abs(down * axes[0, 0] + right * axes[1, 0])
    return float(np.hypot(down, right))


def compare_tiles(before, after, mask):
    """Return one row per tile of jewelry: top, left, shift in pixels, match up to 1."""
    rows = []
    height, width = mask.shape
    padded = np.pad(before, REACH, mode="edge")
    downs, rights = np.mgrid[-REACH : REACH + 1, -REACH : REACH + 1]
    penalty = 0.005 * np.hypot(downs, rights)  # prefer no shift unless another is clearly better
    for top in range(0, height - TILE + 1, STEP):
        for left in range(0, width - TILE + 1, STEP):
            part = mask[top : top + TILE, left : left + TILE]
            # The middle must hold jewelry too, or the tile is mostly shadow.
            if part.mean() < 0.15 or part[15:-15, 15:-15].mean() < 0.15:
                continue
            tile = after[top : top + TILE, left : left + TILE]
            if max(tile.std(), before[top : top + TILE, left : left + TILE].std()) < FLAT:
                continue  # smooth in both photos, so there is no detail to compare
            tile = tile - tile.mean()
            area = padded[top : top + TILE + 2 * REACH, left : left + TILE + 2 * REACH]
            windows = np.lib.stride_tricks.sliding_window_view(area, (TILE, TILE))
            means = windows.mean(axis=(2, 3))
            power = np.einsum("abij,abij->ab", windows, windows) - TILE * TILE * means**2
            match = np.einsum("abij,ij->ab", windows, tile)
            match = match / np.sqrt(np.maximum(power, 1e-9) * (tile * tile).sum() + 1e-9)
            best = np.unravel_index(np.argmax(match - penalty), match.shape)
            shift = across(part, downs[best], rights[best])
            rows.append((top, left, float(shift), float(match[best])))
    return rows


def find_spots(rows, shape):
    """Join neighboring bad tiles into spots: kind, how bad, and box."""
    spots = []
    for kind in ("moved", "different"):
        badness = np.zeros((shape[0] // STEP + 1, shape[1] // STEP + 1))
        for top, left, shift, match in rows:
            if kind == "different" and match < MIN_MATCH:
                badness[top // STEP, left // STEP] = 1 + MIN_MATCH - match
            # A poor match says nothing reliable about where a part went.
            if kind == "moved" and match >= MIN_MATCH and shift > MAX_SHIFT:
                badness[top // STEP, left // STEP] = shift / MAX_SHIFT
        groups, _ = ndimage.label(badness > 0, np.ones((3, 3)))
        for index, box in enumerate(ndimage.find_objects(groups), 1):
            tiles = groups[box] == index
            if tiles.sum() >= MIN_TILES:
                top, left = box[0].start * STEP, box[1].start * STEP
                bottom, right = (box[0].stop - 1) * STEP + TILE, (box[1].stop - 1) * STEP + TILE
                spots.append((kind, float(badness[box][tiles].sum()), (left, top, right, bottom)))
    return spots


def find_missing(before, after, mask):
    """Spots beside the jewelry where the original has strong edges and the edit has none."""
    near = ndimage.binary_dilation(mask, iterations=30)
    drawn = ndimage.binary_dilation(mask | (after > 0.05), iterations=6)
    lost = (before > 0.35) & near & ~drawn
    groups, _ = ndimage.label(ndimage.binary_dilation(lost, iterations=5))
    # Lost parts were joined to the jewelry; dust and holes in the card were not.
    joined = np.unique(groups[ndimage.binary_dilation(mask, iterations=12)])
    spots = []
    for index, box in enumerate(ndimage.find_objects(groups), 1):
        amount = int((lost[box] & (groups[box] == index)).sum())
        if index in joined and amount >= MIN_MISSING:
            corners = (box[1].start, box[0].start, box[1].stop, box[0].stop)
            spots.append(("missing", amount / 20, corners))
    return spots


def to_lab(pixels):
    lab = ImageCms.createProfile("LAB")
    change = ImageCms.buildTransform(ImageCms.createProfile("sRGB"), lab, "RGB", "LAB")
    image = Image.fromarray(np.clip(pixels, 0, 255).astype(np.uint8))
    values = np.asarray(ImageCms.applyTransform(image, change))
    # Pillow stores a and b as signed bytes.
    return np.dstack([values[..., 0] / 2.55, values[..., 1:].astype(np.int8).astype(float)])


def compare_colors(before, after, mask):
    """Return spots where a colored stone changed hue, strength or depth.

    Clear and white stones have no color to compare.
    """
    before, after = (ndimage.gaussian_filter(to_lab(i), (2, 2, 0)) for i in (before, after))
    strength = [np.hypot(i[..., 1], i[..., 2]) for i in (before, after)]
    colored = ndimage.binary_opening(np.maximum(*strength) > COLORED, iterations=2) & mask
    groups, _ = ndimage.label(colored)
    spots = []
    for index, box in enumerate(ndimage.find_objects(groups), 1):
        area = groups[box] == index
        if area.sum() < 100:
            continue
        (l1, a1, b1), (l2, a2, b2) = (i[box][area].mean(axis=0) for i in (before, after))
        c1, c2 = np.hypot(a1, b1), np.hypot(a2, b2)
        turn = abs((np.degrees(np.arctan2(b2, a2) - np.arctan2(b1, a1)) + 180) % 360 - 180)
        worst = max(turn / 15, abs(c2 - c1) / max(0.35 * c1, 5), abs(l2 - l1) / 15)
        if worst > 1:
            corners = (box[1].start, box[0].start, box[1].stop, box[0].stop)
            spots.append(("color", 5 * float(worst), corners))
    return spots


def compare(before, after):
    """Return (details, original laid over the edit, edit). Both images are WORK_SIZE."""
    before, after = small_pair(before, after)
    mask = after.min(axis=2) < JEWELRY_BELOW
    if not mask.any():
        raise ValueError("no jewelry found")
    after_edges = edge_map(after) * ndimage.binary_dilation(mask, iterations=4)
    placement = align(edge_map(before), after_edges, mask)
    center = np.array(ndimage.center_of_mass(mask))
    moved = np.dstack([move(before[..., i], placement, center) for i in range(3)])
    edges = move(edge_map(before), placement, center)
    level = moved * 250 / np.maximum(np.median(before.reshape(-1, 3), axis=0), 1)

    rows = compare_tiles(edges, after_edges, mask)
    if not rows:
        raise ValueError("too little jewelry to compare")
    spots = find_spots(rows, mask.shape)
    spots += find_missing(edges, edge_map(after), mask) + compare_colors(level, after, mask)
    spots.sort(key=lambda spot: -spot[1])
    growth = float(placement[0])
    score = sum(spot[1] for spot in spots) + (10 if abs(growth) > MAX_GROWTH else 0)
    details = {
        "score": round(score, 1),
        "growth": round(growth, 4),
        # How to lay the original over the edit; see move().
        "placement": [round(float(v), 5) for v in placement],
        "center": [round(float(v), 2) for v in center],
        "match": round(float(np.mean([row[3] for row in rows])), 3),
        "spots": [{"kind": k, "score": round(s, 1), "box": b} for k, s, b in spots],
    }
    # Slightly darker than the edit, so bright detail in the original is not clipped.
    return details, *(
        Image.fromarray(np.clip(i, 0, 255).astype(np.uint8)) for i in (level * 0.85, after)
    )


def summary(details):
    kinds = [spot["kind"] for spot in details["spots"]]
    parts = [f"{kinds.count(k)} {k}" for k in ("missing", "color", "moved", "different") if k in kinds]
    if abs(details["growth"]) > MAX_GROWTH:
        parts.insert(0, f"{abs(details['growth']):.0%} {'larger' if details['growth'] > 0 else 'smaller'}")
    return ", ".join(parts) or "nothing flagged"


def strip(name, details, before, after):
    """Return the edit with its spots outlined, then close-ups of the worst three."""
    cell, label = 380, 30
    image = Image.new("RGB", (4 * (cell + 10), 2 * cell + label + 20), (150, 150, 150))
    draw = ImageDraw.Draw(image)
    draw.text((6, 5), f"{name}: {summary(details)}. Close-ups: original above, edit below", fill="black", font_size=18)
    whole = after.copy()
    outline = ImageDraw.Draw(whole)
    for index, spot in enumerate(details["spots"]):
        outline.rectangle(spot["box"], outline="red" if index < 3 else "orange", width=5)
    whole.thumbnail((cell, 2 * cell))
    image.paste(whole, (0, label))
    for index, spot in enumerate(details["spots"][:3]):
        left, top, right, bottom = spot["box"]
        half = max(right - left, bottom - top, 120) / 2 + 15
        x, y = (left + right) / 2, (top + bottom) / 2
        area = tuple(round(v) for v in (x - half, y - half, x + half, y + half))
        column = (index + 1) * (cell + 10)
        for row, source in enumerate((before, after)):
            close = source.crop(area).resize((cell, cell), Image.Resampling.LANCZOS)
            image.paste(close, (column, label + row * (cell + 5)))
        draw.text((column + 6, label + 4), f"{index + 1}. {spot['kind']}", fill="red", font_size=20)
    return image


def compare_photo(name, source, prepared):
    """Compare one photo. Returns (name, details or None, strip or None, problem)."""
    try:
        if source is None:
            raise ValueError("not edited yet")
        with Image.open(prepared) as before, Image.open(source) as after:
            details, before, after = compare(before, after)
        details = {"source": str(source.relative_to(ROOT)), **details}
        return name, details, strip(name, details, before, after), None
    except Exception as error:  # one bad file must not stop hundreds of others
        return name, None, None, f"{name}: {type(error).__name__}: {error}"


def main():
    parser = argparse.ArgumentParser(description="Flag edits that may have changed the jewelry.")
    parser.add_argument("photos", nargs="*", help="photo names; default is every edited photo")
    names = parser.parse_args().photos
    settings = tomllib.loads((ROOT / "settings.toml").read_text())
    work = ROOT / settings["folders"]["work"]
    names = names or sorted(p.name for p in (work / "edited").glob("*") if p.is_dir())
    if not names:
        sys.exit("No edited photos yet.")

    target = work / "compared"
    target.mkdir(exist_ok=True)
    sources = [newest(work / "edited" / name) for name in names]
    prepared = [work / "prepared" / f"{name}.png" for name in names]
    with ProcessPoolExecutor(WORKERS) as pool:
        results = list(pool.map(compare_photo, names, sources, prepared))
    good = sorted((r for r in results if r[1]), key=lambda r: -r[1]["score"])
    for name, details, picture, _ in good:
        (target / f"{name}.json").write_text(json.dumps(details, indent=2))
        picture.save(target / f"{name}.jpg", quality=90)
        print(f"{details['score']:6.1f}  {name}: {summary(details)}")
    if good:
        # Only the most suspicious fit on one readable sheet; the rest are in work/compared/.
        shown = [r[2] for r in good[:12]]
        sheet = Image.new("RGB", (shown[0].width, sum(i.height for i in shown)), "white")
        for index, picture in enumerate(shown):
            sheet.paste(picture, (0, sum(i.height for i in shown[:index])))
        folder = ROOT / settings["folders"]["review"]
        folder.mkdir(exist_ok=True)
        sheet.save(folder / "flagged.jpg", quality=90)
    print(f"\nCompared {len(good)} of {len(names)} photos, most suspicious first.")
    for *_, problem in results:
        if problem:
            print("CHECK", problem)


if __name__ == "__main__":
    main()
