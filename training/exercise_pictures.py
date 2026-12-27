"""The app's own exercise pictures (#192): a start and a finish position, plus a cropped card picture.

The browser resizes and crops them, so this module only checks and stores JPEG bytes. The key is the exercise's
``hevy_exercise_cache.id`` (the ``template_id`` of a workout draft). There is deliberately no foreign key: an exercise
sync must never delete a picture.

Pictures that ship with the app live in ``bundled_pictures/`` (written by ``tools/export_pictures.py``). An upload made
on this install always wins over a shipped one, and removing the upload brings the shipped one back.
"""
import base64
import binascii
import json
import os
from pathlib import Path
from uuid import uuid4

BUNDLE_DIR = Path(__file__).parent / "bundled_pictures"

MAX_BYTES = 1_000_000
JPEG_START = b"\xff\xd8\xff"
_COLUMNS = {"start": "start_jpeg", "finish": "finish_jpeg", "card": "card_jpeg"}
_FILES = {"start": "start.jpg", "finish": "finish.jpg", "card": "card.jpg"}


def decode(text: str) -> bytes:
    """The bytes of a base64 JPEG, or ValueError with a message fit to show on the page."""
    try:
        data = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("That picture did not arrive intact. Choose the file again.")
    if len(data) > MAX_BYTES:
        raise ValueError("That picture is too large. The limit is 1 MB after resizing.")
    if not data.startswith(JPEG_START):
        raise ValueError("Only JPEG pictures can be stored.")
    return data


def bundled(conn) -> dict:
    """The shipped pictures for this install's exercises: matched by exercise id, otherwise by exact name."""
    try:
        entries = json.loads((BUNDLE_DIR / "index.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    exercises = conn.execute("SELECT id, title FROM hevy_exercise_cache").fetchall()
    ids = {row["id"] for row in exercises}
    by_id = {entry["id"]: entry for entry in entries}
    by_title = {entry["title"].casefold(): entry for entry in entries}
    found = {row["id"]: by_title[row["title"].casefold()] for row in exercises if row["title"].casefold() in by_title}
    found.update({key: by_id[key] for key in ids & by_id.keys()})
    return found


def index(conn) -> dict:
    result = {key: {"v": entry["v"], "loop": entry["loop"], "bundled": True} for key, entry in bundled(conn).items()}
    rows = conn.execute("SELECT exercise_key, version, start_jpeg IS NOT NULL AS loop FROM exercise_pictures")
    result.update({row["exercise_key"]: {"v": row["version"], "loop": bool(row["loop"])} for row in rows})
    return result


def save(conn, key: str, start: bytes | None, finish: bytes, card: bytes) -> dict:
    if conn.execute("SELECT 1 FROM hevy_exercise_cache WHERE id = ?", (key,)).fetchone() is None:
        raise LookupError("That exercise is not in the exercise list.")
    version = uuid4().hex
    conn.execute(
        """INSERT INTO exercise_pictures (exercise_key, start_jpeg, finish_jpeg, card_jpeg, version)
           VALUES (?, ?, ?, ?, ?)
           ON CONFLICT(exercise_key) DO UPDATE SET start_jpeg = excluded.start_jpeg,
               finish_jpeg = excluded.finish_jpeg, card_jpeg = excluded.card_jpeg, version = excluded.version""",
        (key, start, finish, card, version),
    )
    return {"v": version, "loop": start is not None}


def image(conn, key: str, which: str) -> bytes | None:
    column = _COLUMNS[which]   # a fixed column name, never the request's text
    row = conn.execute(f"SELECT {column} FROM exercise_pictures WHERE exercise_key = ?", (key,)).fetchone()
    if row is not None:
        return None if row[0] is None else bytes(row[0])
    entry = bundled(conn).get(key)
    if entry is None or (which == "start" and not entry["loop"]):
        return None
    root = os.path.realpath(BUNDLE_DIR)
    path = os.path.realpath(os.path.join(root, entry["folder"], _FILES[which]))
    if not path.startswith(root + os.sep):   # never read outside the shipped folder
        return None
    try:
        with open(path, "rb") as picture:
            return picture.read()
    except FileNotFoundError:
        return None


def remove(conn, key: str) -> None:
    conn.execute("DELETE FROM exercise_pictures WHERE exercise_key = ?", (key,))


def usage(conn) -> dict:
    """How many workouts each exercise has logged sets in, for the upload page's order."""
    rows = conn.execute("SELECT exercise_template_id, COUNT(DISTINCT workout_start) AS n FROM logged_sets "
                        "GROUP BY exercise_template_id")
    return {row["exercise_template_id"]: row["n"] for row in rows}
