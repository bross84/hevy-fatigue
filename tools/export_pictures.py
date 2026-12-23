"""Copy the pictures uploaded on a running install into rackbook/bundled_pictures/, so they ship with the app.

    python -m tools.export_pictures [--url http://127.0.0.1:8136/training]

It only reads from the install. Pictures already shipped are skipped unless an upload has replaced them.
"""
import argparse
import hashlib
import json
import re
import urllib.request
from pathlib import Path

BUNDLE_DIR = Path(__file__).resolve().parents[1] / "rackbook" / "bundled_pictures"


def read_entries(folder: Path) -> list:
    path = folder / "index.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def write(folder: Path, key: str, title: str, images: dict) -> None:
    """Store one exercise's JPEGs (``finish``, ``card`` and optionally ``start``), replacing any with the same name."""
    entries = read_entries(folder)
    old = next((entry for entry in entries if entry["title"].casefold() == title.casefold()), None)
    name = old["folder"] if old else re.sub(r"[^a-z0-9]+", "-", title.casefold()).strip("-") or "exercise"
    if not old and any(entry["folder"] == name for entry in entries):
        name += "-" + hashlib.sha1(key.encode()).hexdigest()[:6]
    (folder / name).mkdir(parents=True, exist_ok=True)
    (folder / name / "start.jpg").unlink(missing_ok=True)
    for which, data in images.items():
        (folder / name / f"{which}.jpg").write_bytes(data)
    version = hashlib.sha1(b"".join(images.values())).hexdigest()[:16]
    if old:
        entries.remove(old)
    entries.append({"id": key, "title": title, "folder": name, "v": version, "loop": "start" in images})
    entries.sort(key=lambda entry: entry["title"].casefold())
    (folder / "index.json").write_text(json.dumps(entries, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def export(get, folder: Path = BUNDLE_DIR) -> list:
    """``get(path)`` returns the bytes of a training address. Returns the names of the exercises copied."""
    pictures = json.loads(get("/exercise-pictures"))["pictures"]
    titles = {row["id"]: row["title"] for row in json.loads(get("/exercises"))}
    copied = []
    for key, picture in pictures.items():
        if picture.get("bundled") or key not in titles:
            continue
        images = {which: get(f"/exercise-pictures/{key}/{which}")
                  for which in ("start", "finish", "card") if which != "start" or picture["loop"]}
        write(folder, key, titles[key], images)
        copied.append(titles[key])
    return sorted(copied)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default="http://127.0.0.1:8136/training")
    base = parser.parse_args().url.rstrip("/")

    def get(path):
        with urllib.request.urlopen(base + path, timeout=30) as response:
            return response.read()

    copied = export(get)
    print(f"Copied {len(copied)}: {', '.join(copied) or 'nothing new'}")


if __name__ == "__main__":
    main()
