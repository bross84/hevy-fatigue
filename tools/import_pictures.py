"""Turn original picture files into shipped exercise pictures in rackbook/bundled_pictures/.

    python -m tools.import_pictures plan.json [--url http://127.0.0.1:8136/training]

``plan.json`` is ``[{"exercise": "Bench Press (Barbell)", "finish": "path", "start": "path or null"}, ...]``. Exercise
names are checked against a running install. Needs Pillow, which the app itself does not. Originals that were imported
move to a ``done`` folder beside them. The resizing matches rackbook/static/exercise-pictures.js.
"""
import argparse
import io
import json
import urllib.request
from pathlib import Path

from PIL import Image, ImageChops, ImageOps

from tools import export_pictures

FULL, CARD, PROBE, SOURCE_MAX, QUALITY = 720, 320, 180, 2160, 85
DIFFERENCE, MARGIN = 24, 0.04


def square(path) -> Image.Image:
    """The picture padded to a square with its own top-left colour, centred and never cropped."""
    picture = ImageOps.exif_transpose(Image.open(path)).convert("RGBA")
    picture = Image.alpha_composite(Image.new("RGBA", picture.size, "white"), picture).convert("RGB")
    picture.thumbnail((SOURCE_MAX, SOURCE_MAX), Image.LANCZOS)
    size = max(picture.size)
    canvas = Image.new("RGB", (size, size), picture.getpixel((0, 0)))
    canvas.paste(picture, ((size - picture.width) // 2, (size - picture.height) // 2))
    return canvas


def figure_box(probe: Image.Image) -> tuple:
    """(x, y, side) of the square around the drawn figure, in the probe's pixels."""
    size = probe.width
    difference = ImageChops.difference(probe, Image.new("RGB", probe.size, probe.getpixel((0, 0))))
    red, green, blue = difference.split()
    found = ImageChops.lighter(ImageChops.lighter(red, green), blue).point(lambda v: 255 if v > DIFFERENCE else 0).getbbox()
    if found is None:
        return 0, 0, size
    left, top, right, bottom = found
    side = min(size, max(right - left, bottom - top) + size * MARGIN * 2)

    def place(start, end):
        return min(size - side, max(0, (start + end) / 2 - side / 2))

    return place(left, right), place(top, bottom), side


def jpeg(picture, size, box=None) -> bytes:
    out = io.BytesIO()
    picture.resize((size, size), Image.LANCZOS, box=box).save(out, "JPEG", quality=QUALITY)
    return out.getvalue()


def prepare(start, finish) -> dict:
    """The stored JPEGs for one exercise. Start is optional."""
    full = square(finish)
    x, y, side = figure_box(full.resize((PROBE, PROBE), Image.LANCZOS))
    ratio = full.width / PROBE
    images = {"start": jpeg(square(start), FULL)} if start else {}
    images["finish"] = jpeg(full, FULL)
    images["card"] = jpeg(full, CARD, (x * ratio, y * ratio, (x + side) * ratio, (y + side) * ratio))
    return images


def run(plan: list, exercises: list, folder: Path = export_pictures.BUNDLE_DIR) -> list:
    """Import every item, or nothing: all names and files are checked before anything is written."""
    known = {row["title"].casefold(): row for row in exercises}
    unknown = [item["exercise"] for item in plan if item["exercise"].casefold() not in known]
    if unknown:
        raise ValueError("Not in the exercise list: " + ", ".join(unknown))
    ready = [(known[item["exercise"].casefold()], item, prepare(item.get("start"), item["finish"])) for item in plan]
    for row, item, images in ready:
        export_pictures.write(folder, row["id"], row["title"], images)
        for original in filter(None, (item.get("start"), item["finish"])):
            original = Path(original)
            done = original.parent / "done"
            done.mkdir(exist_ok=True)
            target, n = done / original.name, 1
            while target.exists():
                n += 1
                target = done / f"{original.stem}-{n}{original.suffix}"
            original.rename(target)
    return [row["title"] for row, _, _ in ready]


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("plan", type=Path)
    parser.add_argument("--url", default="http://127.0.0.1:8136/training")
    args = parser.parse_args()
    with urllib.request.urlopen(args.url.rstrip("/") + "/exercises", timeout=30) as response:
        exercises = json.loads(response.read())
    done = run(json.loads(args.plan.read_text(encoding="utf-8")), exercises)
    print(f"Imported {len(done)}: {', '.join(done)}")


if __name__ == "__main__":
    main()
