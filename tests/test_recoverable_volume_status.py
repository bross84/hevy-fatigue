"""Recoverable-volume status: signs and status per muscle group (#191/#337).

Mostly pure tests on volume_status/e1rm_signs/checkin_signs with plain dicts, plus a few loader
tests with temporary SQLite only. No Hevy client or AI provider is called, and no real database
is touched."""
from datetime import date, datetime, timedelta, timezone
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import database
import joint_baseline
import muscle_groups
import recoverable_volume
from database import Base, DailyReadiness, ExerciseMapping
from rackbook import database as logger
from rackbook import mesocycles

e1rm_signs = recoverable_volume.e1rm_signs
checkin_signs = recoverable_volume.checkin_signs
volume_status = recoverable_volume.volume_status


# ── Helpers ──────────────────────────────────────────────────────────────────────────────

def lift_set(exercise_id, weight_kg=100.0, reps=5, rpe=8.0, rpe_source='entered', title=None):
    return dict(exercise_id=exercise_id, title=title or exercise_id, weight_kg=weight_kg, reps=reps,
                actual_rpe=rpe, rpe_source=rpe_source)


def trained(identity, day, start, entries):
    """A `_training_sessions`-shaped entry. entries: [(set_dict, credit_dict), ...]."""
    return dict(id=identity, date=str(day), start_time=start, working=entries)


def tm_row(exercise_id, e1rm_lb, set_at):
    return dict(exercise_template_id=exercise_id, e1rm_lb=e1rm_lb, set_at=set_at)


def raw_set(exercise_id, rpe, title=None, weight_kg=100.0, reps=5, role='working', conditioning=False,
            rpe_source='entered'):
    return dict(exercise_id=exercise_id, title=title or exercise_id, actual_rpe=rpe, role=role,
                conditioning=conditioning, rpe_source=rpe_source, weight_kg=weight_kg, reps=reps)


def raw_session(identity, day, start, entries):
    return dict(id=identity, date=str(day), start_time=start, sets=entries)


def credit_map(mapping):
    return lambda title: mapping.get(title, {})


class TZTestCase(unittest.TestCase):
    def setUp(self):
        self.tz = patch.dict(os.environ, TZ='UTC')
        self.tz.start()
        self.addCleanup(self.tz.stop)


# ── e1RM signs: a TS lift compares TS e1RMs only ────────────────────────────────────────────

class E1rmTsTests(TZTestCase):
    def test_three_percent_drop_signs_two_percent_does_not(self):
        cutoff = datetime(2026, 12, 20, tzinfo=timezone.utc)
        days = [date(2026, 12, 1), date(2026, 12, 3), date(2026, 12, 5)]
        baseline = [trained(f's{i}', d, f'{d}T17:00:00Z', [(lift_set('sq', title='Squat'), {})])
                    for i, d in enumerate(days)]
        baseline_tm = [tm_row('sq', 300.0, f'{d}T17:00:00Z') for d in days]

        sign_session = trained('sign', date(2026, 12, 7), '2026-12-07T17:00:00Z', [(lift_set('sq', title='Squat'), {})])
        signs = e1rm_signs(baseline + [sign_session], baseline_tm + [tm_row('sq', 291.0, '2026-12-07T17:00:00Z')], cutoff)
        self.assertEqual(['e1rm_drop'], [s['kind'] for s in signs['sign']])
        self.assertAlmostEqual(3.0, signs['sign'][0]['drop_pct'], places=1)
        self.assertEqual('top_set', signs['sign'][0]['compared'])

        none_session = trained('none', date(2026, 12, 7), '2026-12-07T17:00:00Z', [(lift_set('sq', title='Squat'), {})])
        signs2 = e1rm_signs(baseline + [none_session], baseline_tm + [tm_row('sq', 292.0, '2026-12-07T17:00:00Z')], cutoff)
        self.assertNotIn('none', signs2)

    def test_session_without_a_ts_row_is_skipped_and_excluded_from_the_baseline(self):
        cutoff = datetime(2026, 12, 20, tzinfo=timezone.utc)
        s1 = trained('s1', date(2026, 12, 1), '2026-12-01T17:00:00Z', [(lift_set('sq', title='Squat'), {})])
        s2 = trained('s2', date(2026, 12, 3), '2026-12-03T17:00:00Z', [(lift_set('sq', title='Squat'), {})])
        speed = trained('speed', date(2026, 12, 4), '2026-12-04T17:00:00Z', [(lift_set('sq', title='Squat'), {})])
        s3 = trained('s3', date(2026, 12, 5), '2026-12-05T17:00:00Z', [(lift_set('sq', title='Squat'), {})])
        drop = trained('drop', date(2026, 12, 7), '2026-12-07T17:00:00Z', [(lift_set('sq', title='Squat'), {})])
        tm_rows = [tm_row('sq', 300.0, '2026-12-01T17:00:00Z'), tm_row('sq', 300.0, '2026-12-03T17:00:00Z'),
                   tm_row('sq', 300.0, '2026-12-05T17:00:00Z'), tm_row('sq', 291.0, '2026-12-07T17:00:00Z')]
        signs = e1rm_signs([s1, s2, speed, s3, drop], tm_rows, cutoff)
        self.assertNotIn('speed', signs)
        self.assertIn('drop', signs)
        self.assertAlmostEqual(3.0, signs['drop'][0]['drop_pct'], places=1)


# ── e1RM signs: every other lift compares the standard session e1RM, 2 in a row ────────────

class E1rmOtherLiftTests(TZTestCase):
    @staticmethod
    def _sessions(weights):
        days = [date(2026, 12, 1) + timedelta(days=2 * i) for i in range(len(weights))]
        return [trained(f's{i}', d, f'{d}T17:00:00Z', [(lift_set('bn', weight_kg=w, title='Bench'), {})])
                for i, (d, w) in enumerate(zip(days, weights))]

    def test_single_six_percent_drop_gives_no_sign(self):
        cutoff = datetime(2026, 12, 20, tzinfo=timezone.utc)
        signs = e1rm_signs(self._sessions([100.0, 100.0, 100.0, 94.0]), [], cutoff)
        self.assertEqual({}, signs)

    def test_two_five_percent_drops_in_a_row_sign_the_second_only(self):
        cutoff = datetime(2026, 12, 20, tzinfo=timezone.utc)
        sessions = self._sessions([100.0, 100.0, 100.0, 100.0, 85.0, 85.0])
        signs = e1rm_signs(sessions, [], cutoff)
        self.assertNotIn(sessions[4]['id'], signs)
        self.assertIn(sessions[5]['id'], signs)
        self.assertEqual('e1rm_drop', signs[sessions[5]['id']][0]['kind'])
        self.assertEqual('standard', signs[sessions[5]['id']][0]['compared'])

    def test_four_percent_drops_in_a_row_give_no_sign(self):
        cutoff = datetime(2026, 12, 20, tzinfo=timezone.utc)
        signs = e1rm_signs(self._sessions([100.0, 100.0, 100.0, 96.0, 96.0]), [], cutoff)
        self.assertEqual({}, signs)


# ── e1RM signs: limits ──────────────────────────────────────────────────────────────────────

class E1rmLimitsTests(TZTestCase):
    def test_fewer_than_minimum_baseline_sessions_gives_no_sign(self):
        cutoff = datetime(2026, 12, 20, tzinfo=timezone.utc)
        sessions = [trained('s0', date(2026, 12, 1), '2026-12-01T17:00:00Z', [(lift_set('bn', weight_kg=100.0, title='Bench'), {})]),
                    trained('s1', date(2026, 12, 3), '2026-12-03T17:00:00Z', [(lift_set('bn', weight_kg=80.0, title='Bench'), {})])]
        self.assertEqual({}, e1rm_signs(sessions, [], cutoff))

    def test_baseline_sessions_older_than_84_days_are_ignored(self):
        cutoff = datetime(2027, 6, 1, tzinfo=timezone.utc)
        old = [trained(f'old{i}', date(2026, 1, 1) + timedelta(days=i), f'{date(2026, 1, 1) + timedelta(days=i)}T17:00:00Z',
                       [(lift_set('bn', weight_kg=100.0, title='Bench'), {})]) for i in range(3)]
        recent = trained('recent', date(2026, 6, 1), '2026-06-01T17:00:00Z', [(lift_set('bn', weight_kg=80.0, title='Bench'), {})])
        self.assertEqual({}, e1rm_signs(old + [recent], [], cutoff))

    def test_baseline_still_uses_sessions_from_before_a_break(self):
        # A TS lift signs from a single session, so this isolates the baseline rule from the
        # non-TS "2 in a row" rule: the break (a 15-day gap) does not keep the pre-break TS
        # sessions out of the baseline for the session after it.
        cutoff = datetime(2026, 12, 20, tzinfo=timezone.utc)
        days = [date(2026, 11, 1), date(2026, 11, 3), date(2026, 11, 5)]
        before_break = [trained(f's{i}', d, f'{d}T17:00:00Z', [(lift_set('sq', title='Squat'), {})])
                         for i, d in enumerate(days)]
        before_break_tm = [tm_row('sq', 300.0, f'{d}T17:00:00Z') for d in days]
        after_break = trained('after', date(2026, 11, 20), '2026-11-20T17:00:00Z', [(lift_set('sq', title='Squat'), {})])
        after_break_tm = tm_row('sq', 291.0, '2026-11-20T17:00:00Z')  # 3% drop against the pre-break baseline
        signs = e1rm_signs(before_break + [after_break], before_break_tm + [after_break_tm], cutoff)
        self.assertIn('after', signs)
        self.assertAlmostEqual(3.0, signs['after'][0]['drop_pct'], places=1)


# ── checkin_signs: tiredness/recovery, joint above usual, soreness ─────────────────────────

class CheckinSignsTests(unittest.TestCase):
    def test_tiredness_or_recovery_at_3_signs_all_trained(self):
        day = date(2026, 12, 1)
        self.assertEqual([dict(kind='tired', muscles='all_trained')],
                          checkin_signs(day, dict(tiredness=3, perceived_recovery=1), {}))
        self.assertEqual([dict(kind='tired', muscles='all_trained')],
                          checkin_signs(day, dict(tiredness=1, perceived_recovery=3), {}))

    def test_tiredness_and_recovery_at_2_gives_no_sign(self):
        day = date(2026, 12, 1)
        self.assertEqual([], checkin_signs(day, dict(tiredness=2, perceived_recovery=2), {}))

    def test_missing_checkin_gives_no_sign(self):
        self.assertEqual([], checkin_signs(date(2026, 12, 1), None, {}))

    def test_joint_above_usual_maps_upper_and_lower_regions(self):
        day = date(2026, 12, 1)
        self.assertEqual([dict(kind='joint_above_usual', region='upper', muscles=recoverable_volume.JOINT_MUSCLES['upper'])],
                          checkin_signs(day, None, {('upper', day): True}))
        self.assertEqual([dict(kind='joint_above_usual', region='lower', muscles=recoverable_volume.JOINT_MUSCLES['lower'])],
                          checkin_signs(day, None, {('lower', day): True}))
        self.assertEqual([], checkin_signs(day, None, {('upper', day): False}))

    def test_soreness_at_2_gives_none_at_3_signs_with_mapping(self):
        day = date(2026, 12, 1)
        self.assertEqual([], checkin_signs(day, dict(sore_quad_dom=2), {}))
        self.assertEqual([dict(kind='soreness', field='sore_quad_dom', rating=3, muscles=('Quads',))],
                          checkin_signs(day, dict(sore_quad_dom=3), {}))

    def test_each_soreness_field_maps_to_its_muscles(self):
        day = date(2026, 12, 1)
        for field, muscles in recoverable_volume.SORENESS_MUSCLES.items():
            self.assertEqual([dict(kind='soreness', field=field, rating=4, muscles=muscles)],
                              checkin_signs(day, {field: 4}, {}))

    def test_sore_arms_none_gives_nothing(self):
        self.assertEqual([], checkin_signs(date(2026, 12, 1), dict(sore_arms=None), {}))


# ── e1RM credit: a drop lands on every muscle the lift credits, not on others ──────────────

class CreditAttributionTests(TZTestCase):
    def test_e1rm_sign_credits_only_the_mapped_muscles(self):
        cutoff = datetime(2026, 12, 20, tzinfo=timezone.utc)
        days = [date(2026, 12, 1), date(2026, 12, 3), date(2026, 12, 5), date(2026, 12, 7)]
        sessions = [raw_session(f's{i}', d, f'{d}T12:00:00Z', [raw_set('bn', 8.0, title='Bench')]) for i, d in enumerate(days)]
        credit_for = credit_map({'Bench': {'Chest': 1.0, 'Shoulders': 0.5}})
        tm_rows = [tm_row('bn', w, f'{d}T12:00:00Z') for d, w in zip(days, [300.0, 300.0, 300.0, 291.0])]
        result = volume_status(sessions, credit_for, cutoff, 4, {}, {}, tm_rows)
        self.assertEqual(['e1rm_drop'], [s['kind'] for s in result['muscles']['Chest']['sessions'][-1]['signs']])
        self.assertEqual(['e1rm_drop'], [s['kind'] for s in result['muscles']['Shoulders']['sessions'][-1]['signs']])
        self.assertEqual([], result['muscles']['Quads']['sessions'])


# ── Status rules ─────────────────────────────────────────────────────────────────────────

class StatusTests(TZTestCase):
    @staticmethod
    def credit_for():
        return credit_map({'Squat': {'Quads': 1.0}})

    def test_fewer_than_two_sessions_is_not_enough_data(self):
        cutoff = datetime(2026, 12, 10, tzinfo=timezone.utc)
        s = raw_session('a', date(2026, 12, 1), '2026-12-01T12:00:00Z', [raw_set('sq', 6.0, title='Squat')])
        result = volume_status([s], self.credit_for(), cutoff, 1, {}, {}, [])
        self.assertEqual('not_enough_data', result['muscles']['Quads']['status'])
        self.assertEqual('fewer_than_2_sessions', result['muscles']['Quads']['reason'])

    def test_no_microcycle_gives_not_enough_data_for_every_muscle(self):
        cutoff = datetime(2026, 12, 10, tzinfo=timezone.utc)
        result = volume_status([], self.credit_for(), cutoff, None, {}, {}, [])
        for muscle in muscle_groups.MUSCLE_GROUPS:
            self.assertEqual('not_enough_data', result['muscles'][muscle]['status'])
            self.assertEqual('no_microcycle', result['muscles'][muscle]['reason'])

    def _two_sessions(self, checkins):
        a_day, b_day = date(2026, 12, 1), date(2026, 12, 3)
        sa = raw_session('a', a_day, '2026-12-01T12:00:00Z', [raw_set('sq', 6.0, title='Squat')])
        sb = raw_session('b', b_day, '2026-12-03T12:00:00Z', [raw_set('sq', 6.0, title='Squat')])
        cutoff = datetime(2026, 12, 4, tzinfo=timezone.utc)
        return volume_status([sa, sb], self.credit_for(), cutoff, 2, checkins, {}, [])

    def test_one_sign_in_each_of_a_and_b_is_near_limit(self):
        result = self._two_sessions({date(2026, 12, 1): dict(tiredness=3), date(2026, 12, 3): dict(sore_quad_dom=3)})
        self.assertEqual('near_limit', result['muscles']['Quads']['status'])

    def test_two_kinds_in_b_only_is_near_limit(self):
        result = self._two_sessions({date(2026, 12, 3): dict(tiredness=3, sore_quad_dom=3)})
        self.assertEqual('near_limit', result['muscles']['Quads']['status'])

    def test_two_kinds_in_b_plus_one_in_a_is_past_limit(self):
        result = self._two_sessions({date(2026, 12, 1): dict(tiredness=3),
                                      date(2026, 12, 3): dict(tiredness=3, sore_quad_dom=3)})
        self.assertEqual('past_limit', result['muscles']['Quads']['status'])

    def test_two_kinds_in_a_none_in_b_is_recovering_fine(self):
        result = self._two_sessions({date(2026, 12, 1): dict(tiredness=3, sore_quad_dom=3)})
        self.assertEqual('recovering_fine', result['muscles']['Quads']['status'])

    def test_tired_in_a_soreness_in_b_is_near_not_past(self):
        result = self._two_sessions({date(2026, 12, 1): dict(tiredness=3), date(2026, 12, 3): dict(sore_quad_dom=3)})
        self.assertEqual('near_limit', result['muscles']['Quads']['status'])
        self.assertNotEqual('past_limit', result['muscles']['Quads']['status'])

    def test_missing_checkins_give_no_sign_and_recovering_fine(self):
        result = self._two_sessions({})
        self.assertEqual('recovering_fine', result['muscles']['Quads']['status'])


# ── Breaks ───────────────────────────────────────────────────────────────────────────────

class BreakTests(TZTestCase):
    @staticmethod
    def credit_for():
        return credit_map({'Squat': {'Quads': 1.0}})

    def _two_sessions(self, a_day, b_day, cutoff_day):
        sa = raw_session('a', a_day, f'{a_day}T12:00:00Z', [raw_set('sq', 6.0, title='Squat')])
        sb = raw_session('b', b_day, f'{b_day}T12:00:00Z', [raw_set('sq', 6.0, title='Squat')])
        checkins = {a_day: dict(tiredness=3, sore_quad_dom=3), b_day: dict(tiredness=3, sore_quad_dom=3)}
        cutoff = datetime(cutoff_day.year, cutoff_day.month, cutoff_day.day, 12, tzinfo=timezone.utc)
        return volume_status([sa, sb], self.credit_for(), cutoff, 2, checkins, {}, [])

    def test_four_rest_days_between_a_and_b_splits_the_chain(self):
        result = self._two_sessions(date(2026, 12, 1), date(2026, 12, 6), date(2026, 12, 7))
        self.assertEqual('near_limit', result['muscles']['Quads']['status'])

    def test_three_rest_days_between_a_and_b_do_not_split(self):
        result = self._two_sessions(date(2026, 12, 1), date(2026, 12, 5), date(2026, 12, 6))
        self.assertEqual('past_limit', result['muscles']['Quads']['status'])

    def test_four_or_more_rest_days_before_the_cutoff_is_recovering_fine_with_break_reason(self):
        result = self._two_sessions(date(2026, 12, 1), date(2026, 12, 3), date(2026, 12, 8))
        self.assertEqual('recovering_fine', result['muscles']['Quads']['status'])
        self.assertEqual('break', result['muscles']['Quads']['reason'])


# ── Cutoff ───────────────────────────────────────────────────────────────────────────────

class CutoffTests(TZTestCase):
    def test_a_session_after_cutoff_is_never_counted(self):
        cutoff = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)
        credit_for = credit_map({'Squat': {'Quads': 1.0}})
        before = raw_session('before', date(2026, 12, 1), '2026-12-01T12:00:00Z', [raw_set('sq', 6.0, title='Squat')])
        after = raw_session('after', date(2026, 12, 6), '2026-12-06T12:00:00Z', [raw_set('sq', 6.0, title='Squat')])
        result = volume_status([before, after], credit_for, cutoff, 5, {}, {}, [])
        self.assertEqual(['before'], [s['id'] for s in result['volume']['window']['sessions']])


# ── Loader ───────────────────────────────────────────────────────────────────────────────

class LoaderTests(TZTestCase):
    def setUp(self):
        super().setUp()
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

    def exact(self, identity, day, rpe, exercise_template_id='sq', title='Squat'):
        at = f'{day}T17:00:00Z'
        raw = dict(exercise_template_id=exercise_template_id, sets=[dict(review=dict(basis='e1rm', rpe_source='entered'))])
        with logger.get_db() as conn:
            conn.execute('INSERT INTO logged_sets (hevy_workout_id,workout_start,exercise_template_id,exercise_title,'
                         'set_number,set_type,weight_kg,reps,rpe,is_ts,target_rpe) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                         (identity, at, exercise_template_id, title, 1, 'normal', 100, 5, rpe, 1, 6))
            conn.execute('INSERT INTO session_reviews VALUES (?,?,?,?,?)',
                         (identity, at, json.dumps(dict(source='plan')), json.dumps([raw]),
                          json.dumps(dict(title='Local session'))))

    def seed_tm(self, exercise_template_id, e1rm_lb, set_at):
        with logger.get_db() as conn:
            conn.execute('INSERT INTO training_max_history (exercise_template_id, e1rm_lb, weight_lb, reps, rpe, set_at) '
                         'VALUES (?,?,?,?,?,?)', (exercise_template_id, e1rm_lb, 250.0, 5, 8.0, set_at))

    def activate_plan(self, days):
        sessions = [dict(id=f'd{i}', name=f'Day {i}') for i in range(days)]
        data = mesocycles.PlanInput.model_validate(dict(name='Test', weeks=[dict(name='Week 1', sessions=sessions)]))
        mesocycles.activate(mesocycles.save_plan(data)['id'])

    def test_loader_returns_version_muscles_and_an_e1rm_drop_from_seeded_ts_history(self):
        days = [date(2026, 12, 1), date(2026, 12, 3), date(2026, 12, 5), date(2026, 12, 7)]
        for i, day in enumerate(days):
            self.exact(f'w{i}', day, rpe=8)
        self.db.add(ExerciseMapping(exercise_title='Squat', pct_m_quads=1.0))
        self.db.commit()
        self.activate_plan(4)
        for day, e1rm in zip(days, [300.0, 300.0, 300.0, 291.0]):
            self.seed_tm('sq', e1rm, f'{day}T17:00:00Z')

        result = recoverable_volume.recoverable_volume_status(self.db, cutoff=datetime(2026, 12, 10, tzinfo=timezone.utc))
        self.assertEqual(recoverable_volume.STATUS_VERSION, result['model_version'])
        self.assertEqual(set(muscle_groups.MUSCLE_GROUPS), set(result['muscles']))
        last_signs = result['muscles']['Quads']['sessions'][-1]['signs']
        self.assertEqual(['e1rm_drop'], [s['kind'] for s in last_signs])

    def test_existing_recoverable_volume_output_is_unchanged(self):
        self.exact('w0', date(2026, 12, 1), rpe=8)
        self.db.add(ExerciseMapping(exercise_title='Squat', pct_m_quads=1.0))
        self.db.commit()
        self.activate_plan(1)
        cutoff = datetime(2026, 12, 10, tzinfo=timezone.utc)
        plain = recoverable_volume.recoverable_volume(self.db, cutoff=cutoff)
        status = recoverable_volume.recoverable_volume_status(self.db, cutoff=cutoff)
        self.assertEqual(plain, status['volume'])

    def test_joint_above_usual_matches_joint_baseline_status(self):
        base_day = date(2026, 10, 1)
        for i in range(7):
            self.db.add(DailyReadiness(date=base_day + timedelta(days=i), joint_upper=1))
        elevated_day = base_day + timedelta(days=10)
        self.db.add(DailyReadiness(date=elevated_day, joint_upper=3))
        self.db.add(ExerciseMapping(exercise_title='Bench', pct_m_chest=1.0))
        self.db.commit()
        self.exact('w0', elevated_day, rpe=8, exercise_template_id='bn', title='Bench')
        self.activate_plan(1)
        cutoff = datetime.combine(elevated_day + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc)

        expected = joint_baseline.status(joint_baseline.load_checkins(self.db, database), [], elevated_day)
        self.assertTrue(expected['regions']['upper']['today']['above'])

        result = recoverable_volume.recoverable_volume_status(self.db, cutoff=cutoff)
        signs = result['muscles']['Chest']['sessions'][-1]['signs']
        self.assertIn('joint_above_usual', [s['kind'] for s in signs])

    def test_replay_at_one_cutoff_matches_status_at_that_cutoff_with_the_same_window_size(self):
        self.exact('w0', date(2026, 12, 1), rpe=8)
        self.db.add(ExerciseMapping(exercise_title='Squat', pct_m_quads=1.0))
        self.db.commit()
        self.activate_plan(4)
        cutoff = datetime(2026, 12, 10, tzinfo=timezone.utc)
        status = recoverable_volume.recoverable_volume_status(self.db, cutoff=cutoff)
        status['volume']['window'].pop('source', None)
        replay = recoverable_volume.recoverable_volume_replay(self.db, [cutoff], size=4)
        self.assertEqual(replay, [status])


if __name__ == '__main__':
    unittest.main()
