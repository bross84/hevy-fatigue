"""Local reads for the logging app (ADR 0003, Phase 3): Recent workouts and exercise history without calling Hevy.

Workouts saved by this app are read from logging storage. Workouts that only ever came from Hevy are read through a
provider the host registers at startup (host_history.py), so logging never imports host internals. With no host
(standalone logging) there is no provider and only the app's own saves appear.
"""
from __future__ import annotations

from contextlib import closing
from typing import Any

from .storage import get_db
from . import local_exercises
from .workout_view import _parse_time

_provider = None


def register(provider):
    global _provider
    _provider = provider


def _host_workouts(limit):
    if _provider is None:
        return []
    try:
        return _provider.workouts(limit)
    except Exception:
        import logging
        logging.getLogger(__name__).error('Could not read Hevy-only workouts from the dashboard data')
        return []


def _linked_hevy_ids():
    with closing(get_db()) as conn:
        return {r[0] for r in conn.execute('SELECT hevy_workout_id FROM workout_saves WHERE hevy_workout_id IS NOT NULL')}


def _app_saves():
    """Hevy-shaped copies of every workout this app recorded, from its own sets (exact RPE and warm-ups included).
    Keyed by record key. Archived (deleted) saves are left out."""
    with closing(get_db()) as conn:
        rows = conn.execute(
            "SELECT ls.* FROM logged_sets ls LEFT JOIN workout_saves ws ON ws.record_key = ls.hevy_workout_id "
            "WHERE ls.hevy_workout_id IS NOT NULL AND ws.archived_at IS NULL ORDER BY ls.hevy_workout_id, ls.id").fetchall()
    out, current = [], None
    for r in rows:
        if current is None or current['id'] != r['hevy_workout_id']:
            current = {'id': r['hevy_workout_id'], 'title': r['workout_title'] or 'Workout', 'description': None,
                       'start_time': r['workout_start'], 'end_time': r['workout_end'], 'exercises': []}
            out.append(current)
        exercises = current['exercises']
        if not exercises or exercises[-1]['exercise_template_id'] != r['exercise_template_id']:
            exercises.append({'title': r['exercise_title'], 'exercise_template_id': r['exercise_template_id'],
                              'notes': None, 'index': len(exercises), 'sets': []})
        exercises[-1]['sets'].append({'index': r['set_number'], 'type': r['set_type'], 'weight_kg': r['weight_kg'],
                                      'reps': r['reps'], 'rpe': r['rpe'], 'target_rpe': r['target_rpe'] if 'target_rpe' in r.keys() else None})
    return out


def _started(workout):
    from datetime import datetime, timezone
    value = _parse_time(workout.get('start_time'))
    if value is None:
        return datetime.min.replace(tzinfo=timezone.utc)
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def recent_workouts(page: int, page_size: int) -> dict[str, Any]:
    """One page of saved workouts, newest first: app saves plus Hevy-only history. Raw Hevy-shaped, keyed by record key."""
    need = page * page_size
    app = sorted(_app_saves(), key=_started, reverse=True)
    hidden = _linked_hevy_ids() | {w['id'] for w in app}  # a Hevy copy of a workout recorded here is shown once
    theirs = [w for w in _host_workouts(need + len(hidden) + 1) if w.get('id') not in hidden]  # one extra: is there another page?
    # A Hevy-only workout's exercise IDs may belong to an exercise made here since: file them under the record key.
    with closing(get_db()) as conn:
        for w in theirs:
            for ex in w.get('exercises') or []:
                if ex.get('exercise_template_id'):
                    ex['exercise_template_id'] = local_exercises.key_for_hevy_id(conn, ex['exercise_template_id'])
    merged = sorted(app[:need + 1] + theirs[:need + 1], key=_started, reverse=True)
    window = merged[(page - 1) * page_size: page * page_size]
    # Page count counts what the sources hold; the host list is only fetched as deep as this page needs.
    more = len(merged) > page * page_size
    return {'page': page, 'page_count': page if not more else page + 1, 'workouts': window}


def hevy_only_history(template_id: str) -> list[dict[str, Any]]:
    """Hevy-shaped exercise history rows for a record key from Hevy-only workouts (newest first)."""
    if _provider is None:
        return []
    with closing(get_db()) as conn:
        hevy_id = local_exercises.hevy_id_for_key(conn, template_id)
    ids = {template_id}
    if hevy_id:
        ids.add(hevy_id)
    try:
        rows = _provider.exercise_history(sorted(ids))
    except Exception:
        import logging
        logging.getLogger(__name__).error('Could not read Hevy-only history from the dashboard data')
        return []
    linked = _linked_hevy_ids()
    return [dict(r, exercise_template_id=template_id) for r in rows if r.get('workout_id') not in linked]


def bodyweight_kind(template_id: str, title: str | None = None) -> str | None:
    """The training-stress rule for an exercise record key (#394): 'added', 'assisted', 'partial' or None. Without
    the host's answer, a library bodyweight exercise is 'partial' (reps and RPE alone)."""
    with closing(get_db()) as conn:
        titles = local_exercises.bodyweight_titles(conn)
        hevy_id = local_exercises.hevy_id_for_key(conn, template_id)
    library = titles.get(template_id.upper())
    fallback = 'partial' if library is not None else None
    if _provider is None:
        return fallback
    ids = [template_id] + ([hevy_id] if hevy_id and hevy_id != template_id else [])
    try:
        return _provider.bodyweight_kind(ids, library or title)
    except Exception:
        import logging
        logging.getLogger(__name__).error('Could not read the bodyweight rule from the dashboard data')
        return fallback


def muscle_split_status(titles: list[str]) -> dict[str, str]:
    """{'title lowercased': 'set'|'fallback'|'unmapped'} from the host's exercise mapping
    cards (#342), for the microcycle-setup missing-split note. Empty with no host registered
    (standalone logging), so the caller shows no note at all."""
    if _provider is None:
        return {}
    try:
        return _provider.mapping_status(titles)
    except Exception:
        import logging
        logging.getLogger(__name__).error('Could not read muscle-split status from the dashboard data')
        return {}
