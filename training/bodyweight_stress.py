"""Bodyweight sets for the training stress index (#394). Pure: no database or network access."""
from __future__ import annotations

from .local_day import local_day
from .strength_score import weight_on

MAX_AGE_DAYS = 15


def prepare(sets, kind, smoothed, *, start=None):
    """Copies of `sets` with the load each one counts as; `sets` itself when `kind` is None.

    kind: 'added', 'assisted', 'partial' (reps and RPE alone) or None (not a bodyweight exercise).
    smoothed: rows from strength_score.smooth_body_weight. start: when sets with no start time of their own began.
    """
    from .stress_index import parse_time
    if kind is None:
        return sets
    out = []
    for s in sets:
        at = parse_time(s.get("workout_start_time") or start)
        body = None
        if at is not None and kind in ("added", "assisted"):
            body = weight_on(smoothed, str(local_day(at)), MAX_AGE_DAYS)
        logged = s.get("weight_kg") or 0
        load = None
        if body is not None and kind == "added":
            load = body + logged
        elif body is not None and logged > 0:
            load = body - logged
        out.append(dict(s, weight_kg=load if load is not None and load > 0 else None, bodyweight=True))
    return out
