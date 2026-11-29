"""Descriptive load trends for the Exercises tab."""
from datetime import date, timedelta
from math import isfinite
from statistics import median

from coaching_progress import PERIOD_DAYS, history_start

MIN_LOAD_SESSIONS = 2


def load_trend(sessions, exercise_id, today):
    """Compare the median of each period's heaviest working load per session."""
    first = history_start(today)
    boundary = today - timedelta(days=PERIOD_DAYS - 1)
    exercise_id = exercise_id.casefold()
    recent, previous = [], []
    for session in sessions:
        day = date.fromisoformat(session['date'])
        if not first <= day <= today:
            continue
        weights = [s['weight_kg'] for s in session['sets']
                   if s['exercise_id'].casefold() == exercise_id
                   and s['role'] != 'warmup' and not s.get('conditioning')
                   and s['reps'] is not None and s['reps'] > 0
                   and s['weight_kg'] is not None and isfinite(s['weight_kg']) and s['weight_kg'] > 0]
        if weights:
            (recent if day >= boundary else previous).append(max(weights))

    result = dict(status='insufficient_evidence', change_pct=None, period_days=PERIOD_DAYS,
                  recent_sessions=len(recent), previous_sessions=len(previous), minimum_sessions=MIN_LOAD_SESSIONS)
    if min(len(recent), len(previous)) >= MIN_LOAD_SESSIONS:
        now, before = median(recent), median(previous)
        status = 'progressing' if now > before else 'declining' if now < before else 'flat'
        result.update(status=status, change_pct=(now / before - 1) * 100)
    return result
