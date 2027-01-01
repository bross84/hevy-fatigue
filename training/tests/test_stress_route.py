import os
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from fastapi.testclient import TestClient
from training import app
from training import set_log
from training import stress_index
from training import stress_service


class TestStressRoute(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree,self.tmp,True)
        env=mock.patch.dict(os.environ,{'RACKBOOK_DB_PATH':os.path.join(self.tmp,'test.db')})
        env.start(); self.addCleanup(env.stop)
        self.client=TestClient(app.app)
        self.client.__enter__(); self.addCleanup(self.client.__exit__,None,None,None)
        patcher=mock.patch('training.app.hevy_api.HevyClient')
        self.hevy=patcher.start().return_value; self.addCleanup(patcher.stop)
        from training.tests import local_history
        self.host=local_history.register(self)
        stress_service.invalidate(); self.addCleanup(stress_service.invalidate)
        self.start=(datetime.now(timezone.utc)-timedelta(days=2)).isoformat()
        self.host.history=[{'workout_id':'h1','workout_start_time':self.start,
            'set_type':'normal','weight_kg':100,'reps':5,'rpe':None}]

    def test_preview_caches_history_but_updates_live_sets_and_local_rpe(self):
        entry={'title':'Test','start_time':self.start,'exercises':[{'exercise_template_id':'bench','sets':[
            {'type':'normal','weight_kg':100,'reps':5,'rpe':4.5}]}]}
        set_log.record(set_log.rows_from_entry(entry,'h1'))
        first=self.client.post('/movement-stress/bench',json={'sets':[]})
        self.assertEqual(200,first.status_code,first.text)
        data=first.json()
        self.assertEqual(1,data['window']['sessions'])
        self.assertEqual(0,data['rolling_7']['estimated_sets'])
        second=self.client.post('/movement-stress/bench',json={'sets':[
            {'type':'normal','weight_kg':100,'reps':5,'rpe':8}]})
        self.assertEqual(200,second.status_code,second.text)
        self.assertGreater(second.json()['rolling_7']['total'],data['rolling_7']['total'])
        self.assertEqual([['bench']],self.host.asked)  # read once, then cached
        self.hevy.exercise_history.assert_not_called()  # no Hevy call (ADR 0003, Phase 3)
        self.hevy.create_workout.assert_not_called()

    def test_isolates_movements_and_handles_network_errors(self):
        self.client.post('/movement-stress/bench',json={'sets':[]})
        self.client.post('/movement-stress/squat',json={'sets':[]})
        self.assertEqual([['bench'],['squat']],self.host.asked)
        self.host.exercise_history=mock.Mock(side_effect=RuntimeError('db'))
        result=self.client.post('/movement-stress/new',json={'sets':[]})
        self.assertEqual(200,result.status_code,result.text)  # a dashboard read failure leaves this app's saved sets
        history=self.client.get('/movement-stress/new/history')
        self.assertIsNone(history.json()['history_note'])
        self.hevy.create_workout.assert_not_called()

    def test_live_preview_exposes_aligned_rows_without_committing_unchecked_sets(self):
        planned = [{'type':'normal','weight_kg':100,'reps':5,'rpe':8},
                   {'type':'warmup','weight_kg':50,'reps':5,'rpe':5},
                   {'type':'normal','weight_kg':90,'reps':8,'rpe':None}]
        initial = self.client.post('/movement-stress/bench', json={'sets':[]}).json()
        response = self.client.post('/movement-stress/bench', json={'sets':[], 'preview_sets':planned})
        self.assertEqual(200, response.status_code, response.text)
        data = response.json()
        self.assertEqual(2, data['preview']['sets'])
        self.assertIsNone(data['preview_set_scores'][1])
        self.assertEqual(0, data['session']['sets'])
        self.assertEqual(initial['rolling_7'], data['rolling_7'])
        self.assertEqual(initial['rolling_28'], data['rolling_28'])
        self.assertAlmostEqual(data['preview']['total'], sum(s['total'] for s in data['preview_set_scores'] if s))
        self.hevy.create_workout.assert_not_called()

    def test_rejects_invalid_input_before_reading_hevy(self):
        for body in ({'sets':[{'weight_kg':100,'reps':5,'rpe':11}]},
                     {'session_start':'2026-10-17T10:00:00'}):
            response=self.client.post('/movement-stress/bench',json=body)
            self.assertEqual(422,response.status_code)
        self.hevy.exercise_history.assert_not_called()

    def test_dashboard_retroactively_scores_history_and_shares_preview_cache(self):
        response=self.client.get('/movement-stress/bench/history?days=0')
        self.assertEqual(200,response.status_code,response.text)
        data=response.json()
        self.assertEqual('bench',data['exercise_template_id'])
        self.assertEqual(1,data['available_sessions'])
        self.assertEqual(1,data['sessions'][0]['score']['estimated_sets'])
        self.assertIsNone(data['sessions'][0]['window']['median'])
        self.client.post('/movement-stress/bench',json={'sets':[]})
        self.assertEqual([['bench']],self.host.asked)
        self.hevy.exercise_history.assert_not_called()
        self.hevy.create_workout.assert_not_called()

    def test_dashboard_catalog_identifies_main_lifts_and_retains_other_movements(self):
        with app.get_db() as conn:
            conn.executemany('INSERT INTO hevy_exercise_cache (id,title) VALUES (?,?)',[
                ('sq',app.progress.LIFT_TITLES['squat']),('bp',app.progress.LIFT_TITLES['bench']),
                ('dl',app.progress.LIFT_TITLES['deadlift']),('row','Pendlay Row (Barbell)')])
        result=self.client.get('/stress/movements')
        self.assertEqual(200,result.status_code,result.text)
        values={r['id']:r['primary_key'] for r in result.json()}
        self.assertEqual({'sq':'squat','bp':'bench','dl':'deadlift','row':None},values)
        self.hevy.exercise_history.assert_not_called()

    def test_dashboard_page_and_invalid_history_range(self):
        response=self.client.get('/stress')
        self.assertEqual(200,response.status_code)
        self.assertIn('no-cache',response.headers['cache-control'])
        detail=self.client.get('/stress/details?movement=bench&days=180')
        self.assertEqual(200,detail.status_code)
        self.assertIn('no-cache',detail.headers['cache-control'])
        self.assertIn('detailsLink',response.text)
        self.assertIn('dashboardLink',detail.text)
        self.assertEqual(422,self.client.get('/movement-stress/bench/history?days=-1').status_code)
        self.hevy.exercise_history.assert_not_called()

    def weigh(self, kg=80.0):
        with app.get_db() as conn:
            conn.execute('INSERT INTO body_measurements (date, weight_kg) VALUES (?,?)',
                         ((datetime.now(timezone.utc)-timedelta(days=3)).date().isoformat(), kg))

    def both(self, sets, **extra):
        live=self.client.post('/movement-stress/pull',json={'sets':sets, **extra})
        self.assertEqual(200,live.status_code,live.text)
        history=self.client.get('/movement-stress/pull/history?days=0')
        self.assertEqual(200,history.status_code,history.text)
        return live.json(), history.json()

    def save_pull_ups(self, *sets):
        self.host.history=[]
        entry={'title':'Test','start_time':self.start,'exercises':[{'exercise_template_id':'pull','title':'Pull Up',
            'sets':[{'type':'normal','weight_kg':w,'reps':r,'rpe':e} for w,r,e in sets]}]}
        set_log.record(set_log.rows_from_entry(entry,'h1'))

    def score(self, weights, reps=5, rpe=8):
        return stress_index.session_score([{'weight_kg':w,'reps':reps,'rpe':rpe,'bodyweight':True} for w in weights])['total']

    def test_added_lift_counts_the_stored_body_weight_and_saved_rows_are_unchanged(self):
        self.weigh(); self.save_pull_ups((10,5,8),(None,5,8))
        saved=set_log.for_exercise('pull')
        self.host.kind='added'
        sets=[{'type':'normal','weight_kg':20,'reps':5,'rpe':8}]
        live, history=self.both(sets, preview_sets=sets+[{'type':'normal','weight_kg':None,'reps':5,'rpe':None}])
        self.assertAlmostEqual(self.score([90,80]),history['sessions'][0]['score']['total'])
        reference=stress_index.session_e1rm([{'weight_kg':90,'reps':5,'rpe':8}])
        today=stress_index.session_score([{'weight_kg':100,'reps':5,'rpe':8}],reference)['total']
        self.assertAlmostEqual(today,live['session']['total'])
        self.assertAlmostEqual(today,live['preview']['total'])
        self.assertEqual(1,live['preview']['unrated_sets'])
        self.assertEqual(saved,set_log.for_exercise('pull'))

    def test_partial_and_unrated_sets(self):
        self.save_pull_ups((45,8,8),(None,8,None))
        self.host.kind='partial'
        live, history=self.both([{'type':'normal','weight_kg':45,'reps':8,'rpe':None}])
        score=history['sessions'][0]['score']
        self.assertAlmostEqual(self.score([None],reps=8),score['total'])
        self.assertEqual((1,1,0,0),(score['sets'],score['unrated_sets'],score['skipped_sets'],score['estimated_sets']))
        self.assertEqual((0,1,0),(live['session']['sets'],live['session']['unrated_sets'],live['session']['skipped_sets']))

    def test_a_changed_kind_shows_without_waiting_for_the_cache(self):
        self.save_pull_ups((None,8,8))
        self.host.history=[{'workout_id':'old','workout_start_time':self.start,'set_type':'normal',
            'weight_kg':None,'reps':8,'rpe':8}]
        first=self.both([])[1]
        self.assertEqual(2,first['current']['rolling_7']['skipped_sets'])
        self.host.kind='partial'
        second=self.both([])[1]
        self.assertEqual(0,second['current']['rolling_7']['skipped_sets'])
        self.assertEqual(2,second['current']['rolling_7']['sets'])
        self.assertEqual(1,len(self.host.asked))

    def test_a_failing_provider_scores_a_library_bodyweight_exercise_from_reps_and_rpe(self):
        self.save_pull_ups((None,8,8))
        with app.get_db() as conn:
            conn.execute("""INSERT INTO local_exercises(id,title,exercise_type,origin,hevy_id,created_at,updated_at)
                VALUES('l1','Pull Up','bodyweight_reps','hevy','pull',0,0)""")
        self.host.bodyweight_kind=mock.Mock(side_effect=RuntimeError('db'))
        with self.assertLogs('training.host_reader','ERROR'):
            live, history=self.both([{'type':'normal','weight_kg':None,'reps':8,'rpe':8}])
        self.assertEqual(1,live['session']['sets'])
        self.assertEqual(1,history['sessions'][0]['score']['sets'])


if __name__=='__main__':
    unittest.main()
