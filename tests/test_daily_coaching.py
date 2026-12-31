"""Personal ranges and saved daily coaching, using only temporary databases/providers."""
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch, MagicMock
from uuid import uuid4

from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import coaching
import daily_coaching
import database
import main
from database import Base, DailyReadiness, WorkoutSession, WorkoutLog, CoachingConversation, CoachingTurn
from training import storage as logger
from readiness_context import historical_ranges

DAY=date.today()


class HistoricalRangeTests(TestCase):
    def rows(self, count=40):
        return [dict(date=str(DAY-timedelta(days=count-i-1)),data_sufficient=True,
                     smoothed_score=float(i%5+5),combined_score=float(i%5+4)) for i in range(count)]

    def test_prior_only_percentiles_and_no_score_mutation(self):
        rows=self.rows();before=json.dumps(rows)
        result=historical_ranges(rows)
        expected=sorted(r['smoothed_score'] for r in rows[:-1])
        ref=result[-1]['historical_range']
        self.assertTrue(ref['sufficient']);self.assertEqual(ref['observations'],39)
        self.assertEqual((ref['lower'],ref['upper']),(5,9))
        self.assertEqual(ref['end'],str(DAY-timedelta(days=1)))
        rows[-1]['smoothed_score']=20
        future=dict(date=str(DAY+timedelta(days=1)),data_sufficient=True,smoothed_score=0)
        updated=historical_ranges(rows+[future])
        self.assertEqual(updated[-2]['historical_range'],ref)
        self.assertEqual(updated[-2]['historical_position'],'above_usual')
        self.assertEqual(json.dumps(self.rows()),before)
        self.assertEqual([r['combined_score'] for r in result],[r['combined_score'] for r in self.rows()])

    def test_missing_ineligible_sparse_and_window_expiry(self):
        rows=self.rows(100)
        for i in range(10,90): rows[i]['data_sufficient']=False
        rows[90]['smoothed_score']=None
        result=historical_ranges(rows)
        ref=result[-1]['historical_range']
        self.assertEqual(ref['observations'],8)
        self.assertFalse(ref['sufficient']);self.assertIsNone(ref['lower'])
        self.assertEqual(ref['missing_or_ineligible_days'],76)
        self.assertFalse(historical_ranges(self.rows(20))[-1]['historical_range']['sufficient'])
        sparse=[dict(date=str(DAY-timedelta(days=84-i*6)),data_sufficient=True,smoothed_score=8) for i in range(14)]
        sparse.append(dict(date=str(DAY),data_sufficient=False,smoothed_score=None))
        ref=historical_ranges(sparse)[-1]
        self.assertTrue(ref['historical_range']['sufficient'])
        self.assertEqual(ref['historical_range']['lower'],8)
        self.assertEqual(ref['historical_position'],'unavailable')


class DailyCoachingTests(TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.env=patch.dict(os.environ,RACKBOOK_DB_PATH=str(Path(self.temp.name)/'logging.db'),COACH_TOOLS_ENABLED='0');self.env.start()
        logger.init_db()
        self.engine=create_engine('sqlite://',connect_args={'check_same_thread':False},poolclass=StaticPool)
        Base.metadata.create_all(self.engine);self.sessions=sessionmaker(bind=self.engine);self.db=self.sessions()
        def dependency():
            with self.sessions() as db: yield db
        main.app.dependency_overrides[main.get_db]=dependency
        self.persist=patch.object(main,'SessionLocal',self.sessions);self.persist.start()
        self.client=TestClient(main.app)
        for offset in range(1,45):
            self.db.add(DailyReadiness(date=DAY-timedelta(days=offset),**{k:offset%3 for k in coaching.RATINGS}))
        for offset in (60,50,40,30,20,10,2,0):
            day=DAY-timedelta(days=offset);key='workout-'+str(offset)
            self.db.add(WorkoutSession(hevy_workout_id=key,workout_date=day,workout_title='Test strength'))
            self.db.add(WorkoutLog(workout_id=key,date=day,exercise_id='pull',exercise_title='Weighted pull-up',set_number=1,weight_lbs=25,reps=5,rpe=7))
        self.db.commit()

    def tearDown(self):
        self.client.close();main.app.dependency_overrides.clear();self.persist.stop()
        self.db.close();self.engine.dispose();self.env.stop();self.temp.cleanup()

    def submit(self):
        ratings={k:0 for k in coaching.RATINGS};ratings['tiredness']=2
        result=self.client.post('/api/readiness',json=dict(date=str(DAY),**ratings))
        self.assertEqual(result.status_code,200,result.text)

    def prepare(self, day=DAY):
        result=self.client.post('/api/ai/daily-reviews',json=dict(date=str(day)))
        self.assertEqual(result.status_code,200,result.text)
        return result.json()

    def test_save_independent_capture_cutoff_range_and_immutable_revision(self):
        with patch.object(main,'_stream_openrouter',side_effect=AssertionError('Save cannot call AI')):
            self.submit()
        monitoring=main._build_diagnostics_snapshot(self.db)
        before=Path(os.environ['RACKBOOK_DB_PATH']).read_bytes()
        view=self.prepare();context=view['evidence']['daily_context']
        self.assertEqual(context['observation']['tiredness'],2)
        self.assertEqual(context['observation']['perceived_recovery'],0)
        self.assertTrue(context['scores']['historical_range']['sufficient'])
        self.assertEqual(view['evidence']['coverage']['sessions'],7)
        self.assertTrue(all(s['date']<str(DAY) for s in view['evidence']['recent_sessions']))
        self.assertNotIn('workout-0',json.dumps(view['evidence']))
        self.assertEqual(self.prepare(),view)
        self.assertEqual(main._build_diagnostics_snapshot(self.db),monitoring)
        self.assertEqual(Path(os.environ['RACKBOOK_DB_PATH']).read_bytes(),before)
        self.assertEqual(self.client.get('/api/ai/daily-reviews/'+str(DAY)).json(),view)
        self.client.put('/api/readiness/'+str(DAY),json={k:1 for k in coaching.RATINGS})
        self.assertIsNone(self.client.get('/api/ai/daily-reviews/'+str(DAY)).json())
        revised=self.prepare();self.assertNotEqual(view['id'],revised['id'])
        self.assertEqual(self.client.get('/api/ai/conversations/'+view['id']).json()['evidence'],view['evidence'])
        self.assertIn('Daily check-in',self.client.get('/api/ai/conversations').json()[0]['label'])
        self.client.delete('/api/readiness/'+str(DAY))
        self.assertIsNone(self.client.get('/api/ai/daily-reviews/'+str(DAY)).json())
        self.assertEqual(self.client.get('/api/ai/conversations/'+view['id']).status_code,200)

    def test_daily_evidence_carries_microcycle_history_for_movements_seen_in_28_days(self):
        self.submit()
        evidence=self.prepare()['evidence']
        self.assertEqual(coaching.build_report(self.db,today=DAY-timedelta(days=1))['microcycle_summary'],evidence['microcycle_summary'])
        pull=next(e for e in evidence['exercises'] if e['exercise_id']=='pull')
        block=pull['microcycles']
        self.assertEqual(daily_coaching.DAILY_MICROCYCLES,len(block['rows']))
        self.assertEqual('flat',block['load_trend']['status'])
        self.assertIn('latest four microcycle rows',' '.join(evidence['limitations']))

    def test_daily_evidence_carries_recoverable_volume_with_the_before_checkin_cutoff(self):
        import coaching_volume
        self.submit()
        evidence=self.prepare()['evidence']
        self.assertIn('recoverable_volume',evidence)
        self.assertEqual(evidence['recoverable_volume']['basis'],'before_checkin')
        self.assertEqual(evidence['recoverable_volume']['as_of'],coaching_volume.day_start(DAY).isoformat())
        self.assertIn(coaching.VOLUME_LIMITATION,evidence['limitations'])

    def test_daily_digest_path_also_carries_recoverable_volume(self):
        import coaching_volume
        with patch.dict(os.environ,COACH_TOOLS_ENABLED='1'):
            self.submit()
            evidence=self.prepare()['evidence']
        self.assertIn('recoverable_volume',evidence)
        self.assertEqual(evidence['recoverable_volume']['basis'],'before_checkin')
        self.assertEqual(evidence['recoverable_volume']['as_of'],coaching_volume.day_start(DAY).isoformat())

    def add_plan(self,sessions,active=1):
        document=dict(name='Block A',weeks=[dict(name='Week 1',sessions=sessions)])
        with logger.get_db() as conn:
            conn.execute('INSERT INTO mesocycles (id, document, active, archived, revision) VALUES (?, ?, ?, 0, 1)',
                         ('plan-a',json.dumps(document),active))

    def test_daily_evidence_names_the_next_planned_session_without_weights(self):
        self.add_plan([
            dict(id='d1',name='Day 1',exercises=[dict(exercise_template_id='bench',title='Bench Press',sets=[dict(reps=5,rpe=8,weight_kg=100,type='normal')])]),
            dict(id='d2',name='Day 2',exercises=[dict(exercise_template_id='sbbs',title='Safety Bar Box Squat',sets=[dict(reps=5,rpe=8,weight_kg=140,type='normal')])])])
        with logger.get_db() as conn:
            conn.execute("INSERT INTO mesocycle_completions (mesocycle_id, session_id, hevy_workout_id, workout_start, outcome) "
                         "VALUES ('plan-a','d1','w1','2026-01-01T10:00:00Z','completed')")
        self.submit()
        upcoming=self.prepare()['evidence']['daily_context']['next_session']
        self.assertEqual(('planned','Day 2',2),(upcoming['status'],upcoming['name'],upcoming['day']))
        self.assertEqual(['Safety Bar Box Squat'],[e['title'] for e in upcoming['exercises']])
        self.assertNotIn('140',json.dumps(upcoming))
        self.assertIn('daily_context.next_session',coaching.DAILY_RECOMMENDATION_INSTRUCTIONS)

    def test_daily_evidence_says_so_when_there_is_no_planned_session(self):
        self.submit()
        upcoming=self.prepare()['evidence']['daily_context']['next_session']
        self.assertEqual('not_planned',upcoming['status'])
        self.assertNotIn('exercises',upcoming)

    def test_raw_scores_and_ranges_agree_across_chart_windows(self):
        self.submit()
        short=self.client.get('/api/readiness/combined-history?days=7').json()
        long=self.client.get('/api/readiness/combined-history?days=90').json()
        self.assertEqual(short,long[-7:])
        raw=main._recommendation_history(self.db,DAY)[-1]
        for key,value in raw.items():self.assertEqual(short[-1][key],value,key)
        view=self.prepare()
        self.assertEqual(view['evidence']['daily_context']['scores'],
                         {k:v for k,v in short[-1].items() if not k.startswith('recommendation')})
        self.assertTrue(all(not any(k.startswith('recommendation') for k in row)
                            for row in view['evidence']['daily_context']['recent_daily_scores']))

    def test_mocked_interpretation_and_followup_persist_with_exact_context(self):
        self.submit();view=self.prepare()
        remote=MagicMock();response=remote.send.return_value;response.status_code=200
        def send(seq,message):
            content = (json.dumps(dict(action='continue', reason='Recent effort is steady.')) if seq == 0
                       else 'Watch how your working sets feel.')
            event = json.dumps(dict(choices=[dict(delta=dict(content=content))]))
            response.iter_text.return_value=iter(['data: '+event+'\n\ndata: [DONE]\n\n'])
            return self.client.post('/api/ai/conversations/'+view['id']+'/messages',json=dict(id=str(uuid4()),message=message,model='test/value-model',expected_sequence=seq))
        with patch.object(main,'_get_ai_api_key',return_value='mock-only'),patch.object(main.httpx,'Client',return_value=remote):
            self.assertEqual(send(0,'Interpret today').status_code,200)
            supplied=json.loads(remote.build_request.call_args.kwargs['json']['messages'][0]['content'].split('FROZEN TRAINING REPORT:\n')[1])
            self.assertEqual(supplied,view['evidence'])
            self.assertIn('SAW2016',{r['id'] for r in supplied['references']})
            self.assertEqual(send(0,'Accidental duplicate').status_code,409)
            self.assertEqual(send(1,'What should I watch during training?').status_code,200)
        saved=self.client.get('/api/ai/daily-reviews/'+str(DAY)).json()
        self.assertEqual(len(saved['turns']),2);self.assertEqual(saved['turns'][0]['status'],'complete')
        self.assertEqual(saved['turns'][0]['model'],'test/value-model')
        self.assertEqual(saved['daily_recommendation'], dict(action='continue', label='Continue as planned',
                                                            reason='Recent effort is steady.'))
        self.assertEqual(saved['turns'][1]['response'], 'Watch how your working sets feel.')
        self.assertEqual(remote.send.call_count,2)
        # Daily snippets must not crowd previous programming discussions out of full reviews.
        self.assertEqual(coaching.build_report(self.db,today=DAY)['prior_review_excerpts'],[])

    def test_with_lookups_on_the_first_note_can_look_up_up_to_the_day_before_and_records_only_its_answer(self):
        self.submit()
        with patch.dict(os.environ,COACH_TOOLS_ENABLED='1'):
            view=self.prepare()
        self.assertEqual('digest',view['evidence']['mode'])
        asks=('data: '+json.dumps(dict(choices=[dict(delta=dict(content='Checking recent pulls. '))]))+'\n\n'
              'data: '+json.dumps(dict(choices=[dict(delta=dict(tool_calls=[dict(index=0,id='c1',function=dict(
                  name='recent_sessions',arguments=json.dumps(dict(limit=20,days=60))))]))]))+'\n\ndata: [DONE]\n\n')
        answer=json.dumps(dict(action='continue',reason='Pull work has been steady.'))
        remote=MagicMock()
        first,second=remote.send.side_effect=[MagicMock(status_code=200),MagicMock(status_code=200)]
        first.iter_text.return_value=iter([asks])
        second.iter_text.return_value=iter(['data: '+json.dumps(dict(choices=[dict(delta=dict(content=answer))]))+'\n\ndata: [DONE]\n\n'])
        turn=str(uuid4())
        with patch.object(main,'_get_ai_api_key',return_value='mock-only'),patch.object(main.httpx,'Client',return_value=remote):
            result=self.client.post('/api/ai/conversations/'+view['id']+'/messages',json=dict(
                id=turn,message='What should I do at my next training session?',model='test/model',expected_sequence=0))
        self.assertEqual(200,result.status_code,result.text)
        body=remote.build_request.call_args_list[0].kwargs['json']
        self.assertEqual(5,len(body['tools']))
        system=body['messages'][0]['content']
        self.assertIn('return exactly one JSON object',system)
        self.assertIn('If lookups are offered',system)
        self.assertNotIn('LIVE PLANNING STATE',system)
        looked=json.loads(remote.build_request.call_args_list[1].kwargs['json']['messages'][-1]['content'])
        self.assertEqual(str(DAY-timedelta(days=1)),looked['window']['end'])
        self.assertNotIn('workout-0',[s['id'] for s in looked['sessions']],'no same-day training')
        self.assertIn('workout-2',[s['id'] for s in looked['sessions']])
        with self.sessions() as db:
            self.assertEqual(answer,db.get(CoachingTurn,turn).response,'only the answer is recorded')
        saved=self.client.get('/api/ai/daily-reviews/'+str(DAY)).json()
        self.assertEqual('complete',saved['turns'][0]['status'])
        self.assertEqual(dict(action='continue',label='Continue as planned',reason='Pull work has been steady.'),
                         saved['daily_recommendation'])

    def test_retry_stale_pending_reuses_checkin_and_fences_late_response(self):
        self.submit()
        view = self.prepare()
        path = '/api/ai/conversations/' + view['id']
        finish_callbacks = []

        def provider(model, api_key, messages, on_finish, endpoint=None):
            finish_callbacks.append(on_finish)
            if len(finish_callbacks) == 2:
                on_finish(json.dumps(dict(action='reduce', reason='Repeated overshoots support backing off.')), 'complete')
            return {'mock': 'accepted'}

        def send(sequence, pending_id=None):
            turn_id = str(uuid4())
            response = self.client.post(path + '/messages', json=dict(
                id=turn_id, message='Interpret today', model='test/model',
                expected_sequence=sequence, retry_pending_turn_id=pending_id,
            ))
            return turn_id, response

        with patch.object(main, '_get_ai_api_key', return_value='mock-only'), patch.object(
            main, '_stream_openrouter', side_effect=provider
        ) as remote:
            original, response = send(0)
            self.assertEqual(response.status_code, 200)
            self.assertNotIn('retry_pending_turn_id', self.client.get(path).json())
            self.assertEqual(send(1, original)[1].status_code, 409)

            with self.sessions() as db:
                db.get(CoachingTurn, original).created_at = (
                    datetime.now(timezone.utc) - timedelta(minutes=6)
                ).isoformat()
                db.commit()

            pending = self.client.get(path).json()
            self.assertEqual(pending['retry_pending_turn_id'], original)
            self.assertEqual(pending['turns'][0]['status'], 'pending')
            self.assertEqual(send(1)[1].status_code, 409)
            self.assertEqual(send(1, str(uuid4()))[1].status_code, 409)
            remote.assert_called_once()

            _, response = send(1, original)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(send(1, original)[1].status_code, 409)
            finish_callbacks[0]('Late response from the earlier request.', 'complete')
            self.assertEqual(remote.call_count, 2)

        saved = self.client.get('/api/ai/daily-reviews/' + str(DAY)).json()
        self.assertEqual(saved['id'], view['id'])
        self.assertEqual(saved['evidence'], view['evidence'])
        self.assertEqual([t['status'] for t in saved['turns']], ['interrupted', 'complete'])
        self.assertIsNone(saved['turns'][0]['response'])
        self.assertEqual(saved['daily_recommendation']['action'], 'reduce')
        self.assertNotIn('retry_pending_turn_id', saved)
        self.assertEqual(self.client.get('/api/readiness/today').json()['tiredness'], 2)

    def test_verbose_response_fails_and_legacy_review_remains_accessible(self):
        self.submit()
        legacy_id = daily_coaching.identity(daily_coaching.observation(self.db, DAY), 'v1')
        self.db.add(CoachingConversation(id=legacy_id, created_at=coaching.now_iso(),
                                         evidence=coaching.encode({'version':'daily-interpretation-v1'})))
        self.db.add(CoachingTurn(id=str(uuid4()), conversation_id=legacy_id, sequence=1,
                                 message='Interpret today', model='test/model', status='complete',
                                 response='Existing long review.', created_at=coaching.now_iso()))
        self.db.commit()
        current = self.prepare()
        self.assertNotEqual(current['id'], legacy_id)
        path = '/api/ai/conversations/'
        self.assertEqual(self.client.get(path + legacy_id).json()['turns'][0]['response'],
                         'Existing long review.')

        def provider(model, api_key, messages, on_finish, endpoint=None):
            on_finish('## Long report instead of a recommendation', 'complete')
            return {'mock': 'done'}

        with patch.object(main, '_get_ai_api_key', return_value='mock-only'), patch.object(
            main, '_stream_openrouter', side_effect=provider
        ):
            response = self.client.post(path + current['id'] + '/messages', json=dict(
                id=str(uuid4()), message='What should I do next session?', model='test/model',
                expected_sequence=0,
            ))
        self.assertEqual(response.status_code, 200)
        failed = self.client.get(path + current['id']).json()
        self.assertEqual(failed['turns'][0]['status'], 'failed')
        self.assertNotIn('daily_recommendation', failed)

    def test_reason_length_tolerates_a_model_overshoot_but_stays_bounded(self):
        # Reply the model actually produced (215 characters) that was shown as failed.
        reason = ("Today's check-in is all zeros with smoothed score below usual range, but last "
                  "session (2026-10-30) showed normal stress levels across squat, bench, and "
                  "deadlift after 9 days off; proceed at your planned normal dose.")
        self.assertGreater(len(reason), 200)
        parsed = coaching.daily_recommendation(json.dumps(dict(action='continue', reason=reason)))
        self.assertEqual(parsed, dict(action='continue', label='Continue as planned', reason=reason))
        limit = coaching.DAILY_REASON_MAX_CHARS
        self.assertIsNotNone(coaching.daily_recommendation(json.dumps(dict(action='reduce', reason='x' * limit))))
        for bad in (dict(action='reduce', reason='x' * (limit + 1)),
                    dict(action='reduce', reason='Line one.\nLine two.'),
                    dict(action='reduce', reason='  '),
                    dict(action='continue', reason='Fine.', extra='field'),
                    dict(action='push harder', reason='Fine.')):
            self.assertIsNone(coaching.daily_recommendation(json.dumps(bad)), bad)
        self.assertIsNone(coaching.daily_recommendation('Sure! ' + json.dumps(dict(action='continue', reason='Fine.'))))
        self.assertIn('160 characters', coaching.DAILY_RECOMMENDATION_INSTRUCTIONS)

    def send(self, view, sequence, *, provider=None, remote=None):
        path = '/api/ai/conversations/' + view['id'] + '/messages'
        body = dict(id=str(uuid4()), message='What should I do next session?', model='test/model', expected_sequence=sequence)
        patches = [patch.object(main, '_get_ai_api_key', return_value='mock-only')]
        patches.append(patch.object(main, '_stream_openrouter', side_effect=provider) if provider
                       else patch.object(main.httpx, 'Client', return_value=remote))
        with patches[0], patches[1]:
            return self.client.post(path, json=body)

    def turns(self, view):
        return self.client.get('/api/ai/conversations/' + view['id']).json()['turns']

    def test_a_failed_turn_says_which_rule_it_broke_and_a_complete_turn_has_no_reason(self):
        self.submit()
        view = self.prepare()
        too_long = json.dumps(dict(action='continue', reason='x' * (coaching.DAILY_REASON_MAX_CHARS + 1)))
        self.assertEqual(200, self.send(view, 0, provider=lambda m, k, msgs, on_finish, endpoint=None: on_finish(too_long, 'complete')).status_code)
        valid = json.dumps(dict(action='continue', reason='Recent effort is steady.'))
        self.assertEqual(200, self.send(view, 1, provider=lambda m, k, msgs, on_finish, endpoint=None: on_finish(valid, 'complete')).status_code)
        failed, complete = self.turns(view)
        self.assertEqual('failed', failed['status'])
        self.assertEqual(f'The reason was {coaching.DAILY_REASON_MAX_CHARS + 1} characters; the limit is {coaching.DAILY_REASON_MAX_CHARS}.',
                         failed['failure'])
        self.assertEqual(('complete', None), (complete['status'], complete['failure']))

    def test_headings_are_plain_calls_and_an_old_reduce_reply_keeps_its_heading(self):
        for action, heading in (('rest_day', 'Rest day or active recovery'), ('continue', 'Continue as planned')):
            parsed = coaching.daily_recommendation(json.dumps(dict(action=action, reason='Soreness is high.')))
            self.assertEqual((action, heading), (parsed['action'], parsed['label']))
        old = coaching.daily_recommendation(json.dumps(dict(action='reduce', reason='Back off.')))
        self.assertEqual('Ease off today', old['label'])
        instructions = coaching.DAILY_RECOMMENDATION_INSTRUCTIONS
        self.assertIn('"rest_day"', instructions)
        self.assertNotIn('active_recovery', instructions)
        self.assertIn('Never answer "ease off"', instructions)
        self.assertNotIn('"continue", "reduce"', instructions)

    def test_every_daily_format_problem_is_named(self):
        cases = {
            'Sure! {"action":"continue","reason":"ok"}': 'not a single JSON object',
            '{"action":"continue"}': 'exactly the keys',
            '{"action":"push harder","reason":"ok"}': 'The action must be one of: continue, rest_day, increase, insufficient_evidence.',
            '{"action":"continue","reason":7}': 'must be text',
            '{"action":"continue","reason":"  "}': 'was empty',
            '{"action":"continue","reason":"a\\nb"}': 'single line',
        }
        for reply, expected in cases.items():
            with self.subTest(reply):
                result, problem = coaching.parse_daily_recommendation(reply)
                self.assertIsNone(result)
                self.assertIn(expected, problem)
        self.assertEqual((None, 'The reply was not a single JSON object (text around the JSON is not accepted).'),
                         coaching.parse_daily_recommendation(None))
        self.assertIsNone(coaching.parse_daily_recommendation('{"action":"reduce","reason":"Back off."}')[1])

    def test_an_error_event_from_the_provider_is_recorded_through_the_real_relay(self):
        self.submit()
        view = self.prepare()
        remote = MagicMock()
        remote.send.return_value.status_code = 200
        remote.send.return_value.iter_text.return_value = iter(['data: {"error":{"message":"Rate limited"}}\n\ndata: [DONE]\n\n'])
        self.assertEqual(200, self.send(view, 0, remote=remote).status_code)
        turn = self.turns(view)[0]
        self.assertEqual(('failed', 'OpenRouter is limiting how often you can send. Wait a minute and try again. '
                                    '(OpenRouter said: "Rate limited")'), (turn['status'], turn['failure']))
        self.assertIsNone(self.client.get('/api/ai/daily-reviews/' + str(DAY)).json().get('daily_recommendation'))

    def test_an_http_error_before_streaming_is_recorded_with_the_provider_message(self):
        self.submit()
        view = self.prepare()

        def provider(model, key, messages, on_finish, endpoint=None):
            raise HTTPException(status_code=502, detail='OpenRouter error: Insufficient credits')
        response = self.send(view, 0, provider=provider)
        self.assertEqual(502, response.status_code)
        turn = self.turns(view)[0]
        self.assertEqual(('failed', 'OpenRouter error: Insufficient credits'), (turn['status'], turn['failure']))

    def test_missing_key_history_and_future_do_not_block_daily_logging(self):
        self.submit();view=self.prepare()
        with patch.object(main,'_get_ai_api_key',return_value=None):
            response=self.client.post('/api/ai/conversations/'+view['id']+'/messages',json=dict(id=str(uuid4()),message='Interpret',model='test/model',expected_sequence=0))
            self.assertEqual(response.status_code,422)
        self.assertEqual(self.client.get('/api/readiness/today').status_code,200)
        self.assertEqual(self.prepare()['turns'],[])
        self.assertEqual(self.client.post('/api/ai/daily-reviews',json=dict(date='2000-01-01')).status_code,422)
        future=DAY+timedelta(days=1)
        self.db.add(DailyReadiness(date=future,tiredness=0));self.db.commit()
        self.assertEqual(self.client.post('/api/ai/daily-reviews',json=dict(date=str(future))).status_code,422)
        # Missing component stays unavailable, even when other historical scores exist.
        self.client.put('/api/readiness/'+str(DAY),json=dict(tiredness=0))
        partial=self.prepare()['evidence']['daily_context']
        self.assertIsNone(partial['scores']['combined_score'])
        self.assertIsNone(partial['observation']['perceived_recovery'])


class FailureColumnMigrationTests(TestCase):
    def test_an_existing_turns_table_gains_the_failure_column_and_keeps_its_rows(self):
        with tempfile.TemporaryDirectory() as folder:
            engine = create_engine('sqlite:///' + str(Path(folder) / 'host.db'))
            try:
                Base.metadata.create_all(engine)
                with engine.begin() as conn:
                    conn.execute(text('DROP TABLE coaching_turns'))
                    conn.execute(text('CREATE TABLE coaching_turns (id VARCHAR PRIMARY KEY, conversation_id VARCHAR NOT NULL, '
                                      'sequence INTEGER NOT NULL, message VARCHAR NOT NULL, response VARCHAR, model VARCHAR NOT NULL, '
                                      'status VARCHAR NOT NULL, created_at VARCHAR NOT NULL, UNIQUE (conversation_id, sequence))'))
                    conn.execute(text("INSERT INTO coaching_turns VALUES ('t', 'c', 1, 'm', 'r', 'x', 'complete', '2026-01-01')"))
                with patch.object(database, 'engine', engine):
                    database.init_db()
                    database.init_db()
                with engine.connect() as conn:
                    self.assertEqual([('t', 'complete', None)],
                                     [tuple(row) for row in conn.execute(text('SELECT id, status, failure FROM coaching_turns'))])
            finally:
                engine.dispose()
