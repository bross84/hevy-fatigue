"""Muscle split and recoverable-volume set-credit (#191/#342).

Temporary SQLite only; no Hevy client or AI provider is called, and no logging
database is touched except through a read-only connection to a temp file."""
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import database
import host_history
import main
import muscle_groups
from database import Base, ExerciseMapping


def mapping(title, **overrides):
    defaults = dict(pct_quad_dom=0.0, pct_posterior=0.0, pct_upper_push=0.0, pct_upper_pull=0.0, pct_arms=0.0)
    defaults.update(overrides)
    return ExerciseMapping(exercise_title=title, **defaults)


class SetCreditTests(unittest.TestCase):
    def test_largest_share_gets_a_full_set(self):
        self.assertEqual({'Quads': 1.0, 'Glutes': 0.5}, muscle_groups.set_credit({'Quads': 0.8, 'Glutes': 0.2}))

    def test_tied_largest_shares_each_get_a_full_set(self):
        self.assertEqual({'Quads': 1.0, 'Hamstrings': 1.0},
                          muscle_groups.set_credit({'Quads': 0.5, 'Hamstrings': 0.5}))

    def test_ten_percent_boundary(self):
        # At 10%: a half set. Just under it: nothing.
        self.assertEqual({'Quads': 1.0, 'Glutes': 0.5},
                          muscle_groups.set_credit({'Quads': 0.9, 'Glutes': 0.10}))
        self.assertEqual({'Quads': 1.0}, muscle_groups.set_credit({'Quads': 0.91, 'Glutes': 0.09}))

    def test_blank_split_credits_nothing(self):
        self.assertEqual({}, muscle_groups.set_credit({}))
        self.assertEqual({}, muscle_groups.set_credit({'Quads': 0.0, 'Glutes': 0.0}))


class FallbackCreditTests(unittest.TestCase):
    def test_primary_gets_a_full_set_others_get_a_half(self):
        self.assertEqual({'Quads': 1.0, 'Glutes': 0.5},
                          muscle_groups.fallback_credit('quadriceps', ['glutes']))

    def test_ignored_muscles_are_dropped(self):
        self.assertEqual({'Chest': 1.0}, muscle_groups.fallback_credit('chest', ['abdominals', 'forearms']))

    def test_unmapped_primary_and_others_credit_nothing(self):
        self.assertEqual({}, muscle_groups.fallback_credit('abdominals', ['forearms']))
        self.assertEqual({}, muscle_groups.fallback_credit(None, []))

    def test_back_group_merges_upper_back_lower_back_and_traps(self):
        self.assertEqual({'Back': 1.0}, muscle_groups.fallback_credit('upper_back', ['traps']))


class ClassifySplitTests(unittest.TestCase):
    def test_saved_split_is_set(self):
        self.assertEqual('set', muscle_groups.classify_split({'Quads': 0.8, 'Glutes': 0.2}, None, []))

    def test_no_split_but_hevy_muscles_is_fallback(self):
        self.assertEqual('fallback', muscle_groups.classify_split({}, 'quadriceps', []))

    def test_no_split_and_no_hevy_muscles_is_unmapped(self):
        self.assertEqual('unmapped', muscle_groups.classify_split({}, None, []))
        self.assertEqual('unmapped', muscle_groups.classify_split({}, 'abdominals', ['forearms']))


class PctsFromMappingTests(unittest.TestCase):
    def test_zeros_are_left_out(self):
        m = mapping('Squat', pct_m_quads=0.8, pct_m_glutes=0.2)
        self.assertEqual({'Quads': 0.8, 'Glutes': 0.2}, muscle_groups.pcts_from_mapping(m))

    def test_none_mapping_is_empty(self):
        self.assertEqual({}, muscle_groups.pcts_from_mapping(None))


class HevyMuscleLookupTests(unittest.TestCase):
    def test_prefers_local_exercises_then_falls_back_to_the_cache(self):
        folder = tempfile.mkdtemp()
        path = os.path.join(folder, 'rack.db')
        with sqlite3.connect(path) as conn:
            conn.execute('CREATE TABLE local_exercises (title TEXT, primary_muscle TEXT, other_muscles TEXT)')
            conn.execute('INSERT INTO local_exercises VALUES (?,?,?)',
                         ('Squat (Barbell)', 'quadriceps', json.dumps(['glutes'])))
            conn.execute('CREATE TABLE hevy_exercise_cache (title TEXT, primary_muscle TEXT)')
            conn.execute("INSERT INTO hevy_exercise_cache VALUES ('Bench Press (Barbell)', 'chest')")
        with mock.patch('rackbook.config.database_path', return_value=Path(path)):
            result = muscle_groups.hevy_muscle_lookup_by_title(['Squat (Barbell)', 'Bench Press (Barbell)', 'Missing'])
        self.assertEqual(('quadriceps', ['glutes']), result['squat (barbell)'])
        self.assertEqual(('chest', []), result['bench press (barbell)'])
        self.assertNotIn('missing', result)

    def test_unreadable_logging_storage_returns_empty(self):
        with mock.patch('rackbook.config.database_path', side_effect=RuntimeError('no logging db')):
            self.assertEqual({}, muscle_groups.hevy_muscle_lookup_by_title(['Squat']))

    def test_blank_titles_return_empty_without_touching_storage(self):
        self.assertEqual({}, muscle_groups.hevy_muscle_lookup_by_title([]))
        self.assertEqual({}, muscle_groups.hevy_muscle_lookup_by_title([None, '  ']))


class DbTestCase(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        self.addCleanup(self.engine.dispose)
        self.addCleanup(self.db.close)


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.sessions = sessionmaker(bind=self.engine)
        db = self.sessions()
        db.add(mapping('Squat (Barbell)', pct_quad_dom=1.0))
        db.commit()
        db.close()

        def override():
            db = self.sessions()
            try:
                yield db
            finally:
                db.close()
        main.app.dependency_overrides[main.get_db] = override
        self.addCleanup(main.app.dependency_overrides.clear)
        self.addCleanup(self.engine.dispose)
        self.client = TestClient(main.app)
        lookup_patch = mock.patch.object(muscle_groups, 'hevy_muscle_lookup_by_title', return_value={})
        self.hevy_lookup = lookup_patch.start()
        self.addCleanup(lookup_patch.stop)

    def put(self, **muscle_pcts):
        mapping_id = self.client.get('/api/exercises/mappings').json()[0]['id']
        body = dict(pct_quad_dom=1.0, pct_posterior=0.0, pct_upper_push=0.0, pct_upper_pull=0.0, pct_arms=0.0)
        for g in muscle_groups.MUSCLE_GROUPS:
            body[muscle_groups.MUSCLE_COLUMNS[g]] = muscle_pcts.get(g, 0.0)
        return self.client.put(f'/api/exercises/mappings/{mapping_id}', json=body)

    def test_blank_muscle_split_saves_as_blank(self):
        ok = self.put()
        self.assertEqual(200, ok.status_code, ok.text)
        self.assertEqual(0.0, ok.json()['pct_m_quads'])
        self.assertEqual('unmapped', ok.json()['muscle_split_status'])

    def test_muscle_split_must_sum_to_one(self):
        bad = self.put(Quads=0.5, Glutes=0.4)
        self.assertEqual(422, bad.status_code)

    def test_full_muscle_split_saves_and_is_reported_as_set(self):
        ok = self.put(Quads=0.8, Glutes=0.2)
        self.assertEqual(200, ok.status_code, ok.text)
        self.assertEqual((0.8, 0.2), (ok.json()['pct_m_quads'], ok.json()['pct_m_glutes']))
        self.assertEqual('set', ok.json()['muscle_split_status'])
        listed = self.client.get('/api/exercises/mappings').json()[0]
        self.assertEqual((0.8, 0.2, 'set'), (listed['pct_m_quads'], listed['pct_m_glutes'], listed['muscle_split_status']))

    def test_conditioning_zeroes_the_muscle_split_even_if_sent(self):
        mapping_id = self.client.get('/api/exercises/mappings').json()[0]['id']
        body = dict(pct_quad_dom=0.0, pct_posterior=0.0, pct_upper_push=0.0, pct_upper_pull=0.0, pct_arms=0.0,
                    is_conditioning=True, pct_m_quads=0.5, pct_m_glutes=0.5)
        ok = self.client.put(f'/api/exercises/mappings/{mapping_id}', json=body)
        self.assertEqual(200, ok.status_code, ok.text)
        self.assertEqual(0.0, ok.json()['pct_m_quads'])

    def test_fallback_status_from_hevy_cache_when_no_split_saved(self):
        self.hevy_lookup.return_value = {'squat (barbell)': ('quadriceps', [])}
        listed = self.client.get('/api/exercises/mappings').json()[0]
        self.assertEqual('fallback', listed['muscle_split_status'])


class SchemaUpgradeTests(unittest.TestCase):
    def test_existing_database_gains_muscle_split_columns(self):
        folder = tempfile.mkdtemp()
        path = os.path.join(folder, 'old.db')
        with sqlite3.connect(path) as conn:
            conn.execute('CREATE TABLE exercise_mappings (id INTEGER PRIMARY KEY, exercise_title VARCHAR UNIQUE NOT NULL, '
                         'pct_quad_dom FLOAT, pct_posterior FLOAT, pct_upper_push FLOAT, pct_upper_pull FLOAT, '
                         'pct_arms FLOAT, source VARCHAR, is_reviewed BOOLEAN, is_conditioning BOOLEAN)')
            conn.execute("INSERT INTO exercise_mappings (exercise_title, pct_quad_dom, pct_posterior, pct_upper_push, "
                         "pct_upper_pull, pct_arms, source, is_reviewed, is_conditioning) "
                         "VALUES ('Row', 0, 0, 0, 1, 0, 'user', 1, 0)")
        engine = create_engine(f'sqlite:///{path}')
        try:
            with mock.patch.object(database, 'engine', engine):
                database.init_db()
                database.init_db()  # a second start changes nothing
            with sqlite3.connect(path) as conn:
                mapping_cols = {r[1] for r in conn.execute('PRAGMA table_info(exercise_mappings)')}
                row = conn.execute("SELECT pct_m_quads, pct_m_calves FROM exercise_mappings WHERE exercise_title='Row'").fetchone()
        finally:
            engine.dispose()
        for column in muscle_groups.MUSCLE_COLUMNS.values():
            self.assertIn(column, mapping_cols)
        self.assertEqual((0.0, 0.0), row)


class HostHistoryMappingStatusTests(DbTestCase):
    def test_reports_set_fallback_and_unmapped_by_title(self):
        self.db.add(mapping('Squat (Barbell)', pct_m_quads=0.8, pct_m_glutes=0.2))
        self.db.commit()
        with mock.patch.object(host_history, 'SessionLocal', sessionmaker(bind=self.engine)), \
             mock.patch.object(muscle_groups, 'hevy_muscle_lookup_by_title',
                                return_value={'bench press': ('chest', [])}):
            result = host_history.mapping_status(['Squat (Barbell)', 'Bench Press', 'Unknown Move'])
        self.assertEqual({'squat (barbell)': 'set', 'bench press': 'fallback', 'unknown move': 'unmapped'}, result)

    def test_blank_titles_return_empty(self):
        self.assertEqual({}, host_history.mapping_status([]))


if __name__ == '__main__':
    unittest.main()
