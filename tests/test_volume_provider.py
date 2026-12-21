"""The #339 session-advice provider: pick_main_muscle, the short status cache, and the
training_integration.enable() wiring. No real databases: database.SessionLocal,
recoverable_volume.credit_lookup and recoverable_volume.recoverable_volume_status are
patched out."""
from datetime import datetime, timezone
import unittest
from unittest.mock import patch

import recoverable_volume


def muscle(status):
    return dict(status=status, reason=None, sessions=[])


class PickMainMuscleTests(unittest.TestCase):
    def test_one_main_muscle_returns_its_status(self):
        status_result = dict(cutoff='c', muscles={'Quads': muscle('near_limit'), 'Hamstrings': muscle('past_limit')})
        result = recoverable_volume.pick_main_muscle({'Quads': 1.0, 'Hamstrings': 0.5}, status_result)
        self.assertEqual(result['status'], 'available')
        self.assertEqual(result['main_muscles'], ['Quads'])
        self.assertEqual(result['muscle'], 'Quads')
        self.assertEqual(result['muscle_status'], 'near_limit')
        self.assertEqual(result['cutoff'], 'c')

    def test_tie_picks_the_worse_status(self):
        status_result = dict(cutoff='c', muscles={'Quads': muscle('near_limit'), 'Glutes': muscle('recovering_fine')})
        result = recoverable_volume.pick_main_muscle({'Quads': 1.0, 'Glutes': 1.0}, status_result)
        self.assertEqual(result['muscle'], 'Quads')
        self.assertEqual(result['muscle_status'], 'near_limit')
        self.assertEqual(set(result['statuses']), {'Quads', 'Glutes'})

    def test_tie_on_equal_status_keeps_muscle_groups_order(self):
        status_result = dict(cutoff='c', muscles={'Quads': muscle('near_limit'), 'Glutes': muscle('near_limit')})
        result = recoverable_volume.pick_main_muscle({'Quads': 1.0, 'Glutes': 1.0}, status_result)
        self.assertEqual(result['muscle'], 'Quads')

    def test_half_credit_muscle_is_ignored(self):
        status_result = dict(cutoff='c', muscles={'Quads': muscle('recovering_fine'), 'Glutes': muscle('past_limit')})
        result = recoverable_volume.pick_main_muscle({'Quads': 1.0, 'Glutes': 0.5}, status_result)
        self.assertEqual(result['main_muscles'], ['Quads'])
        self.assertEqual(result['muscle_status'], 'recovering_fine')

    def test_no_credit_gives_no_main_muscle(self):
        self.assertEqual(recoverable_volume.pick_main_muscle({}, None)['status'], 'no_main_muscle')
        self.assertEqual(recoverable_volume.pick_main_muscle(None, None)['status'], 'no_main_muscle')


class MainMuscleStatusCacheTests(unittest.TestCase):
    def setUp(self):
        recoverable_volume._STATUS_CACHE.clear()
        self.addCleanup(recoverable_volume._STATUS_CACHE.clear)

    def test_same_cutoff_loads_history_once(self):
        with patch('database.SessionLocal'), \
             patch.object(recoverable_volume, 'credit_lookup', return_value=lambda title: {'Quads': 1.0}), \
             patch.object(recoverable_volume, 'recoverable_volume_status',
                           return_value=dict(cutoff='c', muscles={'Quads': muscle('near_limit')})) as mock_status:
            cutoff = datetime(2026, 1, 1, tzinfo=timezone.utc)
            recoverable_volume.main_muscle_status('Squat', cutoff)
            recoverable_volume.main_muscle_status('Squat', cutoff)
            self.assertEqual(mock_status.call_count, 1)

    def test_a_different_cutoff_loads_again(self):
        with patch('database.SessionLocal'), \
             patch.object(recoverable_volume, 'credit_lookup', return_value=lambda title: {'Quads': 1.0}), \
             patch.object(recoverable_volume, 'recoverable_volume_status',
                           return_value=dict(cutoff='c', muscles={'Quads': muscle('near_limit')})) as mock_status:
            recoverable_volume.main_muscle_status('Squat', datetime(2026, 1, 1, tzinfo=timezone.utc))
            recoverable_volume.main_muscle_status('Squat', datetime(2026, 1, 2, tzinfo=timezone.utc))
            self.assertEqual(mock_status.call_count, 2)

    def test_no_credit_skips_the_status_load(self):
        with patch('database.SessionLocal'), \
             patch.object(recoverable_volume, 'credit_lookup', return_value=lambda title: {}), \
             patch.object(recoverable_volume, 'recoverable_volume_status') as mock_status:
            result = recoverable_volume.main_muscle_status('Conditioning drill', datetime(2026, 1, 1, tzinfo=timezone.utc))
            self.assertEqual(result['status'], 'no_main_muscle')
            mock_status.assert_not_called()


class EnableRegistersVolumeProviderTests(unittest.TestCase):
    def test_enable_registers_recoverable_volume_with_session_advice(self):
        import training_integration
        from rackbook import host_reader, session_advice
        saved = (training_integration._host_started, host_reader._provider, session_advice._volume_provider)

        def restore():
            training_integration._host_started, host_reader._provider, session_advice._volume_provider = saved
        self.addCleanup(restore)
        training_integration.enable()
        self.assertIs(session_advice._volume_provider, recoverable_volume)


if __name__ == '__main__':
    unittest.main()
