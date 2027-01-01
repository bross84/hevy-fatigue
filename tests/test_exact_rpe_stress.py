"""Sets rated below what Hevy stores count toward stress and average RPE at their exact RPE (#231).

In-memory SQLite, plus temporary databases for the startup cases. No Hevy or AI provider is called."""
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import textwrap
import unittest
from contextlib import closing
from unittest.mock import patch

import ai_prompt
import bodyweight_load
import database
import session_detail
import session_scoring
import srpe_modifier
import test_session_scoring as scoring
import training_integration
from database import AppSetting, ExerciseMapping, WorkoutLog, WorkoutSession
from rpe_table import get_set_central_stress, get_set_peripheral_stress

START = scoring.START


class ExactBase(scoring.ScoringBase):
    def setUp(self):
        super().setUp()
        self.db.add(AppSetting(key=session_scoring.BODYWEIGHT_START_SETTING, value=START.isoformat()))
        for title in ('Push Up', 'Pull Up'):
            self.db.add(ExerciseMapping(exercise_title=title, pct_quad_dom=0.0, pct_posterior=0.0,
                                        pct_upper_push=1.0, pct_upper_pull=0.0))
        self.db.commit()

    def add_sets(self, key, sets, title='Squat', weight=100.0, reps=5, srpe=None):
        """sets: (rpe, exact_rpe) pairs."""
        self.add_session(key, srpe=srpe)
        for number, (rpe, exact) in enumerate(sets):
            self.db.add(WorkoutLog(date=START, workout_id=key, exercise_id=title.lower(), exercise_title=title,
                                   set_number=number, weight_lbs=weight, reps=reps, rpe=rpe, exact_rpe=exact))
        self.db.commit()

    def session(self, key):
        return self.db.query(WorkoutSession).filter_by(hevy_workout_id=key).one()

    def summary(self, key):
        return session_scoring.session_summary(self.db, database, self.session(key),
                                               session_scoring.start_date(self.db, database))

    def detail(self, key):
        return session_detail.build(self.db, self.session(key), conditioning_scale=lambda db: 29.0)

    def stress_of(self, sets, **options):
        """The day's stress for these sets alone."""
        self.db.query(WorkoutLog).delete()
        self.db.query(WorkoutSession).delete()
        self.db.commit()
        self.add_sets('one', sets, **options)
        return self.stress()


class ScoringTests(ExactBase):
    def test_an_exact_rpe_scores_like_the_same_imported_rpe(self):
        for value in (5.5, 6.5):
            exact, imported = self.stress_of([(None, value)]), self.stress_of([(value, None)])
            self.assertGreater(exact['central'], 0)
            for key in ('central', 'peripheral', 'knee'):
                self.assertEqual(exact[key], imported[key], (value, key))

    def test_the_imported_rpe_wins(self):
        self.assertEqual(self.stress_of([(8.0, 5.0)])['central'], self.stress_of([(8.0, None)])['central'])

    def test_no_exact_rpe_or_zero_stays_unscored(self):
        for exact in (None, 0.0):
            self.assertEqual(self.stress_of([(None, exact)])['central'], 0, exact)
            self.assertEqual((self.summary('one')['scored_sets'], self.summary('one')['unscored_no_rpe']), (0, 1))

    def test_session_summary(self):
        self.add_sets('lift', [(8.0, None), (None, 5.0), (None, 6.5), (None, None)])
        self.assertEqual(self.summary('lift'),
                         dict(lifting_sets=4, scored_sets=3, unscored_sets=1, unscored_no_rpe=1, scored_by='sets'))

    def test_the_feel_check_does_not_see_exact_values(self):
        self.add_sets('lift', [(None, 5.0)])
        self.assertEqual(srpe_modifier._rpes(self.db, database, 'lift'), [None])


class NoWeightTests(ExactBase):
    def test_an_exact_rpe_scores_like_the_same_imported_rpe(self):
        for value in (5.5, 6.5):
            exact = self.stress_of([(None, value)], title='Push Up', weight=None)
            self.assertEqual((self.summary('one')['scored_sets'], self.summary('one')['unscored_sets']), (1, 0))
            imported = self.stress_of([(value, None)], title='Push Up', weight=None)
            self.assertGreater(exact['central'], 0)
            self.assertEqual((exact['central'], exact['peripheral']), (imported['central'], imported['peripheral']))

    def test_over_thirty_reps_is_still_not_scored(self):
        self.add_sets('long', [(None, 5.5)], title='Push Up', weight=None, reps=31)
        self.assertEqual((self.summary('long')['scored_sets'], self.summary('long')['unscored_sets']), (0, 1))
        self.assertEqual(self.stress()['central'], 0)

    def test_an_rir_only_set_still_scores(self):
        self.add_session('rir', [('Push Up', None, False)], weight=None, reps=5, rir=2.0)
        self.assertEqual(self.summary('rir')['scored_sets'], 1)
        self.assertGreater(self.stress()['central'], 0)

    def test_body_weight_estimated_max_ignores_the_exact_value(self):
        weighed = [{'date': START.isoformat(), 'weight_kg': 80.0}]
        patcher = patch.object(training_integration, 'weigh_ins', lambda: weighed)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.assertTrue(bodyweight_load.current(self.db).applies('Pull Up', 'pull up'))
        maxes = []
        for key, exact in (('plain', None), ('exact', 5.0)):
            self.add_sets(key, [(None, exact)], title='Pull Up', weight=None)
            maxes.append(self.detail(key)['exercises'][0]['top_e1rm'])
        self.assertIsNotNone(maxes[0])
        self.assertEqual(maxes[0], maxes[1])


class SessionDetailTests(ExactBase):
    def test_average_rpe_stress_and_unscored_count(self):
        self.db.add(AppSetting(key=srpe_modifier.START_SETTING, value=START.isoformat()))
        self.db.commit()
        self.add_sets('lift', [(None, 4.0), (None, 5.0), (8.0, None), (None, None)], srpe=9.0)
        detail = self.detail('lift')
        self.assertEqual((detail['summary']['avg_rpe'], detail['exercises'][0]['avg_rpe']), (5.7, 5.7))
        self.assertEqual([row['rpe'] for row in detail['sets']], [4.0, 5.0, 8.0, None])
        self.assertEqual(detail['scoring']['unscored_sets'], 1)
        central = sum(get_set_central_stress(100, 5, r, None, 'Squat', self.db) for r in (4.0, 5.0, 8.0))
        peripheral = sum(get_set_peripheral_stress(100, 5, r, None, 'Squat', self.db) for r in (4.0, 5.0, 8.0))
        exercise = detail['exercises'][0]['stress']
        self.assertEqual((exercise['rated_sets'], exercise['central'], exercise['peripheral']),
                         (3, round(central, 2), round(peripheral, 2)))
        feel = detail['srpe_adjustment']
        pct = feel['pct'] if feel else 0.0
        self.assertAlmostEqual(detail['stress']['central'], central * (1 + pct), places=3)
        self.assertAlmostEqual(detail['stress']['peripheral'], peripheral, places=3)


class CoachSummaryTests(ExactBase):
    def test_average_rpe_includes_exact_values(self):
        self.add_sets('lift', [(None, 4.0), (None, 5.0), (8.0, None), (None, None)])
        snapshot = {'recommendation_v2': {'training_state_label': 'x', 'training_state_detail': 'y'}}
        self.assertIn('avg RPE 5.7', ai_prompt.build(snapshot, self.db, START))


def run(folder, script):
    env = {**os.environ, 'DB_PATH': str(Path(folder) / 'host.db'), 'RACKBOOK_DB_PATH': str(Path(folder) / 'rack.db'),
           'FERNET_KEY_PATH': str(Path(folder) / 'key'), 'HEVY_WRITES_ENABLED': '0', 'HEVY_BACKUP_WORKER': '0',
           'PYTHONIOENCODING': 'utf-8'}
    return subprocess.run([sys.executable, '-c', textwrap.dedent(script)], env=env, capture_output=True, text=True,
                          encoding='utf-8', timeout=90)


STARTUP = '''
    from datetime import timedelta
    import main, session_scoring
    from database import AppSetting, SessionLocal, WorkoutSession
    from training.local_day import local_today
    def value(db):
        return db.query(AppSetting).filter_by(key=session_scoring.EXACT_RPE_START_SETTING).one()
'''


class StartupTests(unittest.TestCase):
    def check(self, folder, script):
        result = run(folder, textwrap.dedent(STARTUP) + textwrap.dedent(script))
        self.assertEqual(result.returncode, 0, result.stderr[-3000:])

    def test_the_start_is_today_and_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as folder:
            self.check(folder, '''
                main.startup()
                with SessionLocal() as db:
                    assert value(db).value == local_today().isoformat()
                    value(db).value = '2026-11-01'
                    db.commit()
                main.startup()
                with SessionLocal() as db:
                    assert value(db).value == '2026-11-01'
            ''')

    def test_the_start_is_tomorrow_when_an_app_workout_is_already_saved_today(self):
        with tempfile.TemporaryDirectory() as folder:
            self.check(folder, '''
                main.init_db()
                with SessionLocal() as db:
                    db.add(WorkoutSession(hevy_workout_id='w', workout_date=local_today(), workout_title='w',
                                          modality='strength', source='app'))
                    db.commit()
                main.startup()
                with SessionLocal() as db:
                    assert value(db).value == (local_today() + timedelta(days=1)).isoformat()
            ''')

    def test_an_existing_table_gains_the_column_with_old_rows_left_blank(self):
        with tempfile.TemporaryDirectory() as folder:
            self.check(folder, '''
                from datetime import date
                from database import WorkoutLog
                main.startup()
                with SessionLocal() as db:
                    db.add(WorkoutLog(date=date(2026, 1, 1), workout_id='w', exercise_title='Squat', set_number=1))
                    db.commit()
            ''')
            path = Path(folder) / 'host.db'
            with closing(sqlite3.connect(path)) as conn, conn:
                conn.execute('ALTER TABLE workout_logs DROP COLUMN exact_rpe')

            def columns():
                with closing(sqlite3.connect(path)) as conn:
                    return ([row[1] for row in conn.execute('PRAGMA table_info(workout_logs)')],
                            conn.execute('SELECT * FROM workout_logs').fetchall())

            self.check(folder, 'main.startup()')
            first = columns()
            self.assertEqual(first[0][-1], 'exact_rpe')
            self.assertEqual([row[-1] for row in first[1]], [None])
            self.check(folder, 'main.startup()')
            self.assertEqual(columns(), first)


if __name__ == '__main__':
    unittest.main()
