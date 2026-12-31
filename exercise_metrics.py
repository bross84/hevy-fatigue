"""Descriptive load trends for the Exercises tab."""
from datetime import timedelta
from itertools import groupby, islice
from math import isfinite
from statistics import median

from coaching_progress import DECLINE_PCT, NOISE_PCT
import bodyweight_load
from database import WorkoutLog, WorkoutSession
from rpe_table import calculate_e1rm

SESSIONS_PER_GROUP = 2
TREND_LOOKBACK_DAYS = 90


def trend_window_start(today):
    return today - timedelta(days=TREND_LOOKBACK_DAYS)


def _latest_working_loads(ordered_sessions, exercise_id, start, end):
    for session in reversed(ordered_sessions):
        if not start <= session['date'] <= end:
            continue
        weights = [s['weight_kg'] for s in session['sets']
                   if s['exercise_id'].casefold() == exercise_id
                   and s['role'] != 'warmup' and not s.get('conditioning')
                   and s['reps'] is not None and s['reps'] > 0
                   and s['weight_kg'] is not None and isfinite(s['weight_kg']) and s['weight_kg'] > 0]
        if weights:
            yield max(weights)


def _compare_latest(values, *, rise=0, drop=0):
    required = 2 * SESSIONS_PER_GROUP
    points = list(islice(values, required))
    result = dict(status='insufficient_evidence', change_pct=None,
                  eligible_sessions=len(points), sessions_per_group=SESSIONS_PER_GROUP,
                  lookback_days=TREND_LOOKBACK_DAYS)
    if len(points) == required:
        now = median(points[:SESSIONS_PER_GROUP])
        before = median(points[SESSIONS_PER_GROUP:])
        change = (now - before) / before * 100
        classification = round(change, 6)
        status = 'flat'
        if change > 0 and classification >= rise:
            status = 'progressing'
        elif change < 0 and classification <= -drop:
            status = 'declining'
        result.update(status=status, change_pct=change)
    return result


def load_trend(ordered_sessions, exercise_id, today):
    """Compare the heaviest working load from each of the latest four sessions."""
    return _compare_latest(_latest_working_loads(
        ordered_sessions, exercise_id.casefold(), str(trend_window_start(today)), str(today)
    ))


def best_session_e1rm(sets, load=None):
    """Use the same session estimate in the movement chart and the Exercises badge.
    `load(row)` gives the weight a set counts as when that differs from the logged one (#392)."""
    estimates = (calculate_e1rm(load(row) if load else row.weight_lbs, row.reps, row.rpe, row.rir) for row in sets)
    best = max((value for value in estimates if value is not None), default=None)
    return round(best, 1) if best is not None else None


def _latest_e1rm_estimates(db, exercise_id, today, loads=None):
    loads = loads or bodyweight_load.current(db)
    load = lambda r: loads.load(r.exercise_title, r.weight_lbs, r.workout_date, r.workout_id, exercise_id)
    rows = (db.query(WorkoutLog.workout_id, WorkoutLog.weight_lbs, WorkoutLog.reps, WorkoutLog.rpe, WorkoutLog.rir,
                     WorkoutLog.exercise_title, WorkoutSession.workout_date)
            .join(WorkoutSession, WorkoutLog.workout_id == WorkoutSession.hevy_workout_id)
            .filter(WorkoutLog.exercise_id.collate('NOCASE') == exercise_id,
                    WorkoutSession.verification_status == 'verified',
                    WorkoutSession.workout_date.between(trend_window_start(today), today))
            .order_by(WorkoutSession.workout_date.desc(), WorkoutLog.workout_id.desc()))
    for _, sets in groupby(rows, key=lambda row: row.workout_id):
        estimate = best_session_e1rm(sets, load)
        if estimate is not None and isfinite(estimate) and estimate > 0:
            yield estimate


def e1rm_trend(db, exercise_id, today, loads=None):
    return _compare_latest(_latest_e1rm_estimates(db, exercise_id, today, loads), rise=NOISE_PCT, drop=DECLINE_PCT)
