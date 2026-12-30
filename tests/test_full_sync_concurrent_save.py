"""A workout saved while Force Full Sync holds the host database still reaches the dashboard (#383, ADR 0003).
Temporary SQLite databases and mocked Hevy clients only."""
import unittest

import test_local_first_import as local


SETUP = '''
from sqlalchemy import event
from fastapi import HTTPException
import database

# A short wait stands in for the default five seconds, so a blocked write gives up quickly.
@event.listens_for(database.engine, 'connect')
def short_wait(connection, _):
    connection.execute('PRAGMA busy_timeout=100')
database.engine.dispose()

replay = training_integration.replay_local_workouts

def full_sync_during(action, listing=HEVY, after=None):
    """Run a full sync and call action() while its rebuild holds the write lock, after saved workouts were replayed."""
    def busy(db, canonical_map=None):
        count = replay(db, canonical_map)
        action()
        if after:
            raise after
        return count
    with patch.object(importer.training_integration, 'replay_local_workouts', side_effect=busy):
        full_sync(listing)

def refresh(key):
    with get_db() as conn:
        return conn.execute('SELECT monitoring_refresh FROM workout_saves WHERE record_key=?', (key,)).fetchone()[0]

seen = []
def save_blocked(entry):
    """Save while the host is locked: kept on the server, but its dashboard copy could not be written."""
    result = workout_saves.save(entry)
    seen.append((result['state'], result['monitoring_refresh']))
'''


class FullSyncConcurrentSaveTests(unittest.TestCase):

    def check(self, script):
        result = local.run(SETUP + local.textwrap.dedent(script))
        self.assertEqual(result.returncode, 0, result.stderr[-3000:])

    def test_a_workout_saved_during_the_rebuild_is_on_the_dashboard_afterwards(self):
        self.check('''
            e = make(); key = str(e.client_workout_id)
            full_sync_during(lambda: save_blocked(e))
            assert seen == [('complete', 'failed')], seen
            assert sessions() == [(key, 'app')] and len(logs(key)) == 1, sessions()
            assert refresh(key) == 'complete', refresh(key)
        ''')

    def test_it_is_written_even_when_the_full_sync_fails(self):
        self.check('''
            e = make(); key = str(e.client_workout_id)
            try:
                full_sync_during(lambda: save_blocked(e), after=RuntimeError('boom'))
                raise AssertionError('full sync should have failed')
            except HTTPException as error:
                assert error.status_code == 500
            assert seen == [('complete', 'failed')], seen
            assert sessions() == [(key, 'app')] and refresh(key) == 'complete', (sessions(), refresh(key))
        ''')

    def test_a_normal_sync_writes_a_copy_that_failed_earlier(self):
        self.check('''
            e = make(); key = str(e.client_workout_id)
            with patch.object(importer, 'apply_local_workout', side_effect=RuntimeError('locked')):
                save_blocked(e)
            assert seen == [('complete', 'failed')] and sessions() == [], (seen, sessions())
            sync_events()
            assert sessions() == [(key, 'app')] and refresh(key) == 'complete', (sessions(), refresh(key))
        ''')

    def test_an_archived_workout_is_not_brought_back(self):
        self.check('''
            e = make(); key = str(e.client_workout_id)
            workout_saves.save(e)
            with SessionLocal() as db:
                assert training_integration.delete_workout(db, key)
            workout_saves.monitoring_status(key, 'failed')
            sync_events()
            assert sessions() == [] and refresh(key) == 'failed', (sessions(), refresh(key))
        ''')

    def test_a_copy_already_on_the_dashboard_is_left_alone(self):
        self.check('''
            e = make(); key = str(e.client_workout_id)
            workout_saves.save(e)
            with SessionLocal() as db:
                db.query(WorkoutSession).one().workout_title = 'Untouched'
                db.commit()
            workout_saves.monitoring_status(key, 'failed')
            sync_events()
            with SessionLocal() as db:
                assert db.query(WorkoutSession).one().workout_title == 'Untouched'
            assert refresh(key) == 'complete', refresh(key)
        ''')

    def test_a_catch_up_failure_never_fails_the_sync(self):
        self.check('''
            with patch.object(hevy_links, 'keys_missing_from_dashboard', side_effect=RuntimeError('unavailable')):
                sync_events()
            assert main._sync_status['last_result'].get('error') is None, main._sync_status
        ''')


if __name__ == '__main__':
    unittest.main()
