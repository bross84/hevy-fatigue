"""The app's own exercise pictures (#192): a start and a finish position, plus a cropped card picture.

The browser resizes and crops them, so this module only checks and stores JPEG bytes. The key is the exercise's
``hevy_exercise_cache.id`` (the ``template_id`` of a workout draft). There is deliberately no foreign key: an exercise
sync must never delete a picture.
"""
import base64
import binascii
from uuid import uuid4

MAX_BYTES = 1_000_000
JPEG_START = b"\xff\xd8\xff"
_COLUMNS = {"start": "start_jpeg", "finish": "finish_jpeg", "card": "card_jpeg"}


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


def index(conn) -> dict:
    rows = conn.execute("SELECT exercise_key, version, start_jpeg IS NOT NULL AS loop FROM exercise_pictures")
    return {row["exercise_key"]: {"v": row["version"], "loop": bool(row["loop"])} for row in rows}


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
    return None if row is None or row[0] is None else bytes(row[0])


def remove(conn, key: str) -> None:
    conn.execute("DELETE FROM exercise_pictures WHERE exercise_key = ?", (key,))


def usage(conn) -> dict:
    """How many workouts each exercise has logged sets in, for the upload page's order."""
    rows = conn.execute("SELECT exercise_template_id, COUNT(DISTINCT workout_start) AS n FROM logged_sets "
                        "GROUP BY exercise_template_id")
    return {row["exercise_template_id"]: row["n"] for row in rows}
