"""No real account or DB: an exercise is saved here first (ADR 0003, Phase 2); the Hevy copy is the worker's job."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

from pydantic import ValidationError
from rackbook import exercise_creation as service
from rackbook import local_exercises
from rackbook.database import init_db, get_db
from rackbook.hevy_client import HevyClient, WorkoutNotSent


class CreationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = patch.dict(os.environ, {'RACKBOOK_DB_PATH':str(Path(self.tmp.name)/'test.db'), 'HEVY_WRITES_ENABLED':'1', 'RACKBOOK_READ_ONLY_PREVIEW':'0'})
        env.start(); self.addCleanup(env.stop)
        init_db()
        self.client = Mock()
        self.data = service.CreationInput(request_id=uuid4(), title='Low Pin Bench', exercise_type='weight_reps', equipment_category='barbell', muscle_group='chest', other_muscles=['triceps'])

    def test_saving_is_local_and_never_calls_hevy(self):
        result = service.create(self.data, self.client)
        self.assertEqual((result['backup_state'], result['exercise_id'], result['hevy_id']), ('queued', str(self.data.request_id), None))
        self.assertEqual(service.create(self.data, self.client), result)   # same ID again: same answer, nothing new
        self.assertEqual(self.client.mock_calls, [])
        with get_db() as db:
            self.assertEqual(db.execute('SELECT title FROM hevy_exercise_cache WHERE id=?', (str(self.data.request_id),)).fetchone()[0], 'Low Pin Bench')
            row = local_exercises.get(db, str(self.data.request_id))
            self.assertEqual((row['hevy_id'], row['origin'], row['other_muscles']), (None, 'app', ['triceps']))
            self.assertEqual(db.execute('SELECT local_keyed FROM exercise_creations').fetchone()[0], 1)

    def test_saving_needs_no_hevy_writes(self):
        for flags in ({'HEVY_WRITES_ENABLED':'0'}, {'RACKBOOK_READ_ONLY_PREVIEW':'1'}):
            with patch.dict(os.environ, flags):
                data = self.data.model_copy(update={'request_id': uuid4(), 'title': 'Bench ' + str(flags)})
                self.assertEqual(service.create(data, self.client)['backup_state'], 'queued')
                with patch('rackbook.hevy_client.httpx.Client') as network:   # the client itself refuses before any request
                    with self.assertRaises(WorkoutNotSent):HevyClient('test').create_exercise_template({})
                    network.assert_not_called()
        self.assertEqual(self.client.mock_calls, [])

    def test_same_id_with_different_details_is_refused(self):
        service.create(self.data, self.client)
        with self.assertRaises(ValueError):
            service.create(service.CreationInput(**{**self.data.model_dump(), 'equipment_category': 'dumbbell'}), self.client)

    def test_duplicate_name_check_stays(self):
        service.create(self.data, self.client)
        again = service.CreationInput(**{**self.data.model_dump(), 'request_id': uuid4(), 'title': ' low pin bench '})
        with self.assertRaises(ValueError):service.create(again, self.client)
        with get_db() as db:
            local_exercises.mirror_hevy(db, [{'id': 'h1', 'title': 'Squat', 'type': 'weight_reps', 'equipment': 'barbell', 'primary_muscle_group': 'quadriceps', 'is_custom': False}])
        with self.assertRaises(ValueError):
            service.create(service.CreationInput(**{**self.data.model_dump(), 'request_id': uuid4(), 'title': 'SQUAT'}), self.client)

    def test_duplicate_copies_only_preferences_under_the_local_id(self):
        with get_db() as db:
            local_exercises.mirror_hevy(db, [{'id': 'original', 'title': 'Bench', 'type': 'weight_reps', 'equipment': 'barbell', 'primary_muscle_group': 'chest', 'is_custom': False}])
            db.execute("INSERT INTO exercise_refs(exercise_template_id,e1rm_lb,tm_lb,bar_kg,rest_sec,step_kg) VALUES('original',300,285,30,210,.5)")
        self.data.source_id = 'original'
        service.create(self.data, self.client)
        with get_db() as db:
            ref = db.execute("SELECT * FROM exercise_refs WHERE exercise_template_id=?", (str(self.data.request_id),)).fetchone()
            self.assertEqual((ref['bar_kg'],ref['rest_sec'],ref['step_kg']), (30,210,.5))
            self.assertIsNone(ref['e1rm_lb']); self.assertIsNone(ref['tm_lb'])
            self.assertEqual(db.execute('SELECT count(*) FROM training_max_history').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT count(*) FROM logged_sets').fetchone()[0],0)

    def test_duplicate_needs_a_known_source_and_a_new_name(self):
        self.data.source_id = 'nope'
        with self.assertRaises(ValueError):service.create(self.data, self.client)
        with get_db() as db:
            local_exercises.mirror_hevy(db, [{'id': 'original', 'title': 'Low Pin Bench', 'type': 'weight_reps', 'equipment': 'barbell', 'primary_muscle_group': 'chest', 'is_custom': False}])
        # The name collides with the source itself, which the name check reports first.
        self.data.source_id = 'original'
        with self.assertRaises(ValueError):service.create(self.data, self.client)

    def test_validation(self):
        for change in ({'title':' '},{'equipment_category':'invented'},{'other_muscles':['chest']},{'other_muscles':['triceps','triceps']}):
            with self.assertRaises(ValidationError):service.CreationInput(**{**self.data.model_dump(),**change})

    def test_client_payload_matches_public_spec(self):
        response=Mock();response.json.return_value={'id':123}
        with patch('rackbook.hevy_client.httpx.Client') as client:
            client.return_value.__enter__.return_value.post.return_value=response
            body=self.data.model_dump(exclude={'request_id','source_id'})
            self.assertEqual(HevyClient('test').create_exercise_template(body),'123')
            self.assertEqual(client.return_value.__enter__.return_value.post.call_args.kwargs['json'],{'exercise':body})

    def _client_reply(self, json_value=None, text='', json_error=False):
        response=Mock();response.text=text
        if json_error:response.json.side_effect=ValueError('not json')
        else:response.json.return_value=json_value
        with patch('rackbook.hevy_client.httpx.Client') as client:
            client.return_value.__enter__.return_value.post.return_value=response
            return HevyClient('test').create_exercise_template({'title':'x'})

    def test_client_reads_every_known_reply_shape(self):
        uuid='0f8e2a8c-1d2b-4c3d-9e4f-5a6b7c8d9e0f'
        cases=[({'id':123},'123'),({'id':uuid},uuid),({'exercise_template':{'id':uuid}},uuid),
               ({'exercise_template':[{'id':uuid}]},uuid),({'exercise_templates':[{'id':'D04AC939'}]},'D04AC939'),
               ({'exercise':{'id':7}},'7'),(123,'123'),(uuid,uuid)]
        for reply,expected in cases:
            with self.subTest(reply=reply):self.assertEqual(self._client_reply(reply),expected)
        self.assertEqual(self._client_reply(text=f'"{uuid}"\n',json_error=True),uuid)

    def test_client_never_guesses_an_id(self):
        from rackbook.hevy_client import CreatedWithoutId
        for reply in ({},{'id':True},{'id':''},{'exercise_template':[{'id':'a'},{'id':'b'}]},'Created',None,[]):
            with self.subTest(reply=reply):
                with self.assertLogs('rackbook.hevy_client','WARNING'):
                    with self.assertRaises(CreatedWithoutId):self._client_reply(reply)
        with self.assertLogs('rackbook.hevy_client','WARNING') as logs:
            with self.assertRaises(CreatedWithoutId):self._client_reply({'secret_field':'value-123'})
        self.assertNotIn('value-123',''.join(logs.output))
        with self.assertLogs('rackbook.hevy_client','WARNING'):
            with self.assertRaises(CreatedWithoutId):self._client_reply(text='<html>OK</html>',json_error=True)

    def test_routes_save_locally_and_list_the_exercise(self):
        from fastapi.testclient import TestClient
        from rackbook import main
        with patch.object(main.hevy_client, 'HevyClient', return_value=self.client):
            with TestClient(main.app) as api:
                body=self.data.model_dump(mode='json')
                self.assertEqual(api.post('/exercise-creation',json={**body,'title':' '}).status_code,422)
                with patch.dict(os.environ,{'RACKBOOK_READ_ONLY_PREVIEW':'1'}):
                    self.assertFalse(api.get('/exercise-creation/options').json()['enabled'])
                    result=api.post('/exercise-creation',json=body)   # saving here does not need Hevy writes
                self.assertEqual(result.status_code,200,result.text)
                self.assertEqual(result.json()['backup_state'],'queued')
                key=str(self.data.request_id)
                self.assertEqual(api.get('/exercise-creation/'+key).json()['exercise_id'],key)
                listed={e['id']:e for e in api.get('/exercises').json()}
                self.assertEqual((listed[key]['local_id'],listed[key]['in_hevy'],listed[key]['made_here'],listed[key]['backup_state']),(key,0,1,'queued'))
                local=[e for e in api.get('/exercises/local').json() if e['id']==key]
                self.assertEqual((local[0]['hevy_id'],local[0]['in_hevy'],local[0]['backup_state']),(None,False,'queued'))
                template=api.get('/exercise-creation/template/'+key).json()   # copy details come from here, not from Hevy
                self.assertEqual((template['title'],template['type'],template['primary_muscle_group']),('Low Pin Bench','weight_reps','chest'))
                self.assertEqual(api.get('/static/exercise-create.js').headers['cache-control'],'no-cache')
        self.assertEqual(self.client.mock_calls,[])

    def test_catalog_sync_copies_everything_and_keeps_local_ids(self):
        templates = [{'id': 'h1', 'title': 'Squat', 'type': 'weight_reps', 'equipment': 'barbell', 'primary_muscle_group': 'quadriceps', 'secondary_muscle_groups': ['glutes'], 'is_custom': False}]
        with get_db() as db:
            local_exercises.mirror_hevy(db, templates)
            first = db.execute("SELECT id FROM local_exercises WHERE hevy_id='h1'").fetchone()['id']
            local_exercises.mirror_hevy(db, [{**templates[0], 'title': 'Back Squat'}])
            row = db.execute("SELECT * FROM local_exercises WHERE hevy_id='h1'").fetchall()
        self.assertEqual(len(row), 1)
        self.assertEqual((row[0]['id'], row[0]['title'], row[0]['equipment'], row[0]['origin']), (first, 'Back Squat', 'barbell', 'hevy'))
        with self.assertRaises(ValueError):
            service.create(service.CreationInput(**{**self.data.model_dump(), 'title': 'back squat'}), self.client)

    def test_a_sync_never_renames_an_exercise_made_here(self):
        service.create(self.data, self.client)
        with get_db() as db:
            local_exercises.link_hevy(db, str(self.data.request_id), 'remote')
            local_exercises.mirror_hevy(db, [{'id': 'remote', 'title': 'Hevy Name', 'type': 'weight_reps', 'equipment': 'barbell', 'primary_muscle_group': 'chest', 'is_custom': True}])
            rows = db.execute("SELECT id,title,origin FROM local_exercises WHERE hevy_id='remote'").fetchall()
        self.assertEqual([tuple(r) for r in rows], [(str(self.data.request_id), 'Low Pin Bench', 'app')])

    def test_key_helpers_translate_only_exercises_made_here(self):
        service.create(self.data, self.client)
        key = str(self.data.request_id)
        with get_db() as db:
            local_exercises.mirror_hevy(db, [{'id': 'h1', 'title': 'Squat', 'is_custom': False}])
            self.assertTrue(local_exercises.is_local_only(db, key))
            self.assertIsNone(local_exercises.hevy_id_for_key(db, key))
            self.assertEqual(local_exercises.hevy_id_for_key(db, 'h1'), 'h1')     # older exercises are keyed by their Hevy ID
            self.assertFalse(local_exercises.is_local_only(db, 'h1'))
            local_exercises.link_hevy(db, key, 'remote')
            self.assertEqual(local_exercises.hevy_id_for_key(db, key), 'remote')
            self.assertEqual(local_exercises.key_for_hevy_id(db, 'remote'), key)
            self.assertEqual(local_exercises.key_for_hevy_id(db, 'h1'), 'h1')


if __name__ == '__main__':unittest.main()
