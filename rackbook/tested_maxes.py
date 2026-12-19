"""tested_maxes.py — Dated real 1RMs, from a meet or the gym (#189).

A tested max belongs to one movement and one local training day. For that day's workout of that movement, the RPE
fits (rpe_observed, lift_charts) use it as the workout's e1RM instead of working it out from the RPE ratings. It never
re-scales other workouts and never changes a TS, TM or planned weight directly. A tested max on a day with no logged
sets of that movement is kept but changes nothing ("used" is false).
"""
from __future__ import annotations

from contextlib import closing
from datetime import date, datetime, timezone
from typing import Any

from .database import get_db
from .local_day import local_today
from . import rpe_assignments, rpe_observed

MAX_KG = 600.0


def ensure_schema(conn) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS tested_maxes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        exercise_template_id TEXT NOT NULL,
        exercise_title TEXT,
        tested_on TEXT NOT NULL,
        weight_kg REAL NOT NULL CHECK(weight_kg > 0),
        created_at TEXT NOT NULL)""")


def read(conn) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(
        "SELECT id, exercise_template_id, exercise_title, tested_on, weight_kg, created_at FROM tested_maxes "
        "ORDER BY tested_on DESC, id DESC")]


def _with_use(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Mark each tested max that meets logged sets of its movement on its day, the only ones the fits use."""
    from . import rpe_history  # imported here: rpe_history -> hevy_links -> workout_saves -> lift_charts imports this module
    use = rpe_observed._usable([row for group in rpe_history.chart_sets().values() for row in group])
    return [{**row, "used": bool(rpe_observed.anchors_for(use, [row]))} for row in rows]


def rows() -> list[dict[str, Any]]:
    """The tested maxes, for the fits (anchors_for matches each to its day's workout)."""
    with closing(get_db()) as conn:
        return read(conn)


def list_all() -> list[dict[str, Any]]:
    with closing(get_db()) as conn:
        rows = read(conn)
    return _with_use(rows)


def add(exercise_template_id: str, exercise_title: str | None, tested_on: date, weight_kg: float,
        now: datetime | None = None) -> dict[str, Any]:
    """Store a tested max. Raises ValueError for a movement with no RPE chart, a future day or an impossible weight."""
    now = now or datetime.now(timezone.utc)
    if tested_on > local_today(now):
        raise ValueError("A tested max can't be dated in the future.")
    if not 0 < weight_kg <= MAX_KG:
        raise ValueError("Enter the weight you lifted.")
    with closing(get_db()) as conn, conn:
        if not rpe_assignments.read(conn, [exercise_template_id])[exercise_template_id]["group"]:
            raise ValueError("Assign this movement to an RPE chart on the Microcycles page first.")
        cursor = conn.execute(
            "INSERT INTO tested_maxes (exercise_template_id, exercise_title, tested_on, weight_kg, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (exercise_template_id, exercise_title, tested_on.isoformat(), round(weight_kg, 3), now.isoformat()))
        row = dict(conn.execute("SELECT id, exercise_template_id, exercise_title, tested_on, weight_kg, created_at "
                                "FROM tested_maxes WHERE id = ?", (cursor.lastrowid,)).fetchone())
    return _with_use([row])[0]


def remove(max_id: int) -> bool:
    with closing(get_db()) as conn, conn:
        return conn.execute("DELETE FROM tested_maxes WHERE id = ?", (max_id,)).rowcount > 0
