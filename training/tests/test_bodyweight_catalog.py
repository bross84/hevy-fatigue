"""The bodyweight exercises Settings can pick from (#396). Temporary SQLite only."""
import os
import shutil
import tempfile
import unittest
from unittest import mock

from training import local_exercises, storage


class BodyweightCatalogTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        env = mock.patch.dict(os.environ, {'RACKBOOK_DB_PATH': os.path.join(folder, 't.db')})
        env.start()
        self.addCleanup(env.stop)
        storage.init_db()
        self.conn = storage.get_db()
        self.addCleanup(self.conn.close)

    def add(self, identity, title, kind, hevy_id=None, muscle='chest', equipment='none'):
        self.conn.execute(
            """INSERT INTO local_exercises(id,title,exercise_type,equipment,primary_muscle,origin,hevy_id,
                   created_at,updated_at) VALUES(?,?,?,?,?,'hevy',?,0,0)""",
            (identity, title, kind, equipment, muscle, hevy_id))

    def made_here(self, identity):
        self.conn.execute(
            """INSERT INTO exercise_creations(id,payload,title_key,state,before_ids,preferences,created_at,local_keyed)
               VALUES(?,'{}',?,'complete','[]','{}',0,1)""", (identity, identity))

    def catalog(self):
        return local_exercises.bodyweight_catalog(self.conn)

    def test_each_qualifying_type_and_no_other(self):
        for number, kind in enumerate(('reps_only', 'bodyweight_reps', 'bodyweight_weighted', 'bodyweight_assisted',
                                       'bodyweight_assisted_reps', 'weight_reps', 'duration', 'weight_duration',
                                       'distance_duration', 'short_distance_weight', None)):
            self.add(f'l{number}', f'{number:02} {kind}', kind, f'h{number}')
        self.assertEqual([(e['id'], e['assisted']) for e in self.catalog()],
                         [('h0', False), ('h1', False), ('h2', False), ('h3', True), ('h4', True)])

    def test_cardio_and_band_reps_only_are_left_out(self):
        self.add('a', 'Jumping Jack', 'reps_only', 'a', muscle='cardio')
        self.add('b', 'Band Pullaparts', 'reps_only', 'b', equipment='resistance_band')
        self.add('c', 'Band Dip', 'bodyweight_reps', 'c', equipment='resistance_band')
        self.add('d', 'No Muscle', 'reps_only', 'd', muscle=None, equipment=None)
        self.assertEqual([e['id'] for e in self.catalog()], ['c', 'd'])

    def test_the_id_is_the_one_sets_are_filed_under(self):
        self.add('mine', 'Made Here', 'bodyweight_reps', 'H1')
        self.made_here('mine')
        self.add('waiting', 'Made Here, not in Hevy', 'bodyweight_reps')
        self.made_here('waiting')
        self.add('local', 'Push Up', 'bodyweight_reps', 'H2')
        self.add('neither', 'Skipped', 'bodyweight_reps')
        self.assertEqual({e['title']: e['id'] for e in self.catalog()},
                         {'Made Here': 'mine', 'Made Here, not in Hevy': 'waiting', 'Push Up': 'H2'})

    def test_stress_titles_include_bands_and_both_ids(self):
        self.add('a', 'Pull Up (Band)', 'reps_only', 'h-band', equipment='resistance_band')
        self.add('b', 'Jumping Jack', 'reps_only', 'h-jack', muscle='cardio')
        self.add('c', 'Squat', 'weight_reps', 'h-squat')
        self.add('mine', 'Made Here', 'bodyweight_reps', 'h-mine')
        self.made_here('mine')
        self.add('waiting', 'Not In Hevy', 'bodyweight_assisted')
        self.assertEqual(local_exercises.bodyweight_titles(self.conn),
                         {'A': 'Pull Up (Band)', 'H-BAND': 'Pull Up (Band)', 'MINE': 'Made Here',
                          'H-MINE': 'Made Here', 'WAITING': 'Not In Hevy'})

    def test_order_ignores_case(self):
        for identity, title in (('1', 'sit up'), ('2', 'Air Squat'), ('3', 'push up')):
            self.add(identity, title, 'reps_only', identity)
        self.assertEqual([e['title'] for e in self.catalog()], ['Air Squat', 'push up', 'sit up'])


if __name__ == '__main__':
    unittest.main()
