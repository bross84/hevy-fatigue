"""Recoverable volume: hard sets per muscle group, recomputed after every session (#191/#336).

Counts, for each of the 10 muscle groups, the hard sets (working sets at RPE 7 or higher) done
in the last N training sessions, where N is the current microcycle's day count. Results are
always derived on demand from history and the current muscle splits; nothing here is stored, so
a corrected split corrects history immediately.

This is a host module: it reads logging storage read-only through rackbook.config.database_path()
and reuses rackbook's pure helpers (rackbook.weekly_call._sessions/_finished_at) and coaching's
existing session merge (local exact sets preferred over Hevy imports). It reads host exercise
mappings through the host's own SQLAlchemy session. Logging code never imports this module.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
import sqlite3

import coaching_stress
import muscle_groups
from database import ExerciseMapping
from rackbook import local_day, weekly_call
from rackbook.config import database_path

HARD_SET_RPE = 7.0
LOOKBACK_DAYS = 60
MODEL_VERSION = 'recoverable-volume-v1'


def hard_sets(sessions, credit_for, cutoff, window_size):
    """Hard-set counts per muscle group from merged sessions (oldest first), as of cutoff.

    Pure: no database access. `sessions` is what coaching._merged_sessions returns. `credit_for(title)`
    maps an exercise title to its per-muscle credit: {} for an unmapped exercise, or None for one
    marked conditioning (skipped like a conditioning set). `window_size` is the microcycle's day
    count; None or 0 means there is no microcycle to size the window from."""
    cutoff_iso = cutoff.isoformat()
    if not window_size:
        return dict(model_version=MODEL_VERSION, status='no_microcycle', cutoff=cutoff_iso,
                    window=None, muscles={}, unmapped_titles=[])

    today = local_day.local_day(cutoff)
    training_sessions = []
    for session in sessions:
        start_time = session.get('start_time')
        if start_time:
            start = coaching_stress.utc_start(start_time)
            kept = start is not None and start < cutoff
        else:
            day = local_day.local_day(session.get('date'))
            kept = day is not None and day < today
        if not kept:
            continue
        working = []
        for s in session.get('sets', []):
            if s['role'] == 'warmup' or s['conditioning']:
                continue
            credit = credit_for(s['title'])
            if credit is None:
                continue
            working.append((s, credit))
        if working:
            training_sessions.append(dict(id=session['id'], date=session['date'], working=working))

    window = training_sessions[-window_size:]
    stats = {muscle: dict(credited_sets=0, sets_without_rpe=0, hard_credit=0.0, all_credit=0.0)
             for muscle in muscle_groups.MUSCLE_GROUPS}
    unmapped_titles = set()
    for entry in window:
        for s, credit in entry['working']:
            if not credit:
                unmapped_titles.add(s['title'])
                continue
            has_rpe = s['actual_rpe'] is not None and s.get('rpe_source') != 'copied_target'
            hard = has_rpe and s['actual_rpe'] >= HARD_SET_RPE
            for muscle, value in credit.items():
                row = stats[muscle]
                row['credited_sets'] += 1
                if not has_rpe:
                    row['sets_without_rpe'] += 1
                if hard:
                    row['hard_credit'] += value
                row['all_credit'] += value

    muscles = {}
    for muscle in muscle_groups.MUSCLE_GROUPS:
        row = stats[muscle]
        # Never mix the two counting methods within one muscle.
        if row['sets_without_rpe'] * 2 > row['credited_sets']:
            method, count = 'all_sets_rpe_missing', row['all_credit']
        else:
            method, count = 'rpe_7_plus', row['hard_credit']
        muscles[muscle] = dict(hard_sets=count, method=method,
                                credited_sets=row['credited_sets'], sets_without_rpe=row['sets_without_rpe'])

    return dict(model_version=MODEL_VERSION, status='ok', cutoff=cutoff_iso,
                window=dict(size=window_size, session_count=len(window),
                            sessions=[dict(id=e['id'], date=e['date']) for e in window]),
                muscles=muscles, unmapped_titles=sorted(unmapped_titles))


def window_size():
    """(N, source): the active microcycle's day count ('active'), else the most recently finished
    one's ('latest_finished'), else (None, None). N is the microcycle's day count, not replayed
    historically."""
    try:
        with closing(sqlite3.connect(database_path().as_uri() + '?mode=ro', uri=True, timeout=2)) as conn:
            conn.row_factory = sqlite3.Row
            active = conn.execute('SELECT * FROM mesocycles WHERE active = 1 AND archived = 0').fetchone()
            if active is not None:
                sessions = weekly_call._sessions(active)
                if sessions:
                    return len(sessions), 'active'
            best = None
            for row in conn.execute('SELECT * FROM mesocycles WHERE archived = 0').fetchall():
                finished = weekly_call._finished_at(conn, row)
                if finished and (best is None or finished > best[0]):
                    best = (finished, row)
            if best is not None:
                return len(weekly_call._sessions(best[1])), 'latest_finished'
            return None, None
    except (sqlite3.Error, OSError):
        return None, None


def credit_lookup(db, titles):
    """A credit_for(title) function from the host's saved muscle splits, falling back to Hevy's
    own stored muscles when none is saved (#342). Cached per title."""
    mappings = {m.exercise_title.strip().lower(): m for m in db.query(ExerciseMapping).all()}
    hevy = muscle_groups.hevy_muscle_lookup_by_title(titles)
    cache = {}

    def credit_for(title):
        key = (title or '').strip().lower()
        if key in cache:
            return cache[key]
        mapping = mappings.get(key)
        if mapping is not None and mapping.is_conditioning:
            credit = None
        else:
            pcts = muscle_groups.pcts_from_mapping(mapping)
            primary, others = hevy.get(key, (None, []))
            if muscle_groups.classify_split(pcts, primary, others) == 'set':
                credit = muscle_groups.set_credit(pcts)
            else:
                credit = muscle_groups.fallback_credit(primary, others)
        cache[key] = credit
        return credit

    return credit_for


def recoverable_volume(db, *, cutoff=None):
    """Hard-set counts per muscle group, derived fresh from history and the current splits."""
    cutoff = cutoff or datetime.now(timezone.utc)
    today = local_day.local_day(cutoff)
    start = today - timedelta(days=LOOKBACK_DAYS)
    n, source = window_size()

    import coaching  # avoid a top-level cycle: coaching imports this module (#341).

    local = dict(sets=[], reviews=[])
    try:
        with closing(sqlite3.connect(database_path().as_uri() + '?mode=ro', uri=True, timeout=2)) as conn:
            conn.row_factory = sqlite3.Row
            local_day.register(conn)
            conn.execute('BEGIN')
            coaching._read_local_sessions(conn, start, today, local)
    except (sqlite3.Error, OSError):
        local = dict(sets=[], reviews=[])

    sessions = coaching._merged_sessions(db, start, today, local)
    titles = sorted({s['title'] for session in sessions for s in session['sets']})
    credit_for = credit_lookup(db, titles)

    result = hard_sets(sessions, credit_for, cutoff, n)
    if result['window'] is not None:
        result['window']['source'] = source
    return result
