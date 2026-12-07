"""The Hevy backup switch (ADR 0003, Phase 3): On, Paused or Off.

Saving always happens here first. The switch only controls the Hevy side:
  on      copies are sent to Hevy in the background and Hevy changes are imported (the default)
  paused  nothing is sent or imported; the queue is kept and resumes when switched back on
  off     no backup and no import; the queue is kept so switching back on resumes it
The mode is stored in the logging database (app_settings). The host reads it only through training_integration.
"""
from __future__ import annotations

from contextlib import closing

from fastapi import HTTPException

from .database import get_db

KEY = 'hevy_backup_mode'
MODES = ('on', 'paused', 'off')
LABELS = {'on': 'On', 'paused': 'Paused', 'off': 'Off'}


def get():
    with closing(get_db()) as conn:
        row = conn.execute('SELECT value FROM app_settings WHERE key=?', (KEY,)).fetchone()
    return row[0] if row and row[0] in MODES else 'on'


def is_on():
    return get() == 'on'


def require_on(action):
    """Manual Hevy taps (Check Hevy, Send again) are blocked while the switch is not On."""
    mode = get()
    if mode != 'on':
        raise HTTPException(409, f'Hevy backup is {mode}. Switch it On in Settings to {action}.')


def counts():
    """How many backups wait, need a check or were rejected, across workouts and new exercises."""
    out = {'queued': 0, 'needs_check': 0, 'rejected': 0}
    queries = (
        "SELECT backup_state, COUNT(*) FROM workout_saves WHERE state='complete' AND archived_at IS NULL "
        "AND backup_state IN ('queued','sending','off','needs_check','rejected') GROUP BY backup_state",
        "SELECT backup_state, COUNT(*) FROM exercise_creations WHERE local_keyed=1 "
        "AND backup_state IN ('queued','sending','off','needs_check','rejected') GROUP BY backup_state",
    )
    with closing(get_db()) as conn:
        for sql in queries:
            for state, n in conn.execute(sql):
                key = state if state in ('needs_check', 'rejected') else 'queued'
                out[key] += n
    return out


def status():
    from .hevy_backup import writes_enabled
    return {'mode': get(), **counts(), 'writes_enabled': writes_enabled()}


def set_mode(mode):
    if mode not in MODES:
        raise HTTPException(422, 'Mode must be on, paused or off.')
    with closing(get_db()) as conn, conn:
        conn.execute('INSERT INTO app_settings(key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                     (KEY, mode))
    if mode == 'on':
        from . import hevy_backup
        hevy_backup.wake()
    return status()
