"""Hevy backup for exercises made in the app (ADR 0003, Phase 2).

An exercise is saved here first and is usable at once under its local ID. This worker later adds the Hevy copy.
Same rules as the workout backup (hevy_backup.py): the create is claimed (`sending`) and committed before Hevy is
called, an uncertain result becomes `needs_check`, and nothing is ever posted again automatically. A look in Hevy is
read-only and links only on exactly one full match. Hevy has no way to update or delete an exercise template, so a
backup is create-only: a rename here changes only this app's name and Hevy keeps the original.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import logging
import sqlite3
import threading

import httpx
from fastapi import HTTPException

from .database import get_db
from .hevy_client import CreatedWithoutId, WorkoutNotSent
from . import local_exercises, hevy_mode
from .workout_saves import rejection_reason

logger = logging.getLogger(__name__)

BACKOFF_MINUTES = (1, 5, 15, 60)
LOOKUP_DELAY_MINUTES = (1, 10, 60, 60)
MAX_AUTO_LOOKUPS = 5
REJECTED_CODES = (400, 401, 403, 404, 405, 413, 415, 422)

_lock = threading.Lock()


def writes_enabled():
    from .exercise_creation import writes_enabled as enabled
    return enabled()


def wake():
    try:
        from . import hevy_backup
        hevy_backup.wake()
    except Exception:
        pass


def _now(now=None):
    return now or datetime.now(timezone.utc)


def _iso(value):
    return value.isoformat()


def _backoff(attempts, now):
    return _iso(now + timedelta(minutes=BACKOFF_MINUTES[min(max(attempts - 1, 0), len(BACKOFF_MINUTES) - 1)]))


def _update(identity, **fields):
    names = ', '.join(f'{name}=?' for name in fields)
    with closing(get_db()) as conn, conn:
        conn.execute(f'UPDATE exercise_creations SET {names} WHERE id=?', (*fields.values(), identity))


def _row(identity):
    with closing(get_db()) as conn:
        row = conn.execute('SELECT * FROM exercise_creations WHERE id=?', (str(identity),)).fetchone()
    if row is None:
        raise HTTPException(404, 'Creation attempt not found.')
    return dict(row)


def _due(now):
    with closing(get_db()) as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM exercise_creations WHERE local_keyed=1 AND next_backup_at IS NOT NULL AND next_backup_at<=? "
            "AND backup_state IN ('queued','needs_check') ORDER BY next_backup_at", (_iso(now),))]


def _body(row):
    return json.loads(row['payload'])


def _template(body):
    """The Hevy exercise template to send: the frozen intent without the local-only source."""
    return {k: v for k, v in body.items() if k != 'source_id'}


# ── Link ───────────────────────────────────────────────────────────────────────

def link(identity, hevy_id):
    """Record that Hevy has this exercise. Records stay filed under the local ID; the Hevy copy that a catalog
    sync may already have put in the picker is folded away. Returns False if that Hevy exercise is another's."""
    hevy_id = str(hevy_id)
    try:
        with closing(get_db()) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            other = conn.execute('SELECT 1 FROM local_exercises WHERE hevy_id=? AND id<>? AND origin=?', (hevy_id, str(identity), 'app')).fetchone()
            if other:
                return False
            local_exercises.link_hevy(conn, identity, hevy_id)
            # Records use the local ID, so the Hevy-ID picker entry would only duplicate it.
            conn.execute('DELETE FROM hevy_exercise_cache WHERE id=?', (hevy_id,))
            conn.execute("UPDATE exercise_creations SET remote_id=?,backup_state='backed_up',backup_error=NULL,backup_attempts=0,"
                         "next_backup_at=NULL WHERE id=?", (hevy_id, str(identity)))
    except sqlite3.IntegrityError:
        return False
    return True


# ── Create ─────────────────────────────────────────────────────────────────────

def _matches(row, catalog, before):
    body = _body(row)
    return [e for e in catalog if str(e['id']) not in before and e.get('is_custom') is True
            and e.get('title') == body['title'] and e.get('type') == body['exercise_type']
            and e.get('equipment') == body['equipment_category'] and e.get('primary_muscle_group') == body['muscle_group']
            and sorted(e.get('secondary_muscle_groups') or []) == sorted(body['other_muscles'])]


def _create(row, client_factory, now):
    identity = row['id']
    if not writes_enabled():
        _update(identity, backup_state='off', backup_error='Hevy backup is off', next_backup_at=None)
        return 'off'
    attempts = row['backup_attempts'] + 1
    try:
        client = client_factory()
    except Exception:
        _update(identity, backup_error='Add the Hevy key in Settings', backup_attempts=attempts, next_backup_at=_backoff(attempts, now))
        return 'no_credentials'
    body = _body(row)
    try:
        # Read-only, before the write: the catalog as it stands, so a later look can never claim an older exercise.
        catalog = client.list_exercise_templates()
    except Exception:
        _update(identity, backup_error="Couldn't reach Hevy; trying again later.", backup_attempts=attempts,
                next_backup_at=_backoff(attempts, now))
        return 'requeued'
    if any((e.get('title') or '').strip().casefold() == body['title'].strip().casefold() for e in catalog):
        _update(identity, backup_state='rejected', backup_attempts=attempts, next_backup_at=None,
                backup_error='Hevy already has an exercise with this name.')
        return 'rejected'
    before = json.dumps([str(e['id']) for e in catalog])
    with closing(get_db()) as conn, conn:
        claimed = conn.execute("UPDATE exercise_creations SET backup_state='sending',before_ids=? WHERE id=? AND backup_state='queued' "
                               "AND remote_id IS NULL", (before, identity)).rowcount
    if not claimed:
        return 'skipped'
    try:
        remote_id = client.create_exercise_template(_template(body))
        if not isinstance(remote_id, str) or not remote_id.strip():
            raise RuntimeError('Missing remote ID')
    except WorkoutNotSent as exc:
        # Only this exception, or a failed connection, guarantees that nothing reached Hevy.
        _update(identity, backup_state='queued', backup_error=str(exc)[:200], backup_attempts=attempts, next_backup_at=_backoff(attempts, now))
        return 'requeued'
    except (httpx.ConnectError, httpx.ConnectTimeout):
        _update(identity, backup_state='queued', backup_error="Couldn't reach Hevy; trying again later.",
                backup_attempts=attempts, next_backup_at=_backoff(attempts, now))
        return 'requeued'
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code in REJECTED_CODES:
            _update(identity, backup_state='rejected', backup_error=rejection_reason(exc, client), backup_attempts=attempts, next_backup_at=None)
            return 'rejected'
        return _needs_check(identity, attempts, now)
    except CreatedWithoutId:
        # Hevy accepted it but gave no readable ID: look straight away, read-only, with the same full match.
        _needs_check(identity, attempts, now, 'Hevy accepted the exercise but did not return its ID; checking Hevy.')
        return _lookup(_row(identity), client_factory, now)
    except Exception:
        return _needs_check(identity, attempts, now)
    if not link(identity, remote_id.strip()):
        return _needs_check(identity, attempts, now, 'Hevy answered with an exercise that is already linked to another.')
    return 'linked'


def _needs_check(identity, attempts, now, message='Hevy did not confirm the exercise. Check Hevy before sending again.'):
    _update(identity, backup_state='needs_check', backup_error=message, backup_attempts=attempts, lookup_attempts=0,
            next_backup_at=_iso(now + timedelta(minutes=LOOKUP_DELAY_MINUTES[0])))
    return 'needs_check'


# ── Needs check (read-only) ───────────────────────────────────────────────────

def _next_lookup(done, now, manual, row):
    if manual:
        return row['next_backup_at']  # a manual look never changes the automatic schedule
    if done >= MAX_AUTO_LOOKUPS:
        return None
    return _iso(now + timedelta(minutes=LOOKUP_DELAY_MINUTES[min(done - 1, len(LOOKUP_DELAY_MINUTES) - 1)]))


def _lookup(row, client_factory, now, manual=False):
    identity = row['id']
    done = row['lookup_attempts'] + 1
    try:
        client = client_factory()
        catalog = client.list_exercise_templates()
        before = set(json.loads(row['before_ids'] or '[]'))
        with closing(get_db()) as conn:
            linked = {r[0] for r in conn.execute('SELECT hevy_id FROM local_exercises WHERE hevy_id IS NOT NULL')}
        matches = [e for e in _matches(row, catalog, before) if str(e['id']) not in linked]
    except Exception:
        _update(identity, lookup_attempts=done, backup_error="Couldn't check Hevy; trying again later.",
                next_backup_at=_next_lookup(done, now, manual, row))
        return 'error'
    if len(matches) == 1 and link(identity, matches[0]['id']):
        return 'linked'
    if len(matches) > 1:
        _update(identity, lookup_attempts=done, backup_error='More than one Hevy exercise matches; check Hevy.', next_backup_at=None)
        return 'ambiguous'
    _update(identity, lookup_attempts=done, backup_error='Not found in Hevy yet.', next_backup_at=_next_lookup(done, now, manual, row))
    return 'not_found'


# ── The pass ───────────────────────────────────────────────────────────────────

def run_once(client_factory, now=None):
    """One pass over due exercises. Never creates anything from needs_check."""
    now = _now(now)
    outcomes = []
    if not hevy_mode.is_on():
        return outcomes  # Paused or Off: nothing is sent or read; the queue is kept (Phase 3)
    with _lock:
        if writes_enabled():
            with closing(get_db()) as conn, conn:
                conn.execute("UPDATE exercise_creations SET backup_state='queued',backup_error=NULL,next_backup_at=? "
                             "WHERE backup_state='off' AND local_keyed=1 AND remote_id IS NULL", (_iso(now),))
        for row in _due(now):
            try:
                if row['backup_state'] == 'queued' and not row['remote_id']:
                    outcome = _create(row, client_factory, now)
                elif row['backup_state'] == 'needs_check' and not row['remote_id']:
                    outcome = _lookup(row, client_factory, now)
                else:
                    outcome = 'skipped'
            except Exception:
                logger.error('Hevy backup pass failed for one exercise')
                outcome = 'error'
            outcomes.append((row['id'], outcome))
    return outcomes


def recover():
    """Startup: a claimed create is ambiguous even if another worker is alive, and is never reposted."""
    with closing(get_db()) as conn, conn:
        conn.execute("UPDATE exercise_creations SET backup_state='needs_check',backup_error='Hevy backup was interrupted; checking Hevy.',"
                     "lookup_attempts=0,next_backup_at=? WHERE backup_state='sending'", (_iso(_now()),))


# ── Manual actions (the athlete's explicit taps) ──────────────────────────────

def check_now(identity, client_factory):
    """Look in Hevy now, read-only. Links on exactly one full match."""
    hevy_mode.require_on('check Hevy')
    row = _row(identity)
    if row['backup_state'] != 'needs_check' or row['remote_id']:
        raise HTTPException(409, 'Only an exercise that needs a check can be looked up.')
    with _lock:
        _lookup(row, client_factory, _now(), manual=True)
    from .exercise_creation import status
    return status(identity)


def send_again(identity, client_factory):
    """The athlete's explicit tap: runs the create once for an exercise Hevy rejected or that needs a check."""
    hevy_mode.require_on('send again')
    row = _row(identity)
    if row['backup_state'] not in ('needs_check', 'rejected') or row['remote_id']:
        raise HTTPException(409, 'Only a backup that needs a check or was rejected can be sent again.')
    now = _now()
    with _lock:
        _update(identity, backup_state='queued', backup_error=None, backup_attempts=0, next_backup_at=_iso(now))
        outcome = _create(_row(identity), client_factory, now)
    from .exercise_creation import status
    result = status(identity)
    result['send_outcome'] = outcome
    return result
