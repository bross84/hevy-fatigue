"""Starting limits (#361): storage, validation, conversion, recent training and routes. Temporary databases only."""
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main
import recoverable_volume
import starting_limits as sl
from database import AppSetting, Base, ExerciseMapping, WorkoutLog
from rackbook import database as logger

CUTOFF = datetime(2026, 12, 21, 18, tzinfo=timezone.utc)
TODAY = date(2026, 12, 21)
ANSWERS = dict(lower=dict(count=None, feel='fresh', more='never'), upper=dict(count='few', feel='beat', more=None),
               slow=['Quads'])


def entered(days=3, **limits):
    limits = limits or dict(Quads=(14, 18))
    return dict(source='entered', days_per_week=days, limits={m: dict(low=a, high=b) for m, (a, b) in limits.items()})


def row(muscle='Quads', method='rpe_7_plus', range_=None):
    return dict(muscle=muscle, method=method, range=range_, hard_sets=9.0)


class ConversionTests(unittest.TestCase):
    def test_weekly_numbers_become_the_microcycles_to_the_nearest_half_set(self):
        self.assertEqual(sl.per_microcycle(entered(), 'Quads', 4), dict(low=18.5, high=24.0, source='entered'))

    def test_without_training_days_the_number_is_kept(self):
        self.assertEqual(sl.per_microcycle(entered(None), 'Quads', 4), dict(low=14.0, high=18.0, source='entered'))

    def test_nothing_to_convert(self):
        for saved, muscle, size in ((None, 'Quads', 4), (entered(), 'Chest', 4), (entered(), 'Quads', None),
                                    (dict(entered(), source='dismissed'), 'Quads', 4)):
            self.assertIsNone(sl.per_microcycle(saved, muscle, size))

    def test_only_rows_without_a_range_counted_from_rpes_get_one(self):
        rows = [row(), row(range_=dict(low=9, high=12)), row(method='all_sets_rpe_missing'), row('Chest')]
        out = sl.attach_rows(rows, entered(), 4)
        self.assertEqual([('starting_limit' in r) for r in out], [True, False, False, False])
        self.assertTrue(all('starting_limit' not in r for r in rows))  # the given rows are not changed
        self.assertEqual(sl.attach_rows(rows, None, 4), rows)


class DBTestCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = patch.dict(os.environ, RACKBOOK_DB_PATH=str(Path(temp.name) / 'logging.db'), TZ='America/New_York')
        env.start()
        self.addCleanup(env.stop)
        logger.init_db()
        engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.addCleanup(engine.dispose)
        self.sessions = sessionmaker(bind=engine)
        self.db = self.sessions()
        self.addCleanup(self.db.close)

    def mapping(self, title, **pcts):
        self.db.add(ExerciseMapping(exercise_title=title, **{f'pct_m_{k}': v for k, v in pcts.items()}))
        self.db.commit()

    def workout(self, day, *rpes, title='Squat'):
        for n, rpe in enumerate(rpes, 1):
            self.db.add(WorkoutLog(workout_id=f'{day}-{title}', date=day, workout_title='Day', exercise_id=title,
                                   exercise_title=title, set_number=n, weight_lbs=200, reps=5, rpe=rpe))
        self.db.commit()


class StorageTests(DBTestCase):
    def test_round_trip(self):
        self.assertIsNone(sl.load(self.db))
        saved = sl.save(self.db, entered(4, Chest=(20.5, 20.5), Quads=(14, 18)))
        self.assertEqual(saved, sl.load(self.db))
        self.assertEqual((saved['source'], saved['days_per_week'], saved['answers']), ('entered', 4, None))
        self.assertEqual(saved['limits'], dict(Quads=dict(low=14.0, high=18.0), Chest=dict(low=20.5, high=20.5)))
        self.assertTrue(saved['saved_at'])
        sl.save(self.db, dict(entered(), source='dismissed', answers=ANSWERS))
        self.assertEqual(self.db.query(AppSetting).count(), 1)
        saved = sl.load(self.db)
        self.assertEqual((saved['source'], saved['days_per_week'], saved['limits'], saved['answers']),
                         ('dismissed', None, {}, None))
        sl.clear(self.db)
        sl.clear(self.db)
        self.assertIsNone(sl.load(self.db))

    def test_answers_take_training_days_from_the_log(self):
        data = dict(entered(7), source='answers', answers=ANSWERS)
        with patch.object(sl, 'recent_summary', return_value=dict(days_per_week=3, sets={})):
            saved = sl.save(self.db, data)
        self.assertEqual((saved['days_per_week'], saved['answers']), (3, ANSWERS))
        self.assertIsNone(sl.save(self.db, data)['days_per_week'])  # nothing logged

    def test_every_rule(self):
        for data, message in (
                (dict(entered(), source='guess'), 'Unknown kind'),
                (dict(source='entered', days_per_week=3, limits={}), 'at least one muscle'),
                (dict(source='answers', limits={}), 'at least one muscle'),
                (entered(Forearms=(3, 4)), 'Unknown muscle: Forearms'),
                (entered(Quads=(0, 4)), 'Quads: use a number above 0'), (entered(Quads=(-1, 4)), 'above 0'),
                (entered(Quads=(4, 60.5)), 'up to 60'), (entered(Quads=(float('nan'), 4)), 'above 0'),
                (entered(Quads=(9, 8)), 'lowest number is above'), (entered(Quads=(8.25, 9)), 'half sets'),
                (entered(None), 'days a week'), (entered(0), 'days a week'), (entered(8), 'days a week'),
                (dict(entered(), source='answers', answers=dict(ANSWERS, slow=['Neck'])), 'Unknown muscle')):
            with self.subTest(message), self.assertRaisesRegex(sl.StartingLimitError, message):
                sl.save(self.db, data)
        self.assertIsNone(sl.load(self.db))
        sl.save(self.db, entered(1, Quads=(0.5, 60)))
        sl.save(self.db, entered(7))

    def test_unreadable_values_are_none_and_unknown_muscles_are_ignored(self):
        setting = AppSetting(key=sl.SETTING_KEY, value='{broken')
        self.db.add(setting)
        good = dict(source='entered', days_per_week=3, answers=None, saved_at='x',
                    limits=dict(Quads=dict(low=1, high=2), Neck=dict(low=1, high=2)))
        for value in ('{broken', '[]', '3', '{}', None, json.dumps(dict(good, limits=dict(Quads=5)))):
            with self.subTest(value):
                setting.value = value
                self.db.commit()
                self.assertIsNone(sl.load(self.db))
        setting.value = json.dumps(good)
        self.db.commit()
        self.assertEqual(list(sl.load(self.db)['limits']), ['Quads'])

    def test_attach_card(self):
        card = dict(status='ok', rows=[row()])
        with patch.object(recoverable_volume, 'window_size', return_value=(4, 'active')):
            self.assertEqual(sl.attach_card(self.db, card), dict(card, starting=None))
            saved = sl.save(self.db, entered())
            out = sl.attach_card(self.db, card)
        self.assertEqual(out['starting'], saved)
        self.assertEqual(out['rows'][0]['starting_limit']['low'], 18.5)
        with patch.object(sl, 'load', side_effect=RuntimeError('secret')), self.assertLogs('starting_limits', 'ERROR') as logs:
            self.assertIs(sl.attach_card(self.db, card), card)
        self.assertEqual(len(logs.output), 1)
        self.assertNotIn('secret', logs.output[0])


class RecentSummaryTests(DBTestCase):
    def setUp(self):
        super().setUp()
        self.mapping('Squat', quads=0.5, glutes=0.5)
        self.mapping('Bench', chest=0.8, triceps=0.2)
        self.mapping('Deadlift', hamstrings=0.5, back=0.5)

    def summary(self):
        return sl.recent_summary(self.db, cutoff=CUTOFF)

    def test_nothing_logged(self):
        self.assertEqual(self.summary(), dict(days_per_week=None, sets=dict(lower=None, upper=None)))

    def test_days_a_week_needs_two_dates_over_fourteen_days(self):
        self.workout(TODAY - timedelta(days=13), 8)
        self.assertIsNone(self.summary()['days_per_week'])  # one date
        self.workout(TODAY - timedelta(days=1), 8)
        self.assertEqual(self.summary()['days_per_week'], 1)  # 2 dates in 14 days
        self.workout(TODAY - timedelta(days=1), 8, title='Bench')  # the same day counts once
        self.assertEqual(self.summary()['days_per_week'], 1)
        for back in (3, 5, 7, 9):
            self.workout(TODAY - timedelta(days=back), 8)
        self.assertEqual(self.summary()['days_per_week'], 3)

    def test_thirteen_days_is_too_short(self):
        for back in (12, 6, 1):
            self.workout(TODAY - timedelta(days=back), 8)
        self.assertIsNone(self.summary()['days_per_week'])

    def test_days_a_week_is_clamped(self):
        self.workout(TODAY - timedelta(days=27), 8)
        self.workout(TODAY - timedelta(days=26), 8)
        self.assertEqual(self.summary()['days_per_week'], 1)  # 2 dates in 28 days rounds to 1 at the lowest
        for back in range(1, 26):
            self.workout(TODAY - timedelta(days=back), 8)
        self.assertEqual(self.summary()['days_per_week'], 7)

    def test_sessions_older_than_28_days_are_left_out(self):
        self.workout(TODAY - timedelta(days=28), 8)
        self.workout(TODAY - timedelta(days=1), 8)
        self.assertIsNone(self.summary()['days_per_week'])

    def test_a_set_counts_once_per_area_and_only_for_main_muscles(self):
        self.workout(TODAY - timedelta(days=1), 7, 8, 6.5)  # two lower-body main muscles, still one set each
        self.assertEqual(self.summary()['sets'], dict(lower=2, upper=None))
        self.workout(TODAY - timedelta(days=2), 9, title='Deadlift')  # a main muscle in both areas
        self.assertEqual(self.summary()['sets'], dict(lower=3, upper=1))
        self.workout(TODAY - timedelta(days=6), 8, title='Bench')
        self.workout(TODAY - timedelta(days=7), 8, title='Bench')  # outside the last 7 days
        self.assertEqual(self.summary()['sets'], dict(lower=3, upper=2))

    def test_mostly_missing_rpes_say_nothing(self):
        self.workout(TODAY - timedelta(days=1), 8, None)
        self.assertEqual(self.summary()['sets']['lower'], 1)  # exactly half is still counted
        self.workout(TODAY - timedelta(days=2), None)
        self.assertIsNone(self.summary()['sets']['lower'])

    def test_copied_target_rpes_are_not_entered_ones(self):
        def sets(*sources):
            return [(dict(title='Squat', actual_rpe=8, rpe_source=s), {'Quads': 1.0, 'Chest': 0.5}) for s in sources]
        for sources, expected in ((('unknown', 'copied_target'), 1), (('unknown', 'copied_target', 'copied_target'), None)):
            trained = [dict(id='a', date='2026-12-20', start_time=None, working=sets(*sources))]
            with self.subTest(sources), patch.object(recoverable_volume, 'recent_training', return_value=(trained, None)):
                self.assertEqual(self.summary()['sets'], dict(lower=expected, upper=None))


class RouteTests(DBTestCase):
    def setUp(self):
        super().setUp()

        def dependency():
            with self.sessions() as db:
                yield db
        main.app.dependency_overrides[main.get_db] = dependency
        self.addCleanup(main.app.dependency_overrides.clear)
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)

    def test_get_put_delete(self):
        empty = dict(days_per_week=None, sets=dict(lower=None, upper=None))
        self.assertEqual(self.client.get('/api/starting-limits').json(), dict(saved=None, recent=empty))
        res = self.client.put('/api/starting-limits', json=entered())
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()['saved']['limits'], dict(Quads=dict(low=14.0, high=18.0)))
        self.assertEqual(self.client.get('/api/starting-limits').json()['saved'], res.json()['saved'])
        res = self.client.put('/api/starting-limits', json=dict(entered(), source='answers', answers=ANSWERS))
        self.assertEqual(res.json()['saved']['answers'], ANSWERS)
        self.assertEqual(self.client.put('/api/starting-limits', json=dict(source='dismissed')).status_code, 200)
        self.assertEqual(self.client.delete('/api/starting-limits').json(), dict(saved=None))
        self.assertIsNone(self.client.get('/api/starting-limits').json()['saved'])

    def test_a_bad_save_is_a_422_with_its_message(self):
        res = self.client.put('/api/starting-limits', json=entered(Quads=(9, 8)))
        self.assertEqual((res.status_code, res.json()['detail']), (422, 'Quads: the lowest number is above the highest.'))
        for bad in (dict(source='guess'), dict(source='answers', limits={}, answers=dict(ANSWERS, lower=dict(feel='great')))):
            self.assertEqual(self.client.put('/api/starting-limits', json=bad).status_code, 422)
        self.assertIsNone(sl.load(self.db))

    def test_a_failed_summary_still_gives_the_saved_value(self):
        saved = sl.save(self.db, entered())
        with patch.object(sl, 'recent_summary', side_effect=RuntimeError('secret')), self.assertLogs('main', 'ERROR') as logs:
            body = self.client.get('/api/starting-limits').json()
        self.assertEqual(body, dict(saved=saved, recent=dict(days_per_week=None, sets=dict(lower=None, upper=None))))
        self.assertNotIn('secret', ''.join(logs.output))

    def test_the_card_carries_the_saved_value(self):
        card = self.client.get('/api/recoverable-volume').json()
        self.assertIsNone(card['starting'])
        saved = sl.save(self.db, entered())
        self.assertEqual(self.client.get('/api/recoverable-volume').json()['starting'], saved)


if __name__ == '__main__':
    unittest.main()
