"""Fixing an imported workout: correct a set's weight in the app, and pull one workout fresh from Hevy.
Temporary SQLite only; the Hevy client is mocked and no real account is used."""
import unittest
from datetime import date
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import importer
import main
import workout_corrections
from database import Base, SetWeightOverride, WorkoutLog, WorkoutSession

DAY = date(2026, 12, 6)
LB = 2.20462


def hevy_workout(kg_values, workout_id='w1'):
    return {
        'id': workout_id, 'title': 'KBR1.4.4', 'start_time': '2026-12-06T15:00:00+00:00',
        'end_time': '2026-12-06T16:00:00+00:00',
        'exercises': [{'exercise_template_id': 'curl', 'title': 'Curl', 'sets': [
            {'index': i, 'type': 'normal', 'weight_kg': kg, 'reps': 15, 'rpe': 8} for i, kg in enumerate(kg_values)]}],
    }


class FakeClient:
    def __init__(self, workout):
        self.workout = workout
        self.asked = []

    def __call__(self, api_key=None):
        return self

    def get_workout(self, workout_id):
        self.asked.append(workout_id)
        return self.workout


class WorkoutCorrectionTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.sessions = sessionmaker(bind=self.engine)
        self.db = self.sessions()
        self.addCleanup(self.engine.dispose)
        self.addCleanup(self.db.close)

        def dependency():
            with self.sessions() as db:
                yield db
        main.app.dependency_overrides[main.get_db] = dependency
        self.addCleanup(main.app.dependency_overrides.clear)
        self.client = TestClient(main.app)
        self.import_workout(hevy_workout([10, 15, 20]))

    def import_workout(self, workout, source='hevy'):
        with self.sessions() as db:
            db.info[importer._IMPORT_CONTEXT_KEY] = {
                'client': None, 'auto_verify_confidence_threshold': 0.8, 'exercise_conditioning_cache': {},
                'stats': {'new_sets': 0, 'skipped_workouts_missing_date': 0}}
            importer.apply_workout(db, workout, {}, workout_key=workout['id'], source=source)
            db.commit()

    def sets(self):
        with self.sessions() as db:
            return [(r.id, r.weight_lbs) for r in db.query(WorkoutLog).order_by(WorkoutLog.id)]

    def put_weight(self, log_id, weight):
        return self.client.put(f'/api/workout-sessions/w1/sets/{log_id}/weight', json={'weight_lbs': weight})

    def test_the_wrong_weights_are_what_hevy_held_in_kg(self):
        self.assertEqual([22.05, 33.07, 44.09], [w for _, w in self.sets()])

    def test_correcting_a_set_changes_its_weight_and_estimated_1rm_and_is_in_the_detail(self):
        log_id = self.sets()[0][0]
        response = self.put_weight(log_id, 10)
        self.assertEqual(200, response.status_code)
        self.assertEqual(10.0, self.sets()[0][1])
        detail = self.client.get('/api/workout-sessions/w1').json()
        self.assertEqual([10.0, 33.07, 44.09], [s['weight_lbs'] for s in detail['sets']])
        self.assertEqual(log_id, detail['sets'][0]['id'])

    def test_a_correction_survives_a_reimport_while_hevy_is_unchanged(self):
        self.put_weight(self.sets()[0][0], 10)
        self.import_workout(hevy_workout([10, 15, 20]))
        self.assertEqual([10.0, 33.07, 44.09], [w for _, w in self.sets()])

    def test_hevy_being_corrected_later_replaces_the_app_correction(self):
        self.put_weight(self.sets()[0][0], 10)
        self.import_workout(hevy_workout([4.54, 15, 20]))   # 10 lbs typed into Hevy as lbs
        self.assertEqual([10.01, 33.07, 44.09], [w for _, w in self.sets()])
        with self.sessions() as db:
            self.assertEqual(0, db.query(SetWeightOverride).count())

    def test_correcting_twice_keeps_the_original_hevy_weight_for_comparison(self):
        log_id = self.sets()[0][0]
        self.put_weight(log_id, 10)
        self.put_weight(log_id, 11)
        with self.sessions() as db:
            rows = db.query(SetWeightOverride).all()
            self.assertEqual(1, len(rows))
            self.assertAlmostEqual(10.0, rows[0].source_weight_kg, places=2)
            self.assertEqual(11.0, rows[0].weight_lbs)

    def test_a_bad_weight_a_missing_set_and_an_unknown_workout_are_refused(self):
        log_id = self.sets()[0][0]
        self.assertEqual(422, self.put_weight(log_id, 0).status_code)
        self.assertEqual(422, self.put_weight(log_id, 5000).status_code)
        self.assertEqual(404, self.put_weight(99999, 10).status_code)
        self.assertEqual(404, self.client.put('/api/workout-sessions/nope/sets/1/weight', json={'weight_lbs': 10}).status_code)
        self.assertEqual([22.05, 33.07, 44.09], [w for _, w in self.sets()])

    def test_a_workout_saved_in_the_app_is_not_edited_here(self):
        with self.sessions() as db:
            db.query(WorkoutSession).filter(WorkoutSession.hevy_workout_id == 'w1').update({'source': 'app'})
            db.commit()
        response = self.put_weight(self.sets()[0][0], 10)
        self.assertEqual(409, response.status_code)
        self.assertEqual([22.05, 33.07, 44.09], [w for _, w in self.sets()])

    def test_pulling_from_hevy_applies_the_corrected_weights(self):
        fake = FakeClient(hevy_workout([4.54, 6.8, 9.07]))
        with patch.object(workout_corrections, 'HevyClient', fake), \
                patch.object(main, '_get_db_api_key', return_value='test-key'):
            response = self.client.post('/api/workout-sessions/w1/refresh-from-hevy')
        self.assertEqual(200, response.status_code)
        self.assertTrue(response.json()['changed'])
        self.assertEqual(['w1'], fake.asked)
        self.assertEqual([10.01, 14.99, 20.0], [round(w, 2) for _, w in self.sets()])

    def test_pulling_says_so_when_hevy_still_holds_the_same_numbers(self):
        fake = FakeClient(hevy_workout([10, 15, 20]))
        with patch.object(workout_corrections, 'HevyClient', fake), \
                patch.object(main, '_get_db_api_key', return_value='test-key'):
            response = self.client.post('/api/workout-sessions/w1/refresh-from-hevy')
        self.assertFalse(response.json()['changed'])
        self.assertIn('still holds', response.json()['message'])

    def test_pulling_a_workout_hevy_no_longer_has_is_a_clear_404(self):
        with patch.object(workout_corrections, 'HevyClient', FakeClient(None)), \
                patch.object(main, '_get_db_api_key', return_value='test-key'):
            response = self.client.post('/api/workout-sessions/w1/refresh-from-hevy')
        self.assertEqual(404, response.status_code)
        self.assertEqual([22.05, 33.07, 44.09], [w for _, w in self.sets()])


if __name__ == '__main__':
    unittest.main()
