"""Durable workout saves: the server copy comes first, Hevy keeps a backup (ADR 0003).

A save commits every required local record, filed under its record key (the save's UUID), in one transaction
before any Hevy call. The Hevy copy is made afterward by training.hevy_backup. A create is never reposted
automatically once it is sending or needs a check.
"""
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
import logging
from uuid import uuid4

from fastapi import HTTPException

from .storage import get_db, get_rpe_percentage
from . import lift_charts
from . import mesocycles, set_log, training_max, soreness, fatigue_trial, stress_service, session_review, session_advice
from . import motivation
from . import session_rpe
from . import session_checkins
from .workout_payload import build_hevy_workout

logger = logging.getLogger(__name__)

# Columns added for ADR 0003. (name, definition) -- ADD COLUMN cannot carry UNIQUE, so record_key gets an index.
_NEW_COLUMNS = (
    ('record_key', 'TEXT'),
    ('backup_state', 'TEXT'),
    ('backup_attempts', 'INTEGER NOT NULL DEFAULT 0'),
    ('lookup_attempts', 'INTEGER NOT NULL DEFAULT 0'),
    ('next_backup_at', 'TEXT'),
    ('backup_error', 'TEXT'),
    ('local_revision', 'INTEGER NOT NULL DEFAULT 1'),
    ('backed_up_revision', 'INTEGER'),
    ('sent_hash', 'TEXT'),
    ('sync_note', 'TEXT'),
    ('archived_at', 'TEXT'),
    ('archive_reason', 'TEXT'),
    ('archive_snapshot', 'TEXT'),
    ('hevy_delete_pending', 'INTEGER DEFAULT 0'),
    ('previous_hevy_ids', 'TEXT'),
)

BACKUP_MESSAGES = {
    'queued': 'Saved · backing up to Hevy',
    'sending': 'Saved · backing up to Hevy',
    'backed_up': 'Saved · backed up to Hevy',
    'needs_check': 'Saved here. Hevy backup needs a check',
    'rejected': 'Saved here. Hevy rejected the backup',
    'off': 'Saved · Hevy backup is off',
}


def now():
    return datetime.now(timezone.utc).isoformat()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


def rejection_reason(error, client):
    reason=f'Hevy rejected the request (HTTP {error.response.status_code}).'
    try:
        message=error.response.json().get('error')
    except (ValueError, AttributeError):
        message=None
    if isinstance(message,str):
        key=getattr(client,'api_key',None)
        if isinstance(key,str) and key:
            message=message.replace(key,'[redacted]')
        reason+=' '+' '.join(message.split())[:200]
    return reason


def normalized(workout):
    def timestamp(value):
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if parsed.tzinfo is None:
            raise ValueError('Timezone required for reconciliation')
        return parsed.astimezone(timezone.utc).isoformat()
    return {
        'title': workout['title'], 'start_time': timestamp(workout['start_time']), 'end_time': timestamp(workout['end_time']),
        'description': workout.get('description') or '',
        'exercises': [dict(exercise_template_id=ex['exercise_template_id'], notes=ex.get('notes') or '',
                           sets=[{key: (round(float(s[key]), 6) if key == 'weight_kg' and s.get(key) is not None else s.get(key))
                                  for key in ('type', 'weight_kg', 'reps', 'rpe')} for s in ex['sets']])
                      for ex in workout['exercises']],
    }


def body_hash(workout):
    """Hash of normalized(workout), or None when the workout cannot be normalized (echo detection)."""
    try:
        return sha256(canonical(normalized(workout)).encode()).hexdigest()
    except (KeyError, TypeError, ValueError):
        return None


# ── Startup: schema, one-time migration of legacy states ──────────────────────

def ensure_schema(conn):
    """Create workout_saves and add the ADR 0003 columns. Idempotent; safe to run twice."""
    conn.execute('''CREATE TABLE IF NOT EXISTS workout_saves (
        client_workout_id TEXT PRIMARY KEY, payload_hash TEXT NOT NULL,
        request_payload TEXT NOT NULL, hevy_payload TEXT NOT NULL, ts_rows TEXT NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('prepared','sending','remote_saved','complete','rejected','uncertain')),
        hevy_workout_id TEXT UNIQUE, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        failure_reason TEXT, monitoring_refresh TEXT NOT NULL DEFAULT 'pending')''')
    have = {row['name'] for row in conn.execute('PRAGMA table_info(workout_saves)')}
    for name, definition in _NEW_COLUMNS:
        if name not in have:
            conn.execute(f'ALTER TABLE workout_saves ADD COLUMN {name} {definition}')
    conn.execute('CREATE UNIQUE INDEX IF NOT EXISTS idx_workout_saves_record_key ON workout_saves(record_key)')


def initialize():
    with closing(get_db()) as conn, conn:
        ensure_schema(conn)
        # A claimed create is ambiguous even if another worker is still alive. It is never reposted.
        conn.execute("UPDATE workout_saves SET backup_state='needs_check', backup_error='Hevy backup was interrupted; checking Hevy.', updated_at=? WHERE backup_state='sending'", (now(),))
        migrated = _migrate(conn)
    for key, payload in migrated:
        _after_commit(key, payload, host=False)


def _migrate(conn):
    """Give every pre-ADR-0003 row a record key and backup state, once, in the caller's transaction."""
    rows = conn.execute('SELECT * FROM workout_saves WHERE record_key IS NULL').fetchall()
    need_effects = []
    for row in rows:
        client_id, state, payload_text = row['client_workout_id'], row['state'], row['request_payload']
        if state in ('complete', 'remote_saved') and row['hevy_workout_id']:
            key = row['hevy_workout_id']
            if state == 'remote_saved':
                payload = json.loads(payload_text)
                _local_effects(conn, payload, json.loads(row['ts_rows']), key, client_id)
                need_effects.append((key, payload))
            try:
                sent = body_hash(json.loads(row['hevy_payload'])['workout'])
            except (KeyError, TypeError, ValueError):
                sent = None
            conn.execute("UPDATE workout_saves SET record_key=?,state='complete',failure_reason=NULL,backup_state='backed_up',"
                         "backed_up_revision=1,sent_hash=?,updated_at=? WHERE client_workout_id=?", (key, sent, now(), client_id))
        elif state in ('sending', 'uncertain'):
            payload = json.loads(payload_text)
            _local_effects(conn, payload, json.loads(row['ts_rows']), client_id, client_id)
            need_effects.append((client_id, payload))
            conn.execute("UPDATE workout_saves SET record_key=?,state='complete',backup_state='needs_check',"
                         "backup_error=?,next_backup_at=?,updated_at=? WHERE client_workout_id=?",
                         (client_id, 'The Hevy copy may exist; checking Hevy.', now(), now(), client_id))
        else:  # prepared / rejected: they go through the new path on their next save
            conn.execute('UPDATE workout_saves SET record_key=? WHERE client_workout_id=?', (client_id, client_id))
    return need_effects


# ── Reads ──────────────────────────────────────────────────────────────────────

def read(client_id):
    with closing(get_db()) as conn:
        row = conn.execute('SELECT * FROM workout_saves WHERE client_workout_id=?', (str(client_id),)).fetchone()
    if row is None:
        raise HTTPException(404, 'No save attempt is recorded for this draft.')
    return dict(row)


def status(client_id):
    row = read(client_id)
    key = row['record_key'] or row['client_workout_id']
    if row['state']=='complete' and row['monitoring_refresh']!='complete':
        try:
            from training_integration import monitoring_visible
            if monitoring_visible(key):
                monitoring_status(key,'complete')
                row['monitoring_refresh']='complete'
        except Exception:
            pass  # A local monitoring read never invalidates a saved workout.
    if row['state'] == 'complete':
        message = BACKUP_MESSAGES.get(row['backup_state'], 'Saved.')
    else:
        message = {'prepared': 'Ready for the first save attempt.',
                   'rejected': 'This save was rejected. Correct the draft and use a new save identity.'}.get(row['state'], 'Save in progress.')
    return dict(client_workout_id=row['client_workout_id'], state=row['state'], id=row['hevy_workout_id'],
                hevy_workout_id=row['hevy_workout_id'], record_key=key, status=message,
                failure_reason=row['failure_reason'], monitoring_refresh=row['monitoring_refresh'],
                monitoring_sync_url='/#settings', backup_state=row['backup_state'],
                backup_error=row['backup_error'], sync_note=row['sync_note'],
                archived=bool(row['archived_at']))


def transition(client_id, state, reason=None):
    """Move a not-yet-saved attempt (prepared -> rejected). A committed save is never reopened."""
    with closing(get_db()) as conn, conn:
        conn.execute("UPDATE workout_saves SET state=?,failure_reason=?,updated_at=? WHERE client_workout_id=? AND state='prepared'",
                     (state, reason, now(), str(client_id)))


def monitoring_status(workout_id, state):
    with closing(get_db()) as conn, conn:
        conn.execute('UPDATE workout_saves SET monitoring_refresh=? WHERE record_key=? OR hevy_workout_id=?', (state, workout_id, workout_id))


# ── Prepare (freeze and validate) ─────────────────────────────────────────────

def prepare(entry):
    payload = entry.model_dump(mode='json')
    if payload.get('motivation') is None:
        payload.pop('motivation', None)  # Legacy frozen requests retain their exact canonical hash.
    if payload.get('checkin_required') is None:
        payload.pop('checkin_required',None)
    if not payload.get('advisory_links'):
        payload.pop('advisory_links',None)
    if payload.get('prescription') is None:
        payload.pop('prescription', None)
    if payload.get('session_rpe') is None:
        payload.pop('session_rpe', None)  # Saves without a session RPE keep their exact hash.
    # Keep pre-upgrade frozen requests byte-equivalent for identity/hash checks.
    # An absent prescription remains absent, including on legacy retries.
    for exercise in payload['exercises']:
        if exercise.get('rpe_chart') is None:
            exercise.pop('rpe_chart', None)  # Shared-chart exercises keep their exact pre-#188 hash.
        for s in exercise['sets']:
            if s.get('review') is None:
                s.pop('review', None)
            if s.get('target_rpe') is None:
                s.pop('target_rpe', None)
    client_id = str(payload.pop('client_workout_id', None) or uuid4())
    try:
        frozen = canonical(payload)
    except ValueError as exc:
        raise HTTPException(422, 'Workout values must be finite numbers.') from exc
    digest = sha256(frozen.encode()).hexdigest()
    # Compare before recalculating TS or checking changed plan state.
    with closing(get_db()) as conn:
        existing = conn.execute('SELECT payload_hash FROM workout_saves WHERE client_workout_id=?', (client_id,)).fetchone()
    if existing:
        if existing['payload_hash'] != digest:
            raise HTTPException(409, 'This save identity belongs to a different frozen workout.')
        return client_id
    body, rows, completed, rejection = {}, [], None, None
    try:
        with closing(get_db()) as conn:
            session_checkins.validate_save(conn,payload,client_id)
            session_advice.validate_links(conn,entry.advisory_links,entry.client_workout_id,entry.start_time)
        completed = mesocycles.validate_save(entry.planned_session, entry.start_time) if entry.planned_session else None
        body = build_hevy_workout(payload)
        charts = lift_charts.load()
        rows = training_max.ts_rows_from_entry(payload, charts.shared_pct, lambda ex: charts.named(ex.get('rpe_chart')))
    except mesocycles.PlanError as exc:
        rejection = (exc.status, str(exc))
    except session_advice.AdviceError as exc:
        rejection = (exc.status, exc.message)
    except ValueError as exc:
        rejection = (422, str(exc))
    if rejection and not entry.client_workout_id:
        # Older callers retain their original HTTP validation failures.
        raise HTTPException(*rejection)
    stamp = now()
    with closing(get_db()) as conn, conn:
        if completed:
            previous = conn.execute('SELECT client_workout_id,payload_hash FROM workout_saves WHERE record_key=? OR hevy_workout_id=?',
                                    (completed['hevy_workout_id'], completed['hevy_workout_id'])).fetchone()
            if previous:
                if entry.client_workout_id and previous['payload_hash'] != digest:
                    raise HTTPException(409, 'This planned session already belongs to a different saved workout.')
                return previous['client_workout_id']
        legacy_done = bool(completed) and not rejection
        conn.execute('''INSERT INTO workout_saves
            (client_workout_id,payload_hash,request_payload,hevy_payload,ts_rows,state,hevy_workout_id,created_at,updated_at,failure_reason,
             record_key,backup_state,backed_up_revision)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(client_workout_id) DO NOTHING''',
            (client_id, digest, frozen, canonical(body), canonical(rows),
             'rejected' if rejection else 'complete' if completed else 'prepared',
             completed['hevy_workout_id'] if legacy_done else None, stamp, stamp,
             rejection[1] if rejection else None,
             completed['hevy_workout_id'] if legacy_done else client_id,
             'backed_up' if legacy_done else None, 1 if legacy_done else None))
        actual = conn.execute('SELECT payload_hash FROM workout_saves WHERE client_workout_id=?', (client_id,)).fetchone()
        if actual['payload_hash'] != digest:
            raise HTTPException(409, 'This save identity belongs to a different frozen workout.')
    return client_id


# ── The local commit ───────────────────────────────────────────────────────────

def _local_effects(conn, payload, ts_rows, key, client_id):
    """Every required local record, filed under the record key. Runs inside the caller's transaction."""
    set_log.record(set_log.rows_from_entry(payload, key), connection=conn)
    session_review.record(payload, key, conn)
    motivation.record(payload, key, conn)
    session_rpe.record(payload, key, conn)
    session_checkins.link_workout(conn, client_id, key)
    session_advice.record_outcomes(payload, key, conn)
    training_max.record(ts_rows, payload['start_time'], connection=conn)
    if payload.get('planned_session'):
        mesocycles.complete(mesocycles.PlanLink(**payload['planned_session']), key, payload['start_time'], connection=conn)
    if payload.get('soreness'):
        soreness.record(key, payload['start_time'], payload['soreness'], connection=conn)


def host_workout(key, payload, body):
    """The saved workout shaped like a Hevy workout, for the dashboard. It carries the RPE from the frozen Hevy body
    (never the exact local RPE; one Hevy cannot store reaches the dashboard separately, through
    importer.logged_exact_rpes)."""
    workout = body['workout']
    titles = {}
    for exercise in payload.get('exercises') or []:
        titles.setdefault(exercise['exercise_template_id'], exercise.get('title'))
    return {
        'id': key, 'title': workout['title'], 'description': workout.get('description'),
        'start_time': workout['start_time'], 'end_time': workout['end_time'],
        'exercises': [{
            'exercise_template_id': ex['exercise_template_id'],
            'title': titles.get(ex['exercise_template_id']) or ex['exercise_template_id'],
            'notes': ex.get('notes'),
            'sets': [{'index': number, 'type': s['type'], 'weight_kg': s.get('weight_kg'), 'reps': s.get('reps'), 'rpe': s.get('rpe')}
                     for number, s in enumerate(ex['sets'], start=1)],
        } for ex in workout['exercises']],
    }


def finalize(client_id):
    """Commit the local copy of a prepared save (one transaction), then run the optional steps. Idempotent."""
    client_id = str(client_id)
    with closing(get_db()) as conn:
        row = conn.execute('SELECT * FROM workout_saves WHERE client_workout_id=?', (client_id,)).fetchone()
    if row is None:
        raise HTTPException(404, 'Save not found.')
    if row['state'] != 'prepared':
        return status(client_id)
    payload = json.loads(row['request_payload'])
    key = row['record_key'] or client_id
    try:
        with closing(get_db()) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            current = conn.execute('SELECT state FROM workout_saves WHERE client_workout_id=?', (client_id,)).fetchone()
            if current['state'] != 'prepared':
                return status(client_id)  # another request committed it first
            _local_effects(conn, payload, json.loads(row['ts_rows']), key, client_id)
            conn.execute("UPDATE workout_saves SET state='complete',failure_reason=NULL,record_key=?,backup_state='queued',"
                         "next_backup_at=?,backup_error=NULL,updated_at=? WHERE client_workout_id=?",
                         (key, now(), now(), client_id))
    except mesocycles.PlanError as exc:
        raise HTTPException(exc.status, str(exc))
    except HTTPException:
        raise
    except Exception:
        logger.error('Workout could not be saved locally; nothing was recorded')
        raise HTTPException(500, 'The workout could not be saved here. Nothing was recorded; saving again with the same draft is safe.')
    results = _after_commit(key, payload, host=True, body=json.loads(row['hevy_payload']))
    try:
        from . import hevy_backup
        hevy_backup.wake()
    except Exception:
        pass
    return {**status(client_id), **results}


def _after_commit(key, payload, host, body=None):
    """Optional steps after the required local commit. A failure never undoes the save."""
    warning, trial_results = [], []
    try:
        ids = [ex['exercise_template_id'] for ex in payload['exercises']]
        stress_service.invalidate(ids)
        fatigue_trial.record_skips(key, payload['start_time'], ids)
        trial_results = fatigue_trial.complete_workout(key, payload['start_time'])
    except Exception:
        logger.error('Workout saved; optional trial completion failed')
        warning.append('Optional trial results are unavailable. Do not save the workout again.')
    if host:
        try:
            from training_integration import record_local_workout
            record_local_workout(key, host_workout(key, payload, body))
        except Exception:
            logger.error('Workout saved; the dashboard copy could not be written')
            try:
                monitoring_status(key, 'failed')
            except Exception:
                pass
    return {'trial_results': trial_results, 'plan_warning': ' '.join(warning) or None}


def save(entry, client=None):
    """Save a workout here. Hevy is not needed and is never called; `client` is accepted for older callers."""
    client_id = prepare(entry)
    row = read(client_id)
    if row['state'] == 'prepared':
        return finalize(client_id)
    return status(client_id)


# ── Linking ────────────────────────────────────────────────────────────────────

def reconcile(client_id, remote_id, client):
    """Manual 'link this Hevy workout': read-only, full match required, never creates anything."""
    row = read(client_id)
    if row['state'] != 'complete' or row['backup_state'] not in ('needs_check', 'rejected', 'queued', 'off'):
        raise HTTPException(409, 'Only a save without a Hevy copy can be linked.')
    if row['hevy_workout_id']:
        raise HTTPException(409, 'This save already has a Hevy copy.')
    try:
        actual = client().get_workout(remote_id)
        expected = json.loads(row['hevy_payload'])['workout']
        matches = actual.get('id') == remote_id and normalized(expected) == normalized(actual)
    except Exception:
        raise HTTPException(409, 'Could not verify the selected Hevy workout. No records were linked.')
    if not matches:
        raise HTTPException(409, 'The selected Hevy workout does not match the frozen submission.')
    from . import hevy_backup
    if not hevy_backup.link(client_id, remote_id, actual):
        raise HTTPException(409, 'That Hevy workout is already linked to another save.')
    return status(client_id)
