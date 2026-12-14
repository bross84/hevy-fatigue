"""Week in review card data (host, read-only, no AI): tests/test_weekly_review.py.

Temporary SQLite only; builds through coaching.build_report exactly like the AI coach evidence,
so this never re-derives stress, progress or microcycle rules. No Hevy client is touched."""
from datetime import date, timedelta
import json
import os
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import weekly_review
from database import Base, DailyReadiness, ExerciseMapping
from rackbook import database as logger

DAY = date(2026, 11, 29)


def _document(name, session_ids, program=None):
    extra = dict(program_name=program, cycle=1) if program else {}
    return json.dumps(dict(name=name, **extra, weeks=[dict(sessions=[
        dict(id=sid, name=sid, exercises=[dict(exercise_template_id='row', title='Row',
             sets=[dict(reps=8, type='normal')] * 3)]) for sid in session_ids])]))


class WeeklyReviewTests(TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.env = patch.dict(os.environ, RACKBOOK_DB_PATH=str(Path(self.temp.name) / 'logging.db'))
        self.env.start()
        self.addCleanup(self.env.stop)
        logger.init_db()
        self.engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        self.addCleanup(self.engine.dispose)
        self.addCleanup(self.db.close)
        self.db.add(ExerciseMapping(exercise_title='Row', pct_upper_pull=1.0, is_reviewed=True))
        self.db.commit()

    def log(self, conn, workout, day, kg=60, sets=3):
        stamp = f'{day}T17:00:00Z'
        for number in range(1, sets + 1):
            conn.execute('INSERT INTO logged_sets (hevy_workout_id, workout_start, exercise_template_id, exercise_title, '
                         'set_number, set_type, weight_kg, reps, rpe, is_ts) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0)',
                         (workout, stamp, 'row', 'Row', number, 'normal', kg, 8, 8))

    def seed(self, plan_id, name, day_specs, program=None, extra_days=()):
        """day_specs: [(session_id, 'completed'|'skipped', days_ago, sets_or_None)]. extra_days are planned
        sessions with no completion row (still pending)."""
        with logger.get_db() as conn:
            conn.execute('INSERT INTO mesocycles (id, document) VALUES (?, ?)',
                         (plan_id, _document(name, [sid for sid, *_ in day_specs] + list(extra_days), program)))
            for sid, outcome, days_ago, sets in day_specs:
                day = DAY - timedelta(days=days_ago)
                workout = f'{plan_id}-{sid}' if outcome == 'completed' else None
                if workout:
                    self.log(conn, workout, day, sets=sets)
                conn.execute('INSERT INTO mesocycle_completions (mesocycle_id, session_id, hevy_workout_id, '
                             'workout_start, outcome) VALUES (?, ?, ?, ?, ?)',
                             (plan_id, sid, workout, f'{day}T17:00:00Z', outcome))

    def checkin(self, days_ago, **ratings):
        self.db.add(DailyReadiness(date=DAY - timedelta(days=days_ago), **ratings))
        self.db.commit()


class MicrocycleFieldsTests(WeeklyReviewTests):
    def test_a_complete_week_reports_its_own_sessions_and_sets(self):
        self.seed('p0', 'Week 1', [('d1', 'completed', 10, 3)])
        self.seed('p1', 'Week 2', [('d1', 'completed', 3, 5)])
        result = weekly_review.review(self.db, 'p1', today=DAY)
        self.assertEqual(dict(plan_id='p1', name='Week 2', first_date=str(DAY - timedelta(days=3)),
                              last_date=str(DAY - timedelta(days=3)), planned_sessions=1, completed_sessions=1,
                              skipped_sessions=0, pending_sessions=0, working_sets=5, sets_delta=2),
                         result['microcycle'])

    def test_a_skipped_session_is_striped_and_the_delta_skips_it_for_the_last_full_week(self):
        self.seed('p0', 'Week 1', [('d1', 'completed', 24, 3)])
        self.seed('p1', 'Week 2', [('d1', 'completed', 17, 4), ('d2', 'skipped', 15, None)])
        self.seed('p2', 'Week 3', [('d1', 'completed', 3, 6)])
        current = weekly_review.review(self.db, 'p2', today=DAY)
        self.assertEqual(3, current['microcycle']['sets_delta'])  # 6 - Week 1's 3, Week 2 skipped over
        week2 = next(m for m in current['microcycles'] if m['name'] == 'Week 2')
        self.assertEqual(1, week2['skipped_sessions'])

    def test_each_planned_day_is_reported_with_its_own_sets_and_skip_note(self):
        self.seed('p1', 'Week 2', [('d1', 'completed', 6, 4), ('d2', 'skipped', 5, None), ('d3', 'completed', 3, 5)],
                  extra_days=('d4',))
        with logger.get_db() as conn:
            conn.execute("UPDATE mesocycle_completions SET note = 'Travel' WHERE mesocycle_id = 'p1' AND session_id = 'd2'")
        days = weekly_review.review(self.db, 'p1', today=DAY)['microcycles'][-1]['days']
        self.assertEqual([(1, 'd1', 'trained', 4, None), (2, 'd2', 'skipped', None, 'Travel'),
                          (3, 'd3', 'trained', 5, None), (4, 'd4', 'pending', None, None)],
                         [(d['day'], d['name'], d['state'], d['sets'], d['note']) for d in days])

    def test_a_day_marked_done_elsewhere_has_no_sets(self):
        self.seed('p1', 'Week 2', [('d1', 'completed', 3, 3)], extra_days=('d2',))
        with logger.get_db() as conn:
            conn.execute("INSERT INTO mesocycle_completions (mesocycle_id, session_id, hevy_workout_id, workout_start) "
                         "VALUES ('p1', 'd2', NULL, ?)", (f'{DAY - timedelta(days=2)}T17:00:00Z',))
        days = weekly_review.review(self.db, 'p1', today=DAY)['microcycles'][-1]['days']
        self.assertEqual([('trained', 3), ('marked', None)], [(d['state'], d['sets']) for d in days])

    def test_the_chart_only_covers_the_current_programming_block(self):
        self.seed('p0', 'OLD1.5', [('d1', 'completed', 30, 3)], program='OLD')
        self.seed('p1', 'NEW1.1', [('d1', 'completed', 17, 4)], program='NEW')
        self.seed('p2', 'NEW1.2', [('d1', 'completed', 3, 5)], program='NEW')
        result = weekly_review.review(self.db, 'p2', today=DAY)
        self.assertEqual(['NEW1.1', 'NEW1.2'], [m['name'] for m in result['microcycles']])

    def test_plans_without_a_program_name_keep_the_last_six(self):
        for n in range(8):
            self.seed(f'p{n}', f'Week {n}', [('d1', 'completed', 40 - n * 4, 3)])
        result = weekly_review.review(self.db, 'p7', today=DAY)
        self.assertEqual(6, len(result['microcycles']))

    def test_the_ai_report_never_carries_the_card_only_day_breakdown(self):
        import coaching
        self.seed('p1', 'Week 2', [('d1', 'completed', 3, 3)])
        report = coaching.build_report(self.db, today=DAY)
        self.assertTrue(all('days' not in m for m in report['microcycle_summary']['microcycles']))

    def test_no_earlier_full_week_leaves_the_delta_null(self):
        self.seed('p0', 'Week 1', [('d1', 'completed', 3, 3)])
        result = weekly_review.review(self.db, 'p0', today=DAY)
        self.assertIsNone(result['microcycle']['sets_delta'])

    def test_unknown_plan_id_raises(self):
        self.seed('p0', 'Week 1', [('d1', 'completed', 3, 3)])
        with self.assertRaises(ValueError):
            weekly_review.review(self.db, 'does-not-exist', today=DAY)


class CheckinsTests(WeeklyReviewTests):
    def test_no_checkins_in_the_window_is_explicit(self):
        self.seed('p0', 'Week 1', [('d1', 'completed', 3, 3)])
        result = weekly_review.review(self.db, 'p0', today=DAY)
        self.assertEqual(dict(days_with_checkins=0, tiredness=None, joints=None), result['checkins'])

    def test_tiredness_and_joints_use_the_microcycle_window_only(self):
        self.seed('p0', 'Week 1', [('d1', 'completed', 10, 3)])
        self.seed('p1', 'Week 2', [('d1', 'completed', 3, 3), ('d2', 'completed', 1, 3)])
        self.checkin(10, tiredness=4, joint_upper=0, joint_lower=0)  # Week 1, outside Week 2's window
        self.checkin(3, tiredness=1, joint_upper=2, joint_lower=0)
        self.checkin(2, tiredness=2, joint_upper=0, joint_lower=3)
        result = weekly_review.review(self.db, 'p1', today=DAY)
        self.assertEqual(dict(min=1, max=2, word='Moderate'), result['checkins']['tiredness'])
        self.assertEqual(3, result['checkins']['joints']['max'])
        self.assertEqual('High', result['checkins']['joints']['word'])
        self.assertEqual(2, result['checkins']['days_with_checkins'])

    def test_joints_no_flags_when_nothing_is_due(self):
        self.seed('p0', 'Week 1', [('d1', 'completed', 3, 3)])
        self.checkin(3, tiredness=1, joint_upper=0, joint_lower=0)
        result = weekly_review.review(self.db, 'p0', today=DAY)
        self.assertTrue(result['checkins']['joints']['no_flags'])


class StressLabelTests(TestCase):
    """Unit tests of the card's display-only stress label/streak rule over a synthetic pattern_stress_index."""

    def _index(self, latest, median, provisional=False, extra_high=0):
        # `extra_high` prepends that many additional High windows right before the latest one.
        from coaching_stress import PATTERNS

        def bucket(total):
            return {p: dict(total=total, central=total, peripheral=0.) for p in PATTERNS}
        tail = [dict(trained=True, patterns=bucket(median * 2)) for _ in range(extra_high)]
        windows = ([dict(trained=True, patterns=bucket(median))] * (8 - extra_high) + tail +
                   [dict(trained=True, patterns=bucket(latest))])
        return dict(status='available', windows=windows,
                    typical_window={p: dict(median=median, provisional=provisional) for p in PATTERNS})

    def test_provisional_median_hides_the_label(self):
        out = weekly_review._stress_block(self._index(latest=50, median=20, provisional=True))
        self.assertEqual(dict(latest=50, median=20, label=None, high_streak=0, provisional=True), out['push'])

    def test_no_scorable_sessions_marks_every_pattern_provisional(self):
        out = weekly_review._stress_block(dict(status='no_scorable_sessions'))
        self.assertTrue(all(row['provisional'] for row in out.values()))

    def test_high_low_and_normal_labels(self):
        self.assertEqual('High', weekly_review._stress_block(self._index(26, 20))['push']['label'])
        self.assertEqual('Low', weekly_review._stress_block(self._index(14, 20))['push']['label'])
        self.assertEqual('Normal', weekly_review._stress_block(self._index(20, 20))['push']['label'])

    def test_high_streak_of_three_against_the_same_median(self):
        out = weekly_review._stress_block(self._index(latest=50, median=20, extra_high=2))
        self.assertEqual(3, out['push']['high_streak'])

    def test_a_single_high_window_is_not_called_a_streak(self):
        out = weekly_review._stress_block(self._index(latest=50, median=20, extra_high=0))
        self.assertEqual(0, out['push']['high_streak'])


class GapTests(TestCase):
    def test_every_movement_too_new_to_judge(self):
        gaps = weekly_review._gaps(dict(movements=dict(progressing=0, flat=0, declining=0, insufficient_evidence=5)),
                                   dict(status='available', typical_window={'push': dict(provisional=False)}))
        self.assertEqual(['All 5 movements too new to judge'], gaps)

    def test_some_movements_too_new_to_judge(self):
        gaps = weekly_review._gaps(dict(movements=dict(progressing=2, flat=1, declining=0, insufficient_evidence=1)),
                                   dict(status='available', typical_window={'push': dict(provisional=False)}))
        self.assertEqual(['1 movements too new to judge'], gaps)

    def test_usual_stress_range_not_set_yet(self):
        gaps = weekly_review._gaps(dict(movements=dict(progressing=1, flat=0, declining=0, insufficient_evidence=0)),
                                   dict(status='no_scorable_sessions'))
        self.assertEqual(['Usual stress range not set yet'], gaps)
        provisional = weekly_review._gaps(
            dict(movements=dict(progressing=1, flat=0, declining=0, insufficient_evidence=0)),
            dict(status='available', typical_window={'push': dict(provisional=True), 'pull': dict(provisional=True)}))
        self.assertEqual(['Usual stress range not set yet'], provisional)

    def test_no_gaps_when_evidence_is_established(self):
        gaps = weekly_review._gaps(dict(movements=dict(progressing=2, flat=0, declining=0, insufficient_evidence=0)),
                                   dict(status='available', typical_window={'push': dict(provisional=False)}))
        self.assertEqual([], gaps)


class RouteTests(TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.env = patch.dict(os.environ, RACKBOOK_DB_PATH=str(Path(self.temp.name) / 'logging.db'))
        self.env.start()
        self.addCleanup(self.env.stop)
        logger.init_db()
        self.engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.sessions = sessionmaker(bind=self.engine)
        self.db = self.sessions()
        self.addCleanup(self.engine.dispose)
        self.addCleanup(self.db.close)

        import main

        def dependency():
            with self.sessions() as db:
                yield db
        main.app.dependency_overrides[main.get_db] = dependency
        self.addCleanup(main.app.dependency_overrides.clear)
        self.today = patch.object(main, 'local_today', return_value=DAY)
        self.today.start()
        self.addCleanup(self.today.stop)
        self.client = TestClient(main.app)
        with logger.get_db() as conn:
            conn.execute('INSERT INTO mesocycles (id, document) VALUES (?, ?)', ('p0', _document('Week 1', ['d1'])))
            conn.execute('INSERT INTO mesocycle_completions (mesocycle_id, session_id, hevy_workout_id, workout_start) '
                         'VALUES (?, ?, ?, ?)', ('p0', 'd1', 'w0', f'{DAY - timedelta(days=3)}T17:00:00Z'))
            for n in range(1, 4):
                conn.execute('INSERT INTO logged_sets (hevy_workout_id, workout_start, exercise_template_id, '
                             'exercise_title, set_number, set_type, weight_kg, reps, rpe, is_ts) '
                             'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0)',
                             ('w0', f'{DAY - timedelta(days=3)}T17:00:00Z', 'row', 'Row', n, 'normal', 60, 8, 8))

    def test_known_plan_returns_the_card_data(self):
        response = self.client.get('/api/weekly-review/p0')
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual('p0', response.json()['microcycle']['plan_id'])

    def test_unknown_plan_returns_422(self):
        self.assertEqual(422, self.client.get('/api/weekly-review/does-not-exist').status_code)


if __name__ == '__main__':
    import unittest
    unittest.main()
