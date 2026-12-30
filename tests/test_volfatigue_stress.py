"""RPE Load on the Volume · Fatigue chart and the check-in's loads: saved scaling settings are used."""
import unittest
from datetime import date, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import main
from database import AppSetting, Base, ExerciseMapping, WorkoutLog, WorkoutSession


class VolFatigueStressTests(unittest.TestCase):
    day = date(2026, 5, 11)

    def setUp(self):
        self.engine = create_engine('sqlite:///:memory:')
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.addCleanup(self.engine.dispose)
        self.addCleanup(self.db.close)
        self.db.add(ExerciseMapping(
            exercise_title='Squat', pct_quad_dom=1.0, pct_posterior=0.0,
            pct_upper_push=0.0, pct_upper_pull=0.0,
        ))
        self.db.commit()

    def add_session(self, workout_id, modality, rpes=()):
        self.db.add(WorkoutSession(
            hevy_workout_id=workout_id, workout_date=self.day, modality=modality,
            verification_status='verified', srpe=8.0, duration_minutes=30,
        ))
        for number, rpe in enumerate(rpes):
            self.db.add(WorkoutLog(
                date=self.day, workout_id=workout_id, exercise_id='squat',
                exercise_title='Squat', set_number=number, weight_lbs=100.0, reps=5,
                rpe=rpe, is_conditioning=False,
            ))
        self.db.commit()

    def chart_day(self):
        result = main.get_vol_fatigue_summary(self.day.isoformat(), self.day.isoformat(), self.db)
        return result['data'][0]

    def expected(self, **scales):
        scores = main.calculate_stress_scores(self.day, self.db, **scales)
        return round(scores['central'] + scores['peripheral'], 1)

    def test_day_with_two_sessions_is_counted_once(self):
        self.add_session('am', 'strength', rpes=(8.0, 8.0))
        self.add_session('pm', 'cardio')

        row = self.chart_day()

        self.assertEqual(row['session_count'], 2)
        self.assertEqual(row['daily_stress'], self.expected())
        self.assertEqual(row['rolling_stress'], self.expected())

    def test_saved_scaling_settings_are_used(self):
        self.db.add(AppSetting(key='conditioning_stress_scaling_factor', value='10'))
        self.db.add(AppSetting(key='hypertrophy_stress_scaling_factor', value='12'))
        self.add_session('run', 'cardio')
        self.add_session('pump', 'hypertrophy', rpes=(None, None))

        row = self.chart_day()

        saved = self.expected(conditioning_scale=10.0, hyp_scale=12.0)
        self.assertNotEqual(self.expected(), saved)
        self.assertEqual(row['daily_stress'], saved)

    def test_check_in_uses_saved_scaling_settings(self):
        self.db.add(AppSetting(key='conditioning_stress_scaling_factor', value='10'))
        self.db.add(AppSetting(key='hypertrophy_stress_scaling_factor', value='12'))
        self.add_session('run', 'cardio')
        self.add_session('pump', 'hypertrophy', rpes=(None, None))

        result = main.submit_readiness(main.ReadinessInput(
            date=self.day + timedelta(days=1), sore_quad_dom=0, sore_posterior=0,
            sore_upper_push=0, sore_upper_pull=0, sore_arms=0, joint_upper=0,
            joint_lower=0, tiredness=0, perceived_recovery=3,
        ), self.db)

        saved = main.calculate_stress_scores(self.day, self.db, conditioning_scale=10.0, hyp_scale=12.0)
        self.assertEqual(result['central_stress'], saved['central'])
        self.assertEqual(result['peripheral_stress'], saved['peripheral'])


if __name__ == '__main__':
    unittest.main()
