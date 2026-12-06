"""
set_log.py — Rackbook's own record of every set you log.

Hevy cannot store an RPE below 6 (or 6.5), so the workout posted to Hevy loses it. This keeps each set exactly as
it was entered on the log page, with the RPE as typed, so history (and later a per-lift RPE chart) can use it.
Rows are written once Hevy has accepted the workout. Weights are in kg, as typed.
"""
from __future__ import annotations

from typing import Any

from .transactions import transaction
from .database import get_db


def rows_from_entry(entry: dict[str, Any], hevy_workout_id: str | None) -> list[dict[str, Any]]:
    """One row per set of a logged workout. set_number counts from 1 within the exercise, warm-ups included."""
    rows = []
    for exercise in entry.get("exercises") or []:
        for number, s in enumerate(exercise.get("sets") or [], start=1):
            rows.append({
                "hevy_workout_id": hevy_workout_id,
                "workout_title": entry.get("title"),
                "workout_start": entry["start_time"],
                "workout_end": entry.get("end_time"),
                "exercise_template_id": exercise["exercise_template_id"],
                "exercise_title": exercise.get("title"),
                "set_number": number,
                "set_type": s.get("type") or "normal",
                "weight_kg": s.get("weight_kg"),
                "reps": s.get("reps"),
                "rpe": s.get("rpe"),
                "target_rpe": s.get("target_rpe"),
                "is_ts": 1 if s.get("ts") else 0,
            })
    return rows


def record(rows: list[dict[str, Any]], connection=None) -> None:
    if not rows:
        return
    with transaction(connection) as conn:
        conn.executemany(
            """
            INSERT INTO logged_sets (
                hevy_workout_id, workout_title, workout_start, workout_end, exercise_template_id, exercise_title,
                set_number, set_type, weight_kg, reps, rpe, is_ts, target_rpe
            ) VALUES (
                :hevy_workout_id, :workout_title, :workout_start, :workout_end, :exercise_template_id, :exercise_title,
                :set_number, :set_type, :weight_kg, :reps, :rpe, :is_ts, :target_rpe
            )
            """,
            [{"target_rpe": None, **row} for row in rows],
        )


# The real Hevy ID of a logged set's workout (ADR 0003). Logged sets are filed under the record key; an app save
# links to Hevy through workout_saves, and an older workout's record key already is its Hevy ID.
HEVY_LINK_SQL = "COALESCE(ws.hevy_workout_id, CASE WHEN ws.record_key IS NULL THEN ls.hevy_workout_id END)"


def for_exercise(exercise_template_id: str) -> list[dict[str, Any]]:
    """Every recorded set of one movement, oldest first. `hevy_link` is the workout's real Hevy ID (None if not backed up)."""
    with get_db() as conn:
        found = conn.execute(
            f"SELECT ls.*, {HEVY_LINK_SQL} AS hevy_link FROM logged_sets ls "
            "LEFT JOIN workout_saves ws ON ws.record_key = ls.hevy_workout_id "
            "WHERE ls.exercise_template_id = ? ORDER BY ls.workout_start, ls.id",
            (exercise_template_id,),
        ).fetchall()
    return [dict(r) for r in found]


def with_local_saves(entries: list[dict[str, Any]], exercise_template_id: str) -> list[dict[str, Any]]:
    """
    Hevy history plus this app's own saved sets that Hevy history does not show yet (not backed up, or not in the page
    Hevy returned), shaped like Hevy history entries. A workout already in `entries` is never added twice. Newest first.
    """
    present = {e.get("workout_id") for e in entries if e.get("workout_id")}
    extra = [{"workout_id": r["hevy_workout_id"], "workout_title": r.get("workout_title"),
              "workout_start_time": r.get("workout_start"), "workout_end_time": r.get("workout_end"),
              "exercise_template_id": r["exercise_template_id"], "set_type": r.get("set_type") or "normal",
              "weight_kg": r.get("weight_kg"), "reps": r.get("reps"), "rpe": r.get("rpe")}
             for r in for_exercise(exercise_template_id)
             if r.get("hevy_link") not in present and r["hevy_workout_id"] not in present]
    if not extra:
        return entries
    from .stress_index import parse_time
    from datetime import datetime, timezone
    floor = datetime.min.replace(tzinfo=timezone.utc)

    def started(entry):
        value = parse_time(entry.get("workout_start_time"))
        return value if value is not None and value.tzinfo is not None else floor
    return sorted([dict(e) for e in entries] + extra, key=started, reverse=True)


def for_workouts(hevy_workout_ids: list[str]) -> dict[str, list[dict[str, Any]]]:
    """Recorded sets grouped by record key, in the order they were logged (pass record keys; see hevy_links)."""
    ids = [i for i in hevy_workout_ids if i]
    if not ids:
        return {}
    with get_db() as conn:
        found = conn.execute(
            f"SELECT * FROM logged_sets WHERE hevy_workout_id IN ({','.join('?' * len(ids))}) ORDER BY id", ids
        ).fetchall()
    grouped: dict[str, list[dict[str, Any]]] = {}
    for r in found:
        grouped.setdefault(r["hevy_workout_id"], []).append(dict(r))
    return grouped


def workout_record(hevy_workout_id: str) -> dict[str, Any]:
    """
    One saved workout as this app recorded it, for the dashboard's Session Log (#198): exercises in the order they
    were done, each with its sets in order, warm-ups included, with the planned and exact RPE. Read-only; an exercise
    done in two separate places stays two entries so the order is kept.
    """
    exercises: list[dict[str, Any]] = []
    for row in for_workouts([hevy_workout_id]).get(hevy_workout_id, []):
        if not exercises or exercises[-1]["exercise_template_id"] != row["exercise_template_id"]:
            exercises.append({"exercise_template_id": row["exercise_template_id"],
                              "title": row["exercise_title"], "sets": []})
        exercises[-1]["sets"].append({key: row[key] for key in ("set_type", "weight_kg", "reps", "rpe", "target_rpe")})
    return {"recorded": bool(exercises), "exercises": exercises}


def overlay_summary_rpe(summary: dict[str, Any], local_rows: list[dict[str, Any]]) -> dict[str, Any]:
    """
    A summarized Hevy workout (workout_view.summarize_workout) with the RPEs Hevy dropped filled back in from our record.
    Matched per movement, so one movement that no longer lines up cannot hide the RPEs of the others. A movement is
    only filled when both sides hold the same sets, with the same reps and type, in the same order.
    """
    mine: dict[str, list[dict[str, Any]]] = {}
    for row in local_rows:
        mine.setdefault(row["exercise_template_id"], []).append(row)
    for exercise in summary["exercises"]:
        rows = mine.get(exercise.get("exercise_template_id")) or []
        sets = exercise["sets"]
        if len(sets) != len(rows):
            continue
        if any(s.get("reps") != r.get("reps") or (s.get("type") or "normal") != r.get("set_type")
               for s, r in zip(sets, rows)):
            continue
        for s, r in zip(sets, rows):
            if r.get("target_rpe") is not None:
                s["target_rpe"] = r["target_rpe"]
            if s.get("rpe") is None and r.get("rpe") is not None:
                s["rpe"] = r["rpe"]
    return summary


def overlay_exact_rpe(entries: list[dict[str, Any]], local_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Hevy history with the RPE Hevy could not store filled back in from our own record.

    A set's RPE is only filled when Hevy has none and we have one. Sets are matched by Hevy workout id and position
    within the workout. A workout is left exactly as Hevy has it unless both sides hold the same number of sets with
    the same reps and set type in the same order, so a mismatch can never put an RPE on the wrong set.
    """
    mine: dict[str, list[dict[str, Any]]] = {}
    for row in local_rows:
        # Match by the Hevy link: new rows are filed under the record key, not the Hevy ID.
        link = row["hevy_link"] if "hevy_link" in row else row.get("hevy_workout_id")
        if link:
            mine.setdefault(link, []).append(row)
    theirs: dict[str, list[int]] = {}
    for index, entry in enumerate(entries):
        if entry.get("workout_id") in mine:
            theirs.setdefault(entry["workout_id"], []).append(index)
    out = [dict(e) for e in entries]
    for workout_id, indexes in theirs.items():
        rows = mine[workout_id]
        if len(rows) != len(indexes):
            continue
        if any(out[i].get("reps") != r.get("reps") or (out[i].get("set_type") or "normal") != r.get("set_type")
               for i, r in zip(indexes, rows)):
            continue
        for i, r in zip(indexes, rows):
            if out[i].get("rpe") is None and r.get("rpe") is not None:
                out[i]["rpe"] = r["rpe"]
    return out
