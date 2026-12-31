"""Session Log Show Details after Recent merged into it (#198): sets in the order done, exercise notes and
the workout description. Temporary SQLite only; the Hevy client is mocked."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import database
import main
import session_scoring
import training_integration
from database import AppSetting, Base, WorkoutLog, WorkoutSession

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


class BodyweightDetailTests(DetailOrderTests):
    """Pull-ups count body weight in volume and estimated max; push-ups do not (#392)."""
    # The inherited order and stress checks already run once above.
    test_exercises_and_sets_come_in_the_order_done_with_notes_and_description = None
    test_each_exercise_carries_e1rm_volume_reps_and_its_own_stress = None

    def setUp(self):
        super().setUp()
        self.weighed = []
        patcher = patch.object(training_integration, 'weigh_ins', lambda: self.weighed)
        patcher.start()
        self.addCleanup(patcher.stop)
        for key in (session_scoring.START_SETTING, session_scoring.BODYWEIGHT_START_SETTING):
            self.db.add(AppSetting(key=key, value=DAY.isoformat()))
        self.db.add(WorkoutSession(hevy_workout_id='w3', workout_date=DAY, workout_title='Pull', modality='strength',
                                   verification_status='verified', duration_minutes=40))
        for number, (lbs, rpe) in enumerate(((40, 8), (40, 9), (35, 8.5), (30, 9))):
            self.db.add(WorkoutLog(date=DAY, workout_id='w3', exercise_id='pu', exercise_title='Pull Up (Weighted)',
                                   set_number=number, weight_lbs=lbs, reps=6, rpe=rpe, estimated_1rm=50.0))
        self.db.add(WorkoutLog(date=DAY, workout_id='w3', exercise_id='dp', exercise_title='Diamond Push Up',
                               set_number=4, weight_lbs=None, reps=15, rpe=8.5))
        self.db.commit()

    def weigh(self, days_before=0):
        self.weighed = [{'date': str(DAY - timedelta(days=days_before)), 'weight_kg': 77.81}]

    def detail(self):
        response = self.client.get('/api/workout-sessions/w3')
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def assert_todays_numbers(self, detail):
        pull = detail['exercises'][0]
        self.assertEqual((pull['top_e1rm'], pull['total_volume'], pull['top_weight'], pull['bodyweight_lbs']),
                         (50.0, 870, 40.0, None))
        self.assertEqual(detail['summary']['volume'], 870)

    def test_a_same_day_weigh_in_counts_and_stress_is_unchanged(self):
        without = self.detail()
        self.assert_todays_numbers(without)
        self.assertIsNone(without['bodyweight'])
        self.weigh()
        detail = self.detail()
        pull, push = detail['exercises']
        self.assertEqual((pull['top_e1rm'], pull['total_volume'], pull['bodyweight_lbs']), (264.4, 4987, 171.5))
        self.assertEqual((pull['bodyweight_applies'], push['bodyweight_applies']), (True, False))
        self.assertEqual(detail['summary']['volume'], 4987)
        self.assertEqual([40, 40, 35, 30, None], [s['weight_lbs'] for s in detail['sets']])
        self.assertEqual(detail['stress'], without['stress'])
        self.assertEqual([e['stress'] for e in detail['exercises']], [e['stress'] for e in without['exercises']])
        self.assertEqual((detail['bodyweight']['status'], detail['bodyweight']['days_old']), ('included', 0))

    def test_push_ups_score_from_rpe_and_reps_alone(self):
        self.weigh()
        push = self.detail()['exercises'][1]
        self.assertEqual((push['stress']['central'], push['stress']['peripheral']), (4.87, 8.55))
        self.assertEqual((push['total_volume'], push['bodyweight_lbs']), (0, None))

    def test_unanswered_no_or_switch_off_keep_todays_numbers_and_yes_uses_the_offer(self):
        self.weigh(days_before=4)
        detail = self.detail()
        self.assert_todays_numbers(detail)
        self.assertEqual(detail['bodyweight'], {'status': 'ask', 'weight_lbs': 171.5, 'days_old': 4, 'answered': False})
        self.client.put('/api/workout-sessions/w3/bodyweight', json={'use': False})
        self.assert_todays_numbers(self.detail())
        self.client.put('/api/workout-sessions/w3/bodyweight', json={'use': True})
        pull = self.detail()['exercises'][0]
        self.assertEqual((pull['total_volume'], pull['bodyweight_lbs']), (round((40 + 40 + 35 + 30 + 4 * 171.5) * 6), 171.5))
        self.client.put('/api/settings/bodyweight-lifts', json={'enabled': False})
        off = self.detail()
        self.assert_todays_numbers(off)
        self.assertIsNone(off['bodyweight'])


    def pick(self, key, counts):
        self.db.add(database.BodyweightExercise(exercise_id=key.upper(), counts=counts))
        self.db.commit()

    def test_a_picked_push_up_counts_body_weight_and_stress_is_unchanged(self):
        self.weigh()
        before = self.detail()
        self.pick('dp', 'added')
        detail = self.detail()
        push = detail['exercises'][1]
        self.assertEqual((push['bodyweight_applies'], push['bodyweight_lbs'], push['total_volume']), (True, 171.5, 2573))
        self.assertGreater(push['top_e1rm'], 171.5)
        self.assertEqual(detail['summary']['volume'], 7560)
        self.assertEqual(detail['stress'], before['stress'])
        self.assertEqual([e['stress'] for e in detail['exercises']], [e['stress'] for e in before['exercises']])

    def test_a_pull_up_turned_off_reads_as_with_the_switch_off(self):
        self.weigh()
        self.client.put('/api/settings/bodyweight-lifts', json={'enabled': False})
        off = self.detail()
        self.client.put('/api/settings/bodyweight-lifts', json={'enabled': True})
        self.assertNotEqual(self.detail(), off)
        self.pick('pu', 'off')
        self.assertEqual(self.detail(), off)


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
