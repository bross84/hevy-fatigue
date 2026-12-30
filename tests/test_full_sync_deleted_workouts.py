"""Force Full Sync never loses a workout silently (#380, ADR 0003): one Hevy confirms it deleted is archived, and a
sync that cannot read Hevy changes nothing. Temporary SQLite databases and mocked Hevy clients only."""
import unittest

import test_local_first_import as local


SETUP = '''
from fastapi import HTTPException
from database import AppSetting

def hevy_workout(identity, day):
    return {'id': identity, 'title': 'Session ' + identity,
            'start_time': day + 'T10:00:00Z', 'end_time': day + 'T11:00:00Z',
            'exercises': [{'exercise_template_id': 'sq', 'title': 'Squat',
                           'sets': [{'type': 'normal', 'weight_kg': 60, 'reps': 5, 'rpe': 7}]}]}

w1, w2 = hevy_workout('w1', '2026-10-27'), hevy_workout('w2', '2026-10-28')

def import_both():
    sync_events([{'type': 'updated', 'workout': w1}, {'type': 'updated', 'workout': w2}])
    with SessionLocal() as db:
        db.query(WorkoutSession).filter(WorkoutSession.hevy_workout_id == 'w2').one().srpe = 6.5
        db.commit()

def hevy(listed, found=None):
    """A Hevy that lists these workouts; get_workout answers `found` (None means Hevy answers 404)."""
    client = Mock(); client.test_connection.return_value = True
    client.get_workouts.return_value = {'workouts': list(listed), 'page_count': 1}
    client.get_workout.return_value = found
    return client

def force_full(client):
    with patch('importer.HevyClient', return_value=client), SessionLocal() as db:
        return main.trigger_sync_full(db=db)

def fails(client, status):
    try:
        force_full(client)
    except HTTPException as error:
        assert error.status_code == status, (error.status_code, error.detail)
        return
    raise AssertionError('full sync should have failed')

def everything():
    with SessionLocal() as db:
        return ([(s.hevy_workout_id, s.source, s.srpe) for s in
                 db.query(WorkoutSession).order_by(WorkoutSession.hevy_workout_id)],
                sorted((l.workout_id, l.set_number or 0, l.weight_lbs, l.reps) for l in db.query(WorkoutLog)),
                db.query(AppSetting.value).filter(AppSetting.key == 'last_sync').scalar())

def archived():
    with SessionLocal() as db:
        return [(a['key'], a['reason']) for a in training_integration.list_archived(db)]

def older_save():
    """A save from before record keys: everything is filed under its Hevy ID. Returns its Hevy copy."""
    e = make(); key = str(e.client_workout_id)
    workout_saves.save(e); run_backup()
    copy = hevy_copy(e)
    with get_db() as conn:
        conn.execute("UPDATE workout_saves SET record_key='saved' WHERE client_workout_id=?", (key,))
        conn.execute("UPDATE logged_sets SET hevy_workout_id='saved' WHERE hevy_workout_id=?", (key,))
    with SessionLocal() as db:
        db.query(WorkoutSession).filter(WorkoutSession.hevy_workout_id == key).update(
            {'hevy_workout_id': 'saved', 'source': 'hevy'})
        db.query(WorkoutLog).filter(WorkoutLog.workout_id == key).update({'workout_id': 'saved'})
        db.commit()
    assert sessions() == [('saved', 'hevy')] and len(sets('saved')) == 1, (sessions(), sets('saved'))
    return copy
'''


class FullSyncDeletedWorkoutTests(unittest.TestCase):

    def check(self, script):
        result = local.run(SETUP + local.textwrap.dedent(script))
        self.assertEqual(result.returncode, 0, result.stderr[-3000:])

    def test_a_workout_deleted_in_hevy_is_archived_and_can_be_restored(self):
        self.check('''
            import_both()
            client = hevy([w1])
            assert force_full(client)['status'] == 'complete'
            client.get_workout.assert_called_once_with('w2')
            assert sessions() == [('w1', 'hevy')] and logs('w2') == [], sessions()
            assert archived() == [('w2', 'deleted_in_hevy')], archived()
            with SessionLocal() as db:
                assert training_integration.restore_workout(db, 'w2')
            assert ('w2', 'hevy_deleted', 6.5) in everything()[0], everything()
            assert len(logs('w2')) == 1
        ''')

    def test_a_restored_workout_survives_later_full_syncs(self):
        self.check('''
            import_both()
            force_full(hevy([w1]))
            with SessionLocal() as db:
                assert training_integration.restore_workout(db, 'w2')
            for _ in range(2):
                client = hevy([w1])
                force_full(client)
                client.get_workout.assert_not_called()
                assert ('w2', 'hevy_deleted', 6.5) in everything()[0], everything()
                assert len(logs('w2')) == 1 and archived() == [], archived()
        ''')

    def test_an_unreachable_hevy_changes_nothing(self):
        self.check('''
            import_both(); before = everything()
            client = hevy([]); client.test_connection.return_value = False
            fails(client, 502)
            assert everything() == before, everything()
        ''')

    def test_a_failed_page_changes_nothing(self):
        self.check('''
            import_both(); before = everything()
            client = hevy([])
            def pages(page):
                if page == 1:
                    return {'workouts': [w1], 'page_count': 2}
                raise RuntimeError('Hevy went away')
            client.get_workouts.side_effect = pages
            fails(client, 500)
            assert everything() == before, everything()
        ''')

    def test_a_workout_the_list_missed_stays_live(self):
        self.check('''
            import_both()
            for found in (w2, {'workout': w2}):
                force_full(hevy([w1], found))
                assert sorted(sessions()) == [('w1', 'hevy'), ('w2', 'hevy')], sessions()
                assert len(logs('w2')) == 1 and archived() == [], archived()
        ''')

    def test_a_failed_single_lookup_changes_nothing(self):
        self.check('''
            import_both(); before = everything()
            client = hevy([w1]); client.get_workout.side_effect = RuntimeError('Hevy went away')
            fails(client, 500)
            assert everything() == before and archived() == [], (everything(), archived())
        ''')

    def test_an_older_save_deleted_in_hevy_is_archived_with_its_logged_sets(self):
        self.check('''
            older_save()
            force_full(hevy([]))
            assert sessions() == [] and logs('saved') == [], sessions()
            assert archived() == [('saved', 'deleted_in_hevy')], archived()
            assert sets('saved') == [], sets('saved')
        ''')

    def test_an_older_save_still_in_hevy_stays_live(self):
        self.check('''
            copy = older_save()
            force_full(hevy([copy]))
            assert sessions() == [('saved', 'hevy')], sessions()
            assert len(logs('saved')) == 1 and len(sets('saved')) == 1 and archived() == []
        ''')

    def test_an_app_save_is_reapplied_from_the_server_copy(self):
        self.check('''
            e = make(); key = str(e.client_workout_id)
            workout_saves.save(e); run_backup()
            client = hevy([])
            force_full(client)
            client.get_workout.assert_not_called()
            assert sessions() == [(key, 'app')] and len(logs(key)) == 1 and archived() == [], sessions()
        ''')

    def test_a_failure_during_the_rebuild_changes_nothing(self):
        self.check('''
            import_both(); before = everything()
            with patch.object(importer.training_integration, 'replay_local_workouts', side_effect=RuntimeError('boom')):
                fails(hevy([w1, w2]), 500)
            assert everything() == before, everything()
        ''')


if __name__ == '__main__':
    unittest.main()
