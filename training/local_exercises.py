"""The app's own exercise catalog (local_exercises).

Every exercise has a local record with a local ID. hevy_id only links it to the Hevy
copy. Exercises created in the app are written here before Hevy is contacted; the
whole Hevy catalog is copied here on each exercise sync.

Record key (ADR 0003, Phase 2): an exercise created in the app (exercise_creations.local_keyed=1)
is filed under its local ID in every record (sets, training maxes, refs, workouts). Older and
Hevy-catalog exercises keep their Hevy ID as the key. Only code that talks to Hevy needs the real
Hevy ID, and it translates through hevy_id_for_key / key_for_hevy_id.
"""
import json
import time
import uuid


def save_created(conn, identity, body):
    """Insert or update the local record for an exercise created in the app."""
    now = time.time()
    conn.execute(
        """INSERT INTO local_exercises(id,title,exercise_type,equipment,primary_muscle,other_muscles,
               is_custom,origin,source_id,hevy_id,created_at,updated_at)
           VALUES(?,?,?,?,?,?,1,'app',?,NULL,?,?)
           ON CONFLICT(id) DO UPDATE SET title=excluded.title, exercise_type=excluded.exercise_type,
               equipment=excluded.equipment, primary_muscle=excluded.primary_muscle,
               other_muscles=excluded.other_muscles, source_id=excluded.source_id,
               updated_at=excluded.updated_at""",
        (identity, body['title'], body['exercise_type'], body['equipment_category'], body['muscle_group'],
         json.dumps(body.get('other_muscles') or []), body.get('source_id'), now, now))


def link_hevy(conn, identity, hevy_id):
    """Record the confirmed Hevy ID on a local record. A copy of the same Hevy exercise
    made by a catalog sync in the meantime is the same exercise, so it is folded in."""
    hevy_id = str(hevy_id)
    conn.execute("DELETE FROM local_exercises WHERE hevy_id=? AND id != ? AND origin='hevy'", (hevy_id, identity))
    conn.execute("UPDATE local_exercises SET hevy_id=?, updated_at=? WHERE id=?", (hevy_id, time.time(), identity))


def mirror_hevy(conn, templates):
    """Copy Hevy exercise templates into the local catalog, matched on Hevy ID.
    Local IDs, origin and creation time are never changed by a sync."""
    now = time.time()
    conn.executemany(
        """INSERT INTO local_exercises(id,title,exercise_type,equipment,primary_muscle,other_muscles,
               is_custom,origin,hevy_id,created_at,updated_at)
           VALUES(?,?,?,?,?,?,?,'hevy',?,?,?)
           ON CONFLICT(hevy_id) DO UPDATE SET title=excluded.title,
               exercise_type=COALESCE(excluded.exercise_type, exercise_type),
               equipment=COALESCE(excluded.equipment, equipment),
               primary_muscle=COALESCE(excluded.primary_muscle, primary_muscle),
               other_muscles=excluded.other_muscles,
               is_custom=COALESCE(excluded.is_custom, is_custom), updated_at=excluded.updated_at
           WHERE local_exercises.origin='hevy'""",  # an exercise made here keeps its own name (Hevy keeps the original)
        [(uuid.uuid4().hex, t['title'], t.get('type'), t.get('equipment'), t.get('primary_muscle_group'),
          json.dumps(t.get('secondary_muscle_groups') or []),
          None if t.get('is_custom') is None else int(bool(t.get('is_custom'))), str(t['id']), now, now)
         for t in templates if t.get('id') is not None and t.get('title')])


def title_taken(conn, title, except_id=None):
    """True when another local exercise already uses this name (ignoring case). Every local
    exercise counts, including one Hevy has not accepted: it is already usable here."""
    key = title.strip().casefold()
    rows = conn.execute('SELECT id, title FROM local_exercises').fetchall()
    return any(r['id'] != except_id and r['title'].strip().casefold() == key for r in rows)


# ── Record key <-> Hevy ID ─────────────────────────────────────────────────────

def _local_keyed(conn, key):
    row = conn.execute(
        """SELECT l.hevy_id FROM exercise_creations c JOIN local_exercises l ON l.id = c.id
           WHERE c.id=? AND c.local_keyed=1""", (key,)).fetchone()
    return row


def hevy_id_for_key(conn, key):
    """The real Hevy ID for an exercise record key, or None while Hevy has no copy.
    Older exercises and the Hevy catalog are keyed by their Hevy ID already."""
    row = _local_keyed(conn, key)
    return (row['hevy_id'] if row else key)


def key_for_hevy_id(conn, hevy_id):
    """The record key an exercise is filed under: its local ID when it was made here, else the Hevy ID."""
    row = conn.execute(
        """SELECT c.id FROM exercise_creations c JOIN local_exercises l ON l.id = c.id
           WHERE c.local_keyed=1 AND l.hevy_id=?""", (str(hevy_id),)).fetchone()
    return row['id'] if row else hevy_id


def is_local_only(conn, key):
    """True for an exercise made here that Hevy does not have yet: it has local history only."""
    row = _local_keyed(conn, key)
    return bool(row) and row['hevy_id'] is None


def is_local_keyed(conn, key):
    return _local_keyed(conn, key) is not None


def migrate_creations(conn):
    """One-time, idempotent: give every pre-Phase-2 creation a backup state. Hevy-confirmed ones keep
    their Hevy ID as the record key. Ones Hevy never confirmed become usable here under their local ID
    and wait for the Hevy copy (uncertain ones are looked up, read-only, never reposted)."""
    now = time.time()
    iso = time.strftime('%Y-%m-%dT%H:%M:%S+00:00', time.gmtime(now))
    for row in conn.execute('SELECT * FROM exercise_creations WHERE backup_state IS NULL').fetchall():
        identity, body = row['id'], json.loads(row['payload'])
        prefs = json.loads(row['preferences'] or '{}')
        if row['remote_id']:
            save_created(conn, identity, body)
            link_hevy(conn, identity, row['remote_id'])
            conn.execute('INSERT INTO hevy_exercise_cache(id,title,primary_muscle) VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET '
                         'title=excluded.title, primary_muscle=excluded.primary_muscle', (row['remote_id'], body['title'], body['muscle_group']))
            key, keyed, state, check_at = row['remote_id'], 0, 'backed_up', None
        else:
            save_created(conn, identity, body)
            conn.execute('INSERT INTO hevy_exercise_cache(id,title,primary_muscle) VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET '
                         'title=excluded.title, primary_muscle=excluded.primary_muscle', (identity, body['title'], body['muscle_group']))
            key, keyed = identity, 1
            state, check_at = ('rejected', None) if row['state'] == 'rejected' else ('needs_check', iso)
        if prefs:
            conn.execute('INSERT OR IGNORE INTO exercise_refs(exercise_template_id,step_kg,step_lb,bar_kg,chain_kg,rest_sec,weight_unit) '
                         'VALUES(?,?,?,?,?,?,?)', (key, *[prefs.get(k) for k in ('step_kg', 'step_lb', 'bar_kg', 'chain_kg', 'rest_sec', 'weight_unit')]))
        conn.execute("UPDATE exercise_creations SET state='complete', local_keyed=?, backup_state=?, next_backup_at=?, backup_error=? WHERE id=?",
                     (keyed, state, check_at, 'Hevy did not confirm this exercise; checking Hevy.' if state == 'needs_check' else None, identity))


def bodyweight_catalog(conn):
    """Exercises done with body weight, for the Settings picker (#396): {'id', 'title', 'assisted'}, by title.
    id is the key sets are filed under. Cardio and band work logged as reps only are not bodyweight lifts."""
    rows = conn.execute(
        """SELECT CASE WHEN c.local_keyed=1 THEN l.id ELSE l.hevy_id END AS id, l.title, l.exercise_type
           FROM local_exercises l LEFT JOIN exercise_creations c ON c.id = l.id AND c.local_keyed=1
           WHERE l.exercise_type IN ('reps_only','bodyweight_reps','bodyweight_weighted','bodyweight_assisted',
                                     'bodyweight_assisted_reps')
             AND COALESCE(l.primary_muscle,'') != 'cardio'
             AND NOT (l.exercise_type='reps_only' AND COALESCE(l.equipment,'')='resistance_band')""").fetchall()
    assisted = ('bodyweight_assisted', 'bodyweight_assisted_reps')
    return sorted(({'id': r['id'], 'title': r['title'], 'assisted': r['exercise_type'] in assisted}
                   for r in rows if r['id']), key=lambda e: e['title'].casefold())


def bodyweight_titles(conn):
    """{upper-case ID: title} for every exercise done with body weight, for training stress (#394). Unlike
    bodyweight_catalog, band work logged as reps only is included, and both the local and the Hevy ID are listed."""
    rows = conn.execute(
        """SELECT id, hevy_id, title FROM local_exercises
           WHERE exercise_type IN ('reps_only','bodyweight_reps','bodyweight_weighted','bodyweight_assisted',
                                   'bodyweight_assisted_reps')
             AND COALESCE(primary_muscle,'') != 'cardio'""").fetchall()
    return {key.upper(): r['title'] for r in rows for key in (r['id'], r['hevy_id']) if key}


def get(conn, identity):
    row = conn.execute('SELECT * FROM local_exercises WHERE id=?', (identity,)).fetchone()
    if not row:
        return None
    out = dict(row)
    out['other_muscles'] = json.loads(out['other_muscles'] or '[]')
    out['is_custom'] = None if out['is_custom'] is None else bool(out['is_custom'])
    return out
