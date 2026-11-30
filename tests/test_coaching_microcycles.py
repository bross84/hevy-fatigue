"""Per-movement microcycle volume and top-set history in coaching reports: pure, read-only, temporary databases."""
from copy import deepcopy
from datetime import date, datetime, timedelta
import json
import os
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import coaching
import coaching_microcycles as micro
from database import Base, WorkoutLog, WorkoutSession
from exercise_metrics import load_trend
from rackbook import database as logger

DAY = date(2026, 11, 29)
COL = {name: index for index, name in enumerate(micro.COLUMNS)}


def work(kg, reps, rpe=8, source='entered', role='working', conditioning=False, exercise='row'):
    return dict(exercise_id=exercise, title=exercise.upper(), weight_kg=kg, reps=reps, actual_rpe=rpe, role=role,
                rpe_source=source, conditioning=conditioning)


def session(identity, days_ago, *sets):
    return dict(id=identity, date=str(DAY - timedelta(days=days_ago)), title='Strength', start_time=None, sets=list(sets))


def plan(identity, name, days):
    """days: [(session_id, {exercise_id: planned set count})]."""
    document = dict(name=name, weeks=[dict(sessions=[dict(id=sid, name=sid, exercises=[
        dict(exercise_template_id=ex, title=ex, sets=[dict(reps=8, type='normal')] * count + [dict(reps=8, type='warmup')])
        for ex, count in lifts.items()]) for sid, lifts in days])])
    return dict(id=identity, active=0, archived=0, revision=1, document=json.dumps(document))


def done(plan_id, session_id, workout, outcome='completed'):
    return dict(mesocycle_id=plan_id, session_id=session_id, hevy_workout_id=workout, workout_start='x', outcome=outcome)


def attach(ordered, completions=(), plans=(), exercise='row'):
    exercises = {exercise: dict(exercise_id=exercise, title=exercise.upper())}
    summary = micro.attach(exercises, ordered, list(completions), list(plans), DAY)
    return exercises[exercise]['microcycles'], summary


def weekly_block(loads, reps=8):
    """One Row session per planned microcycle, `loads` oldest first, ending in the current week."""
    ordered, completions, plans = [], [], []
    for index, kg in enumerate(loads):
        days_ago = 3 + 7 * (len(loads) - 1 - index)
        sid, pid = f'w{index}', f'p{index}'
        ordered.append(session(sid, days_ago, work(kg, reps), work(kg, reps), work(kg, reps)))
        plans.append(plan(pid, f'Week {index + 1}', [('d1', {'row': 3})]))
        completions.append(done(pid, 'd1', sid))
    return ordered, completions, plans


class RowTests(TestCase):
    def test_sets_planned_sets_and_top_set_per_microcycle(self):
        ordered, completions, plans = weekly_block([60, 62.5])
        block, _ = attach(ordered, completions, plans)
        self.assertEqual(2, len(block['rows']))
        week2 = block['rows'][1]
        self.assertEqual('Week 2', week2[COL['microcycle']])
        self.assertEqual((1, 3, 3, 24), (week2[COL['sessions']], week2[COL['sets']], week2[COL['planned_sets']], week2[COL['reps']]))
        self.assertEqual((62.5, 8, 8, True), tuple(week2[COL[k]] for k in ('top_kg', 'top_reps', 'top_rpe', 'rpe_entered')))

    def test_planned_warmups_are_not_planned_sets_and_logged_warmups_are_not_sets(self):
        ordered = [session('s', 3, work(40, 5, role='warmup'), work(100, 5, exercise='row', conditioning=True), work(60, 8))]
        block, _ = attach(ordered, [done('p', 'd1', 's')], [plan('p', 'Week', [('d1', {'row': 2})])])
        row = block['rows'][0]
        self.assertEqual((1, 2), (row[COL['sets']], row[COL['planned_sets']]))
        self.assertEqual(60, row[COL['top_kg']])

    def test_the_heaviest_set_is_the_top_set_and_ties_go_to_more_reps(self):
        ordered = [session('s', 3, work(100, 3), work(110, 2, rpe=9), work(110, 4, rpe=9.5, source='hevy_import'), work(90, 10))]
        row = attach(ordered)[0]['rows'][0]
        self.assertEqual((110, 4, 9.5, False), tuple(row[COL[k]] for k in ('top_kg', 'top_reps', 'top_rpe', 'rpe_entered')))

    def test_a_blank_rpe_is_unknown_not_zero(self):
        row = attach([session('s', 3, work(100, 5, rpe=None))])[0]['rows'][0]
        self.assertIsNone(row[COL['top_rpe']])
        self.assertIsNone(row[COL['rpe_entered']])

    def test_unloaded_sets_compare_by_reps_and_have_no_top_load(self):
        row = attach([session('s', 3, work(None, 8), work(0, 12))])[0]['rows'][0]
        self.assertEqual((None, 12), (row[COL['top_kg']], row[COL['top_reps']]))
        self.assertEqual(2, row[COL['sets']])

    def test_sets_without_reps_count_as_sets_but_never_as_the_top_set(self):
        row = attach([session('s', 3, work(120, None), work(100, 5))])[0]['rows'][0]
        self.assertEqual((2, 100), (row[COL['sets']], row[COL['top_kg']]))

    def test_other_movements_are_never_pooled(self):
        ordered = [session('s', 3, work(60, 8), work(200, 3, exercise='dl'))]
        self.assertEqual(1, attach(ordered)[0]['rows'][0][COL['sets']])

    def test_sessions_in_one_microcycle_add_up(self):
        ordered = [session('a', 6, work(60, 8)), session('b', 3, work(65, 8), work(65, 8))]
        plans = [plan('p', 'Week 3', [('d1', {'row': 1}), ('d2', {'row': 2})])]
        block, _ = attach(ordered, [done('p', 'd1', 'a'), done('p', 'd2', 'b')], plans)
        self.assertEqual(1, len(block['rows']))
        row = block['rows'][0]
        self.assertEqual((2, 3, 3, 65), (row[COL['sessions']], row[COL['sets']], row[COL['planned_sets']], row[COL['top_kg']]))

    def test_a_skipped_day_is_not_planned_work(self):
        ordered = [session('a', 6, work(60, 8))]
        plans = [plan('p', 'Week 3', [('d1', {'row': 3}), ('d2', {'row': 3})])]
        block, summary = attach(ordered, [done('p', 'd1', 'a'), done('p', 'd2', None, 'skipped')], plans)
        self.assertEqual(3, block['rows'][0][COL['planned_sets']])
        week = summary['microcycles'][0]
        self.assertEqual((2, 1, 1, 0), (week['planned_sessions'], week['completed_sessions'], week['skipped_sessions'], week['pending_sessions']))

    def test_a_movement_missing_from_the_plan_has_no_planned_sets_and_a_missing_plan_is_unknown(self):
        ordered = [session('a', 6, work(60, 8)), session('b', 20, work(60, 8))]
        plans = [plan('p', 'Week 3', [('d1', {'bench': 3})])]
        rows = attach(ordered, [done('p', 'd1', 'a'), done('gone', 'd1', 'b')], plans)[0]['rows']
        self.assertEqual([None, None], [row[COL['planned_sets']] for row in rows])
        self.assertEqual('microcycle from ' + str(DAY - timedelta(days=20)), rows[0][COL['microcycle']])

    def test_future_sessions_and_unreadable_plans_are_ignored(self):
        ordered = [session('a', 3, work(60, 8)), session('f', -2, work(99, 8))]
        bad = dict(id='p', active=0, archived=0, revision=1, document='{not json')
        block, summary = attach(ordered, [done('p', 'a', 'a')], [bad])
        self.assertEqual(1, len(block['rows']))
        self.assertEqual(60, block['rows'][0][COL['top_kg']])
        self.assertIsNone(summary['microcycles'][0]['planned_sessions'])


class GroupingTests(TestCase):
    def test_sessions_outside_any_plan_group_by_calendar_week_and_say_so(self):
        # 2026-11-29 is a Sunday: 3 and 5 days ago are the same Monday-start week, 8 days ago is the one before.
        ordered = [session('a', 8, work(60, 8)), session('b', 5, work(60, 8)), session('c', 3, work(60, 8))]
        block, summary = attach(ordered)
        self.assertEqual([1, 2], [row[COL['sets']] for row in block['rows']])
        self.assertEqual(['calendar_week'] * 2, [m['source'] for m in summary['microcycles']])
        self.assertTrue(block['rows'][0][COL['microcycle']].startswith('week of '))

    def test_a_planned_session_never_merges_into_a_calendar_week(self):
        ordered = [session('a', 5, work(60, 8)), session('b', 3, work(60, 8))]
        block, summary = attach(ordered, [done('p', 'd1', 'a')], [plan('p', 'Week 3', [('d1', {'row': 1})])])
        self.assertEqual(['Week 3', 'week of ' + str(DAY - timedelta(days=6))], [r[COL['microcycle']] for r in block['rows']])
        self.assertEqual(['plan', 'calendar_week'], [m['source'] for m in summary['microcycles']])

    def test_history_is_capped_to_one_block_and_oldest_first(self):
        ordered, completions, plans = weekly_block([50 + i for i in range(9)])
        block, _ = attach(ordered, completions, plans)
        self.assertEqual(micro.MAX_MICROCYCLES, len(block['rows']))
        self.assertEqual([53, 54, 55, 56, 57, 58], [row[COL['top_kg']] for row in block['rows']])

    def test_summary_counts_pending_days_and_unknown_roles(self):
        ordered = [session('a', 3, work(60, 8), work(60, 8, role='unknown', source='hevy_import'))]
        plans = [plan('p', 'Week 3', [('d1', {'row': 3}), ('d2', {'row': 3}), ('d3', {'row': 3})])]
        _, summary = attach(ordered, [done('p', 'd1', 'a')], plans)
        week = summary['microcycles'][0]
        self.assertEqual((3, 1, 0, 2, 2, 1), (week['planned_sessions'], week['completed_sessions'], week['skipped_sessions'],
                                              week['pending_sessions'], week['working_sets'], week['unknown_role_sets']))

    def test_a_manually_marked_day_counts_as_completed_but_adds_no_sets(self):
        plans = [plan('p', 'Week 3', [('d1', {'row': 3}), ('d2', {'row': 3})])]
        _, summary = attach([session('a', 3, work(60, 8))], [done('p', 'd1', 'a'), done('p', 'd2', None)], plans)
        self.assertEqual((2, 0, 3), (summary['microcycles'][0]['completed_sessions'], summary['microcycles'][0]['pending_sessions'],
                                      summary['microcycles'][0]['working_sets'] + 2))


class TrendTests(TestCase):
    def test_load_trend_is_the_exercises_tab_rule(self):
        ordered, completions, plans = weekly_block([60, 60, 60, 60])
        block, _ = attach(ordered, completions, plans)
        self.assertEqual(load_trend(ordered, 'row', DAY), block['load_trend'])
        self.assertEqual('flat', block['load_trend']['status'])

    def test_four_once_a_week_sessions_are_enough_for_a_trend(self):
        self.assertEqual('progressing', attach(*weekly_block([60, 60, 70, 70]))[0]['load_trend']['status'])
        self.assertEqual('declining', attach(*weekly_block([70, 70, 60, 60]))[0]['load_trend']['status'])

    def test_too_few_sessions_is_insufficient_not_flat(self):
        trend = attach(*weekly_block([60, 60, 60]))[0]['load_trend']
        self.assertEqual(('insufficient_evidence', 3), (trend['status'], trend['eligible_sessions']))

    def test_a_movement_never_trained_has_empty_history_and_no_trend(self):
        block, _ = attach([session('s', 3, work(60, 8, exercise='bench'))])
        self.assertEqual(([], 0), (block['rows'], block['same_load_streak']))
        self.assertEqual('insufficient_evidence', block['load_trend']['status'])

    def test_same_load_streak_counts_the_latest_run_at_one_load(self):
        self.assertEqual(3, attach(*weekly_block([60, 65, 65, 65]))[0]['same_load_streak'])
        self.assertEqual(1, attach(*weekly_block([65, 65, 60]))[0]['same_load_streak'])
        self.assertEqual(0, attach([session('s', 3, work(None, 8))])[0]['same_load_streak'])

    def test_a_stall_shows_as_a_streak_with_a_rising_rpe(self):
        ordered, completions, plans = weekly_block([60, 65, 65, 65])
        for session_ in ordered[-3:]:
            session_['sets'] = [work(65, 8, rpe=8 + 0.5 * (int(session_['id'][1:]) - 1))]
        block, _ = attach(ordered, completions, plans)
        self.assertEqual(3, block['same_load_streak'])
        self.assertEqual([8.0, 8.5, 9.0], [row[COL['top_rpe']] for row in block['rows'][-3:]])

    def test_weighted_pull_ups_get_a_history_but_no_invented_max(self):
        ordered, completions, plans = weekly_block([10, 10, 12.5, 12.5])
        block, _ = attach(ordered, completions, plans)
        self.assertEqual('progressing', block['load_trend']['status'])
        self.assertNotIn('e1rm', json.dumps(block).lower())


class PurityTests(TestCase):
    def test_inputs_are_not_mutated_and_output_is_json_serialisable(self):
        ordered, completions, plans = weekly_block([60, 62.5, 65])
        before = deepcopy((ordered, completions, plans))
        block, summary = attach(ordered, completions, plans)
        self.assertEqual(before, (ordered, completions, plans))
        json.dumps([block, summary], allow_nan=False)

    def test_description_and_limitations_name_the_honest_limits(self):
        text = ' '.join((micro.DESCRIPTION + ' '.join(micro.LIMITATIONS)).split())
        for phrase in ('calendar_week', 'not an e1RM', 'not that the movement is fine', 'not hard-set'):
            self.assertIn(phrase, text)


class ReportIntegrationTests(TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'logging.db'
        self.env = patch.dict(os.environ, RACKBOOK_DB_PATH=str(self.path))
        self.env.start()
        logger.init_db()
        self.engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()
        self.env.stop()
        self.temp.cleanup()

    def logged(self, conn, workout, days_ago, kg, sets=3, exercise='row'):
        stamp = f'{DAY - timedelta(days=days_ago)}T17:00:00Z'
        for number in range(1, sets + 1):
            conn.execute('INSERT INTO logged_sets (hevy_workout_id, workout_start, exercise_template_id, exercise_title, '
                         'set_number, set_type, weight_kg, reps, rpe, is_ts) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0)',
                         (workout, stamp, exercise, exercise.title(), number, 'normal', kg, 8, 8))

    def seed_block(self, loads, extra=()):
        with logger.get_db() as conn:
            for index, kg in enumerate(loads):
                pid, workout = f'plan{index}', f'workout{index}'
                days_ago = 3 + 7 * (len(loads) - 1 - index)
                document = plan(pid, f'Week {index + 1}', [('d1', {'row': 3})])['document']
                conn.execute('INSERT INTO mesocycles (id, document) VALUES (?, ?)', (pid, document))
                self.logged(conn, workout, days_ago, kg)
                for name in extra:
                    self.logged(conn, workout, days_ago, kg, exercise=name)
                conn.execute('INSERT INTO mesocycle_completions (mesocycle_id, session_id, hevy_workout_id, workout_start) VALUES (?, ?, ?, ?)',
                             (pid, 'd1', workout, f'{DAY - timedelta(days=days_ago)}T17:00:00Z'))

    def test_report_carries_microcycles_without_touching_the_logger_database(self):
        self.seed_block([60, 65, 65, 65])
        before = self.path.read_bytes()
        report = coaching.build_report(self.db, today=DAY)
        self.assertEqual(before, self.path.read_bytes())
        block = report['exercises'][0]['microcycles']
        self.assertEqual(['Week 1', 'Week 2', 'Week 3', 'Week 4'], [row[COL['microcycle']] for row in block['rows']])
        self.assertEqual((3, 3), (block['rows'][-1][COL['sets']], block['rows'][-1][COL['planned_sets']]))
        self.assertEqual(3, block['same_load_streak'])
        self.assertEqual('progressing', block['load_trend']['status'])
        self.assertEqual(4, len(report['microcycle_summary']['microcycles']))
        self.assertEqual(micro.DESCRIPTION, report['microcycle_summary']['description'])
        for note in micro.LIMITATIONS:
            self.assertIn(note, report['limitations'])
        json.dumps(report, allow_nan=False)

    def test_an_imported_only_history_groups_by_calendar_week(self):
        for index, days_ago in enumerate((17, 10, 3)):
            day = DAY - timedelta(days=days_ago)
            self.db.add(WorkoutSession(hevy_workout_id=f'i{index}', workout_date=day, workout_title='Strength',
                                       start_time=datetime(day.year, day.month, day.day, 17), verification_status='verified'))
            self.db.add(WorkoutLog(workout_id=f'i{index}', date=day, exercise_id='row', exercise_title='Row', set_number=1,
                                   weight_lbs=132.277, reps=8, rpe=8))
        self.db.commit()
        report = coaching.build_report(self.db, today=DAY)
        self.assertEqual({'calendar_week'}, {m['source'] for m in report['microcycle_summary']['microcycles']})
        self.assertEqual(3, len(report['exercises'][0]['microcycles']['rows']))

    def test_the_brief_tells_the_coach_missing_evidence_is_not_a_clean_bill(self):
        brief = ' '.join(coaching.BRIEF.split())
        for phrase in ('microcycle_summary', 'say the trend is unknown',
                       'never say a movement is fine or not stalling from missing evidence', 'same_load_streak'):
            self.assertIn(phrase, brief)

    def test_context_trimming_shortens_microcycle_history_but_keeps_the_trend(self):
        # Several movements, so trimming saves more than the omission note it adds.
        self.seed_block([60, 62.5, 65, 67.5, 70], extra=('dl', 'sq', 'bench', 'ohp', 'curl'))
        full = coaching.build_report(self.db, today=DAY)
        low, high = 0, len(coaching.encode(full))  # the smallest limit that still builds uses every trimming stage
        while high - low > 1:
            middle = (low + high) // 2
            try:
                coaching.build_report(self.db, today=DAY, context_limit=middle)
                high = middle
            except ValueError:
                low = middle
        trimmed = coaching.build_report(self.db, today=DAY, context_limit=high)
        self.assertTrue(any('microcycle history trimmed' in note for note in trimmed['limitations']))
        for exercise in trimmed['exercises']:
            block = exercise['microcycles']
            self.assertEqual(3, len(block['rows']))
            self.assertEqual('progressing', block['load_trend']['status'])
