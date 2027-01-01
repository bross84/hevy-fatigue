"""Bodyweight sets in the training stress index (#394). Pure: no database or network access."""
from copy import deepcopy
from datetime import datetime, timezone
import unittest
from unittest.mock import patch

from training import stress_index as stress
from training.bodyweight_stress import MAX_AGE_DAYS, prepare
from training.strength_score import smooth_body_weight

LB = 2.20462
AT = '2026-10-15T17:00:00Z'
NOW = datetime(2026, 10, 17, 12, tzinfo=timezone.utc)


def weighed(*dates, lb=180):
    return smooth_body_weight([{'date': d, 'weight_kg': lb / LB} for d in dates])


def S(lb=None, reps=8, rpe=8):
    return {'weight_kg': None if lb is None else lb / LB, 'reps': reps, 'rpe': rpe, 'type': 'normal'}


def run(sets, kind, smoothed=None, start=AT):
    return prepare(sets, kind, weighed('2026-10-10') if smoothed is None else smoothed, start=start)


def loads(sets):
    return [None if s['weight_kg'] is None else round(s['weight_kg'] * LB, 4) for s in sets]


class TableTests(unittest.TestCase):
    def check(self, given, kind, expected_loads, total, smoothed=None, **counts):
        out = run(given, kind, smoothed)
        self.assertEqual(expected_loads, loads(out))
        score = stress.session_score(out)
        self.assertAlmostEqual(total, score['total'], places=4)
        for key, value in counts.items():
            self.assertEqual(value, score[key], key)

    def test_added_uses_body_weight_plus_the_logged_weight(self):
        self.check([S(20, 5), S()], 'added', [200, 180], 1.5936)

    def test_added_without_weigh_ins_is_reps_and_rpe_alone(self):
        self.check([S(20, 5), S()], 'added', [None, None], 1.6270, smoothed=[])

    def test_assisted_subtracts_the_logged_weight(self):
        self.check([S(40), S(20)], 'assisted', [140, 160], 1.2953)

    def test_assisted_without_a_weight_or_at_body_weight(self):
        self.check([S(rpe=10)], 'assisted', [None], 1.3203)
        self.check([S(200, rpe=10)], 'assisted', [None], 1.3203)

    def test_partial_ignores_any_weight(self):
        self.check([S(reps=20)] * 3, 'partial', [None] * 3, 1.7625)
        self.check([S(45, reps=20)] * 3, 'partial', [None] * 3, 1.7625)

    def test_a_bodyweight_set_with_no_rpe_adds_nothing(self):
        self.check([S(rpe=None)] * 3, 'added', [180] * 3, 0, unrated_sets=3, skipped_sets=0, sets=0,
                   estimated_sets=0)

    def test_unusable_bodyweight_sets_are_still_skipped(self):
        self.check([S(reps=None)], 'partial', [None], 0, skipped_sets=1, unrated_sets=0)
        self.check([S(reps=60)], 'partial', [None], 0, skipped_sets=1, unrated_sets=0)

    def test_another_exercise_keeps_the_same_list(self):
        sets = [S(100, 5)]
        self.assertIs(sets, run(sets, None))

    def test_contributions_carry_unrated_sets(self):
        total, rows = stress.score_session_sets(run([S(rpe=None), S()], 'added'))
        self.assertIsNone(rows[0])
        self.assertEqual(0, rows[1]['unrated_sets'])
        self.assertEqual(1, total['unrated_sets'])


class WeighInTests(unittest.TestCase):
    def load(self, dates, start=AT):
        return loads(run([S()], 'added', weighed(*dates), start))[0]

    def test_fifteen_days_and_no_later_weigh_in(self):
        self.assertEqual(15, MAX_AGE_DAYS)
        self.assertEqual(180, self.load(['2026-09-30']))
        self.assertIsNone(self.load(['2026-09-29']))
        self.assertIsNone(self.load(['2026-10-16']))

    def test_an_evening_workout_uses_its_local_day(self):
        with patch.dict('os.environ', {'TZ': 'America/New_York'}):
            self.assertEqual(180, self.load(['2026-09-30'], '2026-10-16T02:00:00Z'))
            self.assertIsNone(self.load(['2026-10-16'], '2026-10-16T02:00:00Z'))

    def test_a_sets_own_start_time_wins_and_the_input_is_not_changed(self):
        sets = [{**S(20), 'workout_start_time': AT}]
        before = deepcopy(sets)
        out = run(sets, 'added', start='2027-03-01T00:00:00Z')
        self.assertEqual([200], loads(out))
        self.assertEqual(before, sets)
        self.assertTrue(out[0]['bodyweight'])


class HistoryTests(unittest.TestCase):
    WEIGHED = weighed('2026-09-10', '2026-10-10')

    def session(self, key, at, sets, kind):
        return prepare([{**s, 'workout_id': key, 'workout_start_time': at} for s in sets], kind, self.WEIGHED)

    def scores(self, entries):
        return {r['workout_id']: r for r in stress.build_dashboard(entries, now=NOW, days=0)['sessions']}

    def test_a_heavier_earlier_session_lowers_a_later_one(self):
        later = self.session('later', AT, [S(None, 5)], 'added')
        earlier = self.session('early', '2026-09-15T17:00:00Z', [S(90, 5)], 'added')
        self.assertLess(self.scores(earlier + later)['later']['score']['total'],
                        self.scores(later)['later']['score']['total'])

    def test_a_reps_and_rpe_session_never_sets_a_reference(self):
        later = self.session('later', AT, [S(None, 5)], 'added')
        earlier = self.session('early', '2026-09-15T17:00:00Z', [S(None, 3, 10)], 'partial')
        self.assertIsNone(stress.session_e1rm(earlier))
        self.assertEqual(self.scores(later)['later']['score'], self.scores(earlier + later)['later']['score'])

    def test_a_session_of_only_unrated_sets_is_listed_but_not_typical(self):
        rated = self.session('rated', '2026-10-01T17:00:00Z', [S()], 'added')
        unrated = self.session('unrated', AT, [S(rpe=None)], 'added')
        result = stress.build_dashboard(rated + unrated, now=NOW, days=0)
        row = result['sessions'][-1]
        self.assertEqual(('unrated', 'no_sets', 1), (row['workout_id'], row['status'], row['score']['unrated_sets']))
        alone = stress.build_dashboard(rated, now=NOW, days=0)['current']
        self.assertEqual(alone['window'], result['current']['window'])
        self.assertEqual(1, result['current']['rolling_28']['unrated_sets'])


if __name__ == '__main__':
    unittest.main()
