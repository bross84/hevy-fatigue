"""AI Coach recoverable-volume mentions, cut proposals and proven extra sets (#341).

Pure tests on compact_rows/cut_candidates/proven_extras/day_start with plain dicts, plus
DB-backed tests for accepted_extras (temporary SQLite only) and finished/current (temporary
SQLite plus an isolated host database). No real database or AI provider is touched."""
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
import json
import os
import tempfile
import unittest
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import coaching
import coaching_volume as cv
import database
import muscle_groups
import recoverable_volume
import starting_limits
import weekly_coaching
from database import Base, ExerciseMapping
from rackbook import database as logger

import test_recoverable_volume_card as card_fixtures


# ── Pure: compact_rows ─────────────────────────────────────────────────────────────────────

def card_row(muscle='Quads', hard_sets=9.0, method='rpe_7_plus', status='past_limit', signs=None, range_=None):
    return dict(muscle=muscle, hard_sets=hard_sets, method=method, status=status, signs=signs or [], range=range_)


class CompactRowsTests(unittest.TestCase):
    def test_signs_become_text_deduped_and_capped_at_four_per_day(self):
        tired = dict(kind='tired', muscles='all_trained')
        sore = dict(kind='soreness', field='sore_quad_dom', rating=3, muscles=('Quads',))
        joint = dict(kind='joint_above_usual', region='lower', muscles=('Quads',))
        drop_a = dict(kind='e1rm_drop', exercise_id='sq', title='Squat', drop_pct=5.0)
        drop_b = dict(kind='e1rm_drop', exercise_id='bn', title='Bench', drop_pct=6.0)
        row = card_row(signs=[dict(date='2026-12-17', signs=[tired, tired, sore, joint, drop_a, drop_b])],
                       range_=dict(low=9.0, high=12.0))
        out = cv.compact_rows([row])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]['muscle'], 'Quads')
        self.assertEqual(out[0]['range'], dict(low=9.0, high=12.0))
        self.assertEqual(out[0]['signs'][0]['date'], '2026-12-17')
        texts = out[0]['signs'][0]['signs']
        self.assertEqual(len(texts), 4)  # capped; drop_b (5th distinct) is left out
        self.assertEqual(texts, ['tiredness or poor recovery 3+', 'soreness 3+',
                                  'lower joints above your usual', 'estimated-max drop on Squat (5.0%)'])

    def test_a_day_with_no_signs_stays_empty(self):
        row = card_row(signs=[dict(date='2026-12-17', signs=[])])
        out = cv.compact_rows([row])
        self.assertEqual(out[0]['signs'], [dict(date='2026-12-17', signs=[])])

    def test_a_starting_limit_is_passed_on_only_when_the_row_has_one(self):
        limit = dict(low=14.0, high=16.0, source='entered')
        with_limit, without = cv.compact_rows([dict(card_row(), starting_limit=limit), card_row()])
        self.assertEqual(with_limit['starting_limit'], limit)
        self.assertNotIn('starting_limit', without)


# ── Pure: cut_candidates ────────────────────────────────────────────────────────────────────

def plan_with(*days):
    """A plan document: days is a list of (session_id, [exercise dict, ...])."""
    return dict(weeks=[dict(name='Week', sessions=[dict(id=sid, name=sid, exercises=exs) for sid, exs in days])])


def exercise(template_id, title, n_sets=2, ts=False, warmups=0):
    sets = [dict(reps=8, rpe=7, ts=False, type='normal') for _ in range(n_sets)]
    if ts:
        sets[-1] = dict(sets[-1], ts=True)
    sets = [dict(reps=5, rpe=6, ts=False, type='warmup') for _ in range(warmups)] + sets
    return dict(exercise_template_id=template_id, title=title, sets=sets)


def credit_map(mapping):
    return lambda title: mapping.get(title, {})


class CutCandidatesTests(unittest.TestCase):
    def test_full_credit_multi_set_lift_on_a_past_limit_muscle_is_a_candidate(self):
        plan = plan_with(('d1', [exercise('sq', 'Squat', n_sets=3, ts=True)]))
        rows = [card_row(muscle='Quads', status='past_limit')]
        out = cv.cut_candidates(rows, plan, credit_map({'Squat': {'Quads': 1.0}}))
        self.assertEqual(out, [dict(muscle='Quads', lifts=[
            dict(day=1, exercise_template_id='sq', title='Squat', planned_sets=3, has_top_set=True)])])

    def test_tied_main_muscles_both_get_the_lift(self):
        plan = plan_with(('d1', [exercise('sq', 'Squat', n_sets=2)]))
        rows = [card_row(muscle='Quads', status='past_limit'), card_row(muscle='Glutes', status='past_limit')]
        out = cv.cut_candidates(rows, plan, credit_map({'Squat': {'Quads': 1.0, 'Glutes': 1.0}}))
        self.assertEqual({r['muscle'] for r in out}, {'Quads', 'Glutes'})

    def test_half_credit_lift_is_not_a_candidate(self):
        plan = plan_with(('d1', [exercise('rdl', 'RDL', n_sets=3)]))
        rows = [card_row(muscle='Hamstrings', status='past_limit')]
        out = cv.cut_candidates(rows, plan, credit_map({'RDL': {'Hamstrings': 0.5}}))
        self.assertEqual(out, [])

    def test_a_one_set_lift_is_not_a_candidate(self):
        plan = plan_with(('d1', [exercise('sq', 'Squat', n_sets=1)]))
        rows = [card_row(muscle='Quads', status='past_limit')]
        out = cv.cut_candidates(rows, plan, credit_map({'Squat': {'Quads': 1.0}}))
        self.assertEqual(out, [])

    def test_near_or_fine_muscle_has_no_candidates(self):
        plan = plan_with(('d1', [exercise('sq', 'Squat', n_sets=3)]))
        credit = credit_map({'Squat': {'Quads': 1.0}})
        for status in ('near_limit', 'recovering_fine', 'not_enough_data'):
            with self.subTest(status):
                out = cv.cut_candidates([card_row(muscle='Quads', status=status)], plan, credit)
                self.assertEqual(out, [])

    def test_warmup_sets_are_not_counted_towards_the_multi_set_rule(self):
        plan = plan_with(('d1', [exercise('sq', 'Squat', n_sets=1, warmups=2)]))
        rows = [card_row(muscle='Quads', status='past_limit')]
        out = cv.cut_candidates(rows, plan, credit_map({'Squat': {'Quads': 1.0}}))
        self.assertEqual(out, [])  # only 1 non-warmup set, despite 3 sets total


# ── Pure: proven_extras ─────────────────────────────────────────────────────────────────────

def completion(session_id, workout_id, workout_start):
    return dict(session_id=session_id, hevy_workout_id=workout_id, workout_start=workout_start,
                outcome='completed', note=None)


def status_with(**muscle_statuses):
    return dict(muscles={m: dict(status=s) for m, s in muscle_statuses.items()})


class ProvenExtrasTests(unittest.TestCase):
    def setUp(self):
        self.plan = plan_with(('day1', [exercise('sq', 'Squat', n_sets=3)]),
                               ('day2', [exercise('bn', 'Bench', n_sets=3)]))
        self.trained = [completion('day1', 'w1', '2026-12-01T12:00:00Z'),
                        completion('day2', 'w2', '2026-12-03T12:00:00Z')]

    def test_accepted_once_and_fine_through_the_end_is_proven(self):
        accepted = [dict(workout_id='w1', exercise_template_id='sq', done_sets=4)]
        results = [status_with(Quads='recovering_fine'), status_with(Quads='recovering_fine')]
        out = cv.proven_extras(accepted, self.trained, self.plan, credit_map({'Squat': {'Quads': 1.0}}), results)
        self.assertEqual(out, [dict(day=1, exercise_template_id='sq', title='Squat', planned_sets=3,
                                     proposed_sets=4, done_on='2026-12-01T12:00:00Z', muscles=['Quads'])])

    def test_half_credit_muscle_turning_near_in_a_later_session_blocks_it(self):
        accepted = [dict(workout_id='w1', exercise_template_id='sq', done_sets=4)]
        credit = credit_map({'Squat': {'Quads': 1.0, 'Glutes': 0.5}})
        results = [status_with(Quads='recovering_fine', Glutes='recovering_fine'),
                   status_with(Quads='recovering_fine', Glutes='near_limit')]
        out = cv.proven_extras(accepted, self.trained, self.plan, credit, results)
        self.assertEqual(out, [])

    def test_not_enough_data_does_not_prove_the_set(self):
        accepted = [dict(workout_id='w1', exercise_template_id='sq', done_sets=4)]
        credit = credit_map({'Squat': {'Quads': 1.0}})
        results = [status_with(Quads='not_enough_data'), status_with(Quads='recovering_fine')]
        out = cv.proven_extras(accepted, self.trained, self.plan, credit, results)
        self.assertEqual(out, [])

    def test_lift_not_in_that_days_plan_or_in_it_twice_is_skipped(self):
        credit = credit_map({'Squat': {'Quads': 1.0}})
        results = [status_with(Quads='recovering_fine'), status_with(Quads='recovering_fine')]
        not_planned = [dict(workout_id='w2', exercise_template_id='sq', done_sets=4)]  # day2's plan has no 'sq'
        self.assertEqual(cv.proven_extras(not_planned, self.trained, self.plan, credit, results), [])
        twice = plan_with(('day1', [exercise('sq', 'Squat', n_sets=3), exercise('sq', 'Squat', n_sets=3)]),
                           ('day2', [exercise('bn', 'Bench', n_sets=3)]))
        accepted = [dict(workout_id='w1', exercise_template_id='sq', done_sets=4)]
        self.assertEqual(cv.proven_extras(accepted, self.trained, twice, credit, results), [])

    def test_plan_already_matching_done_sets_is_skipped(self):
        accepted = [dict(workout_id='w1', exercise_template_id='sq', done_sets=3)]  # equals planned_sets
        credit = credit_map({'Squat': {'Quads': 1.0}})
        results = [status_with(Quads='recovering_fine'), status_with(Quads='recovering_fine')]
        self.assertEqual(cv.proven_extras(accepted, self.trained, self.plan, credit, results), [])

    def test_plan_already_past_done_sets_is_skipped(self):
        plan = plan_with(('day1', [exercise('sq', 'Squat', n_sets=5)]),  # already more than done_sets
                          ('day2', [exercise('bn', 'Bench', n_sets=3)]))
        accepted = [dict(workout_id='w1', exercise_template_id='sq', done_sets=4)]
        credit = credit_map({'Squat': {'Quads': 1.0}})
        results = [status_with(Quads='recovering_fine'), status_with(Quads='recovering_fine')]
        self.assertEqual(cv.proven_extras(accepted, self.trained, plan, credit, results), [])

    def test_lift_with_no_credit_is_skipped(self):
        accepted = [dict(workout_id='w1', exercise_template_id='sq', done_sets=4)]
        results = [status_with(Quads='recovering_fine'), status_with(Quads='recovering_fine')]
        self.assertEqual(cv.proven_extras(accepted, self.trained, self.plan, credit_map({}), results), [])

    def test_a_later_session_flagging_a_muscle_the_lift_does_not_credit_does_not_block_it(self):
        accepted = [dict(workout_id='w1', exercise_template_id='sq', done_sets=4)]
        credit = credit_map({'Squat': {'Quads': 1.0}})  # does not credit Glutes
        results = [status_with(Quads='recovering_fine', Glutes='recovering_fine'),
                   status_with(Quads='recovering_fine', Glutes='past_limit')]
        out = cv.proven_extras(accepted, self.trained, self.plan, credit, results)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]['muscles'], ['Quads'])


# ── Pure: day_start ──────────────────────────────────────────────────────────────────────────

class DayStartTests(unittest.TestCase):
    def test_named_zone(self):
        with patch.dict(os.environ, TZ='America/New_York'):
            result = cv.day_start(date(2026, 1, 15))
        expected = datetime.combine(date(2026, 1, 15), time(), tzinfo=ZoneInfo('America/New_York')).astimezone(timezone.utc)
        self.assertEqual(result, expected)

    def test_no_tz_uses_the_servers_own_zone(self):
        env = dict(os.environ)
        env.pop('TZ', None)
        with patch.dict(os.environ, env, clear=True):
            result = cv.day_start(date(2026, 1, 15))
        expected = datetime.combine(date(2026, 1, 15), time()).astimezone(timezone.utc)
        self.assertEqual(result, expected)

    def test_daylight_saving_change_day(self):
        with patch.dict(os.environ, TZ='America/New_York'):
            # Confirm the fixture date is actually a US spring-forward day before trusting the assertion.
            before = datetime(2026, 3, 7, tzinfo=ZoneInfo('America/New_York')).utcoffset()
            after = datetime(2026, 3, 9, tzinfo=ZoneInfo('America/New_York')).utcoffset()
            self.assertNotEqual(before, after)
            result = cv.day_start(date(2026, 3, 8))
        expected = datetime.combine(date(2026, 3, 8), time(), tzinfo=ZoneInfo('America/New_York')).astimezone(timezone.utc)
        self.assertEqual(result, expected)


# ── BRIEF / daily instructions content ────────────────────────────────────────────────────

class BriefContentTests(unittest.TestCase):
    def test_brief_limits_cuts_and_extras_to_the_supplied_lists(self):
        brief = ' '.join(coaching.BRIEF.split())
        for phrase in ('cut_candidates', 'proven_extra_sets', 'recoverable_volume',
                       'never from a\nlift-type label'.replace('\n', ' '),
                       'Never use this section to add a set that is in neither list'):
            self.assertIn(phrase, brief)

    def test_daily_instructions_never_change_the_plan(self):
        instructions = ' '.join(coaching.DAILY_RECOMMENDATION_INSTRUCTIONS.split())
        self.assertIn('Do not propose changing the plan', instructions)
        self.assertIn('recoverable_volume', instructions)


# ── DB-backed: accepted_extras ───────────────────────────────────────────────────────────────

class DBTestCase(TestCase):
    def setUp(self):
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
        self.addCleanup(self.db.close)  # before the engine is disposed


def seed_advisory(workout_id, exercise_template_id, *, action='optional_set', decision_action='accept',
                   done_sets=4, intended_sets=4, title='Squat', session_id=None, local_date='2026-12-01'):
    session_id = session_id or str(uuid4())
    rec_id = str(uuid4())
    snapshot = dict(action=action, title=title)
    decision = None
    intended = None
    if decision_action:
        decision = dict(id=str(uuid4()), action=decision_action,
                        dose=dict(working_sets=intended_sets) if decision_action in ('accept', 'modify') else None)
        intended = decision['dose']
    outcome = dict(recommendation_id=rec_id, title=title, decision=decision, intended=intended,
                   actual=dict(working_sets=done_sets))
    with logger.get_db() as conn:
        conn.execute('INSERT INTO session_advisories (id,session_id,exercise_id,exercise_template_id,workout_start,'
                     'local_date,created_at,request,snapshot) VALUES (?,?,?,?,?,?,?,?,?)',
                     (rec_id, session_id, exercise_template_id, exercise_template_id, local_date + 'T12:00:00Z',
                      local_date, local_date + 'T12:00:00Z', '{}', json.dumps(snapshot)))
        conn.execute('INSERT INTO advisory_outcomes (recommendation_id,hevy_workout_id,local_date,outcome) '
                     'VALUES (?,?,?,?)', (rec_id, workout_id, local_date, json.dumps(outcome)))
    return rec_id


class AcceptedExtrasTests(DBTestCase):
    def test_accepted_and_done_is_kept(self):
        seed_advisory('w1', 'sq')
        self.assertEqual(cv.accepted_extras(['w1']), [dict(workout_id='w1', exercise_template_id='sq', done_sets=4)])

    def test_exclusions(self):
        seed_advisory('w_dismiss', 'sq', decision_action='dismiss')
        seed_advisory('w_not_now', 'sq', decision_action='not_now')
        seed_advisory('w_modify', 'sq', decision_action='modify', intended_sets=5, done_sets=5)
        seed_advisory('w_no_decision', 'sq', decision_action=None)
        seed_advisory('w_accepted_not_done', 'sq', decision_action='accept', intended_sets=4, done_sets=3)
        seed_advisory('w_hold', 'sq', action='hold', decision_action='accept', done_sets=4, intended_sets=4)
        excluded = ['w_dismiss', 'w_not_now', 'w_modify', 'w_no_decision', 'w_accepted_not_done', 'w_hold']
        self.assertEqual(cv.accepted_extras(excluded), [])

    def test_another_workout_not_requested_is_excluded(self):
        seed_advisory('w1', 'sq')
        seed_advisory('w_other', 'bn', title='Bench')
        self.assertEqual([o['workout_id'] for o in cv.accepted_extras(['w1'])], ['w1'])

    def test_no_workout_ids_gives_no_query(self):
        self.assertEqual(cv.accepted_extras([]), [])


# ── DB-backed: current / finished ────────────────────────────────────────────────────────────

class CurrentTests(DBTestCase):
    def test_current_wraps_the_dashboard_card_with_compact_signs(self):
        card = card_fixtures.status_result(counts={'Quads': (9.0, 'rpe_7_plus')})
        mrv = card_fixtures.mrv_result()
        with patch.object(recoverable_volume, 'recoverable_volume_status', return_value=card), \
             patch.object(recoverable_volume, 'recoverable_volume_mrv', return_value=mrv):
            result = cv.current(self.db, basis='before_checkin')
        self.assertEqual(result['basis'], 'before_checkin')
        self.assertEqual(result['version'], cv.VERSION)
        self.assertTrue(result['provisional'])
        self.assertEqual({r['muscle'] for r in result['muscles']}, {'Quads'})

    def test_current_passes_starting_limits_on_without_the_saved_block(self):
        starting_limits.save(self.db, dict(source='entered', days_per_week=4, limits={'Quads': dict(low=14, high=16)}))
        card = dict(cutoff='2026-12-21T00:00:00+00:00', status='ok', session_count=4, break_days=None,
                    rows=[card_row(status='recovering_fine'), card_row(range_=dict(low=9.0, high=12.0))])
        with patch.object(recoverable_volume, 'recoverable_volume_card', return_value=card), \
             patch.object(recoverable_volume, 'window_size', return_value=(4, 'active')):
            result = cv.current(self.db)
        self.assertNotIn('starting', result)
        self.assertEqual(result['muscles'][0]['starting_limit'], dict(low=14.0, high=16.0, source='entered'))
        self.assertNotIn('starting_limit', result['muscles'][1])

    def test_current_failure_gives_unavailable(self):
        with patch.object(recoverable_volume, 'recoverable_volume_card', side_effect=RuntimeError('boom')):
            result = cv.current(self.db)
        self.assertEqual(result, dict(version=cv.VERSION, provisional=True, basis='now', status='unavailable', muscles=[]))

    def test_ten_past_muscles_with_full_signs_and_ranges_stay_small(self):
        rows = []
        for i, muscle in enumerate(muscle_groups.MUSCLE_GROUPS):
            signs_per_day = [dict(kind='tired', muscles='all_trained'),
                              dict(kind='soreness', field='sore_quad_dom', rating=3, muscles=(muscle,)),
                              dict(kind='joint_above_usual', region='lower', muscles=(muscle,)),
                              dict(kind='e1rm_drop', exercise_id=f'ex{i}', title=f'Exercise {i}', drop_pct=5.0)]
            rows.append(dict(muscle=muscle, hard_sets=12.0, method='rpe_7_plus', status='past_limit',
                              signs=[dict(date='2026-12-17', signs=signs_per_day),
                                     dict(date='2026-12-19', signs=signs_per_day)],
                              range=dict(low=9.0, high=14.0)))
        card = dict(cutoff='2026-12-21T00:00:00+00:00', status='ok', session_count=4, break_days=None, rows=rows)
        with patch.object(recoverable_volume, 'recoverable_volume_card', return_value=card):
            result = cv.current(self.db)
        self.assertEqual(len(result['muscles']), 10)
        self.assertLess(len(coaching.encode(result)), 8000)


def completion_row(session_id, workout_id, workout_start, outcome='completed', note=None):
    return dict(session_id=session_id, hevy_workout_id=workout_id, workout_start=workout_start, outcome=outcome, note=note)


class FinishedTests(DBTestCase):
    def context(self, completions, plan):
        return dict(completions=completions, plan=plan)

    def test_no_trained_sessions_when_all_days_are_skipped_or_manually_marked(self):
        ctx = self.context([completion_row('d0', None, '2026-12-01T00:00:00Z', outcome='skipped'),
                            completion_row('d1', None, '2026-12-02T00:00:00Z')],
                           plan_with(('d0', []), ('d1', [])))
        result = cv.finished(self.db, ctx)
        self.assertEqual(result, dict(version=cv.VERSION, provisional=True, basis='finished_microcycle',
                                       status='no_trained_sessions', muscles=[], cut_candidates=[], proven_extra_sets=[]))

    def test_an_exception_gives_unavailable(self):
        ctx = self.context([completion_row('d0', 'w0', 'not-a-timestamp')], plan_with(('d0', [])))
        result = cv.finished(self.db, ctx)
        self.assertEqual(result['status'], 'unavailable')
        self.assertEqual(result['muscles'], [])

    def test_uses_the_finished_plans_own_day_count_not_the_active_plans(self):
        plan = plan_with(('d0', []), ('d1', []))
        ctx = self.context([completion_row('d0', 'w0', '2026-12-01T12:00:00Z'),
                            completion_row('d1', 'w1', '2026-12-03T12:00:00Z')], plan)
        end = card_fixtures.status_result()
        now_result = dict(end, rest_days_before_cutoff=1)
        with patch.object(recoverable_volume, 'recoverable_volume_replay', return_value=[end, end, now_result]) as replay, \
             patch.object(recoverable_volume, 'recoverable_volume_mrv', return_value=card_fixtures.mrv_result()) as mrv, \
             patch.object(recoverable_volume, 'credit_lookup', return_value=credit_map({})):
            cv.finished(self.db, ctx)
        self.assertEqual(replay.call_args.kwargs['size'], 2)
        self.assertEqual(mrv.call_args.kwargs['size'], 2)

    def test_muscles_come_from_just_after_the_last_trained_session_not_now(self):
        plan = plan_with(('d0', []))
        ctx = self.context([completion_row('d0', 'w0', '2026-12-01T12:00:00Z')], plan)
        end = card_fixtures.status_result({'Quads': card_fixtures.state('recovering_fine')},
                                          {'Quads': (9.0, 'rpe_7_plus')})
        now_result = dict(card_fixtures.status_result({'Quads': card_fixtures.state('past_limit')},
                                                       {'Quads': (9.0, 'rpe_7_plus')}), rest_days_before_cutoff=1)
        with patch.object(recoverable_volume, 'recoverable_volume_replay', return_value=[end, now_result]), \
             patch.object(recoverable_volume, 'recoverable_volume_mrv', return_value=card_fixtures.mrv_result()), \
             patch.object(recoverable_volume, 'credit_lookup', return_value=credit_map({})):
            result = cv.finished(self.db, ctx)
        quads = next(r for r in result['muscles'] if r['muscle'] == 'Quads')
        self.assertEqual(quads['status'], 'recovering_fine')

    def test_break_since_finish_blocks_cuts_at_four_rest_days_not_three(self):
        plan = plan_with(('d0', [exercise('sq', 'Squat', n_sets=2)]))
        ctx = self.context([completion_row('d0', 'w0', '2026-12-01T12:00:00Z')], plan)
        end = card_fixtures.status_result({'Quads': card_fixtures.state('past_limit')}, {'Quads': (9.0, 'rpe_7_plus')})
        for rest, expect_break, expect_cuts in ((4, 4, False), (3, None, True)):
            with self.subTest(rest=rest):
                now_result = dict(end, rest_days_before_cutoff=rest)
                with patch.object(recoverable_volume, 'recoverable_volume_replay', return_value=[end, now_result]), \
                     patch.object(recoverable_volume, 'recoverable_volume_mrv', return_value=card_fixtures.mrv_result()), \
                     patch.object(recoverable_volume, 'credit_lookup', return_value=credit_map({'Squat': {'Quads': 1.0}})):
                    result = cv.finished(self.db, ctx)
                self.assertEqual(result['break_since_finish_days'], expect_break)
                self.assertEqual(bool(result['cut_candidates']), expect_cuts)


# ── Limit-finding sets (#358) ───────────────────────────────────────────────────────────────

CREDITS = {'Squat': {'Quads': 1.0, 'Glutes': 0.5}, 'Leg Press': {'Quads': 1.0}, 'Leg Extension': {'Quads': 1.0},
           'Bench': {'Chest': 1.0, 'Triceps': 0.5}, 'Close Grip': {'Triceps': 1.0, 'Chest': 0.5},
           'Pushdown': {'Triceps': 1.0}, 'Row': {'Back': 1.0}, 'Curl': {'Biceps': 1.0},
           'Incline': {'Shoulders': 1.0, 'Chest': 0.5}, 'Raise': {'Shoulders': 1.0}}
credits = credit_map(CREDITS)


def lift(template_id, title, *rpes, top=False, extra=()):
    """A planned lift with one normal set per RPE, optionally led by a top set."""
    sets = [dict(reps=5, rpe=8, ts=True, type='normal')] if top else []
    sets += [dict(reps=8, rpe=rpe, ts=False, type='normal') for rpe in rpes]
    return dict(exercise_template_id=template_id, title=title, sets=sets + list(extra))


def squat(*rpes, **options):
    return lift('sq', 'Squat', *(rpes or (8, 8)), **options)


def bench(*rpes, **options):
    return lift('bn', 'Bench', *(rpes or (8, 8)), **options)


def row_lift(*rpes, **options):
    return lift('rw', 'Row', *(rpes or (8, 8)), **options)


def curl(*rpes, **options):
    return lift('cu', 'Curl', *(rpes or (8, 8)), **options)


def search(muscle, started_on='2026-11-01', lifts=()):
    return dict(muscle=muscle, started_on=started_on,
                lifts=[dict(exercise_template_id=i, title=t) for i, t in lifts])


class Case:
    """A finished microcycle in which everything was trained, checked in and recovering fine."""
    def __init__(self, *days):
        self.plan = plan_with(*[(f'd{i}', list(day)) for i, day in enumerate(days, 1)])
        self.completions = [completion(f'd{i}', f'w{i}', f'2026-12-{i:02d}T12:00:00Z')
                            for i in range(1, len(days) + 1)]
        self.checked_in = {date(2026, 12, i) for i in range(1, len(days) + 1)}
        self.target, self.target_days, self.next_exists = None, None, False
        self.directions, self.held, self.break_days, self.open = {}, [], None, []
        self.earlier, self.entered = [], None
        self.mrv = card_fixtures.mrv_result()
        planned = cv.planned_volume(self.plan, credits)
        self.end = dict(
            muscles={m: dict(status='recovering_fine' if m in planned else 'not_enough_data')
                     for m in muscle_groups.MUSCLE_GROUPS},
            volume=dict(muscles={m: dict(hard_sets=planned.get(m, {}).get('hard', 0.0), method='rpe_7_plus',
                                         credited_sets=planned.get(m, {}).get('sets', 0))
                                 for m in muscle_groups.MUSCLE_GROUPS}))

    def status(self, **muscles):
        for muscle, value in muscles.items():
            self.end['muscles'][muscle] = dict(status=value)
        return self

    def known_range(self, muscle, low, *lift_ids):
        self.mrv['muscles'][muscle].update(range=dict(low=low, high=low + 2, points=2),
                                           range_lifts=[dict(exercise_id=i, title=i) for i in lift_ids])
        return self

    def run(self):
        return cv.add_candidates(
            results=[*self.earlier, self.end], mrv=self.mrv, plan=self.plan, completions=self.completions,
            checked_in=self.checked_in, target=self.target or self.plan, target_days=self.target_days,
            next_exists=self.next_exists, credit_for=credits, directions=self.directions, held_titles=self.held,
            break_days=self.break_days, open_searches=self.open,
            **(dict(entered_limits=self.entered) if self.entered is not None else {}))

    def added(self):
        return [a['muscle'] for a in self.run()[0]]

    def lifts(self):
        return [a['lift']['exercise_template_id'] for a in self.run()[0]]

    def why(self, muscle):
        return self.run()[1].get(muscle)

    def states(self):
        adds, not_adding = self.run()
        return {x['muscle']: x for x in cv.limit_search(
            open_searches=self.open, plan=self.plan, credit_for=credits, end_muscles=self.end['muscles'],
            adds=adds, not_adding=not_adding, held_titles=self.held)}


class AddCandidatesTests(unittest.TestCase):
    def test_a_muscle_meeting_everything_gets_one_add(self):
        planned = squat(8, extra=[dict(reps=8, reps_max=10, rpe=7.5, ts=False, type='normal')], top=True)
        adds, not_adding = Case([planned]).run()
        self.assertEqual(adds, [dict(muscle='Quads', hard_sets=3.0, also_works=['Glutes'], lift=dict(
            day=1, exercise_template_id='sq', title='Squat', direction='unknown', planned_sets=3, proposed_sets=4,
            copy_set=dict(reps=8, reps_max=10, rpe=7.5)))])
        self.assertEqual(not_adding, {'Glutes': 'no_suitable_lift'})

    def test_each_reason_for_not_adding(self):
        def after_break(c): c.break_days = 4
        def another_past(c): c.status(Chest='past_limit')
        def near(c): c.status(Quads='near_limit')
        def thin(c): c.status(Quads='not_enough_data')
        def no_rpes(c): c.end['volume']['muscles']['Quads']['method'] = 'all_sets_rpe_missing'
        def skipped(c): c.completions[0].update(outcome='skipped', hevy_workout_id=None)
        def marked(c): c.completions[0].update(hevy_workout_id=None)
        def pending(c): c.completions.clear()
        def no_checkin(c): c.checked_in.clear()
        def short(c): c.end['volume']['muscles']['Quads']['credited_sets'] = 1
        def known(c): c.known_range('Quads', 3.0, 'sq')
        def climbing(c): c.directions['sq'] = 'climbing'
        def held(c): c.held = ['Squat']
        def falling(c): c.directions['sq'] = 'falling'
        def higher(c):
            c.next_exists, c.target = True, plan_with(('n1', [squat(8, 8, 8)]))
        for reason, change in (('after_break', after_break), ('another_muscle_past_limit', another_past),
                               ('not_recovering_fine', near), ('not_enough_data', thin), ('rpes_missing', no_rpes),
                               ('day_not_trained', skipped), ('day_not_trained', marked), ('day_not_trained', pending),
                               ('checkin_missing', no_checkin), ('sets_not_done', short), ('at_known_limit', known),
                               ('next_plan_already_higher', higher), ('lift_climbing', climbing),
                               ('joints_up', held), ('no_suitable_lift', falling)):
            with self.subTest(change.__name__):
                case = Case([squat()])
                change(case)
                self.assertEqual(case.why('Quads'), reason)
                self.assertNotIn('Quads', case.added())

    def test_waiting_turn_when_two_others_went_first(self):
        case = Case([squat(), bench(), row_lift()])
        adds, not_adding = case.run()
        self.assertEqual(len(adds), 2)
        self.assertIn('waiting_turn', not_adding.values())

    def test_the_first_applicable_reason_wins(self):
        case = Case([squat()]).status(Quads='near_limit', Chest='past_limit')
        case.checked_in.clear()
        case.break_days = 5
        self.assertEqual(case.why('Quads'), 'after_break')
        case.break_days = None
        self.assertEqual(case.why('Quads'), 'another_muscle_past_limit')
        case.status(Chest='not_enough_data')
        self.assertEqual(case.why('Quads'), 'not_recovering_fine')
        case.status(Quads='recovering_fine')
        self.assertEqual(case.why('Quads'), 'checkin_missing')

    def test_done_sets_and_known_range_boundaries(self):
        case = Case([squat(8, 8, 8, 8, 8), lift('lp', 'Leg Press', 8, 8, 8, 8, 8)])
        case.end['volume']['muscles']['Quads']['credited_sets'] = 9  # 90% of 10
        self.assertEqual(case.added(), ['Quads'])
        case.end['volume']['muscles']['Quads']['credited_sets'] = 8
        self.assertEqual(case.why('Quads'), 'sets_not_done')
        case = Case([squat()]).known_range('Quads', 3.0, 'sq')  # 2 hard sets, one more reaches 3
        self.assertEqual(case.why('Quads'), 'at_known_limit')
        self.assertEqual(Case([squat()]).known_range('Quads', 3.5, 'sq').added(), ['Quads'])

    def test_an_entered_limit_stops_the_add_just_below_it(self):
        def entered(low): return {'Quads': dict(low=low, high=low + 2, source='entered')}
        case = Case([squat()])  # 2 hard sets, one more reaches 3
        case.entered = entered(3.0)
        self.assertEqual(case.why('Quads'), 'at_entered_limit')
        case.entered = entered(3.5)
        self.assertEqual(case.added(), ['Quads'])
        case.entered = {'Chest': dict(low=1.0, high=1.0, source='entered')}
        self.assertEqual(case.added(), ['Quads'])

    def test_a_learned_range_wins_over_an_entered_limit(self):
        case = Case([squat()]).known_range('Quads', 9.0, 'sq')
        case.entered = {'Quads': dict(low=1.0, high=1.0, source='entered')}
        self.assertEqual(case.added(), ['Quads'])
        case.known_range('Quads', 3.0, 'sq')
        self.assertEqual(case.why('Quads'), 'at_known_limit')

    def test_only_the_end_of_the_microcycle_must_have_enough_data(self):
        def result(status):
            return dict(muscles={m: dict(status=status) for m in muscle_groups.MUSCLE_GROUPS})
        case = Case([squat()])
        case.earlier = [result('not_enough_data')]
        self.assertEqual(case.added(), ['Quads'])
        case.earlier = [result('near_limit')]
        self.assertEqual(case.why('Quads'), 'not_recovering_fine')

    def test_lift_choice_order(self):
        press = lift('lp', 'Leg Press', 8, 8, 8)
        case = Case([squat(), press])
        self.assertEqual(case.lifts(), ['lp'])  # fewer credited muscles
        case.directions['sq'] = 'flat'
        self.assertEqual(case.lifts(), ['sq'])  # flat before unknown
        self.assertEqual(Case([press, lift('le', 'Leg Extension', 8, 8)]).lifts(), ['le'])  # fewer sets
        self.assertEqual(Case([press], [lift('le', 'Leg Extension', 8, 8, 8)]).lifts(), ['lp'])  # plan order

    def test_lifts_that_never_get_the_set(self):
        cases = dict(
            six_sets=[squat(8, 8, 8, 8, 8, 8)], top_set_only=[lift('sq', 'Squat', top=True)],
            under_rpe_7=[squat(8, 6.5)], blank_rpe=[squat(8, None)], listed_twice=[squat(), squat()],
            no_normal_set=[lift('sq', 'Squat', extra=[dict(reps=8, rpe=8, ts=False, type='dropset')])])
        for name, day in cases.items():
            with self.subTest(name):
                self.assertEqual(Case(day).why('Quads'), 'no_suitable_lift')
        dropset = Case([squat(8, extra=[dict(reps=20, rpe=9, ts=False, type='dropset')])])
        self.assertEqual(dropset.run()[0][0]['lift']['copy_set'], dict(reps=8, reps_max=None, rpe=8))

    def test_a_half_credit_muscle_near_blocks_the_lift_but_not_enough_data_does_not(self):
        self.assertEqual(Case([squat()]).status(Glutes='near_limit').why('Quads'), 'no_suitable_lift')
        self.assertEqual(Case([squat()]).status(Glutes='not_enough_data').added(), ['Quads'])

    def test_top_set_muscles_go_first_then_fewest_hard_sets_and_never_more_than_two(self):
        case = Case([bench(8, 8, 8, 8, top=True), row_lift(8, 8), curl(8, 8, 8)])
        self.assertEqual(case.added(), ['Chest', 'Back'])
        self.assertEqual(case.why('Biceps'), 'waiting_turn')

    def test_an_overlapping_second_lift_is_swapped_or_waits(self):
        incline = lift('in', 'Incline', 8, 8, 8, 8)
        case = Case([bench(top=True), incline, lift('ra', 'Raise', 8, 8, 8, 8)])
        case.directions['in'] = 'flat'  # the best shoulder lift, but it works the chest too
        self.assertEqual(case.lifts(), ['bn', 'ra'])
        case = Case([bench(top=True), incline])
        self.assertEqual(case.added(), ['Chest'])
        self.assertEqual(case.why('Shoulders'), 'waiting_turn')


class PlannedVolumeTests(unittest.TestCase):
    def test_half_credit_warmups_low_and_blank_rpe_and_no_credit(self):
        planned = squat(6, None, 7, extra=[dict(reps=5, rpe=9, type='warmup')])
        plan = plan_with(('d1', [planned, lift('x', 'Unmapped', 9)]))
        self.assertEqual(cv.planned_volume(plan, credits),
                         {'Quads': dict(hard=1.0, sets=3), 'Glutes': dict(hard=0.5, sets=3)})

    def test_cut_candidates_can_be_limited_to_some_days(self):
        plan = plan_with(('d1', [squat()]), ('d2', [lift('lp', 'Leg Press', 8, 8)]))
        rows = [card_row(muscle='Quads', status='past_limit')]
        self.assertEqual([x['day'] for x in cv.cut_candidates(rows, plan, credits)[0]['lifts']], [1, 2])
        self.assertEqual([x['day'] for x in cv.cut_candidates(rows, plan, credits, days={2})[0]['lifts']], [2])


class LimitSearchTests(unittest.TestCase):
    def test_an_open_search_goes_first_even_with_more_hard_sets(self):
        case = Case([bench(8, 8, 8, 8), row_lift(8), curl(8)])
        case.open = [search('Chest')]
        self.assertEqual(case.added(), ['Chest', 'Back'])
        self.assertEqual(case.states()['Chest']['reason'], 'adding')

    def test_a_paused_search_keeps_its_slot(self):
        case = Case([bench(), row_lift(), curl()]).status(Chest='near_limit')
        case.open = [search('Chest')]
        self.assertEqual(case.added(), ['Back'])
        self.assertEqual(case.why('Biceps'), 'waiting_turn')
        state = case.states()['Chest']
        self.assertEqual((state['state'], state['reason']), ('open', 'not_recovering_fine'))

    def test_a_climbing_search_frees_its_slot_and_still_only_two_adds_when_it_resumes(self):
        case = Case([bench(), row_lift(), curl()])
        case.open = [search('Chest')]
        case.directions['bn'] = 'climbing'
        self.assertEqual(case.added(), ['Back', 'Biceps'])
        state = case.states()['Chest']
        self.assertEqual((state['state'], state['reason']), ('open', 'lift_climbing'))
        case.directions.clear()
        case.open = [search('Biceps', '2026-11-03'), search('Back', '2026-11-02'), search('Chest', '2026-11-01')]
        self.assertEqual(case.added(), ['Chest', 'Back'])
        self.assertEqual(case.why('Biceps'), 'waiting_turn')

    def test_each_ending_reason_ends_the_search_and_frees_its_slot(self):
        def limit_reached(c): c.status(Chest='past_limit')
        def joints_up(c): c.held = ['Bench']
        def at_known_limit(c): c.known_range('Chest', 3.0, 'bn')
        def at_entered_limit(c): c.entered = {'Chest': dict(low=3.0, high=3.0, source='entered')}
        def no_suitable_lift(c): c.directions['bn'] = 'falling'
        for change in (limit_reached, joints_up, at_known_limit, at_entered_limit, no_suitable_lift):
            with self.subTest(change.__name__):
                case = Case([bench(), row_lift(), curl()])
                case.open = [search('Chest')]
                change(case)
                state = case.states()['Chest']
                self.assertEqual((state['state'], state['reason']), ('ended', change.__name__))
                if change is not limit_reached:  # a muscle past its limit stops every add
                    self.assertEqual(case.added(), ['Back', 'Biceps'])

    def test_a_swapped_lift_is_reported_and_the_search_stays_open(self):
        case = Case([lift('lp', 'Leg Press', 8, 8)])
        case.open = [search('Quads', lifts=[('sq', 'Squat')])]
        state = case.states()['Quads']
        self.assertEqual(state, dict(muscle='Quads', started_on='2026-11-01', state='open', reason='adding',
                                     lifts=[dict(exercise_template_id='lp', title='Leg Press')],
                                     changed_lifts=['Squat']))

    def test_a_known_range_blocks_only_when_half_the_sets_use_its_lifts(self):
        half = Case([squat(), lift('lp', 'Leg Press', 8, 8)]).known_range('Quads', 5.0, 'sq')
        self.assertEqual(half.why('Quads'), 'at_known_limit')
        less = Case([squat(), lift('lp', 'Leg Press', 8, 8, 8)]).known_range('Quads', 6.0, 'sq')
        self.assertEqual(less.added(), ['Quads'])


class BriefAddCandidateTests(unittest.TestCase):
    def test_brief_explains_starting_limits(self):
        brief = ' '.join(coaching.BRIEF.split())
        for phrase in ('starting_limit is the athlete\'s own starting point', 'never call it proven',
                       'never call a muscle near or past its limit because of it', 'at_entered_limit means'):
            self.assertIn(phrase, brief)

    def test_brief_explains_limit_finding(self):
        brief = ' '.join(coaching.BRIEF.split())
        for phrase in ('add_candidates', 'limit_search', 'keep_lifts', 'not_adding', 'range_lifts', 'changed_lifts',
                       'target_plan', 'propose every one of them', 'Change one only when the muscle went past its '
                       'limit, when its joints are up, or when the athlete says in their own words that they are bored',
                       'Never add more than two sets in one call', 'a set that is in neither list'):
            self.assertIn(phrase, brief)
        self.assertNotIn('add_candidates', coaching.DAILY_RECOMMENDATION_INSTRUCTIONS)


# ── Limit-finding sets with temporary databases ─────────────────────────────────────────────

class LimitDBTestCase(DBTestCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(self.db.close)  # before the engine is disposed
        zone = patch.dict(os.environ, TZ='UTC')
        zone.start()
        self.addCleanup(zone.stop)

    def save_plan(self, plan_id, document, *, active=False, archived=False):
        with logger.get_db() as conn:
            conn.execute('INSERT INTO mesocycles (id, document, active, archived) VALUES (?,?,?,?)',
                         (plan_id, json.dumps(dict(document, name=plan_id)), int(active), int(archived)))

    def complete(self, plan_id, session_id, day, *, workout=True):
        with logger.get_db() as conn:
            conn.execute('INSERT INTO mesocycle_completions (mesocycle_id,session_id,hevy_workout_id,workout_start) '
                         'VALUES (?,?,?,?)',
                         (plan_id, session_id, f'{plan_id}-{session_id}' if workout else None, f'{day}T17:00:00Z'))

    def checkin(self, day, **ratings):
        self.db.add(database.DailyReadiness(date=day, **dict(dict(tiredness=1, perceived_recovery=1), **ratings)))
        self.db.commit()

    def saved_call(self, plan_id, section):
        coaching.save_conversation(self.db, cv.weekly_call.call_identity(plan_id),
                                   dict(captured_at='2026-11-01T00:00:00Z', recoverable_volume=section))

    def microcycle(self, plan_id, document, days, *, active=False, archived=False):
        """A plan with every day trained, one per date in `days`, and its context."""
        self.save_plan(plan_id, document, active=active, archived=archived)
        sessions = cv._plan_days(document)
        for session, day in zip(sessions, days):
            self.complete(plan_id, session['id'], day)
        return dict(plan_id=plan_id, plan=document,
                    completions=[completion(s['id'], f"{plan_id}-{s['id']}", f'{d}T17:00:00Z')
                                 for s, d in zip(sessions, days)])

    def finished(self, context, *, case=None, rest=1):
        """`finished` with the replay, ranges and muscle splits taken from `case`."""
        case = case or Case(*[s['exercises'] for s in cv._plan_days(context['plan'])])
        now = dict(case.end, rest_days_before_cutoff=rest)
        end = dict(case.end, volume=dict(case.end['volume'], status='ok', window=dict(session_count=2,
                   sessions=[dict(id='a', date='2026-12-01')])), rest_days_before_cutoff=rest)
        for muscle, row in end['muscles'].items():
            end['muscles'][muscle] = dict(status=row['status'], reason=None, sessions=[])
        trained = sum(1 for c in context['completions'] if c['hevy_workout_id'])
        with patch.object(recoverable_volume, 'recoverable_volume_replay', return_value=[end] * trained + [now]), \
             patch.object(recoverable_volume, 'recoverable_volume_mrv', return_value=case.mrv), \
             patch.object(recoverable_volume, 'credit_lookup', return_value=credits):
            return cv.finished(self.db, context, now=datetime(2026, 12, 3, tzinfo=timezone.utc))


class NextPlanTests(LimitDBTestCase):
    def test_only_an_active_unfinished_other_plan_counts(self):
        document = plan_with(('a', [squat()]), ('b', [bench()]))
        self.assertIsNone(cv.next_plan('old'))
        self.save_plan('archived', document, archived=True)
        self.save_plan('inactive', document)
        self.assertIsNone(cv.next_plan('old'))
        self.save_plan('next', document, active=True)
        self.assertEqual(cv.next_plan('old')['days'], {1, 2})
        self.assertIsNone(cv.next_plan('next'))  # never the finished plan itself
        self.complete('next', 'a', '2026-12-05')
        found = cv.next_plan('old')
        self.assertEqual((found['plan_id'], found['name'], found['days']), ('next', 'next', {2}))
        self.complete('next', 'b', '2026-12-06', workout=False)
        self.assertIsNone(cv.next_plan('old'))


class FinishedAddTests(LimitDBTestCase):
    def setUp(self):
        super().setUp()
        for day in (date(2026, 12, 1), date(2026, 12, 2)):
            self.checkin(day)
        self.document = plan_with(('a', [squat()]), ('b', [bench()]))

    def context(self, **options):
        return self.microcycle('now', self.document, ['2026-12-01', '2026-12-02'], **options)

    def test_lifts_come_from_the_finished_plan_without_a_next_one(self):
        result = self.finished(self.context())
        self.assertEqual([(a['muscle'], a['lift']['day']) for a in result['add_candidates']],
                         [('Quads', 1), ('Chest', 2)])
        self.assertIsNone(result['target_plan'])
        self.assertEqual(result['limit_search'], [])
        self.assertEqual([x['muscle'] for x in result['keep_lifts']], ['Quads', 'Chest'])

    def test_cuts_adds_and_kept_lifts_use_the_next_plans_pending_days(self):
        context = self.context()
        self.save_plan('next', plan_with(('n1', [squat()]), ('n2', [bench()]), ('n3', [row_lift()])), active=True)
        self.complete('next', 'n1', '2026-12-03')
        case = Case([squat()], [bench()])
        result = self.finished(context, case=case)
        self.assertEqual(result['target_plan'], dict(plan_id='next', name='next'))
        self.assertEqual([(a['muscle'], a['lift']['day']) for a in result['add_candidates']], [('Chest', 2)])
        self.assertEqual(result['keep_lifts'], [dict(muscle='Chest', lifts=[
            dict(day=2, exercise_template_id='bn', title='Bench')])])
        past = Case([squat()], [bench()]).status(Chest='past_limit')
        past.end['volume']['muscles']['Chest'].update(credited_sets=2)
        cuts = self.finished(context, case=past)['cut_candidates']
        self.assertEqual([x['day'] for x in cuts[0]['lifts']], [2])

    def test_a_next_plan_with_more_sets_blocks_and_with_the_same_does_not(self):
        context = self.context()
        self.save_plan('next', plan_with(('n1', [squat(8, 8, 8)]), ('n2', [bench()])), active=True)
        result = self.finished(context)
        self.assertEqual(result['not_adding']['Quads'], 'next_plan_already_higher')
        self.assertEqual([a['muscle'] for a in result['add_candidates']], ['Chest'])

    def test_three_rest_days_still_add_and_four_do_not(self):
        context = self.context()
        self.assertEqual(len(self.finished(context, rest=3)['add_candidates']), 2)
        result = self.finished(context, rest=4)
        self.assertEqual(result['add_candidates'], [])
        self.assertEqual(result['not_adding']['Quads'], 'after_break')

    def test_a_failure_in_the_add_step_keeps_the_cuts_and_muscles(self):
        context = self.context()
        case = Case([squat()], [bench()]).status(Quads='past_limit')
        for name in ('add_candidates', 'next_plan'):
            with self.subTest(name), patch.object(cv, name, side_effect=RuntimeError('secret')), \
                    self.assertLogs('coaching_volume', 'ERROR') as logs:
                result = self.finished(context, case=case)
                self.assertEqual((result['add_candidates'], result['not_adding'], result['limit_search'],
                                  result['keep_lifts']), ([], {}, [], []))
                self.assertEqual([x['muscle'] for x in result['cut_candidates']], ['Quads'])
                self.assertTrue(result['muscles'])
                self.assertEqual(len(logs.output), 1)
                self.assertNotIn('secret', logs.output[0])

    def save_limits(self, source, **limits):
        value = dict(source=source, days_per_week=2, answers=None, saved_at='2026-12-01T00:00:00+00:00',
                     limits={m: dict(low=v, high=v) for m, v in limits.items()})
        self.db.add(database.AppSetting(key=starting_limits.SETTING_KEY, value=json.dumps(value)))
        self.db.commit()

    def test_an_entered_limit_blocks_the_add_and_reaches_the_rows(self):
        context = self.context()
        self.save_limits('entered', Quads=3)  # 2-day microcycle at 2 days a week: 3 stays 3
        result = self.finished(context)
        self.assertEqual(result['not_adding']['Quads'], 'at_entered_limit')
        self.assertEqual([a['muscle'] for a in result['add_candidates']], ['Chest'])
        rows = {r['muscle']: r for r in result['muscles']}
        self.assertEqual(rows['Quads']['starting_limit'], dict(low=3.0, high=3.0, source='entered'))
        self.assertNotIn('starting_limit', rows['Chest'])

    def test_a_suggested_limit_never_blocks_but_is_context(self):
        context = self.context()
        self.save_limits('answers', Quads=1)
        result = self.finished(context)
        self.assertEqual([a['muscle'] for a in result['add_candidates']], ['Quads', 'Chest'])
        self.assertEqual({r['muscle']: r for r in result['muscles']}['Quads']['starting_limit']['source'], 'answers')

    def test_unreadable_starting_limits_change_nothing_else(self):
        context = self.context()
        with patch.object(starting_limits, 'load', side_effect=RuntimeError('secret')), \
                self.assertLogs('coaching_volume', 'ERROR') as logs:
            result = self.finished(context)
        self.assertEqual([a['muscle'] for a in result['add_candidates']], ['Quads', 'Chest'])
        self.assertEqual(len(logs.output), 1)
        self.assertNotIn('secret', logs.output[0])

    def test_current_never_has_the_new_keys(self):
        result = cv.current(self.db)
        for key in ('add_candidates', 'not_adding', 'limit_search', 'keep_lifts', 'target_plan'):
            self.assertNotIn(key, result)


class PreviousSearchTests(LimitDBTestCase):
    ADD = dict(muscle='Quads', lift=dict(exercise_template_id='sq', proposed_sets=3))

    def current(self, sets=(8, 8, 8)):
        return self.microcycle('now', plan_with(('a', [squat(*sets)])), ['2026-12-10'])

    def earlier(self, plan_id, day, section=None, **options):
        self.microcycle(plan_id, plan_with(('a', [squat()])), [day], **options)
        if section is not None:
            self.saved_call(plan_id, section)

    def test_an_accepted_set_opens_a_search_and_an_unaccepted_one_does_not(self):
        self.earlier('before', '2026-12-01', dict(limit_search=[], add_candidates=[self.ADD]))
        self.assertEqual(cv.previous_searches(self.db, self.current(), credits), [dict(
            muscle='Quads', started_on='2026-12-10', lifts=[dict(exercise_template_id='sq', title='Squat')])])
        unaccepted = dict(plan_id='now', plan=plan_with(('a', [squat(8, 8)])),
                          completions=[completion('a', 'now-a', '2026-12-10T17:00:00Z')])
        self.assertEqual(cv.previous_searches(self.db, unaccepted, credits), [])

    def test_open_entries_carry_over_past_a_microcycle_without_a_call(self):
        kept = dict(search('Quads', lifts=[('sq', 'Squat')]), state='open')
        closed = dict(search('Chest'), state='ended')
        self.earlier('called', '2026-12-01', dict(limit_search=[kept, closed]), archived=True)
        self.earlier('repeat', '2026-12-05')
        found = cv.previous_searches(self.db, self.current(), credits)
        self.assertEqual([x['muscle'] for x in found], ['Quads'])
        self.assertEqual(found[0]['started_on'], '2026-11-01')
        self.db.get(cv.CoachingConversation, cv.weekly_call.call_identity('called')).hidden_at = '2026-12-02'
        self.db.commit()
        self.assertEqual(len(cv.previous_searches(self.db, self.current_again(), credits)), 1)

    def current_again(self):
        return dict(plan_id='now', plan=plan_with(('a', [squat()])),
                    completions=[completion('a', 'now-a', '2026-12-10T17:00:00Z')])

    def test_a_call_from_before_this_version_and_one_too_far_back_give_none(self):
        kept = dict(search('Quads'), state='open')
        self.earlier('old', '2026-11-01', dict(limit_search=[kept]))
        for index, day in enumerate(('2026-12-01', '2026-12-03', '2026-12-05'), 1):
            self.earlier(f'v1-{index}', day, dict(status='ok', muscles=[]))
        self.assertEqual(cv.previous_searches(self.db, self.current(), credits), [])


class JointSearchTests(LimitDBTestCase):
    def setUp(self):
        super().setUp()
        self.db.add(ExerciseMapping(exercise_title='Squat', pct_quad_dom=1.0))
        self.db.commit()
        document = plan_with(('a', [squat()]))
        self.microcycle('before', document, ['2026-11-20'])
        self.saved_call('before', dict(limit_search=[dict(search('Quads', lifts=[('sq', 'Squat')]), state='open')]))
        self.context = self.microcycle('now', document, ['2026-12-01'])

    def joints(self, raised):
        for offset in range(14, -1, -1):
            day = date(2026, 12, 2) - timedelta(days=offset)
            self.checkin(day, joint_lower=1 if offset < raised else 0)

    def state(self):
        entry = self.finished(self.context)['limit_search'][0]
        return entry['state'], entry['reason']

    def decide(self, outcome, **values):
        self.db.add(database.JointCallDecision(id=str(uuid4()), request_id=str(uuid4()), region='lower',
                                               decided_on=date(2026, 12, 2), outcome=outcome, evidence='{}',
                                               created_at='2026-12-02T12:00:00Z', **values))
        self.db.commit()

    def test_one_raised_checkin_ends_nothing(self):
        self.joints(1)
        self.assertEqual(self.state(), ('open', 'adding'))

    def test_a_due_joint_call_ends_the_search_until_the_athlete_accepts_or_carries_on(self):
        self.joints(3)
        self.assertEqual(self.state(), ('ended', 'joints_up'))
        self.decide('carry_on', until=date(2026, 12, 9))
        self.assertEqual(self.state(), ('open', 'adding'))

    def test_an_accepted_new_normal_does_not_end_the_search(self):
        self.joints(3)
        self.decide('new_normal', level=1)
        self.assertEqual(self.state(), ('open', 'adding'))


class WholeLoopTests(LimitDBTestCase):
    """Made-up microcycles of two squat days through the real replay, ranges and searches."""
    def setUp(self):
        super().setUp()
        self.db.add(ExerciseMapping(exercise_title='Squat', pct_m_quads=1.0))
        self.db.commit()
        self.day = date(2026, 6, 1)
        self.number = 0

    def week(self, sets, signs=(0, 0)):
        """Train a microcycle of `sets` squat sets on each day, `signs` fatigue signs per day, then
        hold its weekly call."""
        self.number += 1
        plan_id = f'm{self.number}'
        counts = sets if isinstance(sets, tuple) else (sets, sets)
        document = plan_with(*[(f'{plan_id}d{i}', [squat(*[8] * n)]) for i, n in enumerate(counts, 1)])
        self.save_plan(plan_id, document)
        for index, (count, level) in enumerate(zip(counts, signs), 1):
            self.day += timedelta(days=2)
            session = f'{plan_id}d{index}'
            self.complete(plan_id, session, self.day)
            with logger.get_db() as conn:
                for number in range(1, count + 1):
                    conn.execute('INSERT INTO logged_sets (hevy_workout_id,workout_start,exercise_template_id,'
                                 'exercise_title,set_number,set_type,weight_kg,reps,rpe,is_ts) '
                                 'VALUES (?,?,?,?,?,?,?,?,?,0)',
                                 (f'{plan_id}-{session}', f'{self.day}T17:00:00Z', 'sq', 'Squat', number, 'normal',
                                  100, 8, 8))
            self.checkin(self.day, tiredness=3 if level else 1, sore_quad_dom=3 if level > 1 else 0)
        context = weekly_coaching.week_context(weekly_coaching.WeekReviewInput(plan_id=plan_id, kind='call'), self.db)
        now = datetime.combine(self.day + timedelta(days=1), time(12), tzinfo=timezone.utc)
        result = cv.finished(self.db, context, now=now)
        self.db.rollback()
        self.saved_call(plan_id, result)
        return result

    def proposed(self, result):
        return [(a['muscle'], a['lift']['proposed_sets']) for a in result['add_candidates']]

    def quads(self, result):
        return next(r for r in result['muscles'] if r['muscle'] == 'Quads')

    def test_the_loop_finds_a_limit_and_stops_below_it(self):
        self.assertEqual(self.proposed(self.week(3)), [('Quads', 4)])
        second = self.week(4)
        self.assertEqual(self.proposed(second), [('Quads', 5)])
        self.assertEqual(second['limit_search'][0]['reason'], 'adding')

        near = self.week(5, signs=(1, 1))
        self.assertEqual(self.quads(near)['status'], 'near_limit')
        self.assertEqual(near['add_candidates'], [])
        self.assertEqual(near['limit_search'][0]['state'], 'open')

        past = self.week(5, signs=(1, 2))
        self.assertEqual(self.quads(past)['status'], 'past_limit')
        self.assertEqual((past['add_candidates'], [x['muscle'] for x in past['cut_candidates']]), ([], ['Quads']))
        self.assertEqual(past['limit_search'][0]['reason'], 'limit_reached')

        self.week(4)
        self.week(4)
        second_past = self.week(5, signs=(1, 2))
        self.assertIsNotNone(self.quads(second_past)['range'])
        self.assertEqual(self.quads(second_past)['range_lifts'], ['Squat'])

        low = self.quads(second_past)['range']['low']
        self.week(3)
        below = self.week(3)
        self.assertEqual(self.proposed(below), [('Quads', 4)])
        last = self.week((int(low) // 2, int(low) - 1 - int(low) // 2))
        self.assertEqual(last['not_adding']['Quads'], 'at_known_limit')
        self.assertEqual(last['add_candidates'], [])


if __name__ == '__main__':
    unittest.main()
