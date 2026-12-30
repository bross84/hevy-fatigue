"""Host-side archive of deleted workouts (ADR 0003).

A workout's session row and set rows are snapshotted to JSON in `archived_workouts` and removed from the live
tables, so no stress, list or chart query needs to know about archiving. Restoring puts them back.
Callers commit; each function leaves the session uncommitted so it can share a transaction with other work.
"""
from __future__ import annotations

import json
from datetime import date, datetime

from sqlalchemy import Date, DateTime

from database import ArchivedWorkout, WorkoutLog, WorkoutSession


def _dump(row):
    out = {}
    for column in row.__table__.columns:
        value = getattr(row, column.name)
        out[column.name] = value.isoformat() if isinstance(value, (date, datetime)) else value
    return out


def _load(model, data):
    values = {}
    for column in model.__table__.columns:
        if column.name not in data:
            continue
        value = data[column.name]
        if value is not None and isinstance(column.type, DateTime):
            value = datetime.fromisoformat(value)
        elif value is not None and isinstance(column.type, Date):
            value = date.fromisoformat(value)
        values[column.name] = value
    return model(**values)


def snapshot_all(db):
    """{record key: {'session': ..., 'logs': [...]}} for every live workout, so a rebuild can put back what it misses."""
    out = {s.hevy_workout_id: {'session': _dump(s), 'logs': []} for s in db.query(WorkoutSession).all()}
    for log in db.query(WorkoutLog).order_by(WorkoutLog.id).all():
        if log.workout_id in out:
            out[log.workout_id]['logs'].append(_dump(log))
    return out


def put_back(db, saved):
    """Re-insert one workout from snapshot_all. The caller commits."""
    db.add(_load(WorkoutSession, {k: v for k, v in saved['session'].items() if k != 'id'}))
    for log in saved['logs']:
        db.add(_load(WorkoutLog, {k: v for k, v in log.items() if k != 'id'}))
    db.flush()


def is_archived(db, workout_id):
    """True when an archived row holds this Hevy ID or record key, so an import never brings it back."""
    if not workout_id:
        return False
    return db.query(ArchivedWorkout.id).filter(
        (ArchivedWorkout.hevy_workout_id == workout_id) | (ArchivedWorkout.workout_key == workout_id)).first() is not None


def archive(db, key, reason, hevy_id=None):
    """Snapshot and remove one workout. Returns the ArchivedWorkout, or None if the dashboard has no rows for it."""
    session = db.query(WorkoutSession).filter(WorkoutSession.hevy_workout_id == key).first()
    if session is None:
        return None
    logs = db.query(WorkoutLog).filter(WorkoutLog.workout_id == key).order_by(WorkoutLog.id).all()
    archived = ArchivedWorkout(workout_key=key, hevy_workout_id=hevy_id, reason=reason,
                               session_json=json.dumps(_dump(session)), logs_json=json.dumps([_dump(r) for r in logs]))
    db.add(archived)
    db.query(WorkoutLog).filter(WorkoutLog.workout_id == key).delete(synchronize_session=False)
    db.query(WorkoutSession).filter(WorkoutSession.hevy_workout_id == key).delete(synchronize_session=False)
    db.flush()
    return archived


def restore(db, key):
    """Put the newest archived copy of a workout back. Returns (key, reason) or None if nothing is archived under it."""
    archived = db.query(ArchivedWorkout).filter(ArchivedWorkout.workout_key == key).order_by(ArchivedWorkout.id.desc()).first()
    if archived is None:
        return None
    session = json.loads(archived.session_json)
    session.pop('id', None)
    if archived.reason == 'deleted_in_hevy':
        # Hevy no longer has it. Mark it so the dashboard can say "not in Hevy"; an app-saved workout stays 'app'.
        if session.get('source', 'hevy') == 'hevy':
            session['source'] = 'hevy_deleted'
    db.query(WorkoutLog).filter(WorkoutLog.workout_id == key).delete(synchronize_session=False)
    db.query(WorkoutSession).filter(WorkoutSession.hevy_workout_id == key).delete(synchronize_session=False)
    db.add(_load(WorkoutSession, session))
    for log in json.loads(archived.logs_json):
        log.pop('id', None)
        db.add(_load(WorkoutLog, log))
    reason = archived.reason
    db.query(ArchivedWorkout).filter(ArchivedWorkout.workout_key == key).delete(synchronize_session=False)
    db.flush()
    return key, reason


def list_archived(db):
    out = []
    for row in db.query(ArchivedWorkout).order_by(ArchivedWorkout.archived_at.desc(), ArchivedWorkout.id.desc()).all():
        session = json.loads(row.session_json)
        out.append({'key': row.workout_key, 'title': session.get('workout_title'), 'date': (session.get('workout_date') or '')[:10],
                    'reason': row.reason, 'archived_at': row.archived_at.isoformat(), 'hevy_workout_id': row.hevy_workout_id,
                    'source': session.get('source') or 'hevy'})
    return out
