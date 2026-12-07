"""The Workouts tab lists all history, not just the last 30 days (#234). Temporary SQLite only."""
import unittest
from datetime import date, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main
from database import Base, WorkoutSession


class SessionLogHistoryTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.sessions = sessionmaker(bind=engine)
        self.addCleanup(engine.dispose)
        today = date.today()
        with self.sessions() as db:
            # 3 recent sessions, 60 older ones spread over the last two years.
            for n, age in enumerate([1, 5, 20] + [40 + 10 * i for i in range(60)]):
                db.add(WorkoutSession(hevy_workout_id=f'w{n}', workout_date=today - timedelta(days=age),
                                      workout_title=f'S{n}', modality='strength', verification_status='verified'))
            db.commit()

        def dependency():
            with self.sessions() as db:
                yield db
        main.app.dependency_overrides[main.get_db] = dependency
        self.addCleanup(main.app.dependency_overrides.clear)
        self.client = TestClient(main.app)

    def ids(self, **params):
        return [row['hevy_workout_id'] for row in self.client.get('/api/workout-sessions', params=params).json()]

    def test_default_lists_sessions_older_than_30_days_and_pages_through_all(self):
        first = self.ids(limit=50, offset=0)
        second = self.ids(limit=50, offset=50)
        self.assertEqual(50, len(first))
        self.assertEqual(13, len(second))  # 63 in total: Load More stays until the last page is short
        self.assertEqual(63, len(set(first + second)))
        self.assertEqual(['w0', 'w1', 'w2'], first[:3])  # newest first

    def test_days_and_start_date_still_narrow_the_list(self):
        self.assertEqual(['w0', 'w1', 'w2'], self.ids(days=30))
        since = (date.today() - timedelta(days=6)).isoformat()
        self.assertEqual(['w0', 'w1'], self.ids(start_date=since))

    def test_unreadable_start_date_means_all_history(self):
        self.assertEqual(50, len(self.ids(start_date='not-a-date', limit=50)))


if __name__ == '__main__':
    unittest.main()
