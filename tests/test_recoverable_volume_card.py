"""Dashboard Recoverable volume card rows (#340). Pure helpers and mocks; no real databases."""
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

import muscle_groups
import recoverable_volume as rv

CUTOFF = datetime(2026, 12, 21, 18, tzinfo=timezone.utc)
TIRED = dict(kind='tired', muscles='all_trained')
SORE = dict(kind='soreness', field='sore_quad_dom', rating=3, muscles=('Quads',))


def status_result(states=None, counts=None, days=('2026-12-17', '2026-12-19'), rest=1):
    muscles = {m: dict(hard_sets=0.0, method='rpe_7_plus', credited_sets=0, sets_without_rpe=0)
               for m in muscle_groups.MUSCLE_GROUPS}
    for muscle, (sets, method) in (counts or {}).items():
        muscles[muscle].update(hard_sets=sets, method=method, credited_sets=4)
    state = {m: dict(status='not_enough_data', reason=None, sessions=[]) for m in muscle_groups.MUSCLE_GROUPS}
    state.update(states or {})
    return dict(cutoff=CUTOFF.isoformat(), rest_days_before_cutoff=rest, muscles=state,
                volume=dict(status='ok', muscles=muscles,
                            window=dict(size=4, session_count=len(days), sessions=[dict(id=d, date=d) for d in days])))


def mrv_result(**ranges):
    muscles = {m: dict(range=None, fallback_range=None) for m in muscle_groups.MUSCLE_GROUPS}
    for muscle, value in ranges.items():
        muscles[muscle].update(value)
    return dict(muscles=muscles)


def state(name, *signs_by_day):
    return dict(status=name, reason=None, sessions=[dict(id=d, date=d, signs=s) for d, s in signs_by_day])


class CardRowsTest(unittest.TestCase):
    def test_only_trained_muscles_get_a_row_in_fixed_order(self):
        rows = rv.card_rows(status_result(counts={'Chest': (5.5, 'rpe_7_plus'), 'Quads': (0.0, 'rpe_7_plus')}), mrv_result())
        self.assertEqual([r['muscle'] for r in rows], ['Quads', 'Chest'])
        self.assertEqual(rows[1]['hard_sets'], 5.5)

    def test_signs_are_given_only_near_or_past_the_limit(self):
        days = (('2026-12-17', [TIRED]), ('2026-12-19', [TIRED, SORE]))
        for name, expected in (('past_limit', 2), ('near_limit', 2), ('recovering_fine', 0), ('not_enough_data', 0)):
            with self.subTest(name):
                rows = rv.card_rows(status_result({'Quads': state(name, *days)}, {'Quads': (9.0, 'rpe_7_plus')}), mrv_result())
                self.assertEqual(rows[0]['status'], name)
                self.assertEqual(len(rows[0]['signs']), expected)

    def test_signs_from_before_a_break_are_left_out(self):
        days = ('2026-12-10', '2026-12-19')
        rows = rv.card_rows(status_result({'Quads': state('near_limit', (days[0], [TIRED]), (days[1], [TIRED, SORE]))},
                                          {'Quads': (9.0, 'rpe_7_plus')}, days=days), mrv_result())
        self.assertEqual([s['date'] for s in rows[0]['signs']], ['2026-12-19'])

    def test_a_range_must_be_counted_the_same_way_as_the_row(self):
        mrv = mrv_result(Quads=dict(range=dict(low=9.5, high=12.0, points=2)),
                         Lats=dict(range=dict(low=8.0, high=9.0, points=2)))
        rows = rv.card_rows(status_result(counts={'Quads': (9.0, 'rpe_7_plus'), 'Lats': (9.0, 'all_sets_rpe_missing')}), mrv)
        self.assertEqual(rows[0]['range'], dict(low=9.5, high=12.0))
        self.assertIsNone(rows[1]['range'])

    def test_no_microcycle_has_no_rows(self):
        status = status_result()
        status['volume'] = dict(status='no_microcycle', window=None, muscles={})
        self.assertEqual(rv.card_rows(status, mrv_result()), [])


class CardTest(unittest.TestCase):
    def card(self, status):
        with patch.object(rv, 'recoverable_volume_status', return_value=status) as a, \
             patch.object(rv, 'recoverable_volume_mrv', return_value=mrv_result()) as b:
            result = rv.recoverable_volume_card('db', cutoff=CUTOFF)
        a.assert_called_once_with('db', cutoff=CUTOFF)
        b.assert_called_once_with('db', cutoff=CUTOFF)
        return result

    def test_break_days_are_reported_from_four_rest_days(self):
        self.assertIsNone(self.card(status_result(rest=3))['break_days'])
        self.assertEqual(self.card(status_result(rest=4))['break_days'], 4)
        self.assertIsNone(self.card(status_result(rest=None))['break_days'])

    def test_no_microcycle(self):
        status = status_result()
        status['volume'] = dict(status='no_microcycle', window=None, muscles={})
        result = self.card(status)
        self.assertEqual((result['status'], result['session_count'], result['rows']), ('no_microcycle', None, []))


if __name__ == '__main__':
    unittest.main()
