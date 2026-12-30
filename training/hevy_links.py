"""Record key <-> Hevy link translation and the rules for workouts that come back from Hevy (ADR 0003).

Local records are filed under the record key. Only code that calls Hevy, or matches Hevy's own history, needs
the real Hevy ID, and it translates through here. Logging-database side only; the host reaches it through
training_integration.py.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import json

from .storage import get_db
from . import workout_saves, local_exercises
from .workout_saves import body_hash, normalized, canonical


def _row(conn, sql, args):
    found = conn.execute(sql, args).fetchone()
    return dict(found) if found else None


def record_key_for_hevy(hevy_id):
    """The record key a Hevy workout is filed under: its linked key, or the Hevy ID itself (older workouts)."""
    row = link_for_hevy(hevy_id)
    return row['record_key'] if row else hevy_id


def link_for_hevy(hevy_id):
    """The save row linked to a Hevy workout ID (archived rows included), or None."""
    if not hevy_id:
        return None
    with closing(get_db()) as conn:
        return _row(conn, 'SELECT * FROM workout_saves WHERE hevy_workout_id=?', (hevy_id,))


def hevy_id_for(record_key):
    """The real Hevy ID for a record key, or None when Hevy has no copy. Older workouts: the key is the Hevy ID."""
    with closing(get_db()) as conn:
        row = _row(conn, 'SELECT hevy_workout_id,client_workout_id,record_key FROM workout_saves WHERE record_key=?', (record_key,))
    if row is None:
        return record_key  # not an app save: filed under its Hevy ID
    return row['hevy_workout_id']


def hevy_ids_for(record_keys):
    """{record_key: hevy_id} for many keys at once; keys with no Hevy copy are left out."""
    keys = [k for k in record_keys if k]
    if not keys:
        return {}
    out = {k: k for k in keys}
    with closing(get_db()) as conn:
        for row in conn.execute(f"SELECT record_key,hevy_workout_id FROM workout_saves WHERE record_key IN ({','.join('?' * len(keys))})", keys):
            if row['hevy_workout_id']:
                out[row['record_key']] = row['hevy_workout_id']
            else:
                out.pop(row['record_key'], None)
    return out


def record_keys_by_hevy(hevy_ids):
    """{hevy_id: record_key} for many Hevy IDs; IDs with no link map to themselves."""
    ids = [i for i in hevy_ids if i]
    if not ids:
        return {}
    out = {i: i for i in ids}
    with closing(get_db()) as conn:
        for row in conn.execute(f"SELECT record_key,hevy_workout_id FROM workout_saves WHERE hevy_workout_id IN ({','.join('?' * len(ids))})", ids):
            out[row['hevy_workout_id']] = row['record_key']
    return out


def pending_match(workout):
    """An unlinked save that is sending or needs a check, whose body fully matches this Hevy workout."""
    with closing(get_db()) as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM workout_saves WHERE state='complete' AND hevy_workout_id IS NULL AND archived_at IS NULL "
            "AND backup_state IN ('sending','needs_check')")]
    if not rows:
        return None
    try:
        actual = normalized(workout)
    except (KeyError, TypeError, ValueError):
        return None
    for row in rows:
        try:
            if normalized(json.loads(row['hevy_payload'])['workout']) == actual:
                return row
        except (KeyError, TypeError, ValueError):
            continue
    return None


def request_lookup(client_id):
    """Ask the worker to look in Hevy now for a save that needs a check."""
    with closing(get_db()) as conn, conn:
        conn.execute("UPDATE workout_saves SET next_backup_at=? WHERE client_workout_id=? AND backup_state='needs_check' AND hevy_workout_id IS NULL",
                     (workout_saves.now(), client_id))
    try:
        from . import hevy_backup
        hevy_backup.wake()
    except Exception:
        pass


def _today():
    return datetime.now(timezone.utc).date().isoformat()


def _occurrences(rows, key_of):
    """Tag rows with (exercise, occurrence, position) so a set is matched by where it sits in the workout."""
    seen, out, current = {}, {}, None
    for index, row in enumerate(rows):
        template = row['exercise_template_id'] if 'exercise_template_id' in row else row.get('template')
        number = row['set_number'] if 'set_number' in row else row.get('number')
        if current != template or number == 1:
            seen[template] = seen.get(template, 0) + 1
        current = template
        out[(template, seen[template], number)] = row
    return out


def _hevy_body(workout):
    """A Hevy workout reshaped like the body this app sends (the current local copy)."""
    body = {'title': workout['title'], 'start_time': workout['start_time'], 'end_time': workout['end_time'],
            'exercises': [dict(exercise_template_id=ex['exercise_template_id'],
                               **({'notes': ex['notes']} if (ex.get('notes') or '').strip() else {}),
                               sets=[{'type': s.get('type') or 'normal', 'weight_kg': s.get('weight_kg'),
                                      'reps': s.get('reps'), 'rpe': s.get('rpe')} for s in ex['sets']])
                          for ex in workout['exercises'] if ex.get('sets')]}
    if (workout.get('description') or '').strip():
        body['description'] = workout['description'].strip()
    return {'workout': body}


def apply_hevy_update(record_key, workout):
    """Accept an edit made in Hevy: rewrite this workout's logged sets from Hevy's copy, keeping each exact RPE
    where the set still lines up (same position, reps and type) and Hevy's RPE is empty or the one we sent.
    Training maxes, check-ins and microcycle completion are not recalculated."""
    with closing(get_db()) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        save = _row(conn, 'SELECT * FROM workout_saves WHERE record_key=?', (record_key,))
        if save is None:
            return False
        old = [dict(r) for r in conn.execute('SELECT * FROM logged_sets WHERE hevy_workout_id=? ORDER BY id', (record_key,))]
        old_by_position = _occurrences(old, None)

        def key_of(hevy_id):
            # Exercises made here are filed under their local ID; Hevy's copy speaks Hevy IDs (Phase 2).
            return local_exercises.key_for_hevy_id(conn, hevy_id)
        try:
            sent_rows = [{'template': key_of(ex['exercise_template_id']), 'number': n, 'rpe': s.get('rpe')}
                         for ex in json.loads(save['hevy_payload'])['workout']['exercises']
                         for n, s in enumerate(ex['sets'], start=1)]
            sent_sets = _occurrences(sent_rows, None)
        except (KeyError, TypeError, ValueError):
            sent_sets = {}
        titles = {r['exercise_template_id']: r['exercise_title'] for r in old}
        rows, seen = [], {}
        for ex in workout['exercises']:
            template = key_of(ex['exercise_template_id'])
            seen[template] = seen.get(template, 0) + 1
            for number, s in enumerate(ex.get('sets') or [], start=1):
                position = (template, seen[template], number)
                mine, sent = old_by_position.get(position), sent_sets.get(position)
                new_type, new_rpe = s.get('type') or 'normal', s.get('rpe')
                keep = (mine is not None and mine['reps'] == s.get('reps') and mine['set_type'] == new_type
                        and (new_rpe is None or (sent is not None and new_rpe == sent['rpe'])))
                rows.append({
                    'hevy_workout_id': record_key, 'workout_title': workout['title'], 'workout_start': workout['start_time'],
                    'workout_end': workout.get('end_time'), 'exercise_template_id': template,
                    'exercise_title': ex.get('title') or titles.get(template),
                    'set_number': number, 'set_type': new_type, 'weight_kg': s.get('weight_kg'), 'reps': s.get('reps'),
                    'rpe': mine['rpe'] if keep and mine['rpe'] is not None else new_rpe,
                    'target_rpe': mine['target_rpe'] if keep else None, 'is_ts': mine['is_ts'] if keep else 0})
        from . import set_log
        conn.execute('DELETE FROM logged_sets WHERE hevy_workout_id=?', (record_key,))
        set_log.record(rows, connection=conn)
        conn.execute("UPDATE workout_saves SET sent_hash=?,hevy_payload=?,sync_note=?,updated_at=? WHERE record_key=?",
                     (body_hash(workout), canonical(_hevy_body(workout)), f'Edited in Hevy on {_today()}',
                      workout_saves.now(), record_key))
    return True


def handle_hevy_workout(workout):
    """Decide what the importer does with a Hevy workout. Returns (action, record_key):
    archived / echo / server_wins / accepted / pending_match: do not import it as a new workout;
    accepted also means: re-apply the local copy on the dashboard under record_key;
    import: nothing local knows it, import it under its Hevy ID."""
    hevy_id = workout.get('id')
    row = link_for_hevy(hevy_id)
    if row is None:
        match = pending_match(workout)
        if match:
            if match['backup_state'] == 'needs_check':
                request_lookup(match['client_workout_id'])
            return 'pending_match', match['record_key']
        return 'import', hevy_id
    key = row['record_key']
    if row['archived_at']:
        return 'archived', key
    if (digest := body_hash(workout)) is not None and digest == row['sent_hash']:
        return 'echo', key
    unsent = (row['local_revision'] or 1) > (row['backed_up_revision'] or 0) or row['backup_state'] in ('queued', 'sending')
    if unsent:
        revision = max(row['local_revision'] or 1, (row['backed_up_revision'] or 0) + 1)
        with closing(get_db()) as conn, conn:
            conn.execute("UPDATE workout_saves SET local_revision=?,backup_state='queued',next_backup_at=?,sync_note=?,updated_at=? WHERE client_workout_id=?",
                         (revision, workout_saves.now(), f"A Hevy edit on {_today()} was replaced by this app's copy",
                          workout_saves.now(), row['client_workout_id']))
        try:
            from . import hevy_backup
            hevy_backup.wake()
        except Exception:
            pass
        return 'server_wins', key
    apply_hevy_update(key, workout)
    return 'accepted', key


def handle_deleted(hevy_id):
    """A workout was deleted in Hevy. Returns (action, record_key): archived / cleared / unlinked."""
    row = link_for_hevy(hevy_id)
    if row is None:
        return 'unlinked', hevy_id
    from . import workout_archive
    if row['archived_at']:
        workout_archive.clear_delete_pending(row['record_key'])
        return 'cleared', row['record_key']
    workout_archive.archive(row['record_key'], 'deleted_in_hevy')
    return 'archived', row['record_key']


def app_saved_rows():
    """Every non-archived workout saved through this app's own save (record key = its UUID), oldest first."""
    with closing(get_db()) as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM workout_saves WHERE state='complete' AND archived_at IS NULL AND record_key=client_workout_id ORDER BY created_at")]


def _host_shaped(row):
    return workout_saves.host_workout(row['record_key'], json.loads(row['request_payload']), json.loads(row['hevy_payload']))


def local_workouts():
    """[(record_key, host-shaped workout)] for every non-archived app-saved workout, for replay after a full sync."""
    out = []
    for row in app_saved_rows():
        try:
            out.append((row['record_key'], _host_shaped(row)))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def keys_missing_from_dashboard():
    """Record keys of non-archived app saves whose dashboard copy is not confirmed (written late, or it failed)."""
    return [row['record_key'] for row in app_saved_rows() if row['monitoring_refresh'] != 'complete']


def local_workout(record_key):
    """The host-shaped copy of one saved workout (any save row, linked or not), or None."""
    with closing(get_db()) as conn:
        row = _row(conn, "SELECT * FROM workout_saves WHERE record_key=? AND state='complete'", (record_key,))
    try:
        return _host_shaped(row) if row else None
    except (KeyError, TypeError, ValueError):
        return None


def archived_keys():
    """Record keys and Hevy IDs of archived app saves, so a re-import never brings them back."""
    with closing(get_db()) as conn:
        found = conn.execute('SELECT record_key,hevy_workout_id FROM workout_saves WHERE archived_at IS NOT NULL').fetchall()
    keys = set()
    for r in found:
        keys.update(v for v in (r['record_key'], r['hevy_workout_id']) if v)
    return keys


def backup_info(record_keys):
    """{record_key: backup facts} for the saves among these keys (older imports have no row)."""
    keys = [k for k in record_keys if k]
    if not keys:
        return {}
    with closing(get_db()) as conn:
        rows = conn.execute('SELECT record_key,backup_state,backup_error,sync_note,hevy_delete_pending FROM workout_saves '
                            f"WHERE record_key IN ({','.join('?' * len(keys))})", keys).fetchall()
    return {r['record_key']: {'backup_state': r['backup_state'], 'backup_error': r['backup_error'],
                              'sync_note': r['sync_note'], 'hevy_delete_pending': bool(r['hevy_delete_pending'])} for r in rows}
