"""Scoring sessions by what they contain once session-type labels retire (#200, #201).

Temporary SQLite only; the Hevy client is mocked and no AI provider is called."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import database
import main
import session_scoring
import srpe_modifier
from database import AppSetting, Base, ExerciseMapping, WorkoutLog, WorkoutSession
from main import calculate_stress_scores
from rpe_table import get_intensity_pct, get_set_central_stress, get_set_peripheral_stress

START = date(2026, 12, 5)


class ScoringBase(unittest.TestCase):
    day = START

    def setUp(self):
        self.engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.sessions = sessionmaker(bind=self.engine)
        self.db = self.sessions()
        self.db.add(AppSetting(key=session_scoring.START_SETTING, value=START.isoformat()))
        self.db.add(ExerciseMapping(exercise_title='Squat', pct_quad_dom=1.0, pct_posterior=0.0,
                                    pct_upper_push=0.0, pct_upper_pull=0.0))
        # Circuit movements: conditioning exercises that still map to patterns.
        self.db.add(ExerciseMapping(exercise_title='Thruster', is_conditioning=True, pct_quad_dom=0.5,
                                    pct_posterior=0.0, pct_upper_push=0.5, pct_upper_pull=0.0))
        self.db.add(ExerciseMapping(exercise_title='Kettlebell Swing', is_conditioning=True, pct_quad_dom=0.0,
                                    pct_posterior=1.0, pct_upper_push=0.0, pct_upper_pull=0.0))
        # Plain cardio: conditioning with no pattern share at all.
        self.db.add(ExerciseMapping(exercise_title='Running', is_conditioning=True, pct_quad_dom=0.0,
                                    pct_posterior=0.0, pct_upper_push=0.0, pct_upper_pull=0.0))
        self.db.commit()
        self.addCleanup(self.engine.dispose)
        self.addCleanup(self.db.close)

    def add_session(self, key, sets=(), day=None, weight=100.0, reps=10, rir=None, **overrides):
        """sets: (exercise_title, rpe, is_conditioning) tuples; weight, reps and rir apply to every set."""
        day = day or self.day
        values = dict(hevy_workout_id=key, workout_date=day, workout_title=key,
                      modality='strength', verification_status='verified', srpe=None, duration_minutes=40)
        values.update(overrides)
        self.db.add(WorkoutSession(**values))
        for number, (title, rpe, conditioning) in enumerate(sets):
            self.db.add(WorkoutLog(date=day, workout_id=key, exercise_id=title.lower(), exercise_title=title,
                                   set_number=number, weight_lbs=weight, reps=reps, rpe=rpe, rir=rir,
                                   is_conditioning=conditioning))
        self.db.commit()

    def squat(self, rpes):
        c = sum(get_set_central_stress(100, 10, r, None, 'Squat', self.db) for r in rpes)
        p = sum(get_set_peripheral_stress(100, 10, r, None, 'Squat', self.db) for r in rpes)
        return c, p

    def stress(self, day=None):
        return calculate_stress_scores(day or self.day, self.db)


class StressByContentTests(ScoringBase):
    def assert_close(self, result, **expected):
        for key in ('central', 'peripheral', 'knee', 'hip', 'push', 'pull'):
            self.assertAlmostEqual(result[key], round(expected.get(key, 0.0), 3), places=3, msg=key)

    def test_unrated_lifting_sets_are_left_out(self):
        self.add_session('lift', [('Squat', 8.0, False), ('Squat', None, False), ('Squat', 0.0, False)])
        c, p = self.squat([8.0])
        self.assert_close(self.stress(), central=c, peripheral=p, knee=c + p)

    def test_no_hypertrophy_fallback_and_no_minutes_for_lifting(self):
        # Every set unrated, with session RPE and minutes: still nothing, never sRPE x minutes.
        self.add_session('hyp', [('Squat', None, False), ('Squat', None, False)],
                         modality='hypertrophy', srpe=8.0, duration_minutes=24)
        self.assert_close(self.stress())

    def test_run_counts_only_once_it_has_session_rpe(self):
        self.add_session('run', [('Running', None, True)], modality='cardio', verification_status='pending')
        self.assert_close(self.stress())
        self.db.query(WorkoutSession).filter_by(hevy_workout_id='run').update({'srpe': 6.0})
        self.db.commit()
        raw = 6.0 * 40 / 29
        self.assert_close(self.stress(), central=raw * 0.3, peripheral=raw * 0.7)

    def test_class_with_no_sets_is_whole_body(self):
        self.add_session('class', (), modality='strength', srpe=5.0, duration_minutes=58)
        raw = 5.0 * 58 / 29
        self.assert_close(self.stress(), central=raw * 0.3, peripheral=raw * 0.7)

    def test_circuit_is_split_by_its_movements(self):
        self.add_session('circuit', [('Thruster', None, True), ('Kettlebell Swing', None, True)],
                         modality='cardio', srpe=8.0, duration_minutes=29)
        raw = 8.0  # 8 x 29 / 29
        split = dict(knee=0.25, hip=0.5, push=0.25, pull=0.0)
        self.assert_close(self.stress(), central=raw * sum(v * v for v in split.values()),
                          peripheral=raw * sum(split.values()), **{k: raw * v for k, v in split.items()})

    def test_label_and_verification_are_ignored(self):
        self.add_session('lift', [('Squat', 8.0, False)], modality='cardio', verification_status='pending')
        c, p = self.squat([8.0])
        self.assert_close(self.stress(), central=c, peripheral=p, knee=c + p)

    def test_days_before_the_start_keep_the_label_rules(self):
        before = START - timedelta(days=1)
        self.add_session('hyp', [('Squat', None, False), ('Squat', None, False)], day=before,
                         modality='hypertrophy', srpe=8.0, duration_minutes=24)
        self.add_session('run', [('Running', None, True)], day=before, modality='cardio',
                         verification_status='pending', srpe=6.0)
        raw = 8.0 * 24 / 29
        self.assert_close(self.stress(before), central=raw, peripheral=raw, knee=raw)


class BodyweightSetTests(ScoringBase):
    """Rated sets with no weight are scored from RPE and reps alone (#392)."""

    def setUp(self):
        super().setUp()
        self.db.add(AppSetting(key=session_scoring.BODYWEIGHT_START_SETTING, value=START.isoformat()))
        self.db.add(ExerciseMapping(exercise_title='Push Up', pct_quad_dom=0.0, pct_posterior=0.0,
                                    pct_upper_push=1.0, pct_upper_pull=0.0))
        self.db.commit()

    def counts(self, key):
        row = self.db.query(WorkoutSession).filter_by(hevy_workout_id=key).one()
        return session_scoring.session_summary(self.db, database, row, session_scoring.start_date(self.db, database))

    def test_a_rated_set_without_weight_matches_the_same_effort_with_one(self):
        self.add_session('bw', [('Push Up', 8.0, False)], weight=None)
        c, p = get_set_central_stress(100, 10, 8.0), get_set_peripheral_stress(100, 10, 8.0)
        result = self.stress()
        self.assertGreater(c, 0)
        self.assertAlmostEqual(result['central'], round(c, 3), places=3)
        self.assertAlmostEqual(result['peripheral'], round(p, 3), places=3)
        self.assertAlmostEqual(result['push'], round(c + p, 3), places=3)
        self.assertEqual((self.counts('bw')['scored_sets'], self.counts('bw')['unscored_sets']), (1, 0))

    def test_a_zero_weight_counts_the_same_as_none(self):
        self.add_session('bw', [('Push Up', 8.0, False)], weight=0.0)
        self.assertAlmostEqual(self.stress()['central'], round(get_set_central_stress(100, 10, 8.0), 3), places=3)

    def test_the_day_before_the_start_is_unchanged(self):
        later = (START + timedelta(days=1)).isoformat()
        self.db.query(AppSetting).filter_by(key=session_scoring.BODYWEIGHT_START_SETTING).update({'value': later})
        self.db.commit()
        self.add_session('bw', [('Push Up', 8.0, False), ('Push Up', None, False)], weight=None)
        self.assertEqual((self.stress()['central'], self.stress()['peripheral']), (0, 0))
        self.assertEqual(self.counts('bw'),
                         dict(lifting_sets=2, scored_sets=1, unscored_sets=1, unscored_no_rpe=1, scored_by='sets'))

    def test_unrated_sets_without_weight_add_nothing_and_rir_counts(self):
        self.add_session('unrated', [('Push Up', None, False)], weight=None)
        self.assertEqual(self.stress()['central'], 0)
        self.add_session('rir', [('Push Up', None, False)], weight=None, rir=2.0)
        self.assertAlmostEqual(self.stress()['central'], round(get_set_central_stress(100, 10, None, 2.0), 3), places=3)
        self.assertEqual(self.counts('rir')['scored_sets'], 1)

    def test_sets_the_rpe_chart_cannot_read_are_not_scored(self):
        for key, reps in (('timed', 0), ('long', 31)):
            self.add_session(key, [('Push Up', 8.0, False)], weight=None, reps=reps)
            self.assertEqual(self.counts(key),
                             dict(lifting_sets=1, scored_sets=0, unscored_sets=1, unscored_no_rpe=0, scored_by='sets'))
        self.assertEqual((self.stress()['central'], self.stress()['peripheral']), (0, 0))

    def test_no_weight_never_uses_history_or_wendler(self):
        self.db.add(WorkoutLog(date=date.today(), workout_id='past', exercise_title='Push Up', set_number=0,
                               weight_lbs=100.0, reps=5, estimated_1rm=500.0))
        self.db.commit()
        self.assertIsNone(get_intensity_pct(None, 31, 8.0, None, 'Push Up', self.db, True))
        self.assertIsNone(get_intensity_pct(None, 10, None, None, 'Push Up', self.db, True))
        self.assertIsNone(get_intensity_pct(None, 10, 8.0, None, 'Push Up', self.db))
        self.assertEqual(get_set_central_stress(None, 31, 8.0, None, 'Push Up', self.db, bodyweight=True), 0)


class SummaryAndMigrationTests(ScoringBase):
    def summary(self, key):
        row = self.db.query(WorkoutSession).filter_by(hevy_workout_id=key).one()
        return session_scoring.session_summary(self.db, database, row, session_scoring.start_date(self.db, database))

    def test_session_summary(self):
        self.add_session('lift', [('Squat', 8.0, False), ('Squat', None, False), ('Running', None, True)])
        self.add_session('run', [('Running', None, True)])
        self.add_session('rated-run', [('Running', None, True)], srpe=6.0)
        self.add_session('old', [('Squat', None, False)], day=START - timedelta(days=3))
        self.assertEqual(self.summary('lift'),
                         dict(lifting_sets=2, scored_sets=1, unscored_sets=1, unscored_no_rpe=1, scored_by='sets'))
        self.assertEqual(self.summary('run')['scored_by'], 'not_counted')
        self.assertEqual(self.summary('rated-run')['scored_by'], 'srpe_minutes')
        self.assertEqual(self.summary('old')['scored_by'], 'before_change')

    def test_verify_retired_days_only_touches_days_from_the_start(self):
        self.add_session('new', day=START + timedelta(days=1), verification_status='pending')
        self.add_session('old', day=START - timedelta(days=1), verification_status='pending')
        self.assertEqual(session_scoring.verify_retired_days(self.db, database), 1)
        self.db.commit()
        status = {s.hevy_workout_id: s.verification_status for s in self.db.query(WorkoutSession)}
        self.assertEqual(status, {'new': 'verified', 'old': 'pending'})
        self.assertEqual(session_scoring.verify_retired_days(self.db, database), 0)

    def test_without_a_start_nothing_changes(self):
        self.db.query(AppSetting).delete()
        self.db.commit()
        self.add_session('new', verification_status='pending')
        self.assertEqual(session_scoring.verify_retired_days(self.db, database), 0)
        self.assertFalse(session_scoring.applies(START, session_scoring.start_date(self.db, database)))

    def test_feel_check_only_applies_to_sessions_with_lifting_sets(self):
        self.db.add(AppSetting(key=srpe_modifier.START_SETTING, value=START.isoformat()))
        self.db.commit()
        self.add_session('lift', [('Squat', 8.0, False)], modality='cardio', srpe=8.0)
        self.add_session('circuit', [('Thruster', 8.0, True)], modality='strength', srpe=8.0)
        rows = {s.hevy_workout_id: s for s in self.db.query(WorkoutSession)}
        self.assertTrue(srpe_modifier._eligible(rows['lift'], START, self.db, database))
        self.assertFalse(srpe_modifier._eligible(rows['circuit'], START, self.db, database))


class SessionRouteTests(ScoringBase):
    def setUp(self):
        super().setUp()

        def dependency():
            with self.sessions() as db:
                yield db
        main.app.dependency_overrides[main.get_db] = dependency
        self.addCleanup(main.app.dependency_overrides.clear)
        self.client = TestClient(main.app)

    def test_session_list_reports_how_each_session_counts(self):
        self.add_session('lift', [('Squat', 8.0, False), ('Squat', None, False)])
        rows = self.client.get('/api/workout-sessions', params={'start_date': START.isoformat()}).json()
        row = next(r for r in rows if r['hevy_workout_id'] == 'lift')
        self.assertEqual((row['lifting_sets'], row['unscored_sets'], row['scored_by']), (2, 1, 'sets'))

    def test_edit_saves_minutes_and_session_rpe_without_a_label(self):
        self.add_session('run', [('Running', None, True)], modality='cardio', duration_minutes=None)
        r = self.client.put('/api/workout-sessions/run/verify', json={'duration_minutes': 35, 'srpe': 6.5, 'verify': False})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((r.json()['duration_minutes'], r.json()['srpe'], r.json()['modality']), (35, 6.5, 'cardio'))
        # A run may be saved without a session RPE; it just is not counted yet.
        r = self.client.put('/api/workout-sessions/run/verify', json={'duration_minutes': 30, 'verify': False})
        self.assertEqual(r.status_code, 200, r.text)

    def test_older_days_keep_their_checks(self):
        self.add_session('old-run', [('Running', None, True)], day=START - timedelta(days=2),
                         modality='cardio', verification_status='pending')
        r = self.client.put('/api/workout-sessions/old-run/verify', json={'duration_minutes': 30, 'verify': True})
        self.assertEqual(r.status_code, 422, r.text)
        r = self.client.put('/api/workout-sessions/old-run/verify', json={'duration_minutes': 30, 'srpe': 6, 'verify': True})
        self.assertEqual(r.json()['verification_status'], 'verified')


IMPORT_SCRIPT = '''
from unittest.mock import Mock, patch
import main, session_scoring
from database import AppSetting, SessionLocal, WorkoutSession
main.startup()
with SessionLocal() as db:
    row = db.query(AppSetting).filter_by(key=session_scoring.START_SETTING).one()
    print('start-set', bool(row.value))
    body = db.query(AppSetting).filter_by(key=session_scoring.BODYWEIGHT_START_SETTING).one()
    print('bodyweight-start-set', bool(body.value))
    body.value = '2026-11-01'
    db.commit()
main.startup()
with SessionLocal() as db:
    body = db.query(AppSetting).filter_by(key=session_scoring.BODYWEIGHT_START_SETTING).one()
    print('bodyweight-start-kept', body.value == '2026-11-01')
    row = db.query(AppSetting).filter_by(key=session_scoring.START_SETTING).one()
    row.value = '2026-11-01'
    db.commit()
def run(key, day):
    return dict(id=key, title='Tempo run @8', start_time=day + 'T15:00:00Z', end_time=day + 'T15:40:00Z',
                exercises=[dict(exercise_template_id='run', title='Running', sets=[dict(type='normal', duration_seconds=2400)])])
client = Mock(); client.test_connection.return_value = True
client.get_workouts.return_value = {'workouts': [run('new', '2026-11-16'), run('old', '2026-10-20')], 'page_count': 1}
client.get_workout_events.return_value = {'events': [], 'page_count': 1}
with patch('importer.HevyClient', return_value=client), SessionLocal() as db:
    main.trigger_sync_full(db=db)
    for s in db.query(WorkoutSession).order_by(WorkoutSession.hevy_workout_id):
        print(s.hevy_workout_id, s.verification_status, s.srpe)
'''


class ImporterTests(unittest.TestCase):
    def test_new_days_are_verified_and_title_tags_are_not_read(self):
        with tempfile.TemporaryDirectory() as folder:
            env = {**os.environ, 'DB_PATH': str(Path(folder) / 'host.db'), 'RACKBOOK_DB_PATH': str(Path(folder) / 'rack.db'),
                   'FERNET_KEY_PATH': str(Path(folder) / 'key'), 'HEVY_WRITES_ENABLED': '0',
                   'TZ': 'America/New_York', 'PYTHONIOENCODING': 'utf-8'}
            result = subprocess.run([sys.executable, '-c', IMPORT_SCRIPT], env=env, capture_output=True, text=True,
                                    encoding='utf-8', timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr)
            lines = result.stdout.strip().splitlines()
            self.assertIn('start-set True', lines)
            self.assertIn('bodyweight-start-set True', lines)
            self.assertIn('bodyweight-start-kept True', lines)
            self.assertIn('new verified None', lines)
            # Before the start the @8 tag is still read (and the old auto-verify rules apply).
            self.assertTrue(any(line.startswith('old ') and line.endswith(' 8.0') for line in lines), lines)


if __name__ == '__main__':
    unittest.main()
