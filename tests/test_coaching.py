"""Coaching evidence and provider integration on isolated databases; no real API calls."""
from contextlib import closing
from datetime import date, timedelta
import json
import os
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch, MagicMock
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import ai_provider
import coaching
import main
from database import Base, DailyReadiness, WorkoutLog, WorkoutSession, CoachingConversation, CoachingTurn
from training import storage as logger

DAY = date(2026,11,5)


class CoachingTests(TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/'logging.db'
        self.env=patch.dict(os.environ,RACKBOOK_DB_PATH=str(self.path),COACH_TOOLS_ENABLED='0')
        self.env.start()
        logger.init_db()
        self.engine=create_engine('sqlite://',connect_args={'check_same_thread':False},poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.sessions=sessionmaker(bind=self.engine)
        self.db=self.sessions()
        def dependency():
            with self.sessions() as db: yield db
        main.app.dependency_overrides[main.get_db]=dependency
        self.client=TestClient(main.app)
        self.persist=patch.object(main,'SessionLocal',self.sessions)
        self.persist.start()

    def tearDown(self):
        self.client.close()
        main.app.dependency_overrides.clear()
        self.persist.stop()
        self.db.close()
        self.engine.dispose()
        self.env.stop()
        self.temp.cleanup()

    def imported(self, identity, day, reps=5):
        self.db.add(WorkoutSession(hevy_workout_id=identity,workout_date=day,workout_title='Strength'))
        self.db.add(WorkoutLog(workout_id=identity,date=day,exercise_id='sq',exercise_title='Squat',
                               set_number=1,weight_lbs=220.462262185,reps=reps,rpe=7))
        self.db.commit()

    def exact(self, identity, day, *, reps=5, rpe=7, kg=100, basis='e1rm', source='entered', at=None):
        at=at or str(day)+'T12:00:00Z'
        raw=dict(exercise_template_id='sq',sets=[dict(review=dict(basis=basis,rpe_source=source))])
        with logger.get_db() as conn:
            conn.execute('INSERT INTO logged_sets (hevy_workout_id,workout_start,exercise_template_id,exercise_title,set_number,set_type,weight_kg,reps,rpe,is_ts,target_rpe) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                         (identity,at,'sq','Squat',1,'normal',kg,reps,rpe,1,6))
            conn.execute('INSERT INTO session_reviews VALUES (?,?,?,?,?)',(identity,at,json.dumps(dict(source='plan')),json.dumps([raw]),json.dumps(dict(title='Local session'))))

    def test_all_history_deduplicated_local_precedence_and_sparse_monitoring(self):
        for i in range(12): self.imported(str(i),DAY-timedelta(days=i*10))
        self.exact('0',DAY,kg=102.5)
        self.db.add(DailyReadiness(date=DAY,tiredness=0,perceived_recovery=None))
        self.db.commit()
        before=self.path.read_bytes()
        report=coaching.build_report(self.db,today=DAY)
        self.assertEqual(report['coverage']['sessions'],12)
        self.assertEqual(report['coverage']['training_span_days'],110)
        self.assertEqual(report['coverage']['complete_daily_checkins'],0)
        self.assertEqual(report['coverage']['missing_checkin_dates'],report['window']['calendar_days']-1)
        ex=report['exercises'][0]
        self.assertEqual(ex['exposure_count'],12)
        self.assertEqual(ex['median_interval_days'],10)
        self.assertEqual(ex['known_working_sets'],1)
        self.assertEqual(ex['unknown_role_sets'],11)
        self.assertEqual(ex['recent_exposures'][-1]['sets'][0]['weight_kg'],102.5)
        self.assertEqual(ex['recent_exposures'][-1]['sets'][0]['target_rpe'],6)
        self.assertEqual(ex['entered_target_comparisons']['mean_rpe_error'],1)
        self.assertEqual(report['recent_sessions'][-2]['sets'][0]['target_rpe'],None)
        self.assertEqual(report['coverage']['local_source'],'available')
        self.assertEqual(self.path.read_bytes(),before)

    def test_comparisons_require_same_reps_effort_role_and_known_basis(self):
        for i,opts in enumerate([{},dict(kg=105),dict(reps=3),dict(rpe=8),dict(basis='manual'),dict(source='copied_target')]):
            self.exact(str(i),DAY-timedelta(days=20-i*3),**opts)
        ex=coaching.build_report(self.db,today=DAY)['exercises'][0]
        self.assertEqual(ex['exposure_count'],6)
        self.assertEqual(len(ex['matched_load_comparisons']),1)
        self.assertEqual(ex['matched_load_comparisons'][0]['load_change_pct'],5)
        self.assertEqual(ex['matched_load_comparisons'][0]['exposures'],2)
        self.assertEqual(ex['sets_by_reps'],{'5':5,'3':1})
        self.assertNotIn('e1rm',ex)

    def test_window_and_missing_logger_do_not_create_database(self):
        self.imported('old',DAY-timedelta(days=200))
        self.imported('future',DAY+timedelta(days=1))
        absent=Path(self.temp.name)/'absent.db'
        with patch.dict(os.environ,RACKBOOK_DB_PATH=str(absent)):
            report=coaching.build_report(self.db,today=DAY)
        self.assertEqual(report['coverage']['sessions'],0)
        self.assertEqual(report['coverage']['local_source'],'unavailable_or_incomplete')
        self.assertFalse(absent.exists())

    def test_plan_pretraining_and_feedback_are_context_not_writes(self):
        with logger.get_db() as conn:
            conn.execute('INSERT INTO mesocycles(id,document,active) VALUES (?,?,1)',('plan',json.dumps(dict(name='My program',notes='Goal: strength',weeks=[]))))
            conn.execute('INSERT INTO session_soreness(hevy_workout_id,workout_start,squat,squat_pain) VALUES (?,?,?,?)',('w',str(DAY),0,0))
        report=coaching.build_report(self.db,today=DAY)
        self.assertEqual(report['saved_plans'][0]['document']['notes'],'Goal: strength')
        self.assertEqual(report['pretraining_checkins'][0]['squat'],0)
        self.assertEqual(len(report['references']),3)
        self.assertEqual({r['url'] for r in report['references']}, {
            'https://pubmed.ncbi.nlm.nih.gov/19204579/',
            'https://pubmed.ncbi.nlm.nih.gov/33520457/',
            'https://pubmed.ncbi.nlm.nih.gov/35044672/',
        })

    def test_motivation_is_separate_raw_evidence_missing_is_not_zero(self):
        from training.motivation import record
        monitoring=main._build_diagnostics_snapshot(self.db)
        with logger.get_db() as conn:
            record(dict(start_time=str(DAY)+'T12:00:00Z',motivation=dict(level=3,reason='stale',note='Bored',timing='before_working_sets',recorded_at=str(DAY)+'T11:55:00Z')),'w',conn)
        before=self.path.read_bytes()
        report=coaching.build_report(self.db,today=DAY)
        self.assertEqual(report['motivation_checkins'][0]['level'],3)
        self.assertEqual(report['motivation_checkins'][0]['reason'],'stale')
        provider_context=coaching.messages(dict(evidence=report,turns=[]),'Review my training')[0]['content']
        supplied=json.loads(provider_context.split('FROZEN TRAINING REPORT:\n',1)[1])
        self.assertEqual(supplied['motivation_checkins'][0]['note'],'Bored')
        self.assertEqual(supplied['motivation_checkins'],report['motivation_checkins'])
        self.assertEqual(report['daily_checkins'],[])
        self.assertEqual(report['coverage']['complete_daily_checkins'],0)
        self.assertEqual(self.path.read_bytes(),before)
        self.assertEqual(main._build_diagnostics_snapshot(self.db),monitoring)
        self.assertIn('Motivation is separate from fatigue',coaching.BRIEF)
        self.assertIn('One low-motivation day is not evidence',coaching.BRIEF)

    def test_brief_tells_the_model_to_end_a_call_with_the_weekly_summary_block(self):
        from training import weekly_summary
        self.assertIn('weekly coaching call (week_context.kind call)',coaching.BRIEF)
        self.assertIn('```'+weekly_summary.FENCE,coaching.BRIEF)
        self.assertIn('"version":"weekly-summary-v1"',coaching.BRIEF)
        self.assertIn('verdict is keep',coaching.BRIEF)
        self.assertIn('Never put sets, reps, RPE or weights',coaching.BRIEF)

    def test_late_evening_eastern_workout_belongs_to_its_local_day(self):
        # 11:35 pm Eastern on 5 November is stored by the logger as 04:35 UTC on 6 November.
        from training.motivation import record
        late='2026-11-06T04:35:00.000Z'
        with patch.dict(os.environ,TZ='America/New_York'):
            self.exact('late',DAY,at=late)
            with logger.get_db() as conn:
                record(dict(start_time=late,motivation=dict(level=2,reason='fatigue',note='Late session',
                    timing='before_working_sets',recorded_at='2026-11-06T04:30:00Z')),'late',conn)
            report=coaching.build_report(self.db,today=DAY)
            self.assertEqual([r['note'] for r in report['motivation_checkins']],['Late session'])
            self.assertEqual([x['last_date'] for x in report['exercises']],[str(DAY)])
            # Daily readiness for the 5th keeps its same-day cutoff: training ends the day before.
            earlier=coaching.build_report(self.db,today=DAY-timedelta(days=1))
            self.assertEqual(earlier['motivation_checkins'],[])
            self.assertEqual(earlier['exercises'],[])
            # Evidence read the logging database without changing it.
            self.assertEqual(coaching.local_evidence(DAY,DAY)['status'],'available')

    def create(self):
        identity=str(uuid4())
        with patch.object(coaching,'build_report',return_value=dict(captured_at=coaching.now_iso(),version=coaching.VERSION,references=coaching.REFERENCES)):
            result=self.client.post('/api/ai/conversations',json=dict(id=identity))
        self.assertEqual(result.status_code,200,result.text)
        return identity,result.json()

    def provider(self, chunks):
        client=MagicMock()
        response=client.send.return_value
        response.status_code=200
        response.iter_text.return_value=iter(chunks)
        return patch.object(main.httpx,'Client',return_value=client),client

    def send(self, identity, seq=0, turn=None, message='Review my training'):
        return self.client.post('/api/ai/conversations/'+identity+'/messages',json=dict(id=turn or str(uuid4()),message=message,model='test/model',expected_sequence=seq))

    def sent_system(self, remote, index=0):
        return remote.build_request.call_args_list[index].kwargs['json']['messages'][0]['content']

    def test_lookups_are_on_when_the_switch_is_not_set(self):
        identity,_=self.create()
        provider,remote=self.provider(['data: {"choices":[{"delta":{"content":"Keep."}}]}\n\ndata: [DONE]\n\n'])
        with patch.dict(os.environ),patch.object(main,'_get_ai_api_key',return_value='mock-only'),provider:
            os.environ.pop('COACH_TOOLS_ENABLED',None)
            self.assertEqual(self.send(identity).status_code,200)
        self.assertEqual(5,len(remote.build_request.call_args.kwargs['json']['tools']))
        self.assertIn('LOOKUPS:',self.sent_system(remote))

    def test_switched_off_no_lookups_are_offered(self):
        identity,_=self.create()
        provider,remote=self.provider(['data: {"choices":[{"delta":{"content":"Keep."}}]}\n\ndata: [DONE]\n\n'])
        with patch.object(main,'_get_ai_api_key',return_value='mock-only'),provider:
            self.assertEqual(self.send(identity).status_code,200)
        self.assertNotIn('tools',remote.build_request.call_args.kwargs['json'])
        self.assertNotIn('LOOKUPS:',self.sent_system(remote))

    def test_switched_on_the_coach_is_offered_the_five_lookups_and_told_about_them(self):
        identity,_=self.create()
        provider,remote=self.provider(['data: {"choices":[{"delta":{"content":"Keep."}}]}\n\ndata: [DONE]\n\n'])
        with patch.dict(os.environ,COACH_TOOLS_ENABLED='1'),patch.object(main,'_get_ai_api_key',return_value='mock-only'),provider:
            self.assertEqual(self.send(identity).status_code,200)
        body=remote.build_request.call_args.kwargs['json']
        self.assertEqual(['current_block','microcycle','past_conversations','plan_document','recent_sessions'],sorted(t['function']['name'] for t in body['tools']))
        self.assertIn('LOOKUPS:',body['messages'][0]['content'])
        self.assertEqual('complete',self.client.get('/api/ai/conversations/'+identity).json()['turns'][0]['status'])

    def test_a_daily_recommendation_turn_never_gets_lookups(self):
        identity,_=self.create()
        provider,remote=self.provider(['data: {"choices":[{"delta":{"content":"Keep."}}]}\n\ndata: [DONE]\n\n'])
        with patch.dict(os.environ,COACH_TOOLS_ENABLED='1'),patch.object(coaching,'needs_daily_recommendation',return_value=True),\
                patch.object(main,'_get_ai_api_key',return_value='mock-only'),provider:
            self.send(identity)
        self.assertNotIn('tools',remote.build_request.call_args.kwargs['json'])

    def test_a_lookup_runs_against_the_logger_data_and_the_answer_is_saved(self):
        identity,_=self.create()
        with logger.get_db() as conn:
            conn.execute("INSERT INTO mesocycles (id, document, active) VALUES ('p5', ?, 1)",
                         (json.dumps(dict(name='KBR1.5',program_name='KBR',cycle=1,week=5,weeks=[dict(sessions=[dict(id='a',name='Push',exercises=[])])])),))
        client=MagicMock()
        asks='data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c1","function":{"name":"current_block","arguments":"{}"}}]}}]}\n\ndata: [DONE]\n\n'
        first,second=client.send.side_effect=[MagicMock(status_code=200),MagicMock(status_code=200)]
        first.iter_text.return_value=iter([asks])
        second.iter_text.return_value=iter(['data: {"choices":[{"delta":{"content":"Repeat KBR1.5."}}]}\n\ndata: [DONE]\n\n'])
        with patch.dict(os.environ,COACH_TOOLS_ENABLED='1'),patch.object(main,'_get_ai_api_key',return_value='mock-only'),\
                patch.object(main.httpx,'Client',return_value=client):
            self.assertEqual(self.send(identity).status_code,200)
        tool_message=client.build_request.call_args_list[1].kwargs['json']['messages'][-1]
        self.assertEqual('tool',tool_message['role'])
        self.assertEqual(['KBR1.5'],[p['name'] for p in json.loads(tool_message['content'])['plans']])
        saved=self.client.get('/api/ai/conversations/'+identity).json()['turns'][0]
        self.assertEqual(('complete','Repeat KBR1.5.'),(saved['status'],saved['response']))

    def test_stream_and_followup_persist_with_frozen_evidence_and_selected_model(self):
        identity,view=self.create()
        provider,remote=self.provider(['data: {"choices":[{"delta":{"content":"Keep the current plan."}}]}\n\ndata: [DONE]\n\n'])
        with patch.object(main,'_get_ai_api_key',return_value='mock-only'),provider:
            result=self.send(identity)
        self.assertEqual(result.status_code,200)
        self.assertIn('[DONE]',result.text)
        saved=self.client.get('/api/ai/conversations/'+identity).json()
        self.assertEqual(saved['turns'][0]['status'],'complete')
        self.assertEqual(saved['turns'][0]['response'],'Keep the current plan.')
        self.assertEqual(saved['evidence'],view['evidence'])
        req=remote.build_request.call_args.kwargs['json']
        self.assertEqual(req['model'],'test/model')
        self.assertIn('AI-assisted program creation',req['messages'][0]['content'])
        provider,remote=self.provider(['data: {"choices":[{"delta":{"content":"Let us discuss the goal."}}]}\n\ndata: [DONE]\n\n'])
        with patch.object(main,'_get_ai_api_key',return_value='mock-only'),provider:
            self.assertEqual(self.send(identity,1,message='Could we change phases?').status_code,200)
        req=remote.build_request.call_args.kwargs['json']
        self.assertEqual(req['messages'][2]['content'],'Keep the current plan.')
        self.assertEqual(len(self.client.get('/api/ai/conversations/'+identity).json()['turns']),2)
        self.assertEqual(self.client.get('/api/ai/conversations').json()[0]['id'],identity)

    def test_a_saved_conversation_keeps_its_old_model_tag_and_wording(self):
        # #366: new reports use new tags; a saved report is returned exactly as it was stored.
        old_name='rack'+'book'
        tag=old_name+'-stress-v2'
        identity=str(uuid4())
        evidence=dict(captured_at=coaching.now_iso(),version=coaching.VERSION,references=coaching.REFERENCES,
                      stress_model=old_name.title()+' stress index: saved wording',
                      exercises=[dict(exercise_id='sq',title='Squat',stress=dict(model_version=tag,scored_sessions=1))])
        stored=json.dumps(evidence)
        self.db.add(CoachingConversation(id=identity,created_at=coaching.now_iso(),evidence=stored))
        self.db.add(CoachingTurn(id=str(uuid4()),conversation_id=identity,sequence=1,message='Review',response='Scored with '+tag,
                                 status='complete',model='test/model',created_at=coaching.now_iso()))
        self.db.commit()
        saved=self.client.get('/api/ai/conversations/'+identity).json()
        self.assertEqual(evidence,saved['evidence'])
        self.assertEqual('Scored with '+tag,saved['turns'][0]['response'])
        self.db.expire_all()
        self.assertEqual(stored,self.db.get(CoachingConversation,identity).evidence)

    def test_saved_provider_and_model_decide_where_and_what_the_coach_sends(self):
        identity,_=self.create()
        provider,remote=self.provider(['data: [DONE]\n\n'])
        with patch.object(main,'_get_ai_api_key',return_value='mock-only'),provider:
            self.send(identity)
        self.assertEqual(remote.build_request.call_args.args[1],'https://openrouter.ai/api/v1/chat/completions')
        self.assertEqual(remote.build_request.call_args.kwargs['json']['model'],'test/model')
        identity,_=self.create()
        main._set_setting_value(self.db,ai_provider.PROVIDER_KEY,'groq');main._set_setting_value(self.db,ai_provider.MODEL_KEY,'saved/model');self.db.commit()
        provider,remote=self.provider(['data: [DONE]\n\n'])
        with patch.object(main,'_get_ai_api_key',return_value='mock-only'),provider:
            self.assertEqual(self.send(identity).status_code,200)
        self.assertEqual(remote.build_request.call_args.args[1],'https://api.groq.com/openai/v1/chat/completions')
        self.assertEqual(remote.build_request.call_args.kwargs['json']['model'],'saved/model')
        self.assertEqual(self.client.get('/api/ai/conversations/'+identity).json()['turns'][0]['model'],'saved/model')

    def test_a_provider_with_no_address_stops_before_any_turn_is_recorded(self):
        identity,_=self.create()
        main._set_setting_value(self.db,ai_provider.PROVIDER_KEY,'other');self.db.commit()
        with patch.object(main,'_get_ai_api_key',return_value='mock-only'),patch.object(main,'_stream_openrouter') as remote:
            self.assertEqual(self.send(identity).status_code,422)
            remote.assert_not_called()
        self.assertEqual(self.client.get('/api/ai/conversations/'+identity).json()['turns'],[])

    def test_idempotent_snapshot_and_prior_review_excerpts(self):
        identity,view=self.create()
        with patch.object(coaching,'build_report',side_effect=AssertionError('must not recapture')):
            repeated=self.client.post('/api/ai/conversations',json=dict(id=identity))
        self.assertEqual(repeated.json()['evidence'],view['evidence'])
        self.db.add(CoachingTurn(id=str(uuid4()),conversation_id=identity,sequence=1,message='Goal: strength',response='Proposed next phase',status='complete',model='test/model',created_at=coaching.now_iso()))
        self.db.commit()
        report=coaching.build_report(self.db,today=DAY)
        self.assertEqual(report['prior_review_excerpts'][0]['turns'][0]['message'],'Goal: strength')

    def test_empty_and_failed_chats_do_not_take_a_prior_review_place(self):
        answered=[self.create()[0] for _ in range(3)]
        for identity in answered:
            self.db.add(CoachingTurn(id=str(uuid4()),conversation_id=identity,sequence=1,message='Goal',response='Noted',status='complete',model='test/model',created_at=coaching.now_iso()))
        self.create()
        failed,_=self.create()
        self.db.add(CoachingTurn(id=str(uuid4()),conversation_id=failed,sequence=1,message='Goal',response=None,status='failed',model='test/model',created_at=coaching.now_iso()))
        self.db.commit()
        prior=coaching.build_report(self.db,today=DAY)['prior_review_excerpts']
        self.assertEqual(sorted(p['id'] for p in prior),sorted(answered))

    def test_over_budget_shortens_earlier_chats_and_drops_them_only_after_stale_movements(self):
        def report():
            chat=lambda n:dict(id=str(n),evidence_date='2026-01-01',turns=[dict(message='m'*4000,response='r'*4000)]*4)
            stale=dict(exercise_id='old',last_date='2025-01-01',exposure_count=1,recent_exposures=[],pad='s'*20000,
                       microcycles=dict(rows=[]))
            return dict(prior_review_excerpts=[chat(n) for n in range(3)],recommendation_feedback=[dict(pad='f'*5000)],
                        proposal_outcomes=[],preserved_sessions=[dict(pad='p'*1000)],exercises=[stale],saved_plans=[],
                        pretraining_checkins=[],motivation_checkins=[],confirmed_session_checkins=[],recent_sessions=[],
                        limitations=[])
        size=lambda value:len(coaching.encode(value))
        def trim(limit):
            value=report()
            coaching._trim_to_budget(value,limit,lambda:size(value),set(),set())
            return value
        untouched=trim(size(report()))
        self.assertEqual(untouched,report())
        # Shortening, then the other history, then the stale movement: the short excerpts survive.
        value=trim(9500)
        self.assertEqual([p['id'] for p in value['prior_review_excerpts']],['0','1'])
        self.assertEqual([len(t['message']) for t in value['prior_review_excerpts'][0]['turns']],[800,800])
        self.assertEqual((value['recommendation_feedback'],value['exercises']),([],[]))
        self.assertTrue(any(n.startswith('prior_review_excerpts: shortened') for n in value['limitations']))
        self.assertNotIn('prior_review_excerpts: older detail omitted for context size.',value['limitations'])
        self.assertEqual(len(value['preserved_sessions']),1)
        value=trim(4000)
        self.assertEqual((value['prior_review_excerpts'],len(value['preserved_sessions'])),([],1))
        self.assertIn('prior_review_excerpts: older detail omitted for context size.',value['limitations'])

    def test_deleted_review_leaves_list_and_coach_memory_but_keeps_record(self):
        kept,_=self.create()
        gone,_=self.create()
        for identity,message in ((kept,'Goal: strength'),(gone,'Wrong goal: marathon')):
            self.db.add(CoachingTurn(id=str(uuid4()),conversation_id=identity,sequence=1,message=message,response='Noted',status='complete',model='test/model',created_at=coaching.now_iso()))
        self.db.commit()
        result=self.client.delete('/api/ai/conversations/'+gone)
        self.assertEqual(result.status_code,200,result.text)
        hidden_at=result.json()['hidden_at']
        self.assertTrue(hidden_at)
        self.assertEqual([row['id'] for row in self.client.get('/api/ai/conversations').json()],[kept])
        prior=coaching.build_report(self.db,today=DAY)['prior_review_excerpts']
        self.assertEqual([p['id'] for p in prior],[kept])
        self.assertNotIn('marathon',json.dumps(prior))
        # The record and its turns stay, so fixed review identities are not re-generated.
        self.assertEqual(self.client.get('/api/ai/conversations/'+gone).json()['turns'][0]['message'],'Wrong goal: marathon')
        self.assertEqual(self.db.query(CoachingTurn).filter_by(conversation_id=gone).count(),1)
        self.assertEqual(self.client.delete('/api/ai/conversations/'+gone).json()['hidden_at'],hidden_at)
        self.assertEqual(self.client.delete('/api/ai/conversations/'+str(uuid4())).status_code,404)
        self.assertEqual(self.client.delete('/api/ai/conversations/not-a-uuid').status_code,422)

    def test_reply_in_progress_blocks_delete_but_a_stuck_one_does_not(self):
        identity,_=self.create()
        turn=CoachingTurn(id=str(uuid4()),conversation_id=identity,sequence=1,message='Review',response=None,status='pending',model='test/model',created_at=coaching.now_iso())
        self.db.add(turn);self.db.commit()
        result=self.client.delete('/api/ai/conversations/'+identity)
        self.assertEqual(result.status_code,409)
        self.assertIn('still replying',result.json()['detail'])
        self.assertEqual(len(self.client.get('/api/ai/conversations').json()),1)
        turn.created_at=(coaching.datetime.now(coaching.timezone.utc)-timedelta(minutes=6)).isoformat();self.db.commit()
        self.assertEqual(self.client.delete('/api/ai/conversations/'+identity).status_code,200)
        self.assertEqual(self.client.get('/api/ai/conversations').json(),[])

    def test_startup_adds_the_hidden_marker_to_existing_reviews(self):
        import database
        from sqlalchemy import text
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        engine=create_engine('sqlite:///'+str(Path(folder.name)/'host.db'),connect_args={'check_same_thread':False})
        try:
            with engine.begin() as conn:
                conn.execute(text('CREATE TABLE coaching_conversations (id VARCHAR PRIMARY KEY, created_at VARCHAR, evidence VARCHAR)'))
                conn.execute(text("INSERT INTO coaching_conversations VALUES ('old','2026-11-01T00:00:00+00:00','{}')"))
            with patch.object(database,'engine',engine):
                database.init_db()
                database.init_db()
            with engine.connect() as conn:
                self.assertIn('hidden_at',{row[1] for row in conn.execute(text('PRAGMA table_info(coaching_conversations)'))})
                self.assertEqual(conn.execute(text("SELECT hidden_at FROM coaching_conversations WHERE id='old'")).fetchone()[0],None)
        finally:
            # Windows cannot remove an open database file.
            engine.dispose()

    def test_failed_and_interrupted_responses_are_durable_and_not_reposted(self):
        identity,_=self.create()
        provider,remote=self.provider(['data: {"choices":[{"delta":{"content":"Partial"}}]}\n\n'])
        turn=str(uuid4())
        with patch.object(main,'_get_ai_api_key',return_value='mock-only'),provider:
            result=self.send(identity,turn=turn)
            repeated=self.send(identity,turn=turn)
        self.assertIn('interrupted',result.text)
        self.assertEqual(repeated.status_code,409)
        self.assertEqual(remote.send.call_count,1)
        saved=self.client.get('/api/ai/conversations/'+identity).json()
        self.assertEqual(saved['turns'][0]['response'],'Partial')
        self.assertEqual(saved['turns'][0]['status'],'interrupted')
        self.assertEqual(self.client.get('/training/log').status_code,200)

    def test_missing_key_pending_and_stale_conversation_are_explicit(self):
        identity,_=self.create()
        with patch.object(main,'_get_ai_api_key',return_value=None):
            self.assertEqual(self.send(identity).status_code,422)
        self.assertEqual(self.client.get('/api/ai/conversations/'+identity).json()['turns'],[])
        self.db.add(CoachingTurn(id=str(uuid4()),conversation_id=identity,sequence=1,message='test',response=None,status='pending',model='test/model',created_at=coaching.now_iso()))
        self.db.commit()
        with patch.object(main,'_get_ai_api_key',return_value='mock-only'),patch.object(main,'_stream_openrouter') as remote:
            self.assertEqual(self.send(identity,1).status_code,409)
            remote.assert_not_called()

    def test_provider_setup_failure_recorded_without_program_changes(self):
        identity,_=self.create()
        with patch.object(main,'_get_ai_api_key',return_value='mock-only'),patch.object(main,'_stream_openrouter',side_effect=main.HTTPException(502,'Provider unavailable')):
            self.assertEqual(self.send(identity).status_code,502)
        saved=self.client.get('/api/ai/conversations/'+identity).json()
        self.assertEqual(saved['turns'][0]['status'],'failed')
        with logger.get_db() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM logged_sets').fetchone()[0],0)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM mesocycles').fetchone()[0],0)

    def test_stale_sequence_rejected_and_partial_response_labelled_in_context(self):
        identity,_=self.create()
        self.db.add(CoachingTurn(id=str(uuid4()),conversation_id=identity,sequence=1,message='First',response='Incomplete claim',status='interrupted',model='test/model',created_at=coaching.now_iso()))
        self.db.commit()
        with patch.object(main,'_get_ai_api_key',return_value='mock-only'),patch.object(main,'_stream_openrouter') as remote:
            self.assertEqual(self.send(identity,0).status_code,409)
            remote.assert_not_called()
        view=self.client.get('/api/ai/conversations/'+identity).json()
        self.assertIn('Recorded partial response',coaching.messages(view,'Next question')[2]['content'])

    def test_context_size_omissions_are_explicit_and_totals_survive(self):
        self.imported('w',DAY)
        with logger.get_db() as conn:
            conn.execute('INSERT INTO mesocycles(id,document,active) VALUES (?,?,1)',('p',json.dumps(dict(notes='x'*5000))))
        baseline=coaching.build_report(self.db,today=DAY)
        with patch.object(coaching,'MAX_CONTEXT_CHARS',len(coaching.encode(baseline))-4000):
            report=coaching.build_report(self.db,today=DAY)
        self.assertEqual(report['coverage']['sessions'],1)
        self.assertEqual(report['exercises'][0]['exposure_count'],1)
        self.assertEqual(report['saved_plans'],[])
        self.assertTrue(any('saved_plans' in note and 'omitted' in note for note in report['limitations']))

    def lifted(self, identity, day, lifts):
        self.db.add(WorkoutSession(hevy_workout_id=identity,workout_date=day,workout_title='Strength'))
        for exercise_id,title in lifts:
            for number in range(1,4):
                self.db.add(WorkoutLog(workout_id=identity,date=day,exercise_id=exercise_id,exercise_title=title,
                                       set_number=number,weight_lbs=100+number*5,reps=8,rpe=7))

    def long_history(self, today):
        """Twelve recent sessions, eight stale accessories and one old lift kept in the active plan."""
        for k in range(12):
            self.lifted(f'recent{k}',today-timedelta(days=2*k),[('sq','Squat'),('bench','Bench Press')])
        for i in range(8):
            for k in range(6):
                self.lifted(f'old{i}-{k}',today-timedelta(days=40+i*12+k),[(f'old{i}',f'Old accessory {i}')])
        self.lifted('plan-old',today-timedelta(days=150),[('planold','Planned lift')])
        self.db.commit()
        plan=dict(weeks=[dict(sessions=[dict(id='s1',exercises=[dict(exercise_template_id='planold',title='Planned lift')])])])
        with logger.get_db() as conn:
            conn.execute('INSERT INTO mesocycles(id,document,active) VALUES (?,?,1)',('p',json.dumps(plan)))
        return {f'old{i}' for i in range(8)}

    def sweep(self, today):
        """Build at falling limits until the report can no longer fit; every build must fit."""
        full=coaching.build_report(self.db,today=today,context_limit=10**8)
        size=len(coaching.encode(full))
        built=[]
        for limit in range(size,0,-max(1,size//80)):
            try:
                report=coaching.build_report(self.db,today=today,context_limit=limit)
            except coaching.ContextBudgetError:
                break
            self.assertLessEqual(len(coaching.encode(report)),limit)
            built.append(report)
        return full,built

    def test_stale_movements_are_dropped_before_recent_sessions_and_raw_sets(self):
        stale=self.long_history(DAY)
        full,built=self.sweep(DAY)
        by_id={ex['exercise_id']:ex for ex in full['exercises']}
        self.assertEqual(set(by_id),stale|{'sq','bench','planold'})
        def first(prefix):
            return next(r for r in built if any(n.startswith(prefix) for n in r['limitations']))
        # The first cut removes whole stale entries, least recent first; recent detail is untouched.
        report=first('exercises:')
        kept={ex['exercise_id'] for ex in report['exercises']}
        dropped=set(by_id)-kept
        self.assertTrue(dropped and dropped<stale)
        self.assertLess(max(by_id[i]['last_date'] for i in dropped),min(by_id[i]['last_date'] for i in stale-dropped))
        self.assertEqual(report['recent_sessions'],full['recent_sessions'])
        for ex in report['exercises']:
            self.assertEqual(ex['recent_exposures'],by_id[ex['exercise_id']]['recent_exposures'])
        self.assertLessEqual(dropped,{m['exercise_template_id'] for m in report['known_movements']})
        self.assertFalse(any('raw sets' in n or 'recent_sessions' in n for n in report['limitations']))
        # Recent sessions are the last detail cut: every stale entry and every per-movement raw set
        # is gone first, while movements in the latest sessions and the active plan keep their entries.
        report=first('recent_sessions:')
        self.assertEqual({ex['exercise_id'] for ex in report['exercises']},{'sq','bench','planold'})
        self.assertTrue(all(ex['recent_exposures']==[] for ex in report['exercises']))
        for prefix in ('exercises: 8 entries','Per-session stress detail omitted','Per-exposure progress points omitted',
                       'Per-movement microcycle history trimmed','Per-exercise raw sets omitted'):
            self.assertTrue(any(n.startswith(prefix) for n in report['limitations']),prefix)
        # Raw sets shrink oldest exposure first before they are omitted.
        partial=first('Per-exercise raw sets trimmed')
        self.assertEqual(partial['recent_sessions'],full['recent_sessions'])
        self.assertTrue(all(0<len(ex['recent_exposures'])<coaching.RECENT_EXPOSURES and
                            ex['recent_exposures']==by_id[ex['exercise_id']]['recent_exposures'][-len(ex['recent_exposures']):]
                            for ex in partial['exercises'] if by_id[ex['exercise_id']]['exposure_count']>1))
        # The summaries were calculated from the full window before any trimming.
        for key in ('progress_summary','pattern_stress_index','microcycle_summary','workload_windows','coverage','known_movements'):
            self.assertEqual(built[-1][key],full[key])

    def test_evidence_under_budget_is_unchanged(self):
        self.long_history(DAY)
        report=coaching.build_report(self.db,today=DAY)
        untrimmed=coaching.build_report(self.db,today=DAY,context_limit=10**8)
        self.assertLess(len(coaching.encode(untrimmed)),coaching.MAX_CONTEXT_CHARS)
        self.assertEqual({**report,'captured_at':None},{**untrimmed,'captured_at':None})
        self.assertFalse(any('context size' in n for n in report['limitations']))

    def test_every_ai_entry_point_fits_by_dropping_stale_movements_first(self):
        import daily_coaching, joint_baseline, joint_coaching
        today=coaching.local_day.local_today()
        stale=self.long_history(today)
        self.db.add(DailyReadiness(date=today,**{k:1 for k in coaching.RATINGS}))
        self.db.commit()
        full=coaching.build_report(self.db,today=today,monitoring_context={},context_limit=10**8)
        limit=len(coaching.encode(full))-3000
        def check(evidence, recent_sessions):
            ids={ex['exercise_id'] for ex in evidence['exercises']}
            self.assertTrue({'sq','bench'}<=ids and stale-ids)
            self.assertTrue(any(n.startswith('exercises:') for n in evidence['limitations']))
            self.assertEqual(evidence['recent_sessions'],recent_sessions)
        snapshot=dict(date=str(today),score_source=None,recommendation_v2=None,combined_score=None,training_load=None,joint_advisory=None)
        with patch.object(coaching,'MAX_CONTEXT_CHARS',limit),patch.object(main,'_build_diagnostics_snapshot',return_value=snapshot):
            # General AI Coach chat: the default budget with no wrapper.
            result=self.client.post('/api/ai/conversations',json=dict(id=str(uuid4())))
            self.assertEqual(result.status_code,200,result.text)
            self.assertLessEqual(len(coaching.encode(result.json()['evidence'])),limit)
            check(result.json()['evidence'],full['recent_sessions'])
            # Joint call: the same default budget before its joint context is added.
            with patch.object(joint_baseline,'call_context',return_value=dict(call_id=str(uuid4()),regions=['upper'])):
                joint=joint_coaching.prepare(self.db,{},today)['evidence']
            joint.pop('joint_context')
            joint['limitations']=joint['limitations'][:-1]
            self.assertLessEqual(len(coaching.encode(joint)),limit)
            check(joint,full['recent_sessions'])
            # Daily review: built from the previous day's report, then held to its own 36k budget.
            daily=daily_coaching.prepare(self.db,today,[])['evidence']
            self.assertLessEqual(len(coaching.encode(daily)),36000)
            self.assertTrue({'sq','bench'}<={ex['exercise_id'] for ex in daily['exercises']})
            self.assertEqual(len(daily['recent_sessions']),4)

    def test_provider_error_event_is_failed_not_complete(self):
        identity,_=self.create()
        provider,_=self.provider(['data: {"error":{"message":"Mock provider failure"}}\n\ndata: [DONE]\n\n'])
        with patch.object(main,'_get_ai_api_key',return_value='mock-only'),provider:
            self.assertEqual(self.send(identity).status_code,200)
        saved=self.client.get('/api/ai/conversations/'+identity).json()
        self.assertEqual(saved['turns'][0]['status'],'failed')

    def week(self, session='day1', timing='before_working_sets'):
        from training import mesocycles,session_checkins,workout_saves
        from datetime import datetime,timezone
        workout_saves.initialize()
        plan=mesocycles.save_plan(mesocycles.PlanInput(name='Training week',weeks=[dict(name='Week',sessions=[
            dict(id='day1',name='Day 1',exercises=[]),dict(id='day2',name='Day 2',exercises=[])])]))
        identity=str(uuid4())
        check=session_checkins.CheckinInput(session_id=identity,workout_start=datetime.now(timezone.utc),
            planned_session=dict(mesocycle_id=plan['id'],session_id=session),
            motivation=dict(level=0,note='Tired but excited for pull-ups',recorded_at=datetime.now(timezone.utc),timing=timing))
        return plan,check

    def test_opening_review_uses_current_confirmed_checkin_once_without_fatigue_change(self):
        from training import session_checkins
        plan,check=self.week()
        before=main._build_diagnostics_snapshot(self.db)
        result=session_checkins.record(check)
        self.assertTrue(result['weekly_review_eligible'])
        body=dict(plan_id=plan['id'],kind='start',session_id=str(check.session_id))
        response=self.client.post('/api/ai/week-reviews',json=body)
        self.assertEqual(response.status_code,200,response.text)
        view=response.json()
        current=view['evidence']['week_context']['current_checkin']
        self.assertEqual(current['motivation']['level'],0)
        self.assertEqual(current['motivation']['note'],'Tired but excited for pull-ups')
        self.assertEqual(view['evidence']['coverage']['sessions'],0)
        check.motivation.note='Changed after capture'
        session_checkins.record(check)
        again=self.client.post('/api/ai/week-reviews',json=body)
        self.assertEqual(again.json()['id'],view['id'])
        self.assertEqual(again.json()['evidence'],view['evidence'])
        self.assertEqual(main._build_diagnostics_snapshot(self.db),before)

    def test_weekly_opening_rejects_missing_wrong_day_and_late_checkin(self):
        from training import session_checkins
        plan,check=self.week(session='day2')
        body=dict(plan_id=plan['id'],kind='start',session_id=str(check.session_id))
        self.assertEqual(self.client.post('/api/ai/week-reviews',json=body).status_code,422)
        result=session_checkins.record(check)
        self.assertFalse(result['weekly_review_eligible'])
        self.assertEqual(self.client.post('/api/ai/week-reviews',json=body).status_code,422)
        check.planned_session.session_id='day1';check.motivation.timing='after_working_sets'
        session_checkins.record(check)
        self.assertEqual(self.client.post('/api/ai/week-reviews',json=body).status_code,422)

    def test_closing_review_is_manual_complete_week_and_includes_opening_discussion(self):
        from training import session_checkins,mesocycles
        plan,check=self.week()
        session_checkins.record(check)
        opening=self.client.post('/api/ai/week-reviews',json=dict(plan_id=plan['id'],kind='start',session_id=str(check.session_id))).json()
        self.db.add(CoachingTurn(id=str(uuid4()),conversation_id=opening['id'],sequence=1,message='Goal: strength with varied accessories',
            response='Keep main lifts, discuss accessories after the week.',model='test/model',status='complete',created_at=coaching.now_iso()))
        self.db.commit()
        body=dict(plan_id=plan['id'],kind='end')
        self.assertEqual(self.client.post('/api/ai/week-reviews',json=body).status_code,422)
        mesocycles.mark_completed(plan['id'],'day1')
        mesocycles.mark_completed(plan['id'],'day2')
        closing=self.client.post('/api/ai/week-reviews',json=body)
        self.assertEqual(closing.status_code,200,closing.text)
        context=closing.json()['evidence']['week_context']
        self.assertEqual(context['saved_workout_count'],0)
        self.assertEqual(context['manually_marked_count'],2)
        self.assertEqual(context['actual_workouts'],[])
        self.assertEqual(context['opening_review_id'],opening['id'])
        self.assertIn('varied accessories',context['opening_discussion'][0]['message'])
        self.assertNotEqual(closing.json()['id'],opening['id'])
        self.assertEqual(self.client.post('/api/ai/week-reviews',json=body).json()['id'],closing.json()['id'])
        source=coaching.messages(closing.json(),'Discuss next week')[0]['content']
        self.assertIn('remote coach',source)
        self.assertIn('varied accessories',source)

    def test_the_next_checkin_after_the_last_day_is_offered_a_review_the_host_accepts(self):
        from datetime import datetime,timedelta,timezone
        from training import session_checkins,mesocycles
        plan,_=self.week()
        mesocycles.mark_completed(plan['id'],'day1')
        mesocycles.mark_completed(plan['id'],'day2')
        later=datetime.now(timezone.utc)+timedelta(hours=1)
        offer=session_checkins.record(session_checkins.CheckinInput(session_id=str(uuid4()),workout_start=later,
            motivation=dict(level=2,note='',recorded_at=later,timing='before_working_sets')))
        self.assertEqual(offer['closing_review']['plan_id'],plan['id'])
        self.assertFalse(offer['weekly_review_eligible'])  # an unplanned workout: no look-ahead review
        response=self.client.post('/api/ai/week-reviews',json=dict(plan_id=offer['closing_review']['plan_id'],kind='end'))
        self.assertEqual(response.status_code,200,response.text)
        self.assertTrue(response.json()['evidence']['week_context']['label'].endswith('Microcycle review'))
        self.assertIn('progress_summary',response.json()['evidence'])

    def test_weekly_coaching_call_is_one_conversation_per_finished_week(self):
        from training import mesocycles,weekly_call
        plan,_=self.week()
        body=dict(plan_id=plan['id'],kind='call')
        self.assertEqual(self.client.post('/api/ai/week-reviews',json=body).status_code,422)  # days left to train
        mesocycles.mark_completed(plan['id'],'day1')
        mesocycles.skip_day(plan['id'],'day2','travel')
        weekly_call.run_it_back(plan['id'])
        response=self.client.post('/api/ai/week-reviews',json=body)
        self.assertEqual(response.status_code,200,response.text)
        view=response.json()
        self.assertEqual(view['id'],weekly_call.call_identity(plan['id']))
        context=view['evidence']['week_context']
        self.assertEqual(context['kind'],'call')
        self.assertTrue(context['label'].endswith('Weekly coaching call'))
        self.assertEqual(context['next_week']['origin'],'repeat')
        self.assertEqual(context['skipped_count'],1)
        self.assertTrue(any('weekly coaching call' in note for note in context['limitations']))
        self.assertEqual(self.client.post('/api/ai/week-reviews',json=body).json()['id'],view['id'])
        live=coaching.live_planning(view['id'])
        source=coaching.messages(view,'Lay out next week',live=live)[0]['content']
        self.assertIn('A weekly coaching call (week_context.kind call) replaces both',source)
        self.assertIn('LIVE PLANNING STATE',source)

    def large_completed_week(self):
        from tools.weekly_review_fixture import seed_completed_week
        return seed_completed_week()

    def test_large_week_fits_losslessly_and_reaches_provider_once(self):
        import weekly_coaching, coaching_compact
        plan = self.large_completed_week()
        data = weekly_coaching.WeekReviewInput(plan_id=plan['id'], kind='call')
        raw = weekly_coaching.week_context(data, self.db)
        self.assertGreater(len(coaching.encode(raw)), 79_000)
        baseline = coaching.build_report(self.db, context_limit=2_000_000)
        before = self.path.read_bytes()
        response = self.client.post('/api/ai/week-reviews', json=data.model_dump(mode='json'))
        self.assertEqual(response.status_code, 200, response.text)
        view = response.json()
        details = coaching_compact.unpack(view['evidence']['compact_details'])
        self.assertEqual(details['week.plan'], raw['plan'])
        for index, workout in enumerate(raw['actual_workouts']):
            for key in ('sets', 'prescription', 'review'):
                self.assertEqual(details[f'week.actual_workouts.{index}.{key}'], workout[key])
        for key in ('progress_summary', 'pattern_stress_index', 'workload_windows', 'coverage'):
            self.assertEqual(view['evidence'][key], baseline[key])
        self.assertEqual(self.path.read_bytes(), before)
        self.assertLessEqual(len(coaching.encode(view['evidence'])), coaching.MAX_CONTEXT_CHARS)
        messages = coaching.messages(view, 'x' * coaching.MAX_MESSAGE_CHARS, live=coaching.live_planning(view['id']))
        self.assertLessEqual(sum(len(m['content']) for m in messages), coaching.MAX_CONTEXT_CHARS + coaching.MAX_REPLY_CHARS)
        provider, remote = self.provider(['data: {"choices":[{"delta":{"content":"Overall: steady. Next week: keep the plan."}}]}\n\ndata: [DONE]\n\n'])
        with patch.object(main, '_get_ai_api_key', return_value='mock-only'), provider:
            self.assertEqual(self.send(view['id']).status_code, 200)
            self.assertEqual(self.send(view['id']).status_code, 409)
        self.assertEqual(remote.send.call_count, 1)
        with patch.object(weekly_coaching, 'week_context', side_effect=AssertionError('must not recapture')):
            repeated = self.client.post('/api/ai/week-reviews', json=data.model_dump(mode='json'))
        self.assertEqual(repeated.json()['evidence'], view['evidence'])
        self.assertEqual(repeated.json()['turns'][0]['status'], 'complete')

    def test_week_budget_accounts_for_live_state_and_never_saves_oversized_evidence(self):
        import weekly_coaching
        plan = self.large_completed_week()
        body = dict(plan_id=plan['id'], kind='call')
        with patch.object(coaching, 'live_planning', return_value={'large': 'x' * (coaching.MAX_CONTEXT_CHARS + coaching.MAX_REPLY_CHARS)}):
            response = self.client.post('/api/ai/week-reviews', json=body)
        self.assertEqual(response.status_code, 422)
        self.assertIn('No AI review was sent', response.json()['detail'])
        self.assertIsNone(self.db.get(CoachingConversation, weekly_coaching.identity(plan['id'], 'call')))
        # A preparation failure has no frozen conversation or pending turn to block retry.
        self.assertEqual(self.client.post('/api/ai/week-reviews', json=body).status_code, 200)

    def test_week_keeps_complete_data_when_older_history_is_trimmed(self):
        import weekly_coaching, coaching_compact
        plan = self.large_completed_week()
        data = weekly_coaching.WeekReviewInput(plan_id=plan['id'], kind='call')
        context = weekly_coaching.week_context(data, self.db)
        transform = lambda report: weekly_coaching.compact_report(report, context)
        protected = {w['workout_id'] for w in context['actual_workouts']}
        with logger.get_db() as conn:
            conn.execute('INSERT INTO session_checkins(session_id,workout_start,plan_id,plan_session_id,motivation,recorded_at,linked_workout_id) VALUES (?,?,?,?,?,?,?)',
                         (str(uuid4()), coaching.now_iso(), plan['id'], 'day0', json.dumps(dict(level=0,note='Long exact note ' * 100)), coaching.now_iso(), 'completed-0'))
        baseline = coaching.build_report(self.db, encode_report=transform, protected_workouts=protected, context_limit=2_000_000)
        captured = coaching_compact.unpack(baseline['compact_details'])['completed_week_evidence']
        self.assertEqual(len(captured['sessions']), 3)
        self.assertEqual(captured['confirmed_session_checkins'][0]['motivation']['level'], 0)
        old_id = str(uuid4())
        coaching.save_conversation(self.db, old_id, dict(captured_at=coaching.now_iso(), version=coaching.VERSION))
        for sequence in range(1, 5):
            self.db.add(CoachingTurn(id=str(uuid4()), conversation_id=old_id, sequence=sequence,
                message='Old discussion ' * 400, response='Old response ' * 400,
                status='complete', model='mock-only', created_at=coaching.now_iso()))
        self.db.commit()
        report = coaching.build_report(self.db, encode_report=transform, protected_workouts=protected,
                                      context_limit=len(coaching.encode(baseline)) + 1000)
        self.assertTrue(any('prior_review_excerpts: older detail omitted' in note for note in report['limitations']))
        self.assertEqual(coaching_compact.unpack(report['compact_details']),
                         coaching_compact.unpack(baseline['compact_details']))
        for key in ('progress_summary', 'pattern_stress_index', 'workload_windows'):
            self.assertEqual(report[key], baseline[key])

    def test_request_size_exact_boundary_and_one_character_over(self):
        view = dict(evidence={}, turns=[])
        message = 'x' * coaching.MAX_MESSAGE_CHARS
        blank = sum(len(m['content']) for m in coaching.messages(view, message, live={}))
        room = coaching.MAX_CONTEXT_CHARS + coaching.MAX_REPLY_CHARS - blank
        # JSON object adds its quoted key and value delimiters as well as the text.
        padding = room - (len(coaching.encode({'padding': ''})) - len(coaching.encode({})))
        view['evidence'] = {'padding': 'x' * padding}
        self.assertEqual(sum(len(m['content']) for m in coaching.messages(view, message, live={})),
                         coaching.MAX_CONTEXT_CHARS + coaching.MAX_REPLY_CHARS)
        view['evidence']['padding'] += 'x'
        with self.assertRaises(coaching.ContextBudgetError): coaching.messages(view, message, live={})

    def test_context_usage_matches_what_a_send_measures_and_its_thresholds(self):
        live={'plans':['x'*500]}
        view=dict(id='v',evidence={'padding':'x'*1000},turns=[dict(message='Earlier',response='Reply '*50,status='complete')])
        usage=coaching.context_usage(view,live=live)
        sent=sum(len(m['content']) for m in coaching.messages(view,'',live=live))
        limit=coaching.MAX_CONTEXT_CHARS+coaching.MAX_REPLY_CHARS
        typical=min(15_000,max(1_500,len('Earlier')+len('Reply '*50)))
        self.assertEqual(usage,dict(used=sent,limit=limit,percent=round(sent*100/limit),status='ok',room=limit-sent,
                                    messages_left=min(coaching.MAX_TURNS-1,(limit-sent)//typical)))
        base=coaching.context_usage(dict(evidence={'padding':''},turns=[]))['used']
        def at(used):
            return coaching.context_usage(dict(evidence={'padding':'x'*(used-base)},turns=[]))
        nearly=int(limit*coaching.CONTEXT_NEARLY_FULL)
        self.assertEqual(at(nearly-1)['status'],'ok')
        self.assertEqual(at(nearly)['status'],'nearly_full')
        self.assertEqual(at(limit-coaching.CONTEXT_FULL_ROOM)['status'],'nearly_full')
        full=at(limit-coaching.CONTEXT_FULL_ROOM+1)
        self.assertEqual((full['status'],full['percent']),('full',100))
        # Already over the cap still reads full at 100%, never more.
        over=at(limit+500)
        self.assertEqual((over['status'],over['percent'],over['used']),('full',100,limit+500))

    def test_messages_left_is_room_over_typical_exchange_capped_by_turns_and_zero_when_full(self):
        limit=coaching.MAX_CONTEXT_CHARS+coaching.MAX_REPLY_CHARS
        base=coaching.context_usage(dict(evidence={'padding':''},turns=[]))['used']
        def at(used,turns=()):
            return coaching.context_usage(dict(evidence={'padding':'x'*(used-base)},turns=list(turns)))
        # No exchanges yet: the default size, and the turn cap does not bind while there is a lot of room.
        fresh=at(base+100_000)
        self.assertEqual(fresh['room'],limit-fresh['used'])
        self.assertEqual(fresh['messages_left'],min(coaching.MAX_TURNS,fresh['room']//coaching.TYPICAL_EXCHANGE_CHARS))
        # Less room than ten default exchanges: the room binds.
        tight=at(limit-10*coaching.TYPICAL_EXCHANGE_CHARS-500)
        self.assertEqual((tight['status'],tight['messages_left']),('nearly_full',10))
        # The conversation's own exchanges set the size: 6,000-character exchanges halve the count.
        long_turn=dict(message='q',response='r'*5999,status='complete')
        both=at(limit-10*coaching.TYPICAL_EXCHANGE_CHARS-500,[long_turn])
        self.assertLess(both['messages_left'],tight['messages_left'])
        # Plenty of room but the turn limit is nearly reached: the turn limit wins.
        turns=[dict(message='q',response='r',status='complete')]*(coaching.MAX_TURNS-3)
        self.assertEqual(at(base+1000,turns)['messages_left'],3)
        # Full reads zero, never negative.
        self.assertEqual(at(limit+500)['messages_left'],0)
        self.assertEqual(at(limit-coaching.CONTEXT_FULL_ROOM+1)['messages_left'],0)

    def test_conversation_routes_carry_context_usage(self):
        identity,created=self.create()
        self.assertEqual(created['context_usage']['status'],'ok')
        with patch.object(coaching,'live_planning',return_value={'large':'x'*1000}) as live:
            read=self.client.get('/api/ai/conversations/'+identity).json()
        live.assert_called_once_with(identity)
        expected=coaching.context_usage(coaching.conversation(self.db,identity),live={'large':'x'*1000})
        self.assertEqual(read['context_usage'],expected)
        self.assertGreater(read['context_usage']['used'],created['context_usage']['used'])
        # Display only: nothing is stored with the conversation.
        self.assertNotIn('context_usage',coaching.conversation(self.db,identity))

    def test_missing_session_review_preserves_actual_sets_and_unknowns(self):
        import weekly_coaching, coaching_compact
        plan = self.large_completed_week()
        with logger.get_db() as conn:
            conn.execute('DELETE FROM session_reviews WHERE hevy_workout_id=?', ('completed-0',))
        data = weekly_coaching.WeekReviewInput(plan_id=plan['id'], kind='call')
        raw = weekly_coaching.week_context(data, self.db)
        view = weekly_coaching.prepare(self.db, data, None)
        decoded = coaching_compact.unpack(view['evidence']['compact_details'])
        index = next(i for i, row in enumerate(raw['actual_workouts']) if row['workout_id']=='completed-0')
        self.assertIsNone(decoded[f'week.actual_workouts.{index}.review'])
        self.assertIsNone(decoded[f'week.actual_workouts.{index}.prescription'])
        self.assertEqual(decoded[f'week.actual_workouts.{index}.sets'], raw['actual_workouts'][index]['sets'])
        self.assertEqual(len(decoded[f'week.actual_workouts.{index}.sets']), 24)

    def test_a_skipped_day_finishes_the_microcycle_for_review_and_is_shown_as_not_trained(self):
        from training import mesocycles
        plan,_=self.week()
        body=dict(plan_id=plan['id'],kind='end')
        mesocycles.mark_completed(plan['id'],'day1')
        self.assertEqual(self.client.post('/api/ai/week-reviews',json=body).status_code,422,'one day is still open')
        mesocycles.skip_day(plan['id'],'day2','Pull-ups after day 1 of the next microcycle <b>x</b>')
        response=self.client.post('/api/ai/week-reviews',json=body)
        self.assertEqual(response.status_code,200,response.text)
        context=response.json()['evidence']['week_context']
        self.assertEqual((context['saved_workout_count'],context['manually_marked_count'],context['skipped_count']),(0,1,1))
        skipped=context['skipped_sessions'][0]
        self.assertEqual((skipped['session_id'],skipped['name']),('day2','Day 2'))
        self.assertIn('Pull-ups after day 1',skipped['note'])
        self.assertTrue(any('skipped day' in note.lower() for note in context['limitations']))
        self.assertIn("skipped by the athlete's choice and not trained",' '.join(coaching.BRIEF.split()))

    def test_save_conversation_keeps_the_first_saved_evidence_on_duplicates(self):
        identity=str(uuid4())
        first=dict(captured_at='2026-11-05T12:00:00Z',marker='first')
        second=dict(captured_at='2026-11-05T13:00:00Z',marker='second')
        saved=coaching.save_conversation(self.db,identity,first)
        again=coaching.save_conversation(self.sessions(),identity,second)
        self.assertEqual(saved['evidence']['marker'],'first')
        self.assertEqual(again['evidence']['marker'],'first')
        self.assertEqual(self.db.query(CoachingConversation).filter_by(id=identity).count(),1)

    def test_general_chat_and_joint_call_carry_recoverable_volume(self):
        import joint_baseline, joint_coaching
        today = coaching.local_day.local_today()
        snapshot = dict(date=str(today), score_source=None, recommendation_v2=None, combined_score=None,
                        training_load=None, joint_advisory=None)
        with patch.object(main, '_build_diagnostics_snapshot', return_value=snapshot):
            result = self.client.post('/api/ai/conversations', json=dict(id=str(uuid4())))
        self.assertEqual(result.status_code, 200, result.text)
        evidence = result.json()['evidence']
        self.assertIn('recoverable_volume', evidence)
        self.assertIn(coaching.VOLUME_LIMITATION, evidence['limitations'])
        with patch.object(joint_baseline, 'call_context', return_value=dict(call_id=str(uuid4()), regions=['upper'])):
            joint = joint_coaching.prepare(self.db, {}, today)
        self.assertIn('recoverable_volume', joint['evidence'])

    def test_weekly_start_and_call_carry_recoverable_volume_digest_and_full(self):
        from training import session_checkins, mesocycles
        for coach_tools in ('0', '1'):
            with self.subTest(coach_tools=coach_tools), patch.dict(os.environ, COACH_TOOLS_ENABLED=coach_tools):
                plan, check = self.week()
                session_checkins.record(check)
                start = self.client.post('/api/ai/week-reviews',
                    json=dict(plan_id=plan['id'], kind='start', session_id=str(check.session_id)))
                self.assertEqual(start.status_code, 200, start.text)
                self.assertIn('recoverable_volume', start.json()['evidence'])
                mesocycles.mark_completed(plan['id'], 'day1')
                mesocycles.mark_completed(plan['id'], 'day2')
                call = self.client.post('/api/ai/week-reviews', json=dict(plan_id=plan['id'], kind='call'))
                self.assertEqual(call.status_code, 200, call.text)
                self.assertIn('recoverable_volume', call.json()['evidence'])

    def test_limit_finding_keys_reach_the_weekly_call_digest_and_full(self):
        import weekly_coaching
        plan = self.large_completed_week()
        data = weekly_coaching.WeekReviewInput(plan_id=plan['id'], kind='call')
        for digest in (False, True):
            with self.subTest(digest=digest):
                before = self.path.read_bytes()
                with self.assertNoLogs('coaching_volume', 'ERROR'):
                    view = weekly_coaching.prepare(self.db, data, None, digest=digest)
                section = view['evidence']['recoverable_volume']
                self.assertEqual(section['version'], 'coach-volume-v3')
                for key in ('add_candidates', 'not_adding', 'limit_search', 'keep_lifts', 'target_plan'):
                    self.assertIn(key, section)
                self.assertEqual(self.path.read_bytes(), before)
                self.db.delete(self.db.get(CoachingConversation, view['id']))
                self.db.commit()

    def test_week_in_review_does_not_carry_recoverable_volume(self):
        import weekly_review
        plan = self.large_completed_week()
        from training import mesocycles
        for day in (0, 1, 2):
            mesocycles.mark_completed(plan['id'], f'day{day}')
        report = weekly_review.review(self.db, plan['id'])
        self.assertNotIn('recoverable_volume', report)

    def test_large_weekly_call_prep_with_recoverable_volume_touches_nothing_in_the_logger(self):
        import weekly_coaching
        plan = self.large_completed_week()
        before = self.path.read_bytes()
        data = weekly_coaching.WeekReviewInput(plan_id=plan['id'], kind='call')
        view = weekly_coaching.prepare(self.db, data, None)
        self.assertIn('recoverable_volume', view['evidence'])
        self.assertEqual(self.path.read_bytes(), before)
        live = coaching.live_planning(view['id'])
        self.assertEqual(live.get('plan_changes', []), [])

    def test_weekly_call_still_prepares_when_recoverable_volume_fails(self):
        import weekly_coaching
        plan, _ = self.week()
        from training import mesocycles
        mesocycles.mark_completed(plan['id'], 'day1')
        mesocycles.mark_completed(plan['id'], 'day2')
        with logger.get_db() as conn:
            conn.execute("UPDATE mesocycle_completions SET hevy_workout_id='bad', workout_start='not-a-timestamp' "
                         "WHERE mesocycle_id=? AND session_id='day1'", (plan['id'],))
        data = weekly_coaching.WeekReviewInput(plan_id=plan['id'], kind='call')
        view = weekly_coaching.prepare(self.db, data, None)
        self.assertEqual(view['evidence']['recoverable_volume']['status'], 'unavailable')
