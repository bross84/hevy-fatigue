"""Body weight for pull-ups, chin-ups and dips (#392): which lifts and which weigh-in (#401).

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
import training.bodyweight_stress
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


def loads(measurements, enabled=True):
    return bodyweight_load.Loads(measurements, enabled)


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
        self.assertAlmostEqual(book.load('Pull Up (Weighted)', 40, day), body + 40)
        self.assertAlmostEqual(book.load('Pull Up', None, day), body)
        self.assertAlmostEqual(book.load('Pull Up (Assisted)', 50, day), body - 50)
        self.assertIsNone(book.load('Pull Up (Assisted)', 400, day))
        self.assertEqual(book.load('Push Up', None, day), None)
        self.assertEqual(book.load('Squat (Barbell)', 225, day), 225)

    def test_a_later_weigh_in_is_never_used(self):
        day = START - timedelta(days=10)
        book = loads([weigh(day + timedelta(days=1), 80.0)])
        self.assertEqual(book.state(day)['status'], 'unavailable')
        self.assertEqual(loads([weigh(START + timedelta(days=2), 80.0)]).state(START)['status'], 'unavailable')

    def test_a_weigh_in_counts_for_15_days(self):
        for day in (START - timedelta(days=1), START + timedelta(days=1)):
            self.assertEqual(loads([weigh(day - timedelta(days=15), 80.0)]).state(day),
                             {'status': 'included', 'weight_lbs': 80.0 * LB})
            self.assertEqual(loads([weigh(day - timedelta(days=16), 80.0)]).state(day),
                             {'status': 'unavailable', 'weight_lbs': None})

    def test_a_same_day_weigh_in_is_averaged_with_the_week(self):
        book = loads([weigh(START - timedelta(days=2), 79.0), weigh(START, 80.0)])
        self.assertEqual(book.state(START), {'status': 'included', 'weight_lbs': 79.5 * LB})

    def test_without_a_weigh_in_that_day_the_average_is_used(self):
        book = loads([weigh(START - timedelta(days=6), 70.0), weigh(START - timedelta(days=4), 77.81)])
        self.assertEqual(book.state(START)['status'], 'included')
        self.assertAlmostEqual(book.state(START)['weight_lbs'], 73.905 * LB)
        self.assertAlmostEqual(book.load('Pull Up', None, START), 73.905 * LB)

    def test_the_limit_is_the_one_training_stress_uses(self):
        self.assertEqual(bodyweight_load.MAX_AGE_DAYS, 15)
        self.assertIs(bodyweight_load.MAX_AGE_DAYS, training.bodyweight_stress.MAX_AGE_DAYS)

    def test_switch_off_or_no_weigh_ins_leaves_the_logged_weight(self):
        for book in (loads([weigh(START, 80.0)], enabled=False), loads([])):
            self.assertFalse(book.active)
            self.assertFalse(book.applies('Pull Up'))
            self.assertEqual(book.load('Pull Up (Weighted)', 40, START), 40)
            self.assertIsNone(book.load('Pull Up', None, START))


class PickTests(unittest.TestCase):
    """The athlete's own choices (#396), by exercise ID."""
    DAY = START + timedelta(days=1)

    def book(self, **picks):
        return bodyweight_load.Loads([weigh(self.DAY, 80.0)], True,
                                     {key.upper(): value for key, value in picks.items()})

    def test_a_picked_push_up_counts_body_weight_plus_added(self):
        book = self.book(push='added')
        self.assertTrue(book.applies('Push Up', 'push'))
        self.assertAlmostEqual(book.load('Push Up', None, self.DAY, 'push'), 80.0 * LB)
        self.assertAlmostEqual(book.load('Push Up', 25, self.DAY, 'push'), 80.0 * LB + 25)

    def test_a_picked_assisted_exercise_subtracts(self):
        book = self.book(nordic='assisted')
        self.assertAlmostEqual(book.load('Nordic Curl', 30, self.DAY, 'nordic'), 80.0 * LB - 30)

    def test_a_default_turned_off_keeps_the_logged_weight(self):
        book = self.book(pull='off')
        self.assertIsNone(book.kind('Pull Up (Weighted)', 'pull'))
        self.assertFalse(book.applies('Pull Up (Weighted)', 'pull'))
        self.assertEqual(book.load('Pull Up (Weighted)', 40, self.DAY, 'pull'), 40)

    def test_ids_match_in_any_case_and_a_missing_id_uses_the_title(self):
        book = self.book(AbC='added', xyz='off')
        self.assertEqual(book.kind('Push Up', 'aBc'), 'added')
        self.assertIsNone(book.kind('Pull Up', 'XYZ'))
        self.assertEqual(book.kind('Pull Up'), 'added')
        self.assertIsNone(book.kind('Push Up', None))

    def test_a_pick_holds_after_a_rename(self):
        self.assertEqual(self.book(push='added').kind('Press Up, Renamed', 'push'), 'added')


class StressKindTests(unittest.TestCase):
    """Which training-stress rule each exercise follows (#394)."""
    TITLES = {'PUSH': 'Push Up', 'BAND': 'Pull Up (Band)'}

    def kinds(self, measurements=None, enabled=True, picks=None):
        measurements = [weigh(START, 80.0)] if measurements is None else measurements
        book = bodyweight_load.Loads(measurements, enabled, picks or {})
        return bodyweight_load.StressKinds(book, self.TITLES)

    def test_each_rule(self):
        kinds = self.kinds()
        self.assertEqual(kinds.kind('Pull Up', 'pull'), 'added')
        self.assertEqual(kinds.kind('Pull Up (Assisted)', 'assist'), 'assisted')
        self.assertEqual(kinds.kind('Push Up', 'push'), 'partial')
        self.assertEqual(kinds.kind('Pull Up (Band)', 'band'), 'partial')
        self.assertIsNone(kinds.kind('Squat (Barbell)', 'squat'))
        self.assertEqual(self.kinds(picks={'PUSH': 'added'}).kind('Push Up', 'push'), 'added')
        self.assertEqual(self.kinds(picks={'PULL': 'off'}).kind('Pull Up', 'pull'), 'partial')

    def test_without_body_weight_a_chosen_lift_is_partial(self):
        self.assertEqual(self.kinds(enabled=False).kind('Pull Up', 'pull'), 'partial')
        self.assertEqual(self.kinds(measurements=[]).kind('Pull Up', 'pull'), 'partial')


class HostBodyweightKindTests(unittest.TestCase):
    def test_finds_the_latest_logged_title_by_id(self):
        import host_history
        engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.addCleanup(engine.dispose)
        sessions = sessionmaker(bind=engine)
        with sessions() as db:
            for number, title in enumerate(('Old Name', 'Chin Up')):
                db.add(WorkoutLog(date=START + timedelta(days=number), workout_id=f'w{number}', exercise_id='hid',
                                  exercise_title=title, set_number=0, reps=5, rpe=8))
            db.commit()
        with patch.object(host_history, 'SessionLocal', sessions), \
                patch.object(training_integration, 'weigh_ins', lambda: [weigh(START, 80.0)]), \
                patch.object(training_integration, 'bodyweight_titles', lambda: {}):
            self.assertEqual(host_history.bodyweight_kind(['nothing', 'hid'], None), 'added')
            self.assertIsNone(host_history.bodyweight_kind(['nothing'], None))
            self.assertEqual(host_history.bodyweight_kind(['nothing'], 'Pull Up (Assisted)'), 'assisted')


class WeighInReadTests(unittest.TestCase):
    def test_empty_before_the_host_starts_and_when_the_read_fails(self):
        with patch.object(training_integration, '_host_started', False), \
                patch('training.body_weight.list_body_measurements', side_effect=AssertionError('not read')):
            self.assertEqual(training_integration.weigh_ins(), [])
        with patch.object(training_integration, '_host_started', True), \
                patch('training.body_weight.list_body_measurements', side_effect=RuntimeError('no table')), \
                self.assertLogs('training_integration', 'ERROR'):
            self.assertEqual(training_integration.weigh_ins(), [])


class RouteCase(unittest.TestCase):
    """A host database with one pull-up and one squat workout, a weigh-in and the start day."""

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


class RouteTests(RouteCase):
    def test_a_saved_answer_is_ignored_and_the_route_is_gone(self):
        self.db.add(BodyweightChoice(workout_id='pull', use=False, weight_lbs=171.5,
                                     weighed_on=START - timedelta(days=4)))
        self.db.commit()
        self.assertEqual(bodyweight_load.current(self.db).state(START)['status'], 'included')
        r = self.client.put('/api/workout-sessions/pull/bodyweight', json={'use': True})
        self.assertIn(r.status_code, (404, 405))

    def test_the_settings_switch(self):
        self.assertEqual(self.client.get('/api/settings/bodyweight-lifts').json(), {'enabled': True})
        r = self.client.put('/api/settings/bodyweight-lifts', json={'enabled': False})
        self.assertEqual(r.json(), {'enabled': False})
        self.assertEqual(self.client.get('/api/settings/bodyweight-lifts').json(), {'enabled': False})
        self.client.put('/api/settings/bodyweight-lifts', json={'enabled': True})
        self.assertEqual(self.client.get('/api/settings/bodyweight-lifts').json(), {'enabled': True})


def entry(key, title, assisted=False):
    return {'id': key, 'title': title, 'assisted': assisted}


class ChoiceTests(RouteCase):
    """The list of bodyweight exercises and the athlete's choices (#396)."""

    def setUp(self):
        super().setUp()
        self.catalog = [entry('pull', 'Pull Up (Weighted)'), entry('push', 'push up'), entry('dip', 'Triceps Dip'),
                        entry('nordic', 'Nordic Curl', True), entry('band', 'Band Assisted Row'),
                        entry('sissy', 'Sissy Squat')]
        patcher = patch.object(training_integration, 'bodyweight_exercises', lambda: self.catalog)
        patcher.start()
        self.addCleanup(patcher.stop)

    def listed(self):
        r = self.client.get('/api/settings/bodyweight-lifts/exercises')
        self.assertEqual(r.status_code, 200, r.text)
        return {item['id']: item for item in r.json()['exercises']}

    def choose(self, key, on):
        return self.client.put(f'/api/settings/bodyweight-lifts/exercises/{key}', json={'on': on})

    def stored(self):
        self.db.expire_all()
        return {row.exercise_id: row.counts for row in self.db.query(database.BodyweightExercise).all()}

    def log(self, workout, key, title, day=START):
        if not self.db.query(WorkoutSession).filter(WorkoutSession.hevy_workout_id == workout).first():
            self.db.add(WorkoutSession(hevy_workout_id=workout, workout_date=day, workout_title=workout,
                                       modality='strength', verification_status='verified'))
        self.db.add(WorkoutLog(date=day, workout_id=workout, exercise_id=key, exercise_title=title, set_number=0,
                               weight_lbs=None, reps=8, rpe=8))
        self.db.commit()

    def test_the_list_marks_what_is_on_and_logged(self):
        self.log('p', 'PUSH', 'push up')
        items = self.listed()
        self.assertEqual(list(items), ['band', 'nordic', 'pull', 'push', 'sissy', 'dip'])
        self.assertEqual(items['push'], {'id': 'push', 'title': 'push up', 'on': False, 'logged': True})
        self.assertEqual((items['pull']['on'], items['pull']['logged']), (True, False))
        self.assertEqual((items['dip']['on'], items['nordic']['on']), (True, False))

    def test_a_logged_exercise_that_is_on_but_not_in_the_catalog_is_listed(self):
        self.log('a', 'gone', 'Chin Up, Old Name', START - timedelta(days=7))
        self.log('b', 'GONE', 'Chin Up')
        self.log('b', 'other', 'Box Jump')
        items = self.listed()
        self.assertEqual(items['GONE'], {'id': 'GONE', 'title': 'Chin Up', 'on': True, 'logged': True})
        self.assertNotIn('other', items)
        self.assertEqual(self.choose('gone', False).json()['on'], False)
        self.assertEqual(self.stored(), {'GONE': 'off'})

    def test_adding_and_removing(self):
        r = self.choose('push', True)
        self.assertEqual(r.json(), {'id': 'push', 'title': 'push up', 'on': True, 'logged': False})
        self.choose('nordic', True)
        self.choose('band', True)
        self.choose('dip', False)
        self.assertEqual(self.stored(), {'PUSH': 'added', 'NORDIC': 'assisted', 'BAND': 'assisted', 'DIP': 'off'})
        self.assertEqual(self.choose('Push', True).json()['on'], True)
        self.assertEqual(len(self.stored()), 4)
        for key, on in (('push', False), ('nordic', False), ('band', False), ('dip', True)):
            self.assertEqual(self.choose(key, on).json()['on'], on)
            self.assertEqual(self.choose(key, on).json()['on'], on)
        self.assertEqual(self.stored(), {})

    def test_an_unknown_exercise_is_404(self):
        self.assertEqual(self.choose('nothing', True).status_code, 404)
        self.assertEqual(self.stored(), {})

    def test_body_weight_follows_the_choices(self):
        def counted():
            book = bodyweight_load.current(self.db)
            return [book.load(title, 10, START, key) for title, key in (('Push Up', 'push'), ('Pull Up', 'pull'))]
        body = 77.81 * LB + 10
        self.assertEqual(counted(), [10, body])
        self.choose('push', True)
        self.choose('pull', False)
        self.assertEqual(counted(), [body, 10])
        self.db.add(AppSetting(key=bodyweight_load.ENABLED_SETTING, value='0'))
        self.db.commit()
        self.assertEqual(counted(), [10, 10])


class TitleReadTests(unittest.TestCase):
    def test_empty_before_the_host_starts_and_when_the_read_fails(self):
        with patch.object(training_integration, '_host_started', False), \
                patch('training.local_exercises.bodyweight_titles', side_effect=AssertionError('not read')):
            self.assertEqual(training_integration.bodyweight_titles(), {})
        with patch.object(training_integration, '_host_started', True), \
                patch('training.storage.get_db', side_effect=RuntimeError('no table')), \
                self.assertLogs('training_integration', 'ERROR'):
            self.assertEqual(training_integration.bodyweight_titles(), {})


class CatalogReadTests(unittest.TestCase):
    def test_empty_before_the_host_starts_and_when_the_read_fails(self):
        with patch.object(training_integration, '_host_started', False), \
                patch('training.local_exercises.bodyweight_catalog', side_effect=AssertionError('not read')):
            self.assertEqual(training_integration.bodyweight_exercises(), [])
        with patch.object(training_integration, '_host_started', True), \
                patch('training.storage.get_db', side_effect=RuntimeError('no table')), \
                self.assertLogs('training_integration', 'ERROR'):
            self.assertEqual(training_integration.bodyweight_exercises(), [])


FULL_SYNC = '''
from datetime import date
from unittest.mock import Mock, patch
import main
from database import BodyweightChoice, BodyweightExercise, SessionLocal
main.startup()
raw = dict(id='w1', title='Pull', start_time='2026-11-16T15:00:00Z', end_time='2026-11-16T15:55:00Z',
           exercises=[dict(exercise_template_id='pu', title='Pull Up', sets=[dict(index=0, type='normal', reps=5, rpe=8)])])
client = Mock(); client.test_connection.return_value = True
client.get_workouts.return_value = {'workouts': [raw], 'page_count': 1}
client.get_workout_events.return_value = {'events': [], 'page_count': 1}
with patch('importer.HevyClient', return_value=client), SessionLocal() as db:
    main.trigger_sync(db=db)
    db.add(BodyweightChoice(workout_id='w1', use=True, weight_lbs=171.5, weighed_on=date(2026, 11, 12)))
    db.add(BodyweightExercise(exercise_id='PU', counts='off'))
    db.commit()
    assert main.trigger_sync_full(db=db)['status'] == 'complete'
with SessionLocal() as db:
    row = db.query(BodyweightChoice).one()
    print('kept', row.workout_id, row.use, row.weight_lbs)
    pick = db.query(BodyweightExercise).one()
    print('pick', pick.exercise_id, pick.counts)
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
            self.assertIn('pick PU off', result.stdout.splitlines())


if __name__ == '__main__':
    unittest.main()
