"""Recoverable volume: hard sets per muscle group (#191/#336).

Mostly pure tests on hard_sets with plain dicts, plus a few loader tests with temporary
SQLite only. No Hevy client or AI provider is called, and no real database is touched."""
from datetime import date, datetime, timezone
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import muscle_groups
import recoverable_volume
from database import Base, ExerciseMapping, WorkoutLog, WorkoutSession
from rackbook import database as logger
from rackbook import mesocycles

hard_sets = recoverable_volume.hard_sets


def one_set(title, rpe, role='working', conditioning=False, rpe_source='entered'):
    return dict(exercise_id=title.lower(), title=title, actual_rpe=rpe, role=role,
                conditioning=conditioning, rpe_source=rpe_source)


def sets(rpe, title='Squat', role='working', n=1, conditioning=False, rpe_source='entered'):
    return [one_set(title, rpe, role, conditioning, rpe_source) for _ in range(n)]


def session(identity, day, start, entries):
    return dict(id=identity, date=str(day), start_time=start, sets=entries)


def credit_map(mapping):
    """mapping: {title: credit dict, or None for a conditioning-mapped exercise}. Missing title -> {} (unmapped)."""
    return lambda title: mapping.get(title, {})


class PureHardSetsTests(unittest.TestCase):
    def setUp(self):
        self.tz = patch.dict(os.environ, TZ='America/New_York')
        self.tz.start()
        self.addCleanup(self.tz.stop)

    def test_rpe_7_boundary(self):
        cutoff = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
        entries = sets(6.5) + sets(7.0) + sets(8.0)
        s = session('a', date(2026, 12, 1), '2026-12-01T12:00:00Z', entries)
        credit_for = credit_map({'Squat': {'Quads': 1.0}})
        result = hard_sets([s], credit_for, cutoff, window_size=1)
        quads = result['muscles']['Quads']
        self.assertEqual('rpe_7_plus', quads['method'])
        self.assertEqual(2.0, quads['hard_sets'])  # 6.5 doesn't count; 7.0 and 8.0 do
        self.assertEqual(3, quads['credited_sets'])

    def test_warmups_conditioning_sets_and_conditioning_mapped_exercises_are_excluded(self):
        cutoff = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
        strength = (sets(8.0, n=2) + sets(8.0, role='warmup') + sets(8.0, conditioning=True)
                    + sets(9.0, title='Rower'))
        strength_session = session('a', date(2026, 12, 1), '2026-12-01T12:00:00Z', strength)
        cardio_session = session('cardio', date(2026, 12, 2), '2026-12-02T12:00:00Z',
                                  sets(9.0, title='Rower', n=3))
        credit_for = credit_map({'Squat': {'Quads': 1.0}, 'Rower': None})
        result = hard_sets([strength_session, cardio_session], credit_for, cutoff, window_size=5)
        # the cardio-only session has no working sets, so it isn't a training session at all
        self.assertEqual(1, result['window']['session_count'])
        self.assertEqual(2.0, result['muscles']['Quads']['hard_sets'])
        self.assertEqual([], result['unmapped_titles'])

    def test_credit_follows_the_split_including_ties(self):
        cutoff = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
        s = session('a', date(2026, 12, 1), '2026-12-01T12:00:00Z', sets(8.0))
        credit_for = credit_map({'Squat': {'Quads': 1.0, 'Glutes': 0.5, 'Hamstrings': 0.5}})
        result = hard_sets([s], credit_for, cutoff, window_size=1)
        self.assertEqual(1.0, result['muscles']['Quads']['hard_sets'])
        self.assertEqual(0.5, result['muscles']['Glutes']['hard_sets'])
        self.assertEqual(0.5, result['muscles']['Hamstrings']['hard_sets'])

        tie = session('b', date(2026, 12, 2), '2026-12-02T12:00:00Z', sets(8.0, title='Deadlift'))
        credit_for2 = credit_map({'Deadlift': {'Glutes': 1.0, 'Hamstrings': 1.0}})
        result2 = hard_sets([tie], credit_for2, cutoff, window_size=1)
        self.assertEqual(1.0, result2['muscles']['Glutes']['hard_sets'])
        self.assertEqual(1.0, result2['muscles']['Hamstrings']['hard_sets'])

    def test_unmapped_exercise_credits_nothing_and_is_listed(self):
        cutoff = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
        entries = sets(8.0) + sets(8.0, title='Mystery Machine')
        s = session('a', date(2026, 12, 1), '2026-12-01T12:00:00Z', entries)
        credit_for = credit_map({'Squat': {'Quads': 1.0}})
        result = hard_sets([s], credit_for, cutoff, window_size=1)
        self.assertEqual(['Mystery Machine'], result['unmapped_titles'])
        self.assertEqual(1.0, result['muscles']['Quads']['hard_sets'])

    def test_per_muscle_rpe_missing_fallback_is_independent_per_muscle(self):
        cutoff = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
        quad_sets = [one_set('Squat', None)] * 3 + [one_set('Squat', 8.0), one_set('Squat', 5.0)]
        chest_sets = [one_set('Bench', None)] * 2 + [one_set('Bench', 8.0), one_set('Bench', 6.0)]
        s = session('a', date(2026, 12, 1), '2026-12-01T12:00:00Z', quad_sets + chest_sets)
        credit_for = credit_map({'Squat': {'Quads': 1.0}, 'Bench': {'Chest': 1.0}})
        result = hard_sets([s], credit_for, cutoff, window_size=1)
        quads, chest = result['muscles']['Quads'], result['muscles']['Chest']
        # 3 of 5 Quads sets have no RPE: count all 5. 2 of 4 Chest sets: stays RPE 7+.
        self.assertEqual('all_sets_rpe_missing', quads['method'])
        self.assertEqual(5.0, quads['hard_sets'])
        self.assertEqual('rpe_7_plus', chest['method'])
        self.assertEqual(1.0, chest['hard_sets'])

    def test_copied_target_rpe_does_not_count_as_entered_or_hard(self):
        cutoff = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
        entries = [one_set('Squat', 5.0), one_set('Squat', 9.0, rpe_source='copied_target')]
        s = session('a', date(2026, 12, 1), '2026-12-01T12:00:00Z', entries)
        credit_for = credit_map({'Squat': {'Quads': 1.0}})
        result = hard_sets([s], credit_for, cutoff, window_size=1)
        quads = result['muscles']['Quads']
        self.assertEqual(1, quads['sets_without_rpe'])
        self.assertEqual('rpe_7_plus', quads['method'])
        self.assertEqual(0.0, quads['hard_sets'])  # the copied-target 9 never counts as a hard set

    def test_window_keeps_last_n_training_sessions_regardless_of_calendar_gaps(self):
        cutoff = datetime(2026, 12, 31, 12, tzinfo=timezone.utc)
        credit_for = credit_map({'Squat': {'Quads': 1.0}})
        days = [date(2026, 12, 1), date(2026, 12, 3), date(2026, 12, 10), date(2026, 12, 20), date(2026, 12, 25)]
        rpes = [3.0, 3.0, 8.0, 8.0, 8.0]
        sessions = [session(str(i), d, f'{d}T12:00:00Z', sets(r)) for i, (d, r) in enumerate(zip(days, rpes))]
        result = hard_sets(sessions, credit_for, cutoff, window_size=4)
        self.assertEqual(4, result['window']['session_count'])
        self.assertEqual(['1', '2', '3', '4'], [row['id'] for row in result['window']['sessions']])
        self.assertEqual(3.0, result['muscles']['Quads']['hard_sets'])  # session 0 (rpe 3) falls outside the window

    def test_cutoff_and_missing_start_time_rules(self):
        cutoff = datetime(2026, 12, 10, 15, 0, tzinfo=timezone.utc)
        credit_for = credit_map({'Squat': {'Quads': 1.0}})
        after_cutoff = session('after', date(2026, 12, 10), '2026-12-10T16:00:00Z', sets(8.0))
        same_day_no_start = session('sameday', date(2026, 12, 10), None, sets(8.0))
        earlier_no_start = session('earlier', date(2026, 12, 9), None, sets(8.0))
        result = hard_sets([earlier_no_start, same_day_no_start, after_cutoff], credit_for, cutoff, window_size=5)
        self.assertEqual(['earlier'], [row['id'] for row in result['window']['sessions']])

    def test_no_microcycle_is_not_enough_data(self):
        for window_size in (None, 0):
            result = hard_sets([], credit_map({}), datetime(2026, 12, 10, tzinfo=timezone.utc), window_size)
            self.assertEqual('no_microcycle', result['status'])
            self.assertIsNone(result['window'])
            self.assertEqual({}, result['muscles'])


class WindowSizeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.env = patch.dict(os.environ, RACKBOOK_DB_PATH=str(Path(self.temp.name) / 'rack.db'))
        self.env.start()
        self.addCleanup(self.env.stop)
        logger.init_db()

    def plan(self, days):
        sessions = [dict(id=f'd{i}', name=f'Day {i}') for i in range(days)]
        data = mesocycles.PlanInput.model_validate(dict(name='Test', weeks=[dict(name='Week 1', sessions=sessions)]))
        return mesocycles.save_plan(data)['id']

    def test_active_microcycle_wins(self):
        plan_id = self.plan(4)
        mesocycles.activate(plan_id)
        self.assertEqual((4, 'active'), recoverable_volume.window_size())

    def test_falls_back_to_the_latest_finished_microcycle_when_none_is_active(self):
        plan_id = self.plan(2)
        mesocycles.activate(plan_id)
        mesocycles.mark_completed(plan_id, 'd0')
        mesocycles.skip_day(plan_id, 'd1')
        with logger.get_db() as conn:
            conn.execute('UPDATE mesocycles SET active = 0 WHERE id = ?', (plan_id,))
        self.assertEqual((2, 'latest_finished'), recoverable_volume.window_size())

    def test_neither_active_nor_finished_gives_none(self):
        self.assertEqual((None, None), recoverable_volume.window_size())


class CreditLookupTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        self.addCleanup(self.engine.dispose)
        self.addCleanup(self.db.close)

    def test_saved_split_wins_over_hevy_muscles(self):
        self.db.add(ExerciseMapping(exercise_title='Squat (Barbell)', pct_m_quads=0.8, pct_m_glutes=0.2))
        self.db.commit()
        with mock.patch.object(muscle_groups, 'hevy_muscle_lookup_by_title',
                                return_value={'squat (barbell)': ('hamstrings', [])}):
            credit_for = recoverable_volume.credit_lookup(self.db, ['Squat (Barbell)'])
        self.assertEqual({'Quads': 1.0, 'Glutes': 0.5}, credit_for('Squat (Barbell)'))

    def test_title_matching_ignores_case_and_surrounding_spaces(self):
        self.db.add(ExerciseMapping(exercise_title='Squat (Barbell)', pct_m_quads=1.0))
        self.db.commit()
        with mock.patch.object(muscle_groups, 'hevy_muscle_lookup_by_title', return_value={}):
            credit_for = recoverable_volume.credit_lookup(self.db, [' squat (barbell) '])
        self.assertEqual({'Quads': 1.0}, credit_for('  SQUAT (Barbell)  '))

    def test_falls_back_to_hevy_muscles_when_no_split_is_saved(self):
        self.db.add(ExerciseMapping(exercise_title='Bench Press'))
        self.db.commit()
        with mock.patch.object(muscle_groups, 'hevy_muscle_lookup_by_title',
                                return_value={'bench press': ('chest', ['triceps'])}):
            credit_for = recoverable_volume.credit_lookup(self.db, ['Bench Press'])
        self.assertEqual({'Chest': 1.0, 'Triceps': 0.5}, credit_for('Bench Press'))

    def test_unmapped_exercise_credits_nothing(self):
        with mock.patch.object(muscle_groups, 'hevy_muscle_lookup_by_title', return_value={}):
            credit_for = recoverable_volume.credit_lookup(self.db, ['Mystery Machine'])
        self.assertEqual({}, credit_for('Mystery Machine'))

    def test_conditioning_mapped_exercise_returns_none(self):
        self.db.add(ExerciseMapping(exercise_title='Rowing Erg', is_conditioning=True))
        self.db.commit()
        with mock.patch.object(muscle_groups, 'hevy_muscle_lookup_by_title', return_value={}):
            credit_for = recoverable_volume.credit_lookup(self.db, ['Rowing Erg'])
        self.assertIsNone(credit_for('Rowing Erg'))


class RecoverableVolumeIntegrationTests(unittest.TestCase):
    """Host plus logging together: temporary SQLite only, no Hevy client."""

    def setUp(self):
        self.tz = patch.dict(os.environ, TZ='America/New_York')
        self.tz.start()
        self.addCleanup(self.tz.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'logging.db'
        self.env = patch.dict(os.environ, RACKBOOK_DB_PATH=str(self.path))
        self.env.start()
        self.addCleanup(self.env.stop)
        logger.init_db()
        self.engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        self.addCleanup(self.engine.dispose)
        self.addCleanup(self.db.close)

    def imported(self, identity, day, start, rpe):
        self.db.add(WorkoutSession(hevy_workout_id=identity, workout_date=day, workout_title='Strength', start_time=start))
        self.db.add(WorkoutLog(workout_id=identity, date=day, exercise_id='sq', exercise_title='Squat', set_number=1,
                               weight_lbs=220.0, reps=5, rpe=rpe))
        self.db.commit()

    def exact(self, identity, day, rpe):
        at = f'{day}T17:00:00Z'
        raw = dict(exercise_template_id='sq', sets=[dict(review=dict(basis='e1rm', rpe_source='entered'))])
        with logger.get_db() as conn:
            conn.execute('INSERT INTO logged_sets (hevy_workout_id,workout_start,exercise_template_id,exercise_title,'
                         'set_number,set_type,weight_kg,reps,rpe,is_ts,target_rpe) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                         (identity, at, 'sq', 'Squat', 1, 'normal', 100, 5, rpe, 1, 6))
            conn.execute('INSERT INTO session_reviews VALUES (?,?,?,?,?)',
                         (identity, at, json.dumps(dict(source='plan')), json.dumps([raw]),
                          json.dumps(dict(title='Local session'))))

    def activate_plan(self, days=1):
        sessions = [dict(id=f'd{i}', name=f'Day {i}') for i in range(days)]
        data = mesocycles.PlanInput.model_validate(dict(name='Test', weeks=[dict(name='Week 1', sessions=sessions)]))
        mesocycles.activate(mesocycles.save_plan(data)['id'])

    def test_local_exact_set_wins_over_the_imported_one_for_the_same_workout(self):
        day = date(2026, 12, 1)
        self.imported('w1', day, datetime(2026, 12, 1, 17), rpe=8)
        self.exact('w1', day, rpe=6)
        self.db.add(ExerciseMapping(exercise_title='Squat', pct_m_quads=1.0))
        self.db.commit()
        self.activate_plan(days=1)
        result = recoverable_volume.recoverable_volume(self.db, cutoff=datetime(2026, 12, 10, tzinfo=timezone.utc))
        self.assertEqual('ok', result['status'])
        self.assertEqual(1, result['muscles']['Quads']['credited_sets'])
        self.assertEqual(0.0, result['muscles']['Quads']['hard_sets'])  # the local RPE 6 overrides the imported RPE 8


if __name__ == '__main__':
    unittest.main()
