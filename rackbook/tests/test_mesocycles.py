"""Real temporary SQLite; Hevy is mocked for every workout-save test."""
import os
import json
import shutil
import tempfile
import unittest
from copy import deepcopy
from unittest.mock import patch

os.environ.setdefault('RACKBOOK_DB_PATH', os.path.join(tempfile.mkdtemp(), 'import.db'))
from fastapi.testclient import TestClient
import httpx
from rackbook import main
from rackbook import mesocycles


def document():
    return {'name':'Strength block', 'weeks':[
        {'name':'Week 1', 'sessions':[
            {'id':'day-a','name':'Squat day','exercises':[
                {'exercise_template_id':'squat','title':'Squat','sets':[
                    {'reps':1,'rpe':8,'ts':True}, {'reps':5,'rpe':7},
                    {'reps':5,'weight_kg':100}]}]},
            {'id':'day-b','name':'Bench day','exercises':[]},
            {'id':'day-c','name':'Squat day','exercises':[]}]}]}


class MesocycleCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        os.environ['RACKBOOK_DB_PATH'] = os.path.join(self.tmp,'test.db')
        self.client = TestClient(main.app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.mock = patch('rackbook.main.hevy_client.HevyClient')
        self.hevy = self.mock.start().return_value
        self.addCleanup(self.mock.stop)
        self.hevy.create_workout.return_value = {'id':'saved-planned'}
        wenv = patch.dict(os.environ, {'HEVY_WRITES_ENABLED': '1'})  # mocked client only
        wenv.start(); self.addCleanup(wenv.stop)

    def backup(self, minutes=0):
        """One backup-worker pass against the mocked Hevy client, as if `minutes` had passed."""
        from datetime import datetime, timedelta, timezone
        from rackbook import hevy_backup
        return hevy_backup.run_once(lambda: self.hevy, now=datetime.now(timezone.utc) + timedelta(minutes=minutes))

    def create(self):
        response = self.client.post('/api/mesocycles', json=document())
        self.assertEqual(200,response.status_code,response.text)
        return response.json()

    def workout(self, plan):
        return {'title':'Squat day','start_time':'2026-10-17T10:00:00Z',
                'end_time':'2026-10-17T11:00:00Z',
                'planned_session':{'mesocycle_id':plan['id'],'session_id':'day-a'},
                'exercises':[{'exercise_template_id':'squat','title':'Squat','sets':[
                    {'type':'normal','weight_kg':100,'reps':5,'rpe':7}]}]}

    def test_store_plan_without_hevy_and_activate_exactly_one(self):
        a,b=self.create(),self.create()
        self.assertEqual(1,a['revision'])
        first_set=a['weeks'][0]['sessions'][0]['exercises'][0]['sets'][0]
        self.assertEqual(1,first_set['reps'])
        self.assertTrue(first_set['ts'])
        self.assertIsNone(first_set['weight_kg'])
        self.assertFalse(a['active'])
        self.client.post('/api/mesocycles/'+a['id']+'/activate')
        self.client.post('/api/mesocycles/'+b['id']+'/activate')
        self.assertEqual([b['id']], [p['id'] for p in self.client.get('/api/mesocycles').json() if p['active']])
        self.hevy.create_workout.assert_not_called()

    def test_loading_plan_and_discarding_draft_do_not_advance_it(self):
        p=self.create()
        for _ in range(2):
            response=self.client.get('/api/mesocycles/'+p['id'])
            self.assertEqual([],response.json()['completed'])
        self.hevy.create_workout.assert_not_called()

    def test_deactivate_preserves_plan_and_other_active_plan(self):
        a, b = self.create(), self.create()
        url = '/api/mesocycles/' + a['id']
        self.client.post(url + '/activate')
        for _ in range(2):
            response = self.client.post(url + '/deactivate')
            self.assertEqual(200, response.status_code)
            self.assertFalse(response.json()['active'])
            self.assertEqual(a['weeks'], response.json()['weeks'])
            self.assertEqual(a['revision'], response.json()['revision'])
        self.client.post('/api/mesocycles/' + b['id'] + '/activate')
        self.client.post(url + '/deactivate')
        self.assertTrue(self.client.get('/api/mesocycles/' + b['id']).json()['active'])
        self.hevy.create_workout.assert_not_called()

    def test_final_completion_deactivates_manual_and_saved_workouts(self):
        for manual in (True, False):
            p = self.create()
            url = '/api/mesocycles/' + p['id']
            self.client.post(url + '/activate')
            for day in ('day-a', 'day-b', 'day-c'):
                if manual:
                    response = self.client.post(url + '/sessions/' + day + '/complete')
                    self.assertEqual(200, response.status_code)
                else:
                    mesocycles.complete(mesocycles.PlanLink(mesocycle_id=p['id'], session_id=day), 'saved-' + day, 'start')
                current = self.client.get(url).json()
                self.assertEqual(day != 'day-c', current['active'])
            self.assertEqual(409, self.client.post(url + '/activate').status_code)
            self.assertEqual(3, len(current['completed']))

    def test_startup_repairs_completed_active_microcycle(self):
        p = self.create()
        for day in ('day-a', 'day-b', 'day-c'):
            mesocycles.mark_completed(p['id'], day)
        from rackbook.database import get_db
        with get_db() as conn:
            conn.execute('UPDATE mesocycles SET active = 1 WHERE id = ?', (p['id'],))
        mesocycles.deactivate_completed_plans()
        current = mesocycles.get_plan(p['id'])
        self.assertFalse(current['active'])
        self.assertEqual(3, len(current['completed']))

    def test_revision_conflict_and_protection_of_completed_prescriptions(self):
        p=self.create()
        updated=deepcopy(p);updated['notes']='Changed'
        response=self.client.put('/api/mesocycles/'+p['id'],json=updated)
        self.assertEqual(2,response.json()['revision'])
        self.assertEqual(409,self.client.put('/api/mesocycles/'+p['id'],json=p).status_code)
        mesocycles.complete(mesocycles.PlanLink(mesocycle_id=p['id'],session_id='day-a'),'done','start')
        current=self.client.get('/api/mesocycles/'+p['id']).json()
        current['weeks'][0]['sessions'][0]['name']='Do not rewrite'
        self.assertEqual(409,self.client.put('/api/mesocycles/'+p['id'],json=current).status_code)
        current['weeks'][0]['sessions'][0]['name']='Squat day'
        current['weeks'][0]['sessions'][2]['name']='Future edit'
        self.assertEqual(200,self.client.put('/api/mesocycles/'+p['id'],json=current).status_code)

    def test_advance_only_after_success_and_retry_does_not_post_twice(self):
        p=self.create(); entry=self.workout(p)
        # Local first (ADR 0003): the save completes the microcycle step even while Hevy is offline.
        self.hevy.create_workout.side_effect=httpx.ConnectError('offline')
        response=self.client.post('/hevy/workouts',json=entry)
        self.assertEqual(200,response.status_code,response.text)
        self.assertEqual('queued',response.json()['backup_state'])
        done=self.client.get('/api/mesocycles/'+p['id']).json()['completed']
        self.assertEqual(['day-a'],[d['session_id'] for d in done])
        self.backup()
        self.assertEqual(1,self.hevy.create_workout.call_count)
        self.hevy.create_workout.side_effect=None
        self.backup(minutes=2)
        self.assertEqual(2,self.hevy.create_workout.call_count)
        status=self.client.get('/workout-saves/'+response.json()['client_workout_id']).json()
        self.assertEqual(('backed_up','saved-planned'),(status['backup_state'],status['hevy_workout_id']))
        original=self.client.get('/api/mesocycles/'+p['id']).json()['weeks'][0]['sessions'][0]
        self.assertEqual(1,original['exercises'][0]['sets'][0]['reps'])
        # Saving the same workout again, or another workout for a finished step, makes no second copy in Hevy.
        self.assertEqual(409,self.client.post('/hevy/workouts',json={**entry,'start_time':'2026-10-18T10:00:00Z'}).status_code)
        self.backup(minutes=10)
        self.assertEqual(2,self.hevy.create_workout.call_count)

    def test_bad_plan_link_is_rejected_before_hevy_write(self):
        p=self.create();entry=self.workout(p)
        entry['planned_session']['session_id']='missing'
        self.assertEqual(409,self.client.post('/hevy/workouts',json=entry).status_code)
        self.hevy.create_workout.assert_not_called()

    def test_progress_recording_failure_saves_nothing_and_the_same_save_is_safe_to_retry(self):
        # Microcycle completion is part of the one local commit (ADR 0003): if it fails, nothing is saved, so
        # retrying the same save cannot make a duplicate, and nothing was ever sent to Hevy.
        p=self.create();entry=self.workout(p);entry['client_workout_id']='11111111-1111-4111-8111-111111111111'
        with self.assertLogs('rackbook.workout_saves',level='ERROR'), patch('rackbook.main.mesocycles.complete',side_effect=RuntimeError('disk full')):
            response=self.client.post('/hevy/workouts',json=entry)
        self.assertEqual(500,response.status_code)
        self.assertEqual([],self.client.get('/api/mesocycles/'+p['id']).json()['completed'])
        self.backup()
        self.hevy.create_workout.assert_not_called()
        retry=self.client.post('/hevy/workouts',json=entry)
        self.assertEqual(200,retry.status_code,retry.text)
        self.assertEqual(['day-a'],[d['session_id'] for d in self.client.get('/api/mesocycles/'+p['id']).json()['completed']])
        self.backup()
        self.hevy.create_workout.assert_called_once()

    def test_archive_preserves_document_and_completion(self):
        p=self.create()
        mesocycles.complete(mesocycles.PlanLink(mesocycle_id=p['id'],session_id='day-a'),'done','start')
        self.client.post('/api/mesocycles/'+p['id']+'/activate')
        response=self.client.post('/api/mesocycles/'+p['id']+'/archive')
        self.assertEqual(204,response.status_code)
        self.assertEqual([],self.client.get('/api/mesocycles').json())
        retained=self.client.get('/api/mesocycles/'+p['id']).json()
        self.assertTrue(retained['archived']);self.assertEqual(1,len(retained['completed']))
        self.assertFalse(retained['active'])
        self.hevy.create_workout.assert_not_called()

    def test_manual_prior_completion_is_local_idempotent_and_protected(self):
        p=self.create();url='/api/mesocycles/'+p['id']+'/sessions/day-a/complete'
        response=self.client.post(url)
        self.assertEqual(200,response.status_code,response.text)
        completed=response.json()['completed']
        self.assertEqual(1,len(completed));self.assertEqual('day-a',completed[0]['session_id'])
        self.assertIsNone(completed[0]['hevy_workout_id'])
        self.assertEqual(completed,self.client.post(url).json()['completed'])
        self.assertEqual(409,self.client.post('/hevy/workouts',json=self.workout(p)).status_code)
        self.hevy.create_workout.assert_not_called()
        self.assertEqual(404,self.client.post(url.replace('day-a','missing-day')).status_code)
        p['weeks'][0]['sessions'][0]['name']='Renamed'
        self.assertEqual(409,self.client.put('/api/mesocycles/'+p['id'],json=p).status_code)
        self.client.post('/api/mesocycles/'+p['id']+'/archive')
        self.assertEqual(409,self.client.post(url).status_code)

    def test_undo_prior_completion_preserves_saved_workouts(self):
        p=self.create();base='/api/mesocycles/'+p['id']+'/sessions/'
        self.client.post(base+'day-a/complete')
        response=self.client.delete(base+'day-a/complete')
        self.assertEqual(200,response.status_code,response.text)
        self.assertEqual([],response.json()['completed'])
        self.assertEqual(200,self.client.delete(base+'day-a/complete').status_code)
        mesocycles.complete(mesocycles.PlanLink(mesocycle_id=p['id'],session_id='day-b'),'saved-hevy','start')
        self.assertEqual(409,self.client.delete(base+'day-b/complete').status_code)
        kept=self.client.get('/api/mesocycles/'+p['id']).json()['completed']
        self.assertEqual('saved-hevy',kept[0]['hevy_workout_id'])
        self.assertEqual(404,self.client.delete(base+'missing/complete').status_code)
        self.client.post('/api/mesocycles/'+p['id']+'/archive')
        self.assertEqual(409,self.client.delete(base+'day-a/complete').status_code)
        self.hevy.create_workout.assert_not_called()

    def test_validation_and_page(self):
        for change in ('duplicate','rpe','ts'):
            doc=document();sets=doc['weeks'][0]['sessions'][0]['exercises'][0]['sets']
            if change=='duplicate':doc['weeks'][0]['sessions'][2]['id']='day-a'
            elif change=='rpe':sets[0]['rpe']=7.2
            else:sets[1]['ts']=True
            self.assertEqual(422,self.client.post('/api/mesocycles',json=doc).status_code)
        self.assertEqual(404,self.client.get('/api/mesocycles/missing').status_code)
        page=self.client.get('/mesocycles')
        self.assertEqual(200,page.status_code)
        self.assertEqual('no-cache',page.headers['cache-control'])
        self.hevy.create_workout.assert_not_called()

    def test_database_restart_preserves_saved_plan(self):
        p=self.create()
        main.init_db()
        restored=self.client.get('/api/mesocycles/'+p['id']).json()
        self.assertEqual(p['weeks'],restored['weeks'])

    def test_old_multiweek_plans_split_without_losing_work_or_draft_links(self):
        old=mesocycles.PlanInput(**document()).model_dump(exclude={'revision'})
        future=deepcopy(old['weeks'][0]['sessions'][0]);future['id']='future'
        old['weeks'] += [{'name':'Week 2','sessions':[future]},
                         {'name':'Week 3','sessions':[{'id':'empty','name':'Empty','exercises':[]}]},
                         {'name':'Week 4','sessions':[{'id':'past','name':'Completed','exercises':[]}]}]
        with main.get_db() as conn:
            conn.execute('INSERT INTO mesocycles (id,document,active) VALUES (?,?,1)',('old',json.dumps(old)))
        mesocycles.complete(mesocycles.PlanLink(mesocycle_id='old',session_id='day-a'),'first','first-start')
        mesocycles.complete(mesocycles.PlanLink(mesocycle_id='old',session_id='past'),'past-id','past-start')
        mesocycles.migrate_single_week_plans()
        plans=self.client.get('/api/mesocycles').json()
        self.assertEqual(3,len(plans))
        self.assertTrue(all(len(p['weeks'])==1 for p in plans))
        with main.get_db() as conn:
            backup=conn.execute('SELECT document FROM mesocycle_week_backups WHERE plan_id = ?',('old',)).fetchone()
        self.assertEqual(old,json.loads(backup['document']))
        resolved=self.client.get('/api/mesocycles/old/sessions/future').json()
        self.assertNotEqual('old',resolved['id'])
        self.assertTrue(resolved['active'])
        self.assertEqual(future,resolved['weeks'][0]['sessions'][0])
        past=mesocycles.resolve_plan('old','past')
        self.assertEqual('past-id',past['completed'][0]['hevy_workout_id'])
        link=mesocycles.PlanLink(mesocycle_id='old',session_id='future')
        self.assertIsNone(mesocycles.validate_save(link,'future-start'))
        mesocycles.complete(link,'future-id','future-start')
        self.assertEqual('future-id',mesocycles.validate_save(link,'future-start')['hevy_workout_id'])
        mesocycles.migrate_single_week_plans()
        self.assertEqual({p['id'] for p in plans},{p['id'] for p in self.client.get('/api/mesocycles').json()})
        self.assertEqual(422,self.client.post('/api/mesocycles',json=old).status_code)

    def test_empty_extra_weeks_are_removed_and_old_page_alias_still_works(self):
        old=document()
        old['weeks'] += [{'name':'Week 2','sessions':[{'id':'empty','name':'Day 1','exercises':[]}]}]
        with main.get_db() as conn:
            conn.execute('INSERT INTO mesocycles (id,document) VALUES (?,?)',('old',json.dumps(old)))
        mesocycles.migrate_single_week_plans()
        plans=self.client.get('/api/mesocycles').json()
        self.assertEqual(1,len(plans));self.assertEqual(1,len(plans[0]['weeks']))
        for url in ('/microcycles','/mesocycles'):
            html=self.client.get(url).text
            self.assertIn('<h1>Microcycles</h1>',html)
            self.assertNotIn('id="addWeek"',html)
            self.assertNotIn('Copy to next week',html)

    def test_program_naming_persists_and_regenerates_day_names(self):
        doc=document();doc.update(program_name='BS-Bridge',cycle=1,week=1)
        response=self.client.post('/api/mesocycles',json=doc)
        self.assertEqual(200,response.status_code,response.text)
        plan=response.json();url='/api/mesocycles/'+plan['id']
        self.assertEqual('BS-Bridge1.1',plan['name'])
        self.assertEqual(['BS-Bridge1.1.'+str(i) for i in (1,2,3)],[s['name'] for s in plan['weeks'][0]['sessions']])
        self.assertEqual('BS-Bridge',self.client.get(url).json()['program_name'])
        plan.update(cycle=2,week=3)
        updated=self.client.put(url,json=plan)
        self.assertEqual(200,updated.status_code,updated.text)
        self.assertEqual('BS-Bridge2.3.1',updated.json()['weeks'][0]['sessions'][0]['name'])
        plan=updated.json();plan['week']=0
        self.assertEqual(422,self.client.put(url,json=plan).status_code)

    def test_program_naming_cannot_rename_completed_sessions(self):
        doc=document();doc.update(program_name='BS-Bridge',cycle=1,week=1)
        plan=self.client.post('/api/mesocycles',json=doc).json()
        mesocycles.complete(mesocycles.PlanLink(mesocycle_id=plan['id'],session_id='day-a'),'saved-id','2026-10-18T10:00:00Z')
        plan['week']=2
        self.assertEqual(409,self.client.put('/api/mesocycles/'+plan['id'],json=plan).status_code)

    def test_blank_microcycle_can_be_saved_then_days_added_and_last_removed(self):
        doc=document();doc['weeks'][0]['sessions']=[]
        response=self.client.post('/api/mesocycles',json=doc)
        self.assertEqual(200,response.status_code,response.text)
        plan=response.json();url='/api/mesocycles/'+plan['id']
        self.assertEqual(409,self.client.post(url+'/activate').status_code)
        plan['weeks'][0]['sessions']=[{'id':'custom-day','name':'My day','exercises':[]}]
        added=self.client.put(url,json=plan).json()
        self.assertEqual('custom-day',added['weeks'][0]['sessions'][0]['id'])
        added['weeks'][0]['sessions']=[]
        removed=self.client.put(url,json=added)
        self.assertEqual(200,removed.status_code)
        self.assertEqual([],self.client.get(url).json()['weeks'][0]['sessions'])

    def test_old_untouched_day_defaults_clear_once_without_removing_real_plans(self):
        doc=document();doc['weeks'][0]['sessions']=[{'id':'d'+str(i),'name':'Day '+str(i),'exercises':[]} for i in (1,2,3)]
        blank=self.client.post('/api/mesocycles',json=doc).json()
        real=self.create()
        with main.get_db() as conn:
            conn.execute('DELETE FROM app_settings WHERE key = ?',('microcycle_blank_days_v1',))
        mesocycles.clear_initial_day_placeholders()
        self.assertEqual([],self.client.get('/api/mesocycles/'+blank['id']).json()['weeks'][0]['sessions'])
        self.assertEqual(real['weeks'],self.client.get('/api/mesocycles/'+real['id']).json()['weeks'])
        intentional=self.client.post('/api/mesocycles',json=doc).json()
        mesocycles.clear_initial_day_placeholders()
        self.assertEqual(3,len(self.client.get('/api/mesocycles/'+intentional['id']).json()['weeks'][0]['sessions']))

    def test_completed_day_with_fields_the_model_no_longer_has_still_allows_editing_other_days(self):
        # Plans saved while week text existed carry callout fields (amrap, backoff, ...) the model dropped.
        done=dict(id='done',name='Day 1',exercises=[dict(exercise_template_id='squat',title='Squat',notes='',
                  sets=[dict(reps=5,rpe=7,weight_kg=None,type='normal',ts=False,amrap=True,backoff=False)])])
        stored=dict(name='Old',program_name='',cycle=1,week=1,notes='',
                    weeks=[dict(name='Week 1',sessions=[done,dict(done,id='next',name='Day 2')])])
        with main.get_db() as conn:
            conn.execute('INSERT INTO mesocycles (id, document) VALUES (?, ?)',('old',json.dumps(stored)))
            conn.execute("INSERT INTO mesocycle_completions (mesocycle_id, session_id, hevy_workout_id, workout_start) VALUES ('old', 'done', NULL, '2026-11-01T10:00:00Z')")
        edited=json.loads(json.dumps(stored));edited['weeks'][0]['sessions'][1]['exercises'][0]['sets'][0]['reps']=3
        loaded=self.client.get('/api/mesocycles/old').json()
        response=self.client.put('/api/mesocycles/old',json=dict(edited,revision=loaded['revision']))
        self.assertEqual(200,response.status_code,response.text)
        changed=json.loads(json.dumps(stored));changed['weeks'][0]['sessions'][0]['exercises'][0]['sets'][0]['reps']=8
        refused=self.client.put('/api/mesocycles/old',json=dict(changed,revision=self.client.get('/api/mesocycles/old').json()['revision']))
        self.assertEqual(409,refused.status_code,'a real change to the completed day is still refused')


if __name__=='__main__':unittest.main()
