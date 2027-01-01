"""Host adapters; logging never imports monitoring calculation internals.

Host code reaches the logging database only through this module (ADR 0003: record keys, Hevy links, archive).
"""
import logging
import threading
from contextlib import closing

logger = logging.getLogger(__name__)

_host_started = False


def enable():
    global _host_started
    _host_started = True
    # Logging reads Hevy-only history and recoverable-volume status through these providers,
    # never by importing host tables (ADR 0003, Phase 3; #339).
    import host_history
    from training import host_reader
    host_reader.register(host_history)
    import recoverable_volume
    from training import session_advice
    session_advice.register_volume_provider(recoverable_volume)


def hevy_mode():
    """The Hevy backup switch (on, paused, off). Anything but 'on' stops the host importing from Hevy (ADR 0003)."""
    if not _host_started:
        return 'on'
    try:
        from training import hevy_mode as switch
        return switch.get()
    except Exception:
        logger.error('Could not read the Hevy backup switch; treating it as on')
        return 'on'


def weigh_ins():
    """Stored weigh-ins, raw and oldest first, for body weight in pull-ups and dips (#392). [] when unavailable."""
    if not _host_started:
        return []
    try:
        from training import body_weight
        return body_weight.list_body_measurements()
    except Exception:
        logger.error('Could not read the stored weigh-ins')
        return []


def bodyweight_exercises():
    """The library's bodyweight exercises, for the Settings picker (#396). [] when unavailable."""
    if not _host_started:
        return []
    try:
        from training import local_exercises
        from training.storage import get_db
        with closing(get_db()) as conn:
            return local_exercises.bodyweight_catalog(conn)
    except Exception:
        logger.error('Could not read the bodyweight exercises')
        return []


def bodyweight_titles():
    """{upper-case exercise ID: title} of the library's bodyweight exercises, for training stress (#394).
    {} when unavailable."""
    if not _host_started:
        return {}
    try:
        from training import local_exercises
        from training.storage import get_db
        with closing(get_db()) as conn:
            return local_exercises.bodyweight_titles(conn)
    except Exception:
        logger.error('Could not read the bodyweight exercise titles')
        return {}


def monitoring_visible(workout_id):
    """A later normal/manual sync may have imported a previously delayed save."""
    if not _host_started or not workout_id:
        return False
    from database import SessionLocal, WorkoutSession
    with SessionLocal() as db:
        return db.query(WorkoutSession).filter_by(hevy_workout_id=workout_id).first() is not None


def request_monitoring_refresh(workout_id):
    # The usual host entry point owns locking, credential resolution and imports.
    # A delayed Hevy result stays pending; this adapter never posts a workout.
    if not _host_started:
        return 'pending'
    from database import SessionLocal, WorkoutSession
    import main
    if not main._sync_lock.acquire(blocking=False):
        return 'pending'
    main._sync_lock.release()
    def refresh():
        with SessionLocal() as db:
            try:
                # Use this run's own outcome (#148). If another sync grabbed the lock
                # first, its result is not ours: stay pending for a later sync to settle.
                outcome = main.run_incremental_sync(db)
                from training.workout_saves import monitoring_status
                if outcome.get('status') == 'already_running':
                    monitoring_status(workout_id, 'pending')
                    return
                failed = outcome.get('status') == 'failed' or bool((outcome.get('result') or {}).get('error'))
                visible = db.query(WorkoutSession).filter_by(hevy_workout_id=workout_id).first()
                if visible:
                    # The session may have been imported before the save finished locally (#199).
                    from importer import _fill_srpe_from_log
                    _fill_srpe_from_log(db, workout_id)
                    db.commit()
                monitoring_status(workout_id, 'failed' if failed else 'complete' if visible else 'pending')
            except Exception as exc:
                from training.workout_saves import monitoring_status
                try:
                    monitoring_status(workout_id, 'pending' if getattr(exc,'status_code',None)==409 else 'failed')
                except Exception:
                    pass
    threading.Thread(target=refresh, daemon=True).start()
    return 'pending'


# ── ADR 0003: record keys, Hevy links, archive ────────────────────────────────

def hevy_decision(workout):
    """What the importer does with a Hevy workout: (action, record_key). See training.hevy_links.handle_hevy_workout."""
    if not _host_started:
        return 'import', workout.get('id')
    try:
        from training import hevy_links
        return hevy_links.handle_hevy_workout(workout)
    except Exception:
        logger.error('Could not check a Hevy workout against local saves; importing it under its Hevy ID')
        return 'import', workout.get('id')


def record_key_for_hevy(hevy_id):
    if not _host_started:
        return hevy_id
    from training import hevy_links
    return hevy_links.record_key_for_hevy(hevy_id)


def hevy_id_for(record_key):
    """The Hevy ID behind a record key (the key itself for an import), or None when Hevy has no copy."""
    if not _host_started:
        return record_key
    from training import hevy_links
    return hevy_links.hevy_id_for(record_key)


def link_for_hevy(hevy_id):
    if not _host_started:
        return None
    from training import hevy_links
    return hevy_links.link_for_hevy(hevy_id)


def pending_match(workout):
    if not _host_started:
        return None
    from training import hevy_links
    return hevy_links.pending_match(workout)


def apply_hevy_update(record_key, workout):
    from training import hevy_links
    return hevy_links.apply_hevy_update(record_key, workout)


def host_archived(db, hevy_id):
    import host_archive
    return host_archive.is_archived(db, hevy_id)


def record_local_workout(record_key, workout):
    """Write a workout saved on this server to the dashboard (host tables), without waiting on Hevy."""
    if not _host_started:
        return 'pending'
    from database import SessionLocal
    import importer
    from training.workout_saves import monitoring_status
    with SessionLocal() as db:
        try:
            importer.apply_local_workout(db, workout, workout_key=record_key)
            db.commit()
        except Exception:
            db.rollback()
            logger.error('The dashboard copy of a saved workout could not be written')
            monitoring_status(record_key, 'failed')
            return 'failed'
    monitoring_status(record_key, 'complete')
    return 'complete'


def catch_up_local_workouts():
    """Write the dashboard copy of any saved workout that is missing it, for example one saved while Force Full Sync
    held the host database (#383). Returns how many were written. Never raises: a sync must not fail over this."""
    if not _host_started:
        return 0
    count = 0
    try:
        from training import hevy_links
        from training.workout_saves import monitoring_status
        for key in hevy_links.keys_missing_from_dashboard():
            if monitoring_visible(key):
                monitoring_status(key, 'complete')  # it got there another way; never rewrite a copy that exists
                continue
            workout = hevy_links.local_workout(key)
            if workout and record_local_workout(key, workout) == 'complete':
                count += 1
    except Exception:
        logger.error('Could not check for saved workouts missing from the dashboard')
    return count


def relink(hevy_id, record_key):
    """Hevy now has a copy of a saved workout: drop any dashboard rows filed under the Hevy ID (a duplicate import)
    and make sure the local copy is on the dashboard under the record key."""
    if not _host_started:
        return
    from database import SessionLocal, WorkoutLog, WorkoutSession
    from training import hevy_links
    import importer
    with SessionLocal() as db:
        if hevy_id != record_key:
            db.query(WorkoutLog).filter(WorkoutLog.workout_id == hevy_id).delete(synchronize_session=False)
            db.query(WorkoutSession).filter(WorkoutSession.hevy_workout_id == hevy_id).delete(synchronize_session=False)
        if db.query(WorkoutSession).filter(WorkoutSession.hevy_workout_id == record_key).first() is None:
            workout = hevy_links.local_workout(record_key)
            if workout:
                importer.apply_local_workout(db, workout, workout_key=record_key)
        db.commit()


def replay_local_workouts(db, canonical_map=None):
    """After a full re-import, re-apply every non-archived app-saved workout from local records (server wins)."""
    if not _host_started:
        return 0
    from training import hevy_links
    import importer
    count = 0
    for key, workout in hevy_links.local_workouts():
        try:
            importer.apply_local_workout(db, workout, workout_key=key, canonical_map=canonical_map)
            count += 1
        except Exception:
            logger.error('A saved workout could not be re-applied after the full sync')
    return count


def hevy_deleted(db, hevy_id):
    """Hevy says a workout was deleted: archive it (restorable) instead of removing it."""
    import host_archive
    action, key = 'unlinked', hevy_id
    if _host_started:
        try:
            from training import hevy_links
            action, key = hevy_links.handle_deleted(hevy_id)
        except Exception:
            logger.error('Could not archive the logging side of a workout Hevy deleted')
    if action == 'cleared':
        return  # already archived here; the Hevy copy is now gone too
    host_archive.archive(db, key, 'deleted_in_hevy', hevy_id)


def delete_workout(db, key):
    """The athlete deletes a workout here: archive it (restorable). Hevy's API cannot delete, so say so.
    Returns None if there is no such workout, else {title, date, hevy_delete_pending, message}."""
    from database import WorkoutSession
    import host_archive
    session = db.query(WorkoutSession).filter(WorkoutSession.hevy_workout_id == key).first()
    row = None
    if _host_started:
        from training import workout_archive
        row = workout_archive.archive(key, 'deleted_here')
    if session is None and row is None:
        return None
    title = session.workout_title if session is not None else workout_archive.title_of(row)
    day = session.workout_date.isoformat() if session is not None else ''
    if row is not None:
        hevy_id = row['hevy_workout_id']
    else:
        hevy_id = key  # a Hevy-only workout is filed under its Hevy ID
    host_archive.archive(db, key, 'deleted_here', hevy_id)
    db.commit()
    pending = bool(hevy_id)
    message = (f"Hevy's API can't delete workouts. Open Hevy and delete '{title}' from {day} by hand." if pending else None)
    return {'key': key, 'title': title, 'date': day, 'hevy_delete_pending': pending, 'message': message}


def restore_workout(db, key):
    """Bring an archived workout back on both sides. Returns False if nothing is archived under the key."""
    import host_archive
    restored = host_archive.restore(db, key)
    logged = False
    if _host_started:
        from training import workout_archive
        try:
            workout_archive.restore(key)
            logged = True
        except Exception as exc:
            if getattr(exc, 'status_code', None) != 404:
                raise
    db.commit()
    return restored is not None or logged


def list_archived(db):
    """Archived workouts, newest first: the dashboard's copies plus app saves whose dashboard copy never existed."""
    import host_archive
    items = host_archive.list_archived(db)
    pending = {}
    if _host_started:
        from training import workout_archive
        logged = workout_archive.list_archived()
        pending = {i['key']: i['hevy_delete_pending'] for i in logged}
        known = {i['key'] for i in items}
        items += [i for i in logged if i['key'] not in known]
    for item in items:
        item['hevy_delete_pending'] = bool(pending.get(item['key'], item.get('reason') == 'deleted_here' and bool(item.get('hevy_workout_id'))))
    return items


def backup_info(record_keys):
    """{record_key: {backup_state, backup_error, sync_note, hevy_delete_pending}} for workouts saved here."""
    if not _host_started or not record_keys:
        return {}
    try:
        from training import hevy_links
        return hevy_links.backup_info(record_keys)
    except Exception:
        return {}
