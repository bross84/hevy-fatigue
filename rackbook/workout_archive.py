"""Archive and restore for app-saved workouts (ADR 0003), logging database only.

Archiving moves the workout's logged sets into the save's `archive_snapshot` so per-lift history and stress ignore
them. Session RPE, review, check-ins, soreness, training max and microcycle completion stay as the history of what
happened. The dashboard's own copy is archived by training_integration.
"""
from __future__ import annotations

from contextlib import closing
import json

from fastapi import HTTPException

from .database import get_db
from . import set_log, workout_saves

REASONS = ('deleted_in_hevy', 'deleted_here')


def _save(conn, record_key):
    row = conn.execute('SELECT * FROM workout_saves WHERE record_key=?', (record_key,)).fetchone()
    return dict(row) if row else None


def title_of(row):
    try:
        return json.loads(row['hevy_payload'])['workout']['title']
    except (KeyError, TypeError, ValueError):
        return None


def archive(record_key, reason):
    """Move an app-saved workout out of lists, charts and stress. Returns the save row, or None if it is not an app save."""
    if reason not in REASONS:
        raise ValueError('Unknown archive reason.')
    with closing(get_db()) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        row = _save(conn, record_key)
        if row is None or row['archived_at']:
            return row
        sets = [dict(r) for r in conn.execute('SELECT * FROM logged_sets WHERE hevy_workout_id=? ORDER BY id', (record_key,))]
        conn.execute('DELETE FROM logged_sets WHERE hevy_workout_id=?', (record_key,))
        pending = 1 if reason == 'deleted_here' and row['hevy_workout_id'] else 0
        conn.execute('UPDATE workout_saves SET archived_at=?,archive_reason=?,archive_snapshot=?,hevy_delete_pending=?,updated_at=? '
                     'WHERE record_key=?', (workout_saves.now(), reason, json.dumps(sets), pending, workout_saves.now(), record_key))
        return row


def clear_delete_pending(record_key):
    """The athlete deleted the Hevy copy by hand (Hevy's feed told us): nothing more to do."""
    with closing(get_db()) as conn, conn:
        conn.execute('UPDATE workout_saves SET hevy_delete_pending=0,updated_at=? WHERE record_key=?', (workout_saves.now(), record_key))


def restore(record_key):
    """Put an archived app-saved workout back. Returns the save row as it was before."""
    with closing(get_db()) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        row = _save(conn, record_key)
        if row is None or not row['archived_at']:
            raise HTTPException(404, 'No archived workout with that key.')
        sets = json.loads(row['archive_snapshot'] or '[]')
        conn.execute('DELETE FROM logged_sets WHERE hevy_workout_id=?', (record_key,))
        set_log.record([{k: v for k, v in s.items() if k not in ('id', 'recorded_at')} for s in sets], connection=conn)
        fields = {'archived_at': None, 'archive_reason': None, 'archive_snapshot': None, 'hevy_delete_pending': 0}
        if row['archive_reason'] == 'deleted_in_hevy' and row['hevy_workout_id']:
            # The Hevy copy is gone: the old link is history and the worker makes a new copy (the athlete's tap).
            previous = json.loads(row['previous_hevy_ids'] or '[]') + [row['hevy_workout_id']]
            fields.update(previous_hevy_ids=json.dumps(previous), hevy_workout_id=None, backed_up_revision=None, sent_hash=None,
                          backup_state='queued', backup_error=None, backup_attempts=0, lookup_attempts=0,
                          next_backup_at=workout_saves.now(), sync_note='Restored after being deleted in Hevy.')
        elif row['hevy_workout_id'] and (row['local_revision'] or 1) > (row['backed_up_revision'] or 0):
            fields.update(backup_state='queued', next_backup_at=workout_saves.now())
        elif not row['hevy_workout_id'] and row['backup_state'] in ('queued', 'off'):
            fields.update(next_backup_at=workout_saves.now())
        names = ', '.join(f'{k}=?' for k in fields)
        conn.execute(f'UPDATE workout_saves SET {names},updated_at=? WHERE record_key=?', (*fields.values(), workout_saves.now(), record_key))
    try:
        from . import hevy_backup
        hevy_backup.wake()
    except Exception:
        pass
    return row


def list_archived():
    """Archived app-saved workouts, newest archive first (titles and dates only)."""
    with closing(get_db()) as conn:
        rows = [dict(r) for r in conn.execute('SELECT * FROM workout_saves WHERE archived_at IS NOT NULL ORDER BY archived_at DESC')]
    out = []
    for row in rows:
        try:
            body = json.loads(row['hevy_payload'])['workout']
        except (KeyError, TypeError, ValueError):
            body = {}
        out.append({'key': row['record_key'], 'title': body.get('title'), 'date': (body.get('start_time') or '')[:10],
                    'reason': row['archive_reason'], 'archived_at': row['archived_at'],
                    'hevy_delete_pending': bool(row['hevy_delete_pending']), 'hevy_workout_id': row['hevy_workout_id'],
                    'source': 'app'})
    return out
