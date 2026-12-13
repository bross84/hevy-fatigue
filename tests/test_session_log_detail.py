"""Session Log Show Details after Recent merged into it (#198): sets in the order done, exercise notes and
the workout description. Temporary SQLite only; the Hevy client is mocked."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import database
import main
from database import Base, WorkoutLog, WorkoutSession

DAY = date(2026, 12, 4)


class DetailOrderTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.sessions = sessionmaker(bind=self.engine)
        self.db = self.sessions()
        self.addCleanup(self.engine.dispose)
        self.addCleanup(self.db.close)

        def dependency():
            with self.sessions() as db:
                yield db
        main.app.dependency_overrides[main.get_db] = dependency
        self.addCleanup(main.app.dependency_overrides.clear)
        self.client = TestClient(main.app)

    def test_exercises_and_sets_come_in_the_order_done_with_notes_and_description(self):
        self.db.add(WorkoutSession(hevy_workout_id='w1', workout_date=DAY, workout_title='Lower A', modality='strength',
                                   verification_status='verified', duration_minutes=55,
                                   description='Legs felt heavy.'))
        # Done squat -> bench -> row; alphabetical would be bench, row, squat.
        for title, ex_id, notes, sets in (('Squat (Barbell)', 'sq', 'Belt on top set', ((315, 3, 8), (275, 5, None))),
                                          ('Bench Press (Barbell)', 'bp', None, ((185, 5, 7),)),
                                          ('Row (Barbell)', 'rw', 'Strict', ((155, 8, 7),))):
            for number, (lbs, reps, rpe) in enumerate(sets):
                self.db.add(WorkoutLog(date=DAY, workout_id='w1', exercise_id=ex_id, exercise_title=title, set_number=number,
                                       weight_lbs=lbs, reps=reps, rpe=rpe, notes=notes))
        self.db.commit()
        detail = self.client.get('/api/workout-sessions/w1').json()
        self.assertEqual(['Squat (Barbell)', 'Bench Press (Barbell)', 'Row (Barbell)'],
                         [e['exercise_title'] for e in detail['exercises']])
        self.assertEqual(['sq', 'bp', 'rw'], [e['exercise_id'] for e in detail['exercises']])
        self.assertEqual(['Belt on top set', None, 'Strict'], [e['notes'] for e in detail['exercises']])
        self.assertEqual([315, 275, 185, 155], [s['weight_lbs'] for s in detail['sets']])
        self.assertEqual('Legs felt heavy.', detail['session']['description'])

    def test_each_exercise_carries_e1rm_volume_reps_and_its_own_stress(self):
        self.db.add(WorkoutSession(hevy_workout_id='w2', workout_date=DAY, workout_title='Upper', modality='strength',
                                   verification_status='verified', duration_minutes=50))
        for title, ex_id, sets in (('Squat (Barbell)', 'sq', ((315, 3, 8, 361.0), (275, 5, 7.5, 340.0))),
                                   ('Curl (Dumbbell)', 'cu', ((30, 12, None, 45.0),))):
            for number, (lbs, reps, rpe, e1rm) in enumerate(sets):
                self.db.add(WorkoutLog(date=DAY, workout_id='w2', exercise_id=ex_id, exercise_title=title, set_number=number,
                                       weight_lbs=lbs, reps=reps, rpe=rpe, estimated_1rm=e1rm))
        self.db.commit()
        detail = self.client.get('/api/workout-sessions/w2').json()
        squat, curl = detail['exercises']
        self.assertEqual(361.0, squat['top_e1rm'])
        self.assertEqual(315 * 3 + 275 * 5, squat['total_volume'])
        self.assertEqual(8, squat['total_reps'])
        self.assertEqual(2, squat['stress']['rated_sets'])
        self.assertGreater(squat['stress']['central'], 0)
        self.assertGreater(squat['stress']['peripheral'], 0)
        self.assertAlmostEqual(squat['stress']['central'] + squat['stress']['peripheral'], squat['stress']['total'], places=1)
        self.assertEqual({'rated_sets', 'central', 'peripheral', 'total'}, set(curl['stress']))


class MigrationTests(unittest.TestCase):
    def test_startup_adds_the_description_column_to_existing_sessions(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        engine = create_engine('sqlite:///' + str(Path(folder.name) / 'host.db'), connect_args={'check_same_thread': False})
        try:
            with engine.begin() as conn:
                conn.execute(text('CREATE TABLE workout_sessions (id INTEGER PRIMARY KEY, hevy_workout_id VARCHAR, '
                                  'workout_date DATE, modality_note VARCHAR)'))
                conn.execute(text("INSERT INTO workout_sessions (hevy_workout_id, workout_date) VALUES ('old', '2026-11-01')"))
            with patch.object(database, 'engine', engine):
                database.init_db()
                database.init_db()
            with engine.connect() as conn:
                self.assertIn('description', {row[1] for row in conn.execute(text('PRAGMA table_info(workout_sessions)'))})
                self.assertIsNone(conn.execute(text("SELECT description FROM workout_sessions WHERE hevy_workout_id='old'")).fetchone()[0])
        finally:
            engine.dispose()   # Windows cannot remove an open database file.


IMPORT_SCRIPT = '''
from unittest.mock import Mock, patch
import main
from database import SessionLocal, WorkoutLog, WorkoutSession
main.startup()
raw = dict(id='w1', title='Lower A', description='  Legs felt heavy.  ', start_time='2026-11-16T15:00:00Z', end_time='2026-11-16T15:55:00Z',
           exercises=[dict(exercise_template_id='sq', title='Squat', notes='Belt on top set',
                           sets=[dict(index=0, type='warmup', weight_kg=60, reps=5), dict(index=1, type='normal', weight_kg=140, reps=3, rpe=8)]),
                      dict(exercise_template_id='bp', title='Bench Press', notes='', sets=[dict(index=0, type='normal', weight_kg=80, reps=5, rpe=7)])])
client = Mock(); client.test_connection.return_value = True
client.get_workouts.return_value = {'workouts': [raw], 'page_count': 1}
client.get_workout_events.return_value = {'events': [], 'page_count': 1}
with patch('importer.HevyClient', return_value=client), SessionLocal() as db:
    main.trigger_sync_full(db=db)
    print('description', repr(db.query(WorkoutSession).one().description))
    for row in db.query(WorkoutLog).order_by(WorkoutLog.id):
        print('set', row.exercise_id, repr(row.notes))
'''


class ImporterTests(unittest.TestCase):
    def test_import_keeps_the_description_and_exercise_notes_in_order(self):
        with tempfile.TemporaryDirectory() as folder:
            env = {**os.environ, 'DB_PATH': str(Path(folder) / 'host.db'), 'RACKBOOK_DB_PATH': str(Path(folder) / 'rack.db'),
                   'FERNET_KEY_PATH': str(Path(folder) / 'key'), 'HEVY_WRITES_ENABLED': '0',
                   'TZ': 'America/New_York', 'PYTHONIOENCODING': 'utf-8'}
            result = subprocess.run([sys.executable, '-c', IMPORT_SCRIPT], env=env, capture_output=True, text=True,
                                    encoding='utf-8', timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr)
            lines = [line for line in result.stdout.splitlines() if line.startswith(('description', 'set '))]
            self.assertEqual(["description 'Legs felt heavy.'", "set sq 'Belt on top set'", "set bp None"], lines)


if __name__ == '__main__':
    unittest.main()
