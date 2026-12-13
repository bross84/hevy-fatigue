"""Arms stress group (#253): biceps/triceps isolation work gets its own lane.

Temporary SQLite only; no Hevy client or AI provider is called."""
import os
import sqlite3
import tempfile
import unittest
from datetime import date, timedelta
from unittest import mock

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import database
import joint_baseline
import main
import session_scoring
from database import AppSetting, Base, DailyReadiness, ExerciseMapping, WorkoutLog, WorkoutSession
from exercise_classifier import adopt_arms_group, classify_exercise
from main import calculate_stress_scores
from pattern_recovery import build_pattern_history
from rpe_table import get_set_central_stress, get_set_peripheral_stress

START = date(2026, 12, 5)


def mapping(title, arms=0.0, pull=0.0, push=0.0, reviewed=False, conditioning=False):
    return ExerciseMapping(exercise_title=title, pct_quad_dom=0.0, pct_posterior=0.0, pct_upper_push=push,
                           pct_upper_pull=pull, pct_arms=arms, is_reviewed=reviewed,
                           is_conditioning=conditioning)


class ClassifierTests(unittest.TestCase):
    def share(self, title):
        result = classify_exercise(title)
        return {k: v for k, v in result.items() if k.startswith('pct_') and v}

    def test_isolation_arm_work_is_arms(self):
        for title in ('Bicep Curl (Dumbbell)', 'Hammer Curl (Dumbbell)', 'Preacher Curl (Barbell)',
                      'EZ Bar Biceps Curl', 'Triceps Pushdown', 'Triceps Rope Pushdown',
                      'Triceps Extension (Cable)', 'Overhead Tricep Extension', 'Skullcrusher (Barbell)'):
            self.assertEqual({'pct_arms': 1.0}, self.share(title), title)

    def test_compound_pressing_and_pulling_stay_in_push_and_pull(self):
        for title in ('Triceps Dip', 'Dip', 'JM Press', 'Close Grip Bench Press', 'Bench Press (Barbell)'):
            self.assertEqual({'pct_upper_push': 1.0}, self.share(title), title)
        for title in ('Bent Over Row (Barbell)', 'Chin Up', 'Lat Pulldown (Cable)', 'Face Pull'):
            self.assertEqual({'pct_upper_pull': 1.0}, self.share(title), title)

    def test_leg_and_hamstring_curls_stay_hip(self):
        for title in ('Lying Leg Curl (Machine)', 'Seated Leg Curl', 'Nordic Hamstring Curl'):
            self.assertEqual({'pct_posterior': 1.0}, self.share(title), title)


class DbTestCase(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        self.addCleanup(self.engine.dispose)
        self.addCleanup(self.db.close)


class AdoptArmsGroupTests(DbTestCase):
    def test_only_unreviewed_auto_mappings_move(self):
        self.db.add_all([
            mapping('Bicep Curl (Dumbbell)', pull=1.0),                 # unreviewed auto: moves
            mapping('Hammer Curl (Dumbbell)', pull=1.0, reviewed=True),  # reviewed by hand: kept
            mapping('Triceps Pushdown', push=1.0),                       # unreviewed auto: moves
            mapping('Bent Over Row (Barbell)', pull=1.0),                # not arm work: kept
            mapping('Curl Machine Circuit', pull=1.0, conditioning=True),  # conditioning: kept
        ])
        self.db.commit()
        self.assertEqual(2, adopt_arms_group(self.db))
        self.db.commit()
        rows = {m.exercise_title: m for m in self.db.query(ExerciseMapping).all()}
        for title in ('Bicep Curl (Dumbbell)', 'Triceps Pushdown'):
            m = rows[title]
            self.assertEqual((0.0, 0.0, 1.0), (m.pct_upper_pull, m.pct_upper_push, m.pct_arms), title)
            self.assertFalse(m.is_reviewed)
        self.assertEqual((1.0, 0.0), (rows['Hammer Curl (Dumbbell)'].pct_upper_pull, rows['Hammer Curl (Dumbbell)'].pct_arms))
        self.assertEqual(1.0, rows['Bent Over Row (Barbell)'].pct_upper_pull)
        self.assertEqual(0.0, rows['Curl Machine Circuit'].pct_arms)
        # Running it again changes nothing.
        self.assertEqual(0, adopt_arms_group(self.db))


class StressTests(DbTestCase):
    def setUp(self):
        super().setUp()
        self.db.add(AppSetting(key=session_scoring.START_SETTING, value=START.isoformat()))
        self.db.add_all([mapping('Bicep Curl', arms=1.0), mapping('Row', pull=1.0)])
        self.db.add(WorkoutSession(hevy_workout_id='w1', workout_date=START, workout_title='Upper',
                                   modality='strength', verification_status='verified', duration_minutes=40))
        for n, title in enumerate(('Bicep Curl', 'Bicep Curl', 'Row')):
            self.db.add(WorkoutLog(date=START, workout_id='w1', exercise_id=title.lower(), exercise_title=title,
                                   set_number=n, weight_lbs=50.0, reps=12, rpe=8.0))
        self.db.commit()

    def set_stress(self, title):
        return (get_set_central_stress(50.0, 12, 8.0, None, title, self.db)
                + get_set_peripheral_stress(50.0, 12, 8.0, None, title, self.db))

    def test_curls_count_as_arms_not_pull(self):
        result = calculate_stress_scores(START, self.db)
        self.assertAlmostEqual(round(2 * self.set_stress('Bicep Curl'), 3), result['arms'], places=3)
        self.assertAlmostEqual(round(self.set_stress('Row'), 3), result['pull'], places=3)
        self.assertEqual(0.0, result['push'])

    def test_circuit_split_includes_arms(self):
        split = session_scoring.pattern_split([mapping('Curl', arms=1.0), mapping('Row', pull=1.0)])
        self.assertEqual(dict(knee=0.0, hip=0.0, push=0.0, pull=0.5, arms=0.5), split)

    def test_pattern_endpoint_reports_arms(self):
        result = main.get_pattern_stress(START, self.db)['patterns']
        self.assertGreater(result['arms']['central'] + result['arms']['peripheral'], 0)
        self.assertEqual(0.0, result['unassigned']['central'])


class PatternRecoveryTests(unittest.TestCase):
    def history(self, days):
        start = date(2026, 9, 1)
        rows = []
        for i in range(days):
            loads = {p: dict(stress=0.0, atl=0.0, ctl=0.0) for p in ('knee', 'hip', 'push', 'pull')}
            trained = i % 3 == 0
            loads['arms'] = dict(stress=5.0 if trained else 0.0, atl=4.0, ctl=3.0)
            rows.append(dict(date=(start + timedelta(days=i)).isoformat(), pattern_loads=loads))
        return rows

    def test_arms_lane_uses_arms_soreness_and_needs_check_ins(self):
        history = self.history(60)
        rated = [dict(date=h['date'], sore_quad_dom=0, sore_posterior=0, sore_upper_push=0, sore_upper_pull=0,
                      sore_arms=2) for h in history[-5:]]
        arms = build_pattern_history(history, rated)[-1]['patterns']['arms']
        self.assertEqual(2, arms['soreness_rating'])
        self.assertTrue(arms['data_sufficient'])
        self.assertIsNotNone(arms['combined_signal'])

    def test_blank_arms_rating_is_missing_data(self):
        history = self.history(60)
        unrated = [dict(date=h['date'], sore_quad_dom=0, sore_posterior=0, sore_upper_push=0, sore_upper_pull=0,
                        sore_arms=None) for h in history[-5:]]
        result = build_pattern_history(history, unrated)[-1]['patterns']
        self.assertIsNone(result['arms']['soreness_rating'])
        self.assertIsNone(result['arms']['combined_signal'])
        self.assertIsNotNone(result['pull']['soreness_rating'])


class JointTests(unittest.TestCase):
    def test_upper_joint_covers_arms(self):
        self.assertIn('arms', joint_baseline.REGIONS['upper']['patterns'])
        self.assertEqual('arms', joint_baseline.primary_pattern(dict(pct_quad_dom=0, pct_posterior=0,
            pct_upper_push=0, pct_upper_pull=0, pct_arms=1.0)))
        advisory = main._resolve_joint_advisory(3, 0)
        self.assertEqual(['push', 'pull', 'arms'], advisory['upper']['affected_patterns'])


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.sessions = sessionmaker(bind=self.engine)
        db = self.sessions()
        db.add(mapping('Bicep Curl', pull=1.0))
        db.commit()
        db.close()

        def override():
            db = self.sessions()
            try:
                yield db
            finally:
                db.close()
        main.app.dependency_overrides[main.get_db] = override
        self.addCleanup(main.app.dependency_overrides.clear)
        self.addCleanup(self.engine.dispose)
        self.client = TestClient(main.app)

    def test_mapping_save_accepts_arms_and_checks_the_total(self):
        mapping_id = self.client.get('/api/exercises/mappings').json()[0]['id']
        bad = self.client.put(f'/api/exercises/mappings/{mapping_id}', json=dict(
            pct_quad_dom=0, pct_posterior=0, pct_upper_push=0, pct_upper_pull=1.0, pct_arms=0.5))
        self.assertEqual(422, bad.status_code)
        ok = self.client.put(f'/api/exercises/mappings/{mapping_id}', json=dict(
            pct_quad_dom=0, pct_posterior=0, pct_upper_push=0, pct_upper_pull=0, pct_arms=1.0))
        self.assertEqual(200, ok.status_code, ok.text)
        self.assertEqual(1.0, ok.json()['pct_arms'])
        listed = self.client.get('/api/exercises/mappings').json()[0]
        self.assertEqual((0.0, 1.0), (listed['pct_upper_pull'], listed['pct_arms']))

    def test_check_in_stores_arms_and_older_clients_leave_it_blank(self):
        with mock.patch.object(main, 'calculate_stress_scores', return_value=dict(central=0.0, peripheral=0.0)):
            body = dict(sore_quad_dom=0, sore_posterior=0, sore_upper_push=0, sore_upper_pull=1,
                        joint_upper=0, joint_lower=0, tiredness=1, perceived_recovery=1)
            self.assertEqual(200, self.client.post('/api/readiness', json=dict(body, date='2026-12-01', sore_arms=3)).status_code)
            self.assertEqual(200, self.client.post('/api/readiness', json=dict(body, date='2026-12-02')).status_code)
        db = self.sessions()
        try:
            rows = {r.date.isoformat(): r.sore_arms for r in db.query(DailyReadiness).all()}
        finally:
            db.close()
        self.assertEqual({'2026-12-01': 3, '2026-12-02': None}, rows)

    def test_daily_fatigue_score_ignores_arms_soreness(self):
        base = dict(sore_quad_dom=1, sore_posterior=1, sore_upper_push=1, sore_upper_pull=1, tiredness=2,
                    perceived_recovery=2)
        self.assertEqual(main._subjective_fatigue(DailyReadiness(**base, sore_arms=0)),
                         main._subjective_fatigue(DailyReadiness(**base, sore_arms=4)))


class SchemaUpgradeTests(unittest.TestCase):
    def test_existing_database_gains_arms_columns(self):
        folder = tempfile.mkdtemp()
        path = os.path.join(folder, 'old.db')
        with sqlite3.connect(path) as conn:
            conn.execute('CREATE TABLE exercise_mappings (id INTEGER PRIMARY KEY, exercise_title VARCHAR UNIQUE NOT NULL, '
                         'pct_quad_dom FLOAT, pct_posterior FLOAT, pct_upper_push FLOAT, pct_upper_pull FLOAT, '
                         'source VARCHAR, is_reviewed BOOLEAN, is_conditioning BOOLEAN)')
            conn.execute("INSERT INTO exercise_mappings (exercise_title, pct_quad_dom, pct_posterior, pct_upper_push, "
                         "pct_upper_pull, source, is_reviewed, is_conditioning) VALUES ('Row', 0, 0, 0, 1, 'user', 1, 0)")
            conn.execute('CREATE TABLE daily_readiness (date DATE PRIMARY KEY, sore_quad_dom INTEGER, sore_posterior INTEGER, '
                         'sore_upper_push INTEGER, sore_upper_pull INTEGER, joint_upper INTEGER, joint_lower INTEGER, '
                         'tiredness INTEGER, perceived_recovery INTEGER, central_stress FLOAT, peripheral_stress FLOAT)')
        engine = create_engine(f'sqlite:///{path}')
        try:
            with mock.patch.object(database, 'engine', engine):
                database.init_db()
                database.init_db()  # a second start changes nothing
            with sqlite3.connect(path) as conn:
                mapping_cols = {r[1] for r in conn.execute('PRAGMA table_info(exercise_mappings)')}
                readiness_cols = {r[1] for r in conn.execute('PRAGMA table_info(daily_readiness)')}
                row = conn.execute("SELECT pct_upper_pull, pct_arms FROM exercise_mappings WHERE exercise_title='Row'").fetchone()
        finally:
            engine.dispose()
        self.assertIn('pct_arms', mapping_cols)
        self.assertIn('sore_arms', readiness_cols)
        self.assertEqual((1.0, 0.0), row)


if __name__ == '__main__':
    unittest.main()
