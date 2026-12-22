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
                       'Never use this section to add a set that is not listed there'):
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
        self.addCleanup(self.db.close)
        self.addCleanup(self.engine.dispose)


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


if __name__ == '__main__':
    unittest.main()
