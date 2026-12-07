"""Host side of the logging app's local reads (ADR 0003, Phase 3).

The logging app shows Recent workouts and exercise history from this server's own data. Workouts saved by the app
live in logging storage; workouts that only ever came from Hevy live in the host tables (WorkoutSession/WorkoutLog).
This module reads the second kind, shaped like Hevy's own records, and is registered with the logging app at startup
(training_integration.enable) so the logging code never imports host internals. Read-only; no Hevy calls.

Warm-up sets are not imported by the host, so a Hevy-only workout shows working sets only.
"""
from __future__ import annotations

from datetime import datetime

from database import SessionLocal, WorkoutLog, WorkoutSession

LB_PER_KG = 2.20462


def _kg(lbs):
    return round(lbs / LB_PER_KG, 3) if lbs else None


def _rpe(row):
    if row.rpe is not None:
        return row.rpe
    return 10 - row.rir if row.rir is not None else None


def _iso(value, fallback=None):
    if isinstance(value, datetime):
        return value.isoformat() + ('' if value.tzinfo else 'Z')
    return fallback


def _day_start(session):
    return session.workout_date.isoformat() + 'T00:00:00Z'


def workouts(limit):
    """The newest `limit` Hevy-only workouts (not saved by this app), as Hevy-shaped workouts, newest first."""
    with SessionLocal() as db:
        sessions = (db.query(WorkoutSession).filter(WorkoutSession.source != 'app')
                    .order_by(WorkoutSession.workout_date.desc(), WorkoutSession.start_time.desc(), WorkoutSession.id.desc())
                    .limit(limit).all())
        ids = [s.hevy_workout_id for s in sessions]
        rows = (db.query(WorkoutLog).filter(WorkoutLog.workout_id.in_(ids)).order_by(WorkoutLog.id).all() if ids else [])
        by_workout = {}
        for row in rows:
            by_workout.setdefault(row.workout_id, []).append(row)
        out = []
        for s in sessions:
            exercises, order = {}, []
            for row in sorted(by_workout.get(s.hevy_workout_id, []), key=lambda r: (r.set_number if r.set_number is not None else 0, r.id)):
                key = (row.exercise_id, row.exercise_title)
                if key not in exercises:
                    exercises[key] = {'title': row.exercise_title, 'exercise_template_id': row.exercise_id,
                                      'notes': row.notes, 'index': len(order), 'sets': []}
                    order.append(key)
                exercises[key]['sets'].append({'index': row.set_number if row.set_number is not None else len(exercises[key]['sets']),
                                               'type': 'normal', 'weight_kg': _kg(row.weight_lbs), 'reps': row.reps, 'rpe': _rpe(row)})
            out.append({'id': s.hevy_workout_id, 'title': s.workout_title or 'Workout', 'description': s.description,
                        'start_time': _iso(s.start_time, _day_start(s)), 'end_time': _iso(s.end_time),
                        'exercises': [exercises[k] for k in order]})
        return out


def exercise_history(hevy_ids):
    """Working sets of an exercise from Hevy-only workouts, as Hevy exercise-history rows, newest first."""
    ids = [i for i in hevy_ids if i]
    if not ids:
        return []
    with SessionLocal() as db:
        found = (db.query(WorkoutLog, WorkoutSession)
                 .join(WorkoutSession, WorkoutLog.workout_id == WorkoutSession.hevy_workout_id)
                 .filter(WorkoutLog.exercise_id.in_(ids), WorkoutSession.source != 'app')
                 .order_by(WorkoutSession.workout_date.desc(), WorkoutSession.start_time.desc(), WorkoutLog.set_number).all())
        return [{'workout_id': s.hevy_workout_id, 'workout_title': s.workout_title,
                 'workout_start_time': _iso(s.start_time, _day_start(s)), 'workout_end_time': _iso(s.end_time),
                 'exercise_template_id': r.exercise_id, 'set_type': 'normal',
                 'weight_kg': _kg(r.weight_lbs), 'reps': r.reps, 'rpe': _rpe(r)} for r, s in found]
