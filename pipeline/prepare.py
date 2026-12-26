"""Step 2: fix rotation and color, then crop closer to the jewelry.

    .venv/bin/python -m pipeline.prepare                    # photos in originals/
    .venv/bin/python -m pipeline.prepare --from examples/before

Reads the source photos and never writes to them. Results go to work/prepared/, and an
overview of every crop goes to review/crops.jpg. Free: nothing is sent anywhere.
"""

import argparse
import io
import json
import sys
import tomllib
from pathlib import Path

import numpy as np
from PIL import Image, ImageCms, ImageDraw, ImageOps
from pillow_heif import register_heif_opener
from scipy import ndimage

register_heif_opener()

ROOT = Path(__file__).resolve().parent.parent
PHOTO_TYPES = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".tif", ".tiff"}
ADOBE_RGB = Path("/System/Library/ColorSync/Profiles/AdobeRGB1998.icc")

EXIF_IFD, INTEROP_IFD, COLOR_SPACE = 0x8769, 0xA005, 0xA001

DETECT_SIZE = 1000  # detection runs on a copy with this long side
MARGIN = 0.14  # space around the jewelry, as a fraction of its longer side


def find_photos(folder):
    """One file per name; when a photo exists in several formats, keep the largest file."""
    best = {}
    for path in sorted(folder.iterdir()):
        if path.suffix.lower() in PHOTO_TYPES and not path.name.startswith("."):
            other = best.get(path.stem)
            if other is None or path.stat().st_size > other.stat().st_size:
                best[path.stem] = path
    return [best[name] for name in sorted(best)]


def source_profile(image):
    """Return (color profile or None for sRGB, description).

    The camera marks Adobe RGB only in EXIF, without embedding a profile.
    """
    embedded = image.info.get("icc_profile")
    if embedded:
        return ImageCms.ImageCmsProfile(io.BytesIO(embedded)), "embedded profile"
    exif = image.getexif()
    if exif.get_ifd(INTEROP_IFD).get(1) == "R03":
        return ImageCms.getOpenProfile(str(ADOBE_RGB)), "Adobe RGB (from EXIF)"
    if exif.get_ifd(EXIF_IFD).get(COLOR_SPACE) == 0xFFFF:
        return None, "UNKNOWN color space, treated as sRGB"
    return None, "sRGB"


def load_upright_srgb(path):
    with Image.open(path) as image:
        profile, color = source_profile(image)
        upright = ImageOps.exif_transpose(image)
        if profile is None or upright.mode not in ("RGB", "RGBA", "L", "CMYK"):
            return upright.convert("RGB"), color
        if upright.mode == "RGBA":
            upright = upright.convert("RGB")
        converted = ImageCms.profileToProfile(
            upright, profile, ImageCms.createProfile("sRGB"), outputMode="RGB"
        )
        return converted, color


def find_jewelry(image):
    """Return the jewelry's box in full-size pixels, or None if nothing stands out.

    Metal and stones have far stronger edges and color than the card, tape or hairs.
    """
    small = image.copy()
    small.thumbnail((DETECT_SIZE, DETECT_SIZE))
    pixels = np.asarray(small).astype(float)
    pixels *= 160 / max(np.median(pixels), 1)  # so dim photos behave like bright ones

    edges = ndimage.gaussian_gradient_magnitude(pixels.mean(axis=2), 1.0)
    color = pixels.max(axis=2) - pixels.min(axis=2)
    strength = edges + 0.3 * np.abs(color - np.median(color))
    strong = strength > 14

    # Remove a display card's bottom or top edge: one straight line across much of the
    # photo. Side edges are left alone because long earring wires look the same.
    length = int(0.45 * small.width)
    band = ndimage.binary_dilation(strong, np.ones((7, 5)))
    line = ndimage.binary_opening(band, np.ones((1, length)))
    strong &= ~ndimage.binary_dilation(line, np.ones((5, 1)))

    groups, count = ndimage.label(ndimage.binary_dilation(strong, iterations=8))
    if count == 0:
        return None
    energy = ndimage.sum(np.where(strong, strength, 0), groups, range(1, count + 1))
    boxes = [
        box
        for box, amount in zip(ndimage.find_objects(groups), energy)
        if amount > 0.08 * energy.max()
    ]
    scale = image.width / small.width
    return tuple(
        round(value * scale)
        for value in (
            min(box[1].start for box in boxes),
            min(box[0].start for box in boxes),
            max(box[1].stop for box in boxes),
            max(box[0].stop for box in boxes),
        )
    )


def choose_crop(photo_size, box, sizes):
    """Return (crop box, output size).

    Tries sizes in order and uses the first whose shape can hold the jewelry plus its
    margin. The crop is never smaller than the output if the photo allows it, so detail
    does not have to be invented by enlarging.
    """
    photo_w, photo_h = photo_size
    left, top, right, bottom = box
    margin = MARGIN * max(right - left, bottom - top)
    # Margin cannot extend past the photo, which matters for chains that leave the frame.
    left, top = max(0, left - margin), max(0, top - margin)
    right, bottom = min(photo_w, right + margin), min(photo_h, bottom + margin)

    best = None
    for out_w, out_h in sizes:
        largest = min(photo_w / out_w, photo_h / out_h)
        needed = max((right - left) / out_w, (bottom - top) / out_h)
        scale = min(max(needed, 1.0), largest)
        missing = needed / largest
        if best is None or missing < best[0]:
            best = (missing, scale, (out_w, out_h))
        if missing <= 1:
            best = (missing, scale, (out_w, out_h))
            break
    _, scale, (out_w, out_h) = best
    crop_w, crop_h = round(out_w * scale), round(out_h * scale)
    x = min(max(round((left + right - crop_w) / 2), 0), photo_w - crop_w)
    y = min(max(round((top + bottom - crop_h) / 2), 0), photo_h - crop_h)
    return (x, y, x + crop_w, y + crop_h), (out_w, out_h)


def overview(entries, path):
    """Save a sheet showing each whole photo with its crop outlined, beside the crop."""
    cell, label, columns = 420, 26, 2
    rows = -(-len(entries) // columns)
    sheet = Image.new("RGB", (columns * (2 * cell + 30), rows * (cell + label + 14)), "white")
    draw = ImageDraw.Draw(sheet)
    for index, (name, whole, crop) in enumerate(entries):
        x = index % columns * (2 * cell + 30)
        y = index // columns * (cell + label + 14)
        draw.text((x + 6, y + 6), name, fill="black", font_size=16)
        sheet.paste(whole, (x, y + label))
        sheet.paste(crop, (x + cell + 8, y + label))
    path.parent.mkdir(exist_ok=True)
    sheet.save(path, quality=90)


def main():
    settings = tomllib.loads((ROOT / "settings.toml").read_text())
    folders = settings["folders"]
    parser = argparse.ArgumentParser(description="Fix rotation and color, then crop.")
    parser.add_argument("--from", dest="source", default=ROOT / folders["originals"], type=Path)
    source = parser.parse_args().source
    photos = find_photos(source)
    if not photos:
        sys.exit(f"No photos found in {source}")

    overrides_file = ROOT / "photos.toml"
    overrides = tomllib.loads(overrides_file.read_text()) if overrides_file.exists() else {}
    prepared = ROOT / folders["work"] / "prepared"
    prepared.mkdir(parents=True, exist_ok=True)
    entries, problems = [], []

    for path in photos:
        custom = overrides.get(path.stem, {})
        try:
            image, color = load_upright_srgb(path)
            box = tuple(custom["jewelry"]) if "jewelry" in custom else find_jewelry(image)
            if box is None:
                problems.append(f"{path.name}: no jewelry found; whole photo used")
                box = (0, 0, *image.size)
            sizes = [custom["size"]] if "size" in custom else settings["output"]["sizes"]
            crop, size = choose_crop(image.size, box, sizes)
            result = image.crop(crop)
            if result.width > size[0]:
                result = result.resize(size, Image.Resampling.LANCZOS)
        except Exception as error:  # one bad file must not stop hundreds of others
            problems.append(f"{path.name}: {type(error).__name__}: {error}")
            continue
        if color.startswith("UNKNOWN"):
            problems.append(f"{path.name}: {color}")

        srgb = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
        result.save(prepared / f"{path.stem}.png", icc_profile=srgb)
        details = {"source": str(path), "color": color, "crop": crop, "output_size": size}
        (prepared / f"{path.stem}.json").write_text(json.dumps(details, indent=2))

        whole = image.copy()
        whole.thumbnail((420, 420))
        scale = whole.width / image.width
        ImageDraw.Draw(whole).rectangle([v * scale for v in crop], outline="red", width=3)
        result.thumbnail((420, 420))
        entries.append((path.stem, whole, result))
        print(f"{path.name}: {color}; crop {crop[2]-crop[0]}x{crop[3]-crop[1]} -> {size[0]}x{size[1]}")

    if entries:
        overview(entries, ROOT / folders["review"] / "crops.jpg")
    print(f"\nPrepared {len(entries)} of {len(photos)} photos.")
    for problem in problems:
        print("CHECK", problem)


if __name__ == "__main__":
    main()
