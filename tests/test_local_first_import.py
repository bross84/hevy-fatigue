"""Local-first saves meet the Hevy importer (ADR 0003). Each case runs in a fresh process because the host and
the logging app share module names. Temporary SQLite databases, a throwaway key file and mocked Hevy clients only."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest

PRELUDE = '''
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch
from uuid import uuid4
import httpx
import main
import importer
import host_archive
import training_integration
from database import SessionLocal, WorkoutLog, WorkoutSession, ArchivedWorkout
from training import app as training, workout_saves, hevy_backup, hevy_links
from training.storage import get_db

main.startup()
remote = Mock()
remote.create_workout.return_value = {'id': 'saved'}
remote.list_workouts.return_value = {'workouts': [], 'page_count': 1}
HEVY = {'workouts': [], 'page_count': 1}

def run_backup(minutes=0, client=None):
    c = client or remote
    return hevy_backup.run_once(lambda: c, now=datetime.now(timezone.utc) + timedelta(minutes=minutes, seconds=1))

def make(title='ST Test', weight=100, rpe=5, start='2026-10-29T10:00:00Z'):
    return training.WorkoutEntry(client_workout_id=uuid4(), title=title, start_time=start, end_time='2026-10-29T11:00:00Z',
        exercises=[dict(exercise_template_id='sq', title='Squat', sets=[dict(weight_kg=weight, reps=5, rpe=rpe)])])

def hevy_copy(entry, hevy_id='saved', **changes):
    body = workout_saves.read(entry.client_workout_id)['hevy_payload']
    import json
    workout = json.loads(body)['workout']
    for ex in workout['exercises']:
        ex['title'] = 'Squat'  # Hevy always names the exercise when it lists a workout
    return {**workout, 'id': hevy_id, **changes}

def sync_events(events=(), listing=None):
    client = Mock(); client.test_connection.return_value = True
    client.get_workouts.return_value = listing or HEVY
    client.get_workout_events.return_value = {'events': list(events), 'page_count': 1}
    with patch('importer.HevyClient', return_value=client), SessionLocal() as db:
        main.trigger_sync(db=db)

def full_sync(listing):
    client = Mock(); client.test_connection.return_value = True
    client.get_workouts.return_value = listing
    client.get_workout_events.return_value = {'events': [], 'page_count': 1}
    with patch('importer.HevyClient', return_value=client), SessionLocal() as db:
        main.trigger_sync_full(db=db)

def sessions():
    with SessionLocal() as db:
        return [(s.hevy_workout_id, s.source) for s in db.query(WorkoutSession).order_by(WorkoutSession.id)]

def logs(key):
    with SessionLocal() as db:
        return [(round(l.weight_lbs / 2.20462262185), l.reps, l.rpe) for l in db.query(WorkoutLog).filter(WorkoutLog.workout_id == key)]

def sets(key):
    with get_db() as conn:
        return [(r[0], r[1]) for r in conn.execute('SELECT weight_kg, rpe FROM logged_sets WHERE hevy_workout_id=? ORDER BY set_number', (key,))]

sync_events()  # the first sync is a full import; later ones read the events feed
'''


def run(script):
    with tempfile.TemporaryDirectory() as folder:
        env = {**os.environ, 'DB_PATH': str(Path(folder) / 'host.db'), 'RACKBOOK_DB_PATH': str(Path(folder) / 'rack.db'),
               'PYTHONIOENCODING': 'utf-8', 'FERNET_KEY_PATH': str(Path(folder) / 'key'),
               'HEVY_WRITES_ENABLED': '1', 'HEVY_BACKUP_WORKER': '0'}  # a mocked client only; no worker thread
        return subprocess.run([sys.executable, '-c', PRELUDE + textwrap.dedent(script)], env=env,
                              capture_output=True, text=True, encoding='utf-8', timeout=90)


class LocalFirstImportTests(unittest.TestCase):

    def check(self, script):
        result = run(script)
        self.assertEqual(result.returncode, 0, result.stderr[-3000:])

    def test_a_save_reaches_the_dashboard_under_its_record_key_before_hevy_has_it(self):
        self.check('''
            e = make(); key = str(e.client_workout_id)
            assert workout_saves.save(e)['state'] == 'complete'
            remote.create_workout.assert_not_called()
            assert sessions() == [(key, 'app')], sessions()
            assert len(logs(key)) == 1, logs(key)
        ''')

    def test_the_echo_of_our_own_backup_is_skipped_not_imported_again(self):
        self.check('''
            e = make(); key = str(e.client_workout_id)
            workout_saves.save(e); run_backup()
            copy = hevy_copy(e)
            sync_events([{'type': 'updated', 'workout': copy}])
            sync_events([{'type': 'updated', 'workout': copy}])
            assert sessions() == [(key, 'app')], sessions()
        ''')

    def test_a_hevy_edit_is_accepted_keeping_low_exact_rpes(self):
        self.check('''
            e = make(weight=100, rpe=5); key = str(e.client_workout_id)
            workout_saves.save(e); run_backup()
            copy = hevy_copy(e)
            copy['exercises'][0]['sets'][0]['weight_kg'] = 105
            copy['exercises'][0]['sets'][0]['rpe'] = None
            sync_events([{'type': 'updated', 'workout': copy}])
            assert sessions() == [(key, 'app')], sessions()
            assert sets(key) == [(105, 5)], sets(key)       # new weight from Hevy, exact RPE 5 kept
            assert logs(key)[0][0] == 105, logs(key)
        ''')

    def test_a_hevy_edit_is_ignored_while_server_changes_are_unsent(self):
        self.check('''
            e = make(); key = str(e.client_workout_id)
            workout_saves.save(e); run_backup()
            with get_db() as conn:
                conn.execute("UPDATE workout_saves SET local_revision=2,backup_state='queued' WHERE client_workout_id=?", (key,))
            copy = hevy_copy(e); copy['exercises'][0]['sets'][0]['weight_kg'] = 140
            sync_events([{'type': 'updated', 'workout': copy}])
            assert sets(key) == [(100, 5)], sets(key)
            row = workout_saves.read(key)
            assert row['backup_state'] == 'queued' and 'replaced by this app' in row['sync_note'], row
        ''')

    def test_a_copy_that_arrives_while_the_save_needs_a_check_is_linked_not_duplicated(self):
        self.check('''
            e = make(); key = str(e.client_workout_id)
            workout_saves.save(e)
            remote.create_workout.side_effect = httpx.ReadTimeout('slow')
            run_backup()
            assert workout_saves.read(key)['backup_state'] == 'needs_check'
            copy = hevy_copy(e, 'late-1')
            sync_events([{'type': 'updated', 'workout': copy}])
            assert sessions() == [(key, 'app')], sessions()       # skipped, not imported under the Hevy ID
            remote.list_workouts.return_value = {'workouts': [copy], 'page_count': 1}
            run_backup(minutes=5)
            assert workout_saves.read(key)['hevy_workout_id'] == 'late-1'
            assert sessions() == [(key, 'app')], sessions()
            assert remote.create_workout.call_count == 1
        ''')

    def test_a_workout_that_only_hevy_has_is_still_imported_under_its_hevy_id(self):
        self.check('''
            other = {'id': 'elsewhere', 'title': 'Other', 'start_time': '2026-10-20T10:00:00Z', 'end_time': '2026-10-20T11:00:00Z',
                     'exercises': [{'exercise_template_id': 'sq', 'title': 'Squat', 'sets': [{'type': 'normal', 'weight_kg': 60, 'reps': 5, 'rpe': 7}]}]}
            sync_events([{'type': 'updated', 'workout': other}])
            assert sessions() == [('elsewhere', 'hevy')], sessions()
        ''')

    def test_a_delete_in_hevy_archives_and_restore_puts_it_back_marked_not_in_hevy(self):
        self.check('''
            e = make(); key = str(e.client_workout_id)
            workout_saves.save(e); run_backup()
            sync_events([{'type': 'deleted', 'id': 'saved'}])
            assert sessions() == [] and logs(key) == [] and sets(key) == []
            with SessionLocal() as db:
                assert [a['key'] for a in training_integration.list_archived(db)] == [key]
            # An update for the same Hevy workout must not bring it back.
            sync_events([{'type': 'updated', 'workout': hevy_copy(e)}])
            assert sessions() == [], sessions()
            remote.create_workout.return_value = {'id': 'saved-2'}
            with SessionLocal() as db:
                assert training_integration.restore_workout(db, key)
            assert sessions() == [(key, 'app')], sessions()
            assert len(sets(key)) == 1
            row = workout_saves.read(key)
            assert row['backup_state'] == 'queued' and row['hevy_workout_id'] is None, row
            run_backup(minutes=1)
            assert workout_saves.read(key)['hevy_workout_id'] == 'saved-2'
        ''')

    def test_deleting_here_archives_both_sides_and_restoring_brings_both_back(self):
        self.check('''
            e = make(); key = str(e.client_workout_id)
            workout_saves.save(e); run_backup()
            with SessionLocal() as db:
                result = training_integration.delete_workout(db, key)
            assert result['hevy_delete_pending'] and "can't delete" in result['message'], result
            assert sessions() == [] and sets(key) == []
            assert run_backup(minutes=30) == []                        # an archived workout is never sent
            with SessionLocal() as db:
                assert training_integration.restore_workout(db, key)
            assert sessions() == [(key, 'app')] and len(sets(key)) == 1 and len(logs(key)) == 1
            with SessionLocal() as db:
                assert training_integration.list_archived(db) == []
        ''')

    def test_a_full_sync_keeps_a_save_hevy_does_not_have_yet(self):
        self.check('''
            backed = make(title='Backed up', start='2026-10-28T10:00:00Z'); pending = make(title='Not sent yet')
            workout_saves.save(backed); run_backup()
            remote.create_workout.side_effect = httpx.ConnectError('down')
            workout_saves.save(pending); run_backup(minutes=1)
            full_sync({'workouts': [hevy_copy(backed)], 'page_count': 1})
            keys = {s[0] for s in sessions()}
            assert keys == {str(backed.client_workout_id), str(pending.client_workout_id)}, sessions()
            assert len(sets(str(pending.client_workout_id))) == 1
        ''')

    def test_a_full_sync_does_not_bring_back_an_archived_workout(self):
        self.check('''
            e = make(); key = str(e.client_workout_id)
            workout_saves.save(e); run_backup()
            copy = hevy_copy(e)
            with SessionLocal() as db:
                training_integration.delete_workout(db, key)
            full_sync({'workouts': [copy], 'page_count': 1})   # Hevy still lists it: the delete there is by hand
            assert sessions() == [], sessions()
            assert logs(key) == []
        ''')

    def test_full_sync_replay_is_repeatable(self):
        self.check('''
            e = make(); key = str(e.client_workout_id)
            workout_saves.save(e)
            full_sync(HEVY); full_sync(HEVY)
            assert sessions() == [(key, 'app')], sessions()
            assert len(logs(key)) == 1
        ''')


    # Sets rated below what Hevy stores keep their exact RPE for stress and average RPE (#231).

    def test_a_low_rated_save_keeps_its_exact_rpe_beside_a_blank_hevy_rpe(self):
        self.check(EXACT + textwrap.dedent('''
            for rpe, stored, exact in ((5, None, 5), (6.5, None, 6.5), (8, 8, None)):
                e = lift([(100, rpe)]); key = str(e.client_workout_id)
                workout_saves.save(e)
                assert rated(key) == [(stored, exact)], (rpe, rated(key))
                assert hevy_copy(e)['exercises'][0]['sets'][0]['rpe'] == stored, hevy_copy(e)
        '''))

    def test_a_low_rated_set_has_the_same_estimated_max_as_one_with_no_rpe(self):
        self.check(EXACT + textwrap.dedent('''
            maxes = []
            for rpe in (5, None):
                e = lift([(100, rpe)]); key = str(e.client_workout_id)
                workout_saves.save(e)
                with SessionLocal() as db:
                    maxes.append(db.query(WorkoutLog).filter(WorkoutLog.workout_id == key).one().estimated_1rm)
            assert maxes[0] == maxes[1], maxes
        '''))

    def test_a_workout_dated_before_the_start_is_never_recounted(self):
        self.check(EXACT + textwrap.dedent('''
            set_start('2026-10-30')
            e = lift([(100, 5)]); key = str(e.client_workout_id)
            workout_saves.save(e)
            assert rated(key) == [(None, None)], rated(key)
            full_sync(HEVY)
            assert rated(key) == [(None, None)], rated(key)
        '''))

    def test_each_exact_rpe_lands_on_its_own_set_and_survives_a_full_sync(self):
        self.check(EXACT + textwrap.dedent('''
            e = lift([(60, 4, 'warmup'), (100, 5), (100, 8), (100, 6.5), (100, None)]); key = str(e.client_workout_id)
            workout_saves.save(e)
            want = [(None, 5), (8, None), (None, 6.5), (None, None)]
            assert rated(key) == want, rated(key)
            full_sync(HEVY)
            assert rated(key) == want, rated(key)
        '''))

    def test_an_accepted_hevy_edit_keeps_drops_or_replaces_the_exact_rpe(self):
        self.check(EXACT + textwrap.dedent('''
            e = lift([(100, 5)]); key = str(e.client_workout_id)
            workout_saves.save(e); run_backup()
            def edit(**changes):
                copy = hevy_copy(e)
                copy['exercises'][0]['sets'][0].update(changes)
                sync_events([{'type': 'updated', 'workout': copy}])
            edit(weight_kg=105, rpe=None)
            assert logs(key)[0][0] == 105 and rated(key) == [(None, 5)], (logs(key), rated(key))
            edit(weight_kg=105, reps=6, rpe=None)
            assert rated(key) == [(None, None)], rated(key)
            edit(weight_kg=105, reps=6, rpe=9)
            assert rated(key) == [(9, None)], rated(key)
        '''))

    def test_archive_then_restore_keeps_the_exact_rpe(self):
        self.check(EXACT + textwrap.dedent('''
            e = lift([(100, 5)]); key = str(e.client_workout_id)
            workout_saves.save(e)
            with SessionLocal() as db:
                training_integration.delete_workout(db, key)
            with SessionLocal() as db:
                assert training_integration.restore_workout(db, key)
            assert rated(key) == [(None, 5)], rated(key)
        '''))


EXACT = '''
import session_scoring
from database import AppSetting

def set_start(day):
    with SessionLocal() as db:
        db.query(AppSetting).filter_by(key=session_scoring.EXACT_RPE_START_SETTING).update({'value': day})
        db.commit()

def lift(sets):
    built = [dict(weight_kg=s[0], reps=5, rpe=s[1], type=s[2] if len(s) > 2 else 'normal') for s in sets]
    return training.WorkoutEntry(client_workout_id=uuid4(), title='ST Test', start_time='2026-10-29T10:00:00Z',
        end_time='2026-10-29T11:00:00Z', exercises=[dict(exercise_template_id='sq', title='Squat', sets=built)])

def rated(key):
    with SessionLocal() as db:
        rows = db.query(WorkoutLog).filter(WorkoutLog.workout_id == key).order_by(WorkoutLog.id)
        return [(l.rpe, l.exact_rpe) for l in rows]

set_start('2026-10-29')
'''


if __name__ == '__main__':
    unittest.main()
