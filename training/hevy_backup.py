"""Hevy backup worker (ADR 0003): sends the Hevy copy of a saved workout, never blocking or undoing the save.

`run_once` does one pass over due rows and is what the tests call. `start` runs it in a daemon thread from host
startup. A create is claimed (`sending`) and committed before Hevy is called, and is never reposted automatically
once it is sending or needs a check; the only way to send again is the athlete's explicit tap (`send_again`).
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import logging
import os
import sqlite3
import threading

import httpx
from fastapi import HTTPException

from .storage import get_db
from .hevy_api import WorkoutNotSent
from . import workout_saves, local_exercises, exercise_backup, hevy_mode, body_weight
from .workout_saves import normalized, body_hash, rejection_reason, canonical

logger = logging.getLogger(__name__)

BACKOFF_MINUTES = (1, 5, 15, 60)          # then every 60 minutes
LOOKUP_DELAY_MINUTES = (1, 10, 60, 60)    # delay after lookup 1..4; after the fifth there are no more automatic lookups
MAX_AUTO_LOOKUPS = 5
REJECTED_CODES = (400, 401, 403, 404, 405, 413, 415, 422)
MAX_LOOKUP_PAGES = 30

_lock = threading.Lock()
_wake = threading.Event()
_thread = None


def writes_enabled():
    return os.environ.get('HEVY_WRITES_ENABLED', '0') == '1' and os.environ.get('RACKBOOK_READ_ONLY_PREVIEW') != '1'


def _now(now=None):
    return now or datetime.now(timezone.utc)


def _iso(value):
    return value.isoformat()


def _backoff(attempts, now):
    minutes = BACKOFF_MINUTES[min(max(attempts - 1, 0), len(BACKOFF_MINUTES) - 1)]
    return _iso(now + timedelta(minutes=minutes))


def _update(client_id, **fields):
    names = ', '.join(f'{name}=?' for name in fields)
    with closing(get_db()) as conn, conn:
        conn.execute(f'UPDATE workout_saves SET {names},updated_at=? WHERE client_workout_id=?',
                     (*fields.values(), workout_saves.now(), client_id))


def _due(now):
    with closing(get_db()) as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM workout_saves WHERE state='complete' AND archived_at IS NULL AND next_backup_at IS NOT NULL "
            "AND next_backup_at<=? AND backup_state IN ('queued','needs_check') ORDER BY next_backup_at", (_iso(now),))]


# ── Link ───────────────────────────────────────────────────────────────────────

def link(client_id, hevy_id, workout=None):
    """Record that Hevy has a copy. Returns False if that Hevy workout already belongs to another save."""
    with closing(get_db()) as conn:
        row = conn.execute('SELECT * FROM workout_saves WHERE client_workout_id=?', (str(client_id),)).fetchone()
    if row is None:
        return False
    sent = body_hash(workout) if workout else None
    if sent is None:
        try:
            sent = body_hash(json.loads(row['hevy_payload'])['workout'])
        except (KeyError, TypeError, ValueError):
            sent = None
    key = row['record_key'] or row['client_workout_id']
    try:
        with closing(get_db()) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            other = conn.execute('SELECT 1 FROM workout_saves WHERE hevy_workout_id=? AND client_workout_id<>?',
                                 (hevy_id, row['client_workout_id'])).fetchone()
            if other:
                return False
            conn.execute("UPDATE workout_saves SET hevy_workout_id=?,backed_up_revision=local_revision,sent_hash=?,"
                         "backup_state='backed_up',backup_error=NULL,next_backup_at=NULL,updated_at=? WHERE client_workout_id=?",
                         (hevy_id, sent, workout_saves.now(), row['client_workout_id']))
    except sqlite3.IntegrityError:
        return False
    try:
        from training_integration import relink
        relink(hevy_id, key)
    except Exception:
        logger.error('Hevy backup linked; the dashboard copy could not be re-filed')
    return True


# ── Exercises made in the app (Phase 2) ───────────────────────────────────────

WAITING_FOR_EXERCISE = 'Waiting for the new exercise to reach Hevy'


def _hevy_ready(row):
    """Map the workout's exercise record keys to Hevy IDs just before sending. Returns (row, waiting): when every
    exercise has a Hevy copy the rebuilt body is stored as the new frozen payload (so lookups and echo checks use
    exactly what is sent) and the row is returned; while any exercise made here is not in Hevy yet, waiting is True."""
    body = json.loads(row['hevy_payload'])
    mapped, waiting = False, False
    with closing(get_db()) as conn:
        for exercise in (body.get('workout') or {}).get('exercises') or []:
            hevy_id = local_exercises.hevy_id_for_key(conn, exercise['exercise_template_id'])
            if hevy_id is None:
                waiting = True
            elif hevy_id != exercise['exercise_template_id']:
                exercise['exercise_template_id'] = hevy_id
                mapped = True
    if waiting:
        return row, True
    if mapped:
        frozen = canonical(body)
        _update(row['client_workout_id'], hevy_payload=frozen)
        row = {**row, 'hevy_payload': frozen}
    return row, False


def _wait_for_exercise(cid, now):
    _update(cid, backup_error=WAITING_FOR_EXERCISE, next_backup_at=_iso(now + timedelta(minutes=1)))
    return 'waiting'


# ── Create ─────────────────────────────────────────────────────────────────────

def _create(row, client_factory, now):
    cid = row['client_workout_id']
    if not writes_enabled():
        _update(cid, backup_state='off', backup_error='Hevy backup is off', next_backup_at=None)
        return 'off'
    row, waiting = _hevy_ready(row)
    if waiting:
        return _wait_for_exercise(cid, now)
    attempts = row['backup_attempts'] + 1
    try:
        client = client_factory()
    except Exception:
        _update(cid, backup_error='Add the Hevy key in Settings', backup_attempts=attempts, next_backup_at=_backoff(attempts, now))
        return 'no_credentials'
    with closing(get_db()) as conn, conn:
        claimed = conn.execute("UPDATE workout_saves SET backup_state='sending',updated_at=? WHERE client_workout_id=? "
                               "AND backup_state='queued' AND hevy_workout_id IS NULL", (workout_saves.now(), cid)).rowcount
    if not claimed:
        return 'skipped'
    try:
        created = client.create_workout(json.loads(row['hevy_payload']))
        remote_id = created.get('id')
        if not isinstance(remote_id, str) or not remote_id.strip():
            raise RuntimeError('Missing remote ID')
    except WorkoutNotSent as exc:
        # Only this exception, or a failed connection, guarantees that nothing reached Hevy.
        _update(cid, backup_state='queued', backup_error=str(exc)[:200], backup_attempts=attempts, next_backup_at=_backoff(attempts, now))
        return 'requeued'
    except (httpx.ConnectError, httpx.ConnectTimeout):
        _update(cid, backup_state='queued', backup_error="Couldn't reach Hevy; trying again later.",
                backup_attempts=attempts, next_backup_at=_backoff(attempts, now))
        return 'requeued'
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code in REJECTED_CODES:
            _update(cid, backup_state='rejected', backup_error=rejection_reason(exc, client), backup_attempts=attempts, next_backup_at=None)
            return 'rejected'
        return _needs_check(cid, attempts, now)
    except Exception:
        return _needs_check(cid, attempts, now)
    if not link(cid, remote_id.strip(), created):
        return _needs_check(cid, attempts, now, 'Hevy answered with a workout that is already linked to another save.')
    return 'linked'


def _needs_check(cid, attempts, now, message='Hevy did not confirm the backup. Check Hevy before sending again.'):
    _update(cid, backup_state='needs_check', backup_error=message, backup_attempts=attempts, lookup_attempts=0,
            next_backup_at=_iso(now + timedelta(minutes=LOOKUP_DELAY_MINUTES[0])))
    return 'needs_check'


# ── Update (PUT replaces the whole workout, so retrying is safe) ──────────────

def _update_remote(row, client_factory, now):
    cid = row['client_workout_id']
    if not writes_enabled():
        _update(cid, backup_state='off', backup_error='Hevy backup is off', next_backup_at=None)
        return 'off'
    row, waiting = _hevy_ready(row)
    if waiting:
        return _wait_for_exercise(cid, now)
    attempts = row['backup_attempts'] + 1
    revision = row['local_revision']
    try:
        client = client_factory()
    except Exception:
        _update(cid, backup_error='Add the Hevy key in Settings', backup_attempts=attempts, next_backup_at=_backoff(attempts, now))
        return 'no_credentials'
    body = json.loads(row['hevy_payload'])
    try:
        updated = client.update_workout(row['hevy_workout_id'], body)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            _update(cid, backup_state='needs_check', backup_error='Hevy copy not found', backup_attempts=attempts, next_backup_at=None)
            return 'needs_check'
        _update(cid, backup_error=f'Hevy answered HTTP {exc.response.status_code}; trying again later.',
                backup_attempts=attempts, next_backup_at=_backoff(attempts, now))
        return 'requeued'
    except Exception:
        _update(cid, backup_error="Couldn't update Hevy; trying again later.", backup_attempts=attempts, next_backup_at=_backoff(attempts, now))
        return 'requeued'
    sent = body_hash(updated) if updated else None
    sent = sent or body_hash(body['workout'])
    _update(cid, backed_up_revision=revision, sent_hash=sent, backup_state='backed_up', backup_error=None,
            backup_attempts=0, next_backup_at=None)
    return 'updated'


# ── Needs check (read-only) ───────────────────────────────────────────────────

def _parse(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00'))


def _lookup(row, client_factory, now, manual=False):
    cid = row['client_workout_id']
    done = row['lookup_attempts'] + 1
    try:
        client = client_factory()
        expected = normalized(json.loads(row['hevy_payload'])['workout'])
        cutoff = _parse(expected['start_time']) - timedelta(days=1)
        with closing(get_db()) as conn:
            linked = {r[0] for r in conn.execute('SELECT hevy_workout_id FROM workout_saves WHERE hevy_workout_id IS NOT NULL')}
        matches, page, finished = [], 1, False
        while not finished and page <= MAX_LOOKUP_PAGES:
            data = client.list_workouts(page=page, page_size=10)
            for workout in data.get('workouts') or []:
                try:
                    started = _parse(workout['start_time'])
                except (KeyError, TypeError, ValueError):
                    continue
                if started.tzinfo is not None and started < cutoff:
                    finished = True
                    continue
                if workout.get('id') in linked:
                    continue
                try:
                    if normalized(workout) == expected:
                        matches.append(workout)
                except (KeyError, TypeError, ValueError):
                    continue
            if page >= int(data.get('page_count') or 1):
                break
            page += 1
    except Exception:
        _update(cid, lookup_attempts=done, backup_error="Couldn't check Hevy; trying again later.",
                next_backup_at=_next_lookup(done, now, manual, row))
        return 'error'
    if len(matches) == 1 and link(cid, matches[0]['id'], matches[0]):
        return 'linked'
    if len(matches) > 1:
        _update(cid, lookup_attempts=done, backup_error='More than one Hevy workout matches; choose one', next_backup_at=None)
        return 'ambiguous'
    _update(cid, lookup_attempts=done, backup_error='Not found in Hevy yet.', next_backup_at=_next_lookup(done, now, manual, row))
    return 'not_found'


def _next_lookup(done, now, manual, row):
    if manual:
        return row['next_backup_at']  # a manual look never changes the automatic schedule
    if done >= MAX_AUTO_LOOKUPS:
        return None
    return _iso(now + timedelta(minutes=LOOKUP_DELAY_MINUTES[min(done - 1, len(LOOKUP_DELAY_MINUTES) - 1)]))


# ── Exercise catalog refresh (background; no page waits on it) ────────────────

CATALOG_SYNC_HOURS = 6
CATALOG_SYNC_KEY = 'exercise_catalog_synced_at'


def _sync_catalog(client_factory, now):
    """Refresh the picker's Hevy catalog now and then (read-only). A failure or missing key is simply tried later."""
    if os.environ.get('RACKBOOK_READ_ONLY_PREVIEW') == '1':
        return
    try:
        with closing(get_db()) as conn:
            row = conn.execute('SELECT value FROM app_settings WHERE key=?', (CATALOG_SYNC_KEY,)).fetchone()
        if row and _parse(row[0]) > now - timedelta(hours=CATALOG_SYNC_HOURS):
            return
        client_factory().sync_exercise_cache()
        with closing(get_db()) as conn, conn:
            conn.execute('INSERT INTO app_settings(key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                         (CATALOG_SYNC_KEY, _iso(now)))
    except Exception:
        logger.error('The background exercise catalog refresh did not complete')


BODY_WEIGHT_SYNC_HOURS = 6
BODY_WEIGHT_SYNC_KEY = 'body_weight_synced_at'
_body_weight_retry_at = None  # after a failure, leave Hevy alone for an hour


def _sync_body_weight(client_factory, now):
    """Refresh recent weigh-ins now and then (read-only), so today's is usually here before it matters (#392)."""
    global _body_weight_retry_at
    if os.environ.get('RACKBOOK_READ_ONLY_PREVIEW') == '1':
        return
    if _body_weight_retry_at and now < _body_weight_retry_at:
        return
    try:
        with closing(get_db()) as conn:
            row = conn.execute('SELECT value FROM app_settings WHERE key=?', (BODY_WEIGHT_SYNC_KEY,)).fetchone()
            stored = conn.execute('SELECT 1 FROM body_measurements LIMIT 1').fetchone()
        if row and _parse(row[0]) > now - timedelta(hours=BODY_WEIGHT_SYNC_HOURS):
            return
        body_weight.sync_body_measurements(client_factory(), max_pages=1 if stored else None)
        with closing(get_db()) as conn, conn:
            conn.execute('INSERT INTO app_settings(key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                         (BODY_WEIGHT_SYNC_KEY, _iso(now)))
        _body_weight_retry_at = None
    except Exception:
        _body_weight_retry_at = now + timedelta(hours=1)
        logger.error('The background body weight refresh did not complete')


# ── The pass ───────────────────────────────────────────────────────────────────

def run_once(client_factory, now=None):
    """One pass over due rows. Returns the outcome of each. Never creates anything from needs_check."""
    now = _now(now)
    outcomes = []
    if not hevy_mode.is_on():
        return outcomes  # Paused or Off: nothing is sent or read; the queue is kept (Phase 3)
    # Exercises first, so a workout waiting for a new exercise can go out in the same pass.
    try:
        outcomes.extend(exercise_backup.run_once(client_factory, now))
    except Exception:
        logger.error('Hevy backup pass failed for the exercises')
    with _lock:
        if writes_enabled():
            with closing(get_db()) as conn, conn:
                conn.execute("UPDATE workout_saves SET backup_state='queued',backup_error=NULL,next_backup_at=? "
                             "WHERE backup_state='off' AND state='complete' AND archived_at IS NULL "
                             "AND (hevy_workout_id IS NULL OR local_revision>COALESCE(backed_up_revision,0))", (_iso(now),))
        for row in _due(now):
            try:
                if row['backup_state'] == 'queued' and not row['hevy_workout_id']:
                    outcome = _create(row, client_factory, now)
                elif row['backup_state'] == 'queued':
                    outcome = _update_remote(row, client_factory, now) if row['local_revision'] > (row['backed_up_revision'] or 0) else 'skipped'
                elif row['backup_state'] == 'needs_check' and not row['hevy_workout_id']:
                    outcome = _lookup(row, client_factory, now)
                else:
                    outcome = 'skipped'
            except Exception:
                logger.error('Hevy backup pass failed for one workout')
                outcome = 'error'
            outcomes.append((row['client_workout_id'], outcome))
    return outcomes


# ── Manual actions (the athlete's explicit taps) ──────────────────────────────

def _row(client_id):
    return workout_saves.read(client_id)


def check_now(client_id, client_factory):
    """Look in Hevy now, read-only. Links on exactly one full match."""
    hevy_mode.require_on('check Hevy')
    row = _row(client_id)
    if row['state'] != 'complete' or row['backup_state'] != 'needs_check' or row['hevy_workout_id']:
        raise HTTPException(409, 'Only a save that needs a check can be looked up.')
    with _lock:
        _lookup(row, client_factory, _now(), manual=True)
    return workout_saves.status(client_id)


def send_again(client_id, client_factory):
    """The athlete's explicit tap: runs the create flow once for a save that needs a check or was rejected."""
    hevy_mode.require_on('send again')
    row = _row(client_id)
    if row['state'] != 'complete' or row['backup_state'] not in ('needs_check', 'rejected') or row['archived_at']:
        raise HTTPException(409, 'Only a backup that needs a check or was rejected can be sent again.')
    now = _now()
    with _lock:
        if row['hevy_workout_id']:  # the Hevy copy was not found: the old link is kept as history
            previous = json.loads(row['previous_hevy_ids'] or '[]') + [row['hevy_workout_id']]
            _update(client_id, hevy_workout_id=None, previous_hevy_ids=json.dumps(previous), backed_up_revision=None)
        _update(client_id, backup_state='queued', backup_error=None, backup_attempts=0, next_backup_at=_iso(now))
        fresh = _row(client_id)
        outcome = _create(fresh, client_factory, now)
    status = workout_saves.status(client_id)
    status['send_outcome'] = outcome
    return status


# ── Background thread ─────────────────────────────────────────────────────────

def wake():
    _wake.set()


def start(client_factory, interval=30):
    """Start the daemon worker once. The first pass waits for the interval or a wake-up."""
    global _thread
    if _thread is not None and _thread.is_alive():
        return _thread

    def loop():
        while True:
            _wake.wait(interval)
            _wake.clear()
            try:
                run_once(client_factory)
            except Exception:
                logger.error('Hevy backup worker pass failed')
            if hevy_mode.is_on():
                _sync_catalog(client_factory, _now())
                _sync_body_weight(client_factory, _now())

    _thread = threading.Thread(target=loop, name='hevy-backup', daemon=True)
    _thread.start()
    return _thread


# ── Read-only report for a rollback: dates, titles and backup states only ─────

def report():
    lines = []
    with closing(get_db()) as conn:
        try:
            rows = conn.execute("SELECT * FROM workout_saves WHERE state='complete' ORDER BY created_at").fetchall()
        except sqlite3.OperationalError:
            return lines  # no saves table yet: nothing has been saved here
        for row in rows:
            try:
                body = json.loads(row['hevy_payload']).get('workout') or {}
            except (TypeError, ValueError):
                body = {}
            fields = row.keys()
            state = row['backup_state'] if 'backup_state' in fields else None
            archived = 'archived_at' in fields and row['archived_at']
            lines.append(f"{(body.get('start_time') or row['created_at'])[:10]}  {body.get('title') or '(untitled)'}  "
                         f"[{state or 'unknown'}]{'  (archived)' if archived else ''}")
    return lines


if __name__ == '__main__':
    import sys
    if '--report' in sys.argv:
        print('\n'.join(report()) or 'No saved workouts.')
    else:
        print('Usage: python -m training.hevy_backup --report')
