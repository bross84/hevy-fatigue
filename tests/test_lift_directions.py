"""Which way each lift is going, for the weekly call's limit-finding sets (#358). Temporary SQLite only."""
import os
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import coaching
from database import Base
from rackbook import database as logger

TODAY = date(2026, 12, 20)


class LiftDirectionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = patch.dict(os.environ, RACKBOOK_DB_PATH=str(Path(temp.name) / 'logging.db'), TZ='UTC')
        env.start()
        self.addCleanup(env.stop)
        logger.init_db()
        engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        self.addCleanup(engine.dispose)
        self.addCleanup(self.db.close)

    def train(self, exercise_id, day, weight):
        with logger.get_db() as conn:
            conn.execute('INSERT INTO logged_sets (hevy_workout_id,workout_start,exercise_template_id,exercise_title,'
                         'set_number,set_type,weight_kg,reps,rpe,is_ts) VALUES (?,?,?,?,?,?,?,?,?,0)',
                         (f'{exercise_id}-{day}', f'{day}T17:00:00Z', exercise_id, exercise_id, 1, 'normal',
                          weight, 5, 8))

    def directions(self, progress, load):
        with patch.object(coaching.coaching_progress, 'assess_at', return_value={'sq': dict(status=progress)}), \
             patch.object(coaching, 'load_trend', return_value=dict(status=load)):
            return coaching.lift_directions(self.db, ['sq'], today=TODAY)['sq']

    def test_climbing_beats_falling_beats_flat_beats_unknown(self):
        unknown = 'insufficient_evidence'
        for progress, load, expected in (('progressing', 'declining', 'climbing'), ('flat', 'progressing', 'climbing'),
                                         ('declining', 'flat', 'falling'), (unknown, 'declining', 'falling'),
                                         ('flat', unknown, 'flat'), (unknown, 'flat', 'flat'),
                                         (unknown, unknown, 'unknown')):
            with self.subTest(progress=progress, load=load):
                self.assertEqual(self.directions(progress, load), expected)

    def test_reads_the_logs_and_ignores_sessions_after_today(self):
        for index, weight in enumerate((100, 100, 110, 110)):
            self.train('up', TODAY - timedelta(days=12 - index * 3), weight)
        for index in range(4):
            self.train('same', TODAY - timedelta(days=12 - index * 3), 100)
        for days in (1, 2):
            self.train('same', TODAY + timedelta(days=days), 140)
        self.assertEqual(coaching.lift_directions(self.db, ['up', 'same', 'never'], today=TODAY),
                         {'up': 'climbing', 'same': 'flat', 'never': 'unknown'})
        self.assertEqual({k: v['status'] for k, v in
                          coaching.exercise_load_trends(self.db, ['up', 'same'], today=TODAY).items()},
                         {'up': 'progressing', 'same': 'flat'})


if __name__ == '__main__':
    unittest.main()
