"""MRV range per muscle group: turning points and the lowest-to-highest hard-set range (#191/#338).

Mostly pure tests on mrv_ranges with plain dicts, plus a loader test with temporary SQLite only.
No Hevy client or AI provider is called, and no real database is touched."""
from datetime import date, datetime, timedelta, timezone
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import muscle_groups
import recoverable_volume
from database import Base, DailyReadiness, ExerciseMapping
from rackbook import database as logger
from rackbook import mesocycles

mrv_ranges = recoverable_volume.mrv_ranges


# ── Helpers ──────────────────────────────────────────────────────────────────────────────

def raw_set(exercise_id, rpe, title=None, weight_kg=100.0, reps=5, role='working', conditioning=False,
            rpe_source='entered'):
    return dict(exercise_id=exercise_id, title=title or exercise_id, actual_rpe=rpe, role=role,
                conditioning=conditioning, rpe_source=rpe_source, weight_kg=weight_kg, reps=reps)


def raw_session(identity, day, start, entries):
    return dict(id=identity, date=str(day), start_time=start, sets=entries)


def session_at(identity, day, hour, sets):
    return raw_session(identity, day, f'{day}T{hour:02d}:00:00Z', sets)


def credit_map(mapping):
    return lambda title: mapping.get(title, {})


class TZTestCase(unittest.TestCase):
    def setUp(self):
        self.tz = patch.dict(os.environ, TZ='UTC')
        self.tz.start()
        self.addCleanup(self.tz.stop)


# ── Turning points and the range they give ──────────────────────────────────────────────

class TurningPointTests(TZTestCase):
    def test_first_turning_point_is_one_point_with_no_range_yet(self):
        credit_for = credit_map({'Squat': {'Quads': 1.0}})
        lead = session_at('lead', date(2026, 1, 1), 12, [raw_set('sq', 5.0, title='Squat')])
        turn = session_at('turn', date(2026, 1, 2), 12, [raw_set('sq', 8.0, title='Squat')] * 3)
        checkins = {date(2026, 1, 1): dict(tiredness=3),
                    date(2026, 1, 2): dict(tiredness=3, sore_quad_dom=3)}
        cutoff = datetime(2026, 1, 10, tzinfo=timezone.utc)
        result = mrv_ranges([lead, turn], credit_for, cutoff, 2, checkins, {}, [])
        quads = result['muscles']['Quads']
        self.assertEqual(1, len(quads['turning_points']))
        point = quads['turning_points'][0]
        self.assertEqual('turn', point['session_id'])
        self.assertEqual(3.0, point['hard_sets'])
        self.assertEqual('rpe_7_plus', point['method'])
        self.assertIsNone(quads['range'])
        self.assertIsNone(quads['fallback_range'])
        self.assertEqual('not_enough_data', quads['status'])
        self.assertEqual('fewer_than_2_turning_points', quads['reason'])

    def test_second_turning_point_gives_a_range_in_half_set_steps(self):
        credit_for = credit_map({'Squat': {'Quads': 1.0}, 'Good Morning': {'Quads': 0.5}})
        s0 = session_at('s0', date(2026, 1, 1), 12, [raw_set('sq', 5.0, title='Squat')])
        s1 = session_at('s1', date(2026, 1, 2), 12,
                         [raw_set('sq', 8.0, title='Squat')] * 9 + [raw_set('gm', 8.0, title='Good Morning')])
        s2 = session_at('s2', date(2026, 1, 3), 12, [raw_set('sq', 5.0, title='Squat')])
        s3 = session_at('s3', date(2026, 1, 4), 12, [raw_set('sq', 8.0, title='Squat')] * 12)
        checkins = {
            date(2026, 1, 1): dict(tiredness=3),
            date(2026, 1, 2): dict(tiredness=3, sore_quad_dom=3),
            date(2026, 1, 3): dict(tiredness=3),
            date(2026, 1, 4): dict(tiredness=3, sore_quad_dom=3),
        }
        cutoff = datetime(2026, 1, 10, tzinfo=timezone.utc)
        result = mrv_ranges([s0, s1, s2, s3], credit_for, cutoff, 2, checkins, {}, [])
        quads = result['muscles']['Quads']
        self.assertEqual(['s1', 's3'], [p['session_id'] for p in quads['turning_points']])
        self.assertEqual([9.5, 12.0], [p['hard_sets'] for p in quads['turning_points']])
        self.assertEqual(dict(low=9.5, high=12.0, points=2), quads['range'])
        self.assertEqual('range', quads['status'])
        self.assertIsNone(quads['reason'])

    def test_repeated_past_counts_once_then_an_interruption_lets_past_count_again(self):
        credit_for = credit_map({'Squat': {'Quads': 1.0}})
        days = [date(2026, 2, 1) + timedelta(days=i) for i in range(6)]
        sessions = [session_at(f's{i}', d, 12, [raw_set('sq', 8.0, title='Squat')]) for i, d in enumerate(days)]
        checkins = {
            days[0]: dict(tiredness=3),
            days[1]: dict(tiredness=3, sore_quad_dom=3),
            days[2]: dict(tiredness=3, sore_quad_dom=3),
            days[3]: dict(tiredness=3, sore_quad_dom=3),
            days[4]: dict(tiredness=3),
            days[5]: dict(tiredness=3, sore_quad_dom=3),
        }
        cutoff = datetime(2026, 2, 20, tzinfo=timezone.utc)
        result = mrv_ranges(sessions, credit_for, cutoff, 2, checkins, {}, [])
        ids = [p['session_id'] for p in result['muscles']['Quads']['turning_points']]
        # s1, s2 and s3 are all "Past" in a row (the chain counts once, at s1); s4 drops to
        # Near your limit; s5 is "Past" again, a second, separate turning point.
        self.assertEqual(['s1', 's5'], ids)

    def test_fallback_counted_points_are_kept_separate_from_the_main_range(self):
        credit_for = credit_map({'RDL': {'Hamstrings': 1.0}})
        days = [date(2026, 3, 1) + timedelta(days=i) for i in range(11)]
        fill = raw_set('rdl', 5.0, title='RDL')  # entered but not hard, so it never adds to any count
        # lead (1 sign), turn (2 signs, a point), dip (0 signs) - repeated, alternating which
        # turn sessions have RPE entered (rpe_7_plus) and which are missing it (fallback).
        sets_by_day = {
            0: [fill],                                                    # lead
            1: [raw_set('rdl', 8.0, title='RDL')] * 2,                    # turn, rpe entered -> point A: 2.0
            2: [fill],                                                    # dip
            3: [fill],                                                    # lead
            4: [raw_set('rdl', 8.0, title='RDL')] * 3,                    # turn, rpe entered -> point B: 3.0
            5: [fill],                                                    # dip
            6: [fill],                                                    # lead
            7: [raw_set('rdl', None, title='RDL')] * 3,                   # turn, rpe missing -> point C: 4.0
            8: [fill],                                                    # dip
            9: [fill],                                                    # lead
            10: [raw_set('rdl', None, title='RDL')] * 5,                  # turn, rpe missing -> point D: 6.0
        }
        kinds_by_day = {0: 1, 1: 2, 2: 0, 3: 1, 4: 2, 5: 0, 6: 1, 7: 2, 8: 0, 9: 1, 10: 2}
        sessions, checkins = [], {}
        for i, d in enumerate(days):
            sessions.append(session_at(f's{i}', d, 12, sets_by_day[i]))
            kinds = kinds_by_day[i]
            if kinds == 0:
                checkins[d] = dict(tiredness=1)
            elif kinds == 1:
                checkins[d] = dict(tiredness=3)
            else:
                checkins[d] = dict(tiredness=3, sore_posterior=3)
        cutoff = datetime(2026, 3, 20, tzinfo=timezone.utc)
        result = mrv_ranges(sessions, credit_for, cutoff, 2, checkins, {}, [])
        hams = result['muscles']['Hamstrings']
        self.assertEqual(['s1', 's4', 's7', 's10'], [p['session_id'] for p in hams['turning_points']])
        self.assertEqual([2.0, 3.0, 4.0, 6.0], [p['hard_sets'] for p in hams['turning_points']])
        self.assertEqual(['rpe_7_plus', 'rpe_7_plus', 'all_sets_rpe_missing', 'all_sets_rpe_missing'],
                          [p['method'] for p in hams['turning_points']])
        self.assertEqual(dict(low=2.0, high=3.0, points=2), hams['range'])
        self.assertEqual(dict(low=4.0, high=6.0, points=2), hams['fallback_range'])

    def test_turning_points_older_than_12_months_are_ignored(self):
        credit_for = credit_map({'Squat': {'Quads': 1.0}})
        cutoff = datetime(2027, 6, 1, tzinfo=timezone.utc)
        today = date(2027, 6, 1)
        old_lead_day = today - timedelta(days=401)
        old_turn_day = today - timedelta(days=400)
        recent_lead_day = today - timedelta(days=301)
        recent_turn_day = today - timedelta(days=300)
        sessions = [
            session_at('old_lead', old_lead_day, 12, [raw_set('sq', 8.0, title='Squat')]),
            session_at('old_turn', old_turn_day, 12, [raw_set('sq', 8.0, title='Squat')] * 4),
            session_at('recent_lead', recent_lead_day, 12, [raw_set('sq', 8.0, title='Squat')]),
            session_at('recent_turn', recent_turn_day, 12, [raw_set('sq', 8.0, title='Squat')] * 6),
        ]
        checkins = {
            old_lead_day: dict(tiredness=3),
            old_turn_day: dict(tiredness=3, sore_quad_dom=3),
            recent_lead_day: dict(tiredness=3),
            recent_turn_day: dict(tiredness=3, sore_quad_dom=3),
        }
        result = mrv_ranges(sessions, credit_for, cutoff, 2, checkins, {}, [])
        ids = [p['session_id'] for p in result['muscles']['Quads']['turning_points']]
        self.assertEqual(['recent_turn'], ids)

    def test_adding_a_later_session_does_not_change_an_earlier_point(self):
        credit_for = credit_map({'Squat': {'Quads': 1.0}})
        lead = session_at('lead', date(2026, 4, 1), 12, [raw_set('sq', 5.0, title='Squat')])
        turn = session_at('turn', date(2026, 4, 2), 12, [raw_set('sq', 8.0, title='Squat')] * 4)
        checkins = {
            date(2026, 4, 1): dict(tiredness=3),
            date(2026, 4, 2): dict(tiredness=3, sore_quad_dom=3),
            date(2026, 4, 3): dict(tiredness=3, sore_quad_dom=3),
        }
        cutoff = datetime(2026, 4, 10, tzinfo=timezone.utc)
        before = mrv_ranges([lead, turn], credit_for, cutoff, 2, checkins, {}, [])
        later = session_at('later', date(2026, 4, 3), 12, [raw_set('sq', 8.0, title='Squat')] * 20)
        after = mrv_ranges([lead, turn, later], credit_for, cutoff, 2, checkins, {}, [])
        self.assertEqual(before['muscles']['Quads']['turning_points'], after['muscles']['Quads']['turning_points'])

    def test_untrained_muscle_never_gets_a_point_and_missing_start_time_is_skipped(self):
        credit_for = credit_map({'Squat': {'Quads': 1.0}, 'Bench': {'Chest': 1.0}})
        lead = session_at('lead', date(2026, 5, 1), 12, [raw_set('sq', 5.0, title='Squat')])
        no_start = raw_session('no_start', date(2026, 5, 2), None, [raw_set('sq', 8.0, title='Squat')] * 4)
        turn = session_at('turn', date(2026, 5, 3), 12,
                           [raw_set('sq', 8.0, title='Squat')] * 2 + [raw_set('bn', 8.0, title='Bench')] * 3)
        checkins = {
            date(2026, 5, 1): dict(tiredness=3),
            date(2026, 5, 2): dict(tiredness=3),
            date(2026, 5, 3): dict(tiredness=3, sore_quad_dom=3, sore_upper_push=3),
        }
        cutoff = datetime(2026, 5, 10, tzinfo=timezone.utc)
        result = mrv_ranges([lead, no_start, turn], credit_for, cutoff, 2, checkins, {}, [])
        quads_ids = [p['session_id'] for p in result['muscles']['Quads']['turning_points']]
        self.assertEqual(['turn'], quads_ids)
        self.assertNotIn('no_start', quads_ids)
        # Bench (Chest) is only trained once (in 'turn'); with no second Chest session it can
        # never have a status at all, let alone a turning point.
        self.assertEqual([], result['muscles']['Chest']['turning_points'])

    def test_no_microcycle_gives_not_enough_data_for_every_muscle(self):
        result = mrv_ranges([], credit_map({}), datetime(2026, 1, 1, tzinfo=timezone.utc), None, {}, {}, [])
        for muscle in muscle_groups.MUSCLE_GROUPS:
            m = result['muscles'][muscle]
            self.assertEqual('not_enough_data', m['status'])
            self.assertEqual('no_microcycle', m['reason'])
            self.assertEqual([], m['turning_points'])
            self.assertIsNone(m['range'])
            self.assertIsNone(m['fallback_range'])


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

    def activate_plan(self, days):
        sessions = [dict(id=f'd{i}', name=f'Day {i}') for i in range(days)]
        data = mesocycles.PlanInput.model_validate(dict(name='Test', weeks=[dict(name='Week 1', sessions=sessions)]))
        mesocycles.activate(mesocycles.save_plan(data)['id'])

    def test_loader_returns_version_all_muscles_and_a_turning_point_from_seeded_data(self):
        day0, day1 = date(2026, 9, 1), date(2026, 9, 2)
        self.exact('w0', day0, rpe=8)
        self.exact('w1', day1, rpe=8)
        self.db.add(ExerciseMapping(exercise_title='Squat', pct_m_quads=1.0))
        self.db.add(DailyReadiness(date=day0, tiredness=3))
        self.db.add(DailyReadiness(date=day1, tiredness=3, sore_quad_dom=3))
        self.db.commit()
        self.activate_plan(2)

        result = recoverable_volume.recoverable_volume_mrv(self.db, cutoff=datetime(2026, 9, 10, tzinfo=timezone.utc))
        self.assertEqual(recoverable_volume.MRV_VERSION, result['model_version'])
        self.assertEqual(set(muscle_groups.MUSCLE_GROUPS), set(result['muscles']))
        self.assertEqual(['w1'], [p['session_id'] for p in result['muscles']['Quads']['turning_points']])


# ── Lifts behind a range (#358) ──────────────────────────────────────────────────────────

class RangeLiftTests(TZTestCase):
    CREDIT = {'Squat': {'Quads': 1.0, 'Glutes': 0.5}, 'Press': {'Quads': 1.0}, 'Lunge': {'Quads': 0.5}}

    def run_history(self, sessions, checkins):
        cutoff = datetime(2026, 2, 1, tzinfo=timezone.utc)
        return mrv_ranges(sessions, credit_map(self.CREDIT), cutoff, 2, checkins, {}, [])['muscles']

    def history(self, rpe):
        """Two turning points: the first squat-heavy, the second on the press."""
        tired, past = dict(tiredness=3), dict(tiredness=3, sore_quad_dom=3)
        squat = raw_set('sq', rpe, title='Squat')
        press = raw_set('lp', rpe, title='Press')
        lunge = raw_set('lu', rpe, title='Lunge')
        days = [date(2026, 1, d) for d in (1, 2, 4, 5, 6, 7)]
        sets = [[squat], [squat, squat, press, lunge], [squat], [squat], [press], [press, press]]
        sessions = [session_at(f's{i}', d, 12, x) for i, (d, x) in enumerate(zip(days, sets))]
        checkins = dict(zip(days, (tired, past, {}, {}, tired, past)))
        return sessions, checkins

    def test_turning_points_and_ranges_keep_the_main_lifts_without_repeats(self):
        muscles = self.run_history(*self.history(8.0))
        quads = muscles['Quads']
        first = quads['turning_points'][0]['lifts']
        self.assertEqual([(x['exercise_id'], x['title'], x['hard_sets']) for x in first],
                         [('sq', 'Squat', 3.0), ('lp', 'Press', 1.0)])  # half-credit Lunge left out
        self.assertEqual(quads['range_lifts'], [dict(exercise_id='sq', title='Squat'),
                                                dict(exercise_id='lp', title='Press')])
        self.assertEqual(quads['fallback_range_lifts'], [])
        self.assertEqual(set(quads['range']), {'low', 'high', 'points'})
        self.assertEqual(muscles['Glutes']['range_lifts'], [])  # no lift gives it a full set

    def test_the_two_counting_methods_are_never_mixed(self):
        quads = self.run_history(*self.history(None))['Quads']
        self.assertIsNone(quads['range'])
        self.assertEqual(quads['range_lifts'], [])
        self.assertEqual([x['exercise_id'] for x in quads['fallback_range_lifts']], ['sq', 'lp'])

    def test_a_card_row_names_the_lifts_of_its_own_range(self):
        muscles = self.run_history(*self.history(8.0))
        volume = {m: dict(hard_sets=4.0, method='rpe_7_plus', credited_sets=4 if m == 'Quads' else 0)
                  for m in muscle_groups.MUSCLE_GROUPS}
        status = dict(volume=dict(status='ok', muscles=volume, window=dict(sessions=[])),
                      muscles={'Quads': dict(status='recovering_fine', sessions=[])})
        row = recoverable_volume.card_rows(status, dict(muscles=muscles))[0]
        self.assertEqual(row['range_lifts'], ['Squat', 'Press'])


# ── Speed ────────────────────────────────────────────────────────────────────────────────

class SpeedTests(TZTestCase):
    def test_160_sessions_over_about_a_year_finish_quickly(self):
        credit_for = credit_map({'Squat': {'Quads': 1.0}})
        cutoff = datetime(2026, 12, 20, tzinfo=timezone.utc)
        n = 160
        start_day = date(2026, 12, 20) - timedelta(days=2 * n)
        sessions, checkins = [], {}
        for i in range(n):
            day = start_day + timedelta(days=2 * i)
            sessions.append(session_at(f's{i}', day, 12, [raw_set('sq', 8.0, title='Squat')] * 3))
            checkins[day] = dict(tiredness=3, sore_quad_dom=3) if i % 5 == 0 else dict(tiredness=1)
        started = time.perf_counter()
        result = mrv_ranges(sessions, credit_for, cutoff, 2, checkins, {}, [])
        elapsed = time.perf_counter() - started
        print(f'\n160-session MRV replay took {elapsed:.3f}s', flush=True)
        self.assertEqual(set(muscle_groups.MUSCLE_GROUPS), set(result['muscles']))


if __name__ == '__main__':
    unittest.main()
