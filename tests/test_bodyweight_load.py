"""Body weight for pull-ups, chin-ups and dips (#392): which lifts, which weigh-in, and the saved answer.

Temporary SQLite only; weigh-ins are handed in or patched and the Hevy client is mocked."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import bodyweight_load
import database
import main
import session_scoring
import training_integration
from database import AppSetting, Base, BodyweightChoice, WorkoutLog, WorkoutSession

START = date(2026, 12, 5)
LB = bodyweight_load.LB_PER_KG

ADDED = ['Pull Up', 'Pull Up (Weighted)', 'Pull Up, Neutral Grip (CG)', 'Wide Pull Up', 'Ring Pull Up',
         'Kipping Pull Up', 'Negative Pull Up', 'Sternum Pull up (Gironda)', 'Chin Up', 'Chin Up (Weighted)',
         'Triceps Dip', 'Triceps Dip (Weighted)', 'Chest Dip', 'Chest Dip (Weighted)', 'Ring Dips']
ASSISTED = ['Pull Up (Assisted)', 'Wide Grip Pullup (Assisted)', 'Chin Up (Assisted)', 'Triceps Dip (Assisted)',
            'Chest Dip (Assisted)']
NEITHER = ['Pull Up (Band)', 'Chin Up (Band)', 'Scapular Pull Ups', 'Muscle Up', 'Seated Dip Machine', 'Bench Dip',
           'Floor Triceps Dip', 'Push Up', 'Diamond Push Up', 'Lat Pulldown (Machine)', 'Pullover (Machine)',
           None, '']


def weigh(day, kg):
    return {'date': str(day), 'weight_kg': kg, 'lean_mass_kg': None, 'fat_percent': None}


def loads(measurements, answers=None, enabled=True, start=START):
    return bodyweight_load.Loads(measurements, answers or {}, enabled, start)


class TitleTests(unittest.TestCase):
    def test_every_title_in_the_table(self):
        for title in ADDED:
            self.assertEqual(bodyweight_load.kind(title), 'added', title)
        for title in ASSISTED:
            self.assertEqual(bodyweight_load.kind(title), 'assisted', title)
        for title in NEITHER:
            self.assertIsNone(bodyweight_load.kind(title), title)


class LoadTests(unittest.TestCase):
    def test_added_plain_and_assisted(self):
        day = START + timedelta(days=1)
        book = loads([weigh(day, 80.0)])
        body = 80.0 * LB
        self.assertAlmostEqual(book.load('Pull Up (Weighted)', 40, day, 'w'), body + 40)
        self.assertAlmostEqual(book.load('Pull Up', None, day, 'w'), body)
        self.assertAlmostEqual(book.load('Pull Up (Assisted)', 50, day, 'w'), body - 50)
        self.assertIsNone(book.load('Pull Up (Assisted)', 400, day, 'w'))
        self.assertEqual(book.load('Push Up', None, day, 'w'), None)
        self.assertEqual(book.load('Squat (Barbell)', 225, day, 'w'), 225)

    def test_a_later_weigh_in_is_never_used(self):
        day = START - timedelta(days=10)
        book = loads([weigh(day + timedelta(days=1), 80.0)])
        self.assertEqual(book.state(day, 'w')['status'], 'unavailable')
        self.assertEqual(loads([weigh(START + timedelta(days=2), 80.0)]).state(START, 'w')['status'], 'unavailable')

    def test_before_the_start_nothing_is_asked(self):
        day = START - timedelta(days=1)
        self.assertEqual(loads([weigh(day - timedelta(days=60), 80.0)]).state(day, 'w'),
                         {'status': 'included', 'weight_lbs': 80.0 * LB, 'days_old': 60, 'answered': False})
        self.assertEqual(loads([weigh(day - timedelta(days=61), 80.0)]).state(day, 'w')['status'], 'unavailable')
        # A saved answer never matters before the start.
        self.assertEqual(loads([weigh(day, 80.0)], start=None).state(day, 'w')['status'], 'included')

    def test_from_the_start_a_same_day_weigh_in_is_automatic(self):
        book = loads([weigh(START - timedelta(days=2), 79.0), weigh(START, 80.0)])
        self.assertEqual(book.state(START, 'w'),
                         {'status': 'included', 'weight_lbs': 79.5 * LB, 'days_old': 0, 'answered': False})

    def test_from_the_start_without_one_it_asks_with_the_raw_weight(self):
        book = loads([weigh(START - timedelta(days=6), 70.0), weigh(START - timedelta(days=4), 77.81)])
        self.assertEqual(book.state(START, 'w'),
                         {'status': 'ask', 'weight_lbs': 171.5, 'days_old': 4, 'answered': False})
        self.assertIsNone(book.load('Pull Up', None, START, 'w'))
        self.assertEqual(loads([weigh(START - timedelta(days=60), 80.0)]).state(START, 'w')['status'], 'ask')
        self.assertEqual(loads([weigh(START - timedelta(days=61), 80.0)]).state(START, 'w'),
                         {'status': 'unavailable', 'weight_lbs': None, 'days_old': None, 'answered': False})

    def choice(self, use, lbs=171.5):
        return BodyweightChoice(workout_id='w', use=use, weight_lbs=lbs, weighed_on=START - timedelta(days=4))

    def test_yes_keeps_its_weight_and_no_is_remembered(self):
        revised = [weigh(START - timedelta(days=4), 90.0)]
        yes = loads(revised, {'w': self.choice(True)})
        self.assertEqual(yes.state(START, 'w'),
                         {'status': 'included', 'weight_lbs': 171.5, 'days_old': 4, 'answered': True})
        self.assertAlmostEqual(yes.load('Pull Up (Weighted)', 40, START, 'w'), 211.5)
        no = loads(revised, {'w': self.choice(False)})
        self.assertEqual(no.state(START, 'w'),
                         {'status': 'declined', 'weight_lbs': 171.5, 'days_old': 4, 'answered': True})
        self.assertIsNone(no.load('Pull Up (Weighted)', 40, START, 'w'))

    def test_a_same_day_weigh_in_wins_over_either_answer(self):
        for use in (True, False):
            state = loads([weigh(START, 80.0)], {'w': self.choice(use)}).state(START, 'w')
            self.assertEqual((state['status'], state['days_old'], state['answered']), ('included', 0, False))

    def test_switch_off_or_no_weigh_ins_leaves_the_logged_weight(self):
        for book in (loads([weigh(START, 80.0)], enabled=False), loads([])):
            self.assertFalse(book.active)
            self.assertFalse(book.applies('Pull Up'))
            self.assertEqual(book.load('Pull Up (Weighted)', 40, START, 'w'), 40)
            self.assertIsNone(book.load('Pull Up', None, START, 'w'))


class WeighInReadTests(unittest.TestCase):
    def test_empty_before_the_host_starts_and_when_the_read_fails(self):
        with patch.object(training_integration, '_host_started', False), \
                patch('training.body_weight.list_body_measurements', side_effect=AssertionError('not read')):
            self.assertEqual(training_integration.weigh_ins(), [])
        with patch.object(training_integration, '_host_started', True), \
                patch('training.body_weight.list_body_measurements', side_effect=RuntimeError('no table')), \
                self.assertLogs('training_integration', 'ERROR'):
            self.assertEqual(training_integration.weigh_ins(), [])


class RouteTests(unittest.TestCase):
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
        self.weighed = [weigh(START - timedelta(days=4), 77.81)]
        patcher = patch.object(training_integration, 'weigh_ins', lambda: self.weighed)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.db.add(AppSetting(key=session_scoring.BODYWEIGHT_START_SETTING, value=START.isoformat()))
        for key, title in (('pull', 'Pull Up (Weighted)'), ('squat', 'Squat (Barbell)')):
            self.db.add(WorkoutSession(hevy_workout_id=key, workout_date=START, workout_title=key,
                                       modality='strength', verification_status='verified'))
            self.db.add(WorkoutLog(date=START, workout_id=key, exercise_title=title, set_number=0,
                                   weight_lbs=40.0, reps=6, rpe=8))
        self.db.commit()

    def put(self, key, use):
        return self.client.put(f'/api/workout-sessions/{key}/bodyweight', json={'use': use})

    def test_answering_and_changing_the_answer(self):
        r = self.put('pull', True)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json(), {'status': 'included', 'weight_lbs': 171.5, 'days_old': 4, 'answered': True})
        r = self.put('pull', False)
        self.assertEqual((r.json()['status'], r.json()['weight_lbs']), ('declined', 171.5))
        r = self.put('pull', True)
        self.assertEqual(r.json()['status'], 'included')
        row = self.db.query(BodyweightChoice).one()
        self.assertEqual((row.workout_id, row.use, row.weight_lbs, row.weighed_on),
                         ('pull', True, 171.5, START - timedelta(days=4)))

    def test_unknown_workout_or_no_matching_lift_is_404(self):
        self.assertEqual(self.put('missing', True).status_code, 404)
        self.assertEqual(self.put('squat', True).status_code, 404)

    def test_nothing_to_answer_is_409(self):
        self.weighed = [weigh(START, 80.0)]
        r = self.put('pull', True)
        self.assertEqual(r.status_code, 409, r.text)
        self.assertIsInstance(r.json()['detail'], str)
        self.weighed = []
        self.assertEqual(self.put('pull', True).status_code, 409)
        self.weighed = [weigh(START - timedelta(days=4), 77.81)]
        self.db.add(AppSetting(key=bodyweight_load.ENABLED_SETTING, value='0'))
        self.db.commit()
        self.assertEqual(self.put('pull', True).status_code, 409)
        self.assertEqual(self.db.query(BodyweightChoice).count(), 0)

    def test_the_settings_switch(self):
        self.assertEqual(self.client.get('/api/settings/bodyweight-lifts').json(), {'enabled': True})
        r = self.client.put('/api/settings/bodyweight-lifts', json={'enabled': False})
        self.assertEqual(r.json(), {'enabled': False})
        self.assertEqual(self.client.get('/api/settings/bodyweight-lifts').json(), {'enabled': False})
        self.client.put('/api/settings/bodyweight-lifts', json={'enabled': True})
        self.assertEqual(self.client.get('/api/settings/bodyweight-lifts').json(), {'enabled': True})


FULL_SYNC = '''
from datetime import date
from unittest.mock import Mock, patch
import main
from database import BodyweightChoice, SessionLocal
main.startup()
raw = dict(id='w1', title='Pull', start_time='2026-11-16T15:00:00Z', end_time='2026-11-16T15:55:00Z',
           exercises=[dict(exercise_template_id='pu', title='Pull Up', sets=[dict(index=0, type='normal', reps=5, rpe=8)])])
client = Mock(); client.test_connection.return_value = True
client.get_workouts.return_value = {'workouts': [raw], 'page_count': 1}
client.get_workout_events.return_value = {'events': [], 'page_count': 1}
with patch('importer.HevyClient', return_value=client), SessionLocal() as db:
    main.trigger_sync(db=db)
    db.add(BodyweightChoice(workout_id='w1', use=True, weight_lbs=171.5, weighed_on=date(2026, 11, 12)))
    db.commit()
    assert main.trigger_sync_full(db=db)['status'] == 'complete'
with SessionLocal() as db:
    row = db.query(BodyweightChoice).one()
    print('kept', row.workout_id, row.use, row.weight_lbs)
'''


class FullSyncTests(unittest.TestCase):
    def test_the_answer_survives_a_full_sync(self):
        with tempfile.TemporaryDirectory() as folder:
            env = {**os.environ, 'DB_PATH': str(Path(folder) / 'host.db'), 'RACKBOOK_DB_PATH': str(Path(folder) / 'rack.db'),
                   'FERNET_KEY_PATH': str(Path(folder) / 'key'), 'HEVY_WRITES_ENABLED': '0',
                   'TZ': 'America/New_York', 'PYTHONIOENCODING': 'utf-8'}
            result = subprocess.run([sys.executable, '-c', FULL_SYNC], env=env, capture_output=True, text=True,
                                    encoding='utf-8', timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('kept w1 True 171.5', result.stdout.splitlines())


if __name__ == '__main__':
    unittest.main()
