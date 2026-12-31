"""Exercises page numbers for pull-ups and dips with body weight counted (#392).

Temporary SQLite only; weigh-ins are patched."""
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
from database import AppSetting, Base, WorkoutLog, WorkoutSession
from rpe_table import calculate_e1rm

TODAY = main.local_today()
KG = 80.0
BODY = KG * bodyweight_load.LB_PER_KG
# Four weekly workouts; the oldest has no weigh-in that day or before it.
DAYS = [TODAY - timedelta(days=n) for n in (84, 21, 14, 7, 1)]
UNWEIGHED = DAYS[0]
LIFTS = {'weighted': ('Pull Up (Weighted)', 40.0), 'assisted': ('Pull Up (Assisted)', 50.0),
         'plain': ('Pull Up', None), 'squat': ('Squat (Barbell)', 225.0)}


def body_load(key, logged):
    if key == 'assisted':
        return BODY - logged
    return BODY + (logged or 0)


class ExerciseBodyweightTests(unittest.TestCase):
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
        self.weighed = [{'date': str(day), 'weight_kg': KG} for day in DAYS[1:]]
        patcher = patch.object(training_integration, 'weigh_ins', lambda: self.weighed)
        patcher.start()
        self.addCleanup(patcher.stop)
        # Every workout is after the start; the oldest has no weigh-in that day or earlier.
        self.db.add(AppSetting(key=session_scoring.BODYWEIGHT_START_SETTING, value=str(TODAY - timedelta(days=100))))
        for number, day in enumerate(DAYS):
            self.db.add(WorkoutSession(hevy_workout_id=f'w{number}', workout_date=day, workout_title='Pull',
                                       modality='strength', verification_status='verified'))
            for key, (title, lbs) in LIFTS.items():
                self.db.add(WorkoutLog(date=day, workout_id=f'w{number}', exercise_id=key, exercise_title=title,
                                       set_number=0, weight_lbs=lbs, reps=5, rpe=8))
        self.db.commit()

    def get(self, url, **params):
        r = self.client.get(url, params=params)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def metrics(self, key):
        return self.get('/api/exercises/metrics', exercise_id=key)

    def test_detail_uses_body_weight_and_leaves_out_unweighed_workouts(self):
        for key in ('weighted', 'assisted', 'plain'):
            logged = LIFTS[key][1]
            load = body_load(key, logged)
            data = self.metrics(key)
            self.assertTrue(data['includes_bodyweight'], key)
            self.assertEqual(data['personal_records'],
                             {'estimated_1rm': round(load / (1.0278 - 0.0278 * 5), 1),
                              'best_set_volume': round(load * 5, 1), 'max_weight': round(load, 1)}, key)
            self.assertEqual({s['date'] for s in data['top_3_best_sets']} & {str(UNWEIGHED)}, set())
            self.assertEqual(data['top_3_best_sets'][0]['weight_lbs'], round(load, 1))
            for chart in data['charts'].values():
                self.assertEqual([p['date'] for p in chart], [str(d) for d in DAYS[1:]], key)
            self.assertEqual(data['charts']['max_weight_over_time'][0]['value'], round(load, 1))
            self.assertEqual(data['charts']['avg_volume_per_set'][0]['value'], round(load * 5, 1))
            self.assertEqual(data['charts']['session_volume'][0]['value'], round(load * 5, 1))
            self.assertEqual(data['total_sessions'], 5)
        windowed = self.get('/api/exercises/metrics', exercise_id='plain', window_days=10)
        self.assertEqual([p['date'] for p in windowed['charts']['session_volume']], [str(d) for d in DAYS[3:]])

    def test_session_and_week_trends(self):
        for key in ('weighted', 'assisted', 'plain'):
            logged = LIFTS[key][1]
            load = body_load(key, logged)
            rows = self.get('/api/movements/session-trend', exercise_id=key)
            self.assertEqual((rows[0]['top_set'], rows[0]['avg_weight'], rows[0]['e1rm']), (None, None, None), key)
            self.assertEqual((rows[-1]['top_set'], rows[-1]['avg_weight']), (round(load, 1), round(load, 1)))
            self.assertEqual(rows[-1]['e1rm'], round(calculate_e1rm(load, 5, 8), 1))
            weeks = self.get('/api/movements/volume-trend', exercise_id=key)
            self.assertNotIn(str(UNWEIGHED - timedelta(days=UNWEIGHED.weekday())), [w['week_start'] for w in weeks])
            self.assertEqual(weeks[-1]['weekly_volume'], round(load * 5, 1))

    def test_the_e1rm_tag_counts_body_weight_and_the_load_tag_does_not(self):
        keys = ['weighted', 'assisted', 'plain']
        trends = lambda: self.client.post('/api/exercises/trends', json={'exercise_ids': keys}).json()
        with_weight = trends()
        self.assertEqual(with_weight['plain']['e1rm_trend']['eligible_sessions'], 4)
        self.assertEqual(self.metrics('plain')['e1rm_trend'], with_weight['plain']['e1rm_trend'])
        self.weighed = []
        without = trends()
        self.assertEqual(without['plain']['e1rm_trend']['eligible_sessions'], 0)
        for key in keys:
            self.assertEqual(with_weight[key]['load_trend'], without[key]['load_trend'], key)

    def pick(self, key, counts):
        self.db.add(database.BodyweightExercise(exercise_id=key.upper(), counts=counts))
        self.db.commit()

    def everything(self, key):
        return (self.metrics(key), self.get('/api/movements/session-trend', exercise_id=key),
                self.get('/api/movements/volume-trend', exercise_id=key),
                self.client.post('/api/exercises/trends', json={'exercise_ids': [key]}).json())

    def test_a_picked_push_up_counts_body_weight_everywhere(self):
        for number, day in enumerate(DAYS):
            self.db.add(WorkoutLog(date=day, workout_id=f'w{number}', exercise_id='push', exercise_title='Push Up',
                                   set_number=1, weight_lbs=None, reps=5, rpe=8))
        self.db.commit()
        before = self.metrics('push')
        self.assertFalse(before['includes_bodyweight'])
        self.pick('push', 'added')
        detail, sessions, weeks, trends = self.everything('push')
        self.assertTrue(detail['includes_bodyweight'])
        self.assertEqual(detail['personal_records']['max_weight'], round(BODY, 1))
        self.assertEqual(detail['charts']['session_volume'][0]['value'], round(BODY * 5, 1))
        self.assertEqual(sessions[-1]['top_set'], round(BODY, 1))
        self.assertEqual(sessions[-1]['e1rm'], round(calculate_e1rm(BODY, 5, 8), 1))
        self.assertEqual(weeks[-1]['weekly_volume'], round(BODY * 5, 1))
        self.assertEqual(trends['push']['e1rm_trend']['eligible_sessions'], 4)
        self.assertEqual(detail['e1rm_trend'], trends['push']['e1rm_trend'])

    def test_a_pull_up_turned_off_reads_as_with_the_switch_off(self):
        self.db.add(AppSetting(key=bodyweight_load.ENABLED_SETTING, value='0'))
        self.db.commit()
        off = self.everything('plain')
        self.db.query(AppSetting).filter(AppSetting.key == bodyweight_load.ENABLED_SETTING).delete()
        self.db.commit()
        self.assertNotEqual(self.everything('plain'), off)
        self.pick('plain', 'off')
        self.assertEqual(self.everything('plain'), off)

    def test_a_squat_is_identical_with_and_without_weigh_ins(self):
        def read():
            return (self.metrics('squat'), self.get('/api/movements/session-trend', exercise_id='squat'),
                    self.get('/api/movements/volume-trend', exercise_id='squat'),
                    self.client.post('/api/exercises/trends', json={'exercise_ids': ['squat']}).json())
        first = read()
        self.assertFalse(first[0]['includes_bodyweight'])
        self.weighed = []
        self.assertEqual(first, read())

    def test_without_weigh_ins_pull_ups_behave_as_before(self):
        self.weighed = []
        data = self.metrics('weighted')
        self.assertFalse(data['includes_bodyweight'])
        self.assertEqual(data['personal_records']['max_weight'], 40.0)
        weeks = self.get('/api/movements/volume-trend', exercise_id='plain')
        self.assertTrue(weeks and all(w['weekly_volume'] == 0 for w in weeks))


if __name__ == '__main__':
    unittest.main()
