"""Phase 3 of ADR 0003 on the combined host: the Hevy backup switch stops imports without touching data, and Recent
and history read Hevy-only workouts from the dashboard's own tables. Each case runs in a fresh process because the host
and the logging app share module names. Temporary SQLite databases and mocked Hevy clients only."""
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
from rackbook import main as training, workout_saves, hevy_backup, hevy_links
from rackbook.database import get_db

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

OLD = {'id': 'hv-1', 'title': 'Old Hevy', 'start_time': '2026-09-20T10:00:00Z', 'end_time': '2026-09-20T11:00:00Z',
       'exercises': [{'title': 'Squat', 'exercise_template_id': 'sq', 'sets': [
           {'index': 1, 'type': 'normal', 'weight_kg': 100, 'reps': 5, 'rpe': 8}]}]}
from rackbook import hevy_mode, host_reader

sync_events()  # the first sync is a full import; later ones read the events feed
'''


def run(script):
    with tempfile.TemporaryDirectory() as folder:
        env = {**os.environ, 'DB_PATH': str(Path(folder) / 'host.db'), 'RACKBOOK_DB_PATH': str(Path(folder) / 'rack.db'),
               'PYTHONIOENCODING': 'utf-8', 'FERNET_KEY_PATH': str(Path(folder) / 'key'),
               'HEVY_WRITES_ENABLED': '1', 'HEVY_BACKUP_WORKER': '0'}  # a mocked client only; no worker thread
        return subprocess.run([sys.executable, '-c', PRELUDE + textwrap.dedent(script)], env=env,
                              capture_output=True, text=True, encoding='utf-8', timeout=90)


class HevySwitchTests(unittest.TestCase):

    def check(self, script):
        result = run(script)
        self.assertEqual(result.returncode, 0, result.stderr[-3000:])

    def test_a_workout_only_in_hevy_is_imported_when_on_and_not_when_paused_or_off(self):
        self.check('''
            assert training_integration.hevy_mode() == 'on'
            for mode in ('paused', 'off'):
                hevy_mode.set_mode(mode)
                assert training_integration.hevy_mode() == mode
                sync_events([{'type': 'updated', 'workout': OLD}])
                assert [s for s in sessions() if s[0] == 'hv-1'] == [], (mode, sessions())
            hevy_mode.set_mode('on')
            sync_events([{'type': 'updated', 'workout': OLD}])
            assert [s for s in sessions() if s[0] == 'hv-1'] == [('hv-1', 'hevy')], sessions()
        ''')

    def test_paused_sync_and_full_sync_report_it_and_touch_nothing(self):
        self.check('''
            e = make(); key = str(e.client_workout_id)
            workout_saves.save(e)
            before = sessions()
            hevy_mode.set_mode('paused')
            client = Mock()
            with patch('importer.HevyClient', return_value=client), SessionLocal() as db:
                one = main.trigger_sync(db=db)
                full = main.trigger_sync_full(db=db)
            assert one['status'] == 'paused' and full['status'] == 'paused', (one, full)
            client.get_workouts.assert_not_called(); client.get_workout_events.assert_not_called()
            assert sessions() == before and len(logs(key)) == 1, (sessions(), before)   # nothing wiped
        ''')

    def test_the_queue_is_kept_while_paused_and_resumes_when_switched_on(self):
        self.check('''
            e = make(); key = str(e.client_workout_id)
            workout_saves.save(e)
            hevy_mode.set_mode('paused')
            assert run_backup() == []
            remote.create_workout.assert_not_called()
            assert hevy_mode.status()['queued'] == 1, hevy_mode.status()
            hevy_mode.set_mode('on')
            run_backup(minutes=1)
            remote.create_workout.assert_called_once()
            assert hevy_mode.status()['queued'] == 0, hevy_mode.status()
        ''')

    def test_recent_and_history_include_a_hevy_only_workout_from_the_dashboard_tables(self):
        self.check('''
            sync_events([{'type': 'updated', 'workout': OLD}])
            e = make(); key = str(e.client_workout_id)
            workout_saves.save(e)
            page = host_reader.recent_workouts(1, 10)
            ids = [w['id'] for w in page['workouts']]
            assert ids == [key, 'hv-1'], ids      # newest first; the app save appears once, from its own record
            old = page['workouts'][1]
            s = old['exercises'][0]['sets'][0]
            assert (old['title'], round(s['weight_kg']), s['reps'], s['rpe']) == ('Old Hevy', 100, 5, 8), old
            rows = host_reader.hevy_only_history('sq')
            assert [(r['workout_id'], round(r['weight_kg']), r['reps']) for r in rows] == [('hv-1', 100, 5)], rows
        ''')

    def test_a_workout_saved_here_is_not_read_back_from_the_dashboard_copy(self):
        self.check('''
            e = make(); key = str(e.client_workout_id)
            workout_saves.save(e)
            assert host_reader.hevy_only_history('sq') == []     # its sets come from the app's own record
            assert [w['id'] for w in host_reader.recent_workouts(1, 10)['workouts']] == [key]
        ''')


if __name__ == '__main__':
    unittest.main()
