"""Combined workflow and recovery, using disposable SQLite and mocked Hevy."""
import copy
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

import httpx
from fastapi import HTTPException
from fastapi.testclient import TestClient

from rackbook import main as training, workout_saves as saves
from rackbook.database import get_db


def entry():
    return training.WorkoutEntry(client_workout_id=uuid4(), title='ST Test',
        weight_unit='lb', start_time='2026-10-29T10:00:00Z', end_time='2026-10-29T11:00:00Z',
        exercises=[dict(exercise_template_id='sq', title='Squat', sets=[
            dict(weight_kg=100, reps=1, rpe=8, ts=True), dict(weight_kg=80, reps=5, rpe=5)])],
        soreness={'squat': {'level': 2}})


class SaveRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        # Writes are enabled only so the mocked backup worker may call the mocked client; nothing real is reachable.
        env = patch.dict(os.environ, RACKBOOK_DB_PATH=str(Path(self.tmp.name)/'rack.db'), HEVY_WRITES_ENABLED='1')
        env.start(); self.addCleanup(env.stop)
        training.initialize()
        self.remote = Mock()
        self.remote.create_workout.return_value = {'id': 'remote-1'}
        self.remote.list_workouts.return_value = {'workouts': [], 'page_count': 1}
        self.factory = Mock(return_value=self.remote)
        self.data = entry()

    def key(self, data=None):
        return str((data or self.data).client_workout_id)

    def backup(self, minutes=0, factory=None):
        """One backup-worker pass (the server copy is already saved), as if `minutes` had passed."""
        from datetime import datetime, timedelta, timezone
        from rackbook import hevy_backup
        return hevy_backup.run_once(factory or self.factory, now=datetime.now(timezone.utc) + timedelta(minutes=minutes))

    def counts(self):
        with closing(get_db()) as db:
            return tuple(db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0]
                         for table in ('logged_sets','training_max_history','session_soreness','mesocycle_completions'))

    def test_session_rpe_saved_once_with_workout_not_sent_to_hevy(self):
        # #199: the Finish box's session RPE travels in the frozen save and is recorded locally.
        self.data.session_rpe=8.5
        with patch('rackbook.hevy_client.HevyClient',self.factory):
            self.assertEqual(saves.save(self.data,self.factory)['state'],'complete')
            self.assertEqual(saves.save(self.data,self.factory)['state'],'complete')
        self.remote.create_workout.assert_not_called()  # the save never waits on Hevy
        self.backup()
        self.assertEqual(self.remote.create_workout.call_count,1)
        self.assertNotIn('session_rpe',json.dumps(self.remote.create_workout.call_args.args[0]))
        from rackbook import session_rpe
        self.assertEqual(session_rpe.read(self.key()),8.5)
        self.assertIn('"session_rpe":8.5',saves.read(self.data.client_workout_id)['request_payload'])

    def test_session_rpe_uses_the_set_rpe_values(self):
        from pydantic import ValidationError
        for bad in (3.5,10.5,8.25,0):
            with self.assertRaises(ValidationError):
                training.WorkoutEntry(**{**self.data.model_dump(mode='json'),'session_rpe':bad})
        for good in (4,6.5,10):
            training.WorkoutEntry(**{**self.data.model_dump(mode='json'),'session_rpe':good})

    def test_motivation_saved_once_with_workout_not_sent_to_hevy(self):
        from rackbook import motivation
        self.data.motivation=motivation.MotivationInput(level=3,reason='stale',note='Same movements since August',
            recorded_at='2026-10-29T09:59:00Z',timing='before_working_sets')
        with patch('rackbook.hevy_client.HevyClient',self.factory):
            first=saves.save(self.data,self.factory)
            second=saves.save(self.data,self.factory)
        self.assertEqual(first['state'],'complete')
        self.assertEqual(second['state'],'complete')
        self.backup()
        self.assertEqual(self.remote.create_workout.call_count,1)
        sent=self.remote.create_workout.call_args.args[0]
        self.assertNotIn('motivation',json.dumps(sent))
        self.assertNotIn('Same movements since August',json.dumps(sent))
        saved=motivation.read(self.key())
        self.assertEqual(saved['level'],3)
        self.assertEqual(saved['reason'],'stale')
        self.assertEqual(saved['timing'],'before_working_sets')
        with closing(get_db()) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM session_motivation').fetchone()[0],1)
        self.assertEqual(training.get_session_review(self.key())['motivation']['note'],'Same movements since August')

    def test_motivation_failure_rolls_back_and_a_retry_saves_without_any_hevy_call(self):
        # ADR 0003: a failed local commit saves nothing (no half-saved workout); the same UUID can be saved again.
        from rackbook import motivation
        self.data.motivation=motivation.MotivationInput(level=0)
        with patch('rackbook.motivation.record',side_effect=RuntimeError('mock local failure')):
            with self.assertLogs('rackbook.workout_saves',level='ERROR'):
                with self.assertRaises(HTTPException) as failed:saves.save(self.data,self.factory)
        self.assertEqual(failed.exception.status_code,500)
        self.assertEqual(self.counts(),(0,0,0,0))
        self.assertIsNone(motivation.read(self.key()))
        self.assertEqual(saves.read(self.data.client_workout_id)['state'],'prepared')
        result=saves.save(self.data,self.factory)
        self.assertEqual(result['state'],'complete')
        self.assertEqual(motivation.read(self.key())['level'],0)
        self.remote.create_workout.assert_not_called()

    def test_unanswered_motivation_stays_unknown_and_frozen_change_conflicts(self):
        from rackbook import motivation
        identity=saves.prepare(self.data)
        self.assertNotIn('motivation',json.loads(saves.read(identity)['request_payload']))
        self.data.motivation=motivation.MotivationInput(level=4,reason='life_stress')
        with self.assertRaises(HTTPException) as conflict:saves.prepare(self.data)
        self.assertEqual(conflict.exception.status_code,409)

    def test_motivation_request_validation(self):
        from rackbook.motivation import MotivationInput
        for fields in [dict(level=True),dict(level='3'),dict(level=5),dict(level=-1),dict(level=2,reason='unknown'),
                       dict(level=2,note='x'*501),dict(level=2,recorded_at='2026-11-05T12:00:00')]:
            with self.subTest(fields=fields),self.assertRaises(ValueError):MotivationInput(**fields)
        self.assertEqual(MotivationInput(level=0).level,0)

    def test_new_checkin_contract_is_required_and_links_atomically(self):
        from rackbook import session_checkins,motivation
        self.data.checkin_required=True
        self.data.motivation=motivation.MotivationInput(level=0,note='Eager but tired',timing='before_working_sets')
        rejected=saves.save(self.data,self.factory)
        self.assertEqual(rejected['state'],'rejected')
        self.remote.create_workout.assert_not_called()
        self.data.client_workout_id=uuid4()  # Explicit correction after durable rejection.
        check=session_checkins.CheckinInput(session_id=self.data.client_workout_id,workout_start=self.data.start_time,motivation=self.data.motivation)
        session_checkins.record(check)
        result=saves.save(self.data,self.factory)
        self.assertEqual(result['state'],'complete')
        with closing(get_db()) as conn:
            self.assertEqual(conn.execute('SELECT linked_workout_id FROM session_checkins WHERE session_id=?',(str(self.data.client_workout_id),)).fetchone()[0],self.key())
        with self.assertRaises(ValueError):session_checkins.record(check)
        self.backup()
        self.assertNotIn('checkin_required',json.dumps(self.remote.create_workout.call_args.args[0]))

    def test_changed_checkin_must_be_confirmed_and_frozen_legacy_still_matches(self):
        from rackbook import session_checkins,motivation
        self.data.checkin_required=True
        self.data.motivation=motivation.MotivationInput(level=2)
        session_checkins.record(session_checkins.CheckinInput(session_id=self.data.client_workout_id,workout_start=self.data.start_time,motivation=self.data.motivation))
        self.data.motivation.note='Changed without confirmation'
        rejected=saves.save(self.data,self.factory)
        self.assertEqual(rejected['state'],'rejected')
        self.remote.create_workout.assert_not_called()

    def advised_workout(self,action='accept'):
        from datetime import timedelta
        from rackbook import session_advice as advice
        from rackbook.tests.test_session_review import captured_payload
        data=training.WorkoutEntry(client_workout_id=uuid4(),**captured_payload())
        at=advice.stamp(data.start_time)
        request=advice.AdviceRequest(session_id=data.client_workout_id,exercise_id='movement',exercise_template_id='sq',title='Squat',
            workout_start=at,local_date=at.date(),sets=[dict(reps=5,rpe=6) for _ in range(3)])
        with patch('rackbook.session_advice.host_context',return_value=dict(status='unavailable',checkins=[],history=[])):
            row=advice.create(request,now=at+timedelta(minutes=1))
        decision=advice.DecisionRequest(id=uuid4(),action=action,
            modification=dict(working_sets=2,reps=4,target_rpe=6) if action=='modify' else None)
        advice.decide(row['id'],decision,now=at+timedelta(minutes=2))
        data.advisory_links=[advice.AdviceLink(recommendation_id=row['id'],decision_id=decision.id)]
        return data,row,decision

    def test_acceptance_is_separate_from_actual_training_and_decisions_freeze(self):
        from rackbook import session_advice as advice
        data,row,decision=self.advised_workout()
        before=data.model_dump(mode='json')
        self.assertEqual(saves.save(data,self.factory)['state'],'complete')
        self.assertEqual(data.model_dump(mode='json'),before)
        with closing(get_db()) as db:
            outcome=json.loads(db.execute('SELECT outcome FROM advisory_outcomes').fetchone()[0])
        self.assertEqual(outcome['decision']['action'],'accept')
        self.assertEqual(outcome['intended']['working_sets'],3)
        self.assertEqual(outcome['actual']['working_sets'],2)
        self.assertFalse(outcome['matched_intended_sets'])
        self.assertFalse(outcome['actual']['decision_after_recorded_set'])
        self.backup()
        sent=self.remote.create_workout.call_args.args[0]
        self.assertNotIn('advisory_links',sent)
        self.assertNotIn('advisory_links',sent['workout'])
        with self.assertRaises(advice.AdviceError):
            advice.decide(row['id'],advice.DecisionRequest(id=uuid4(),action='dismiss',expected_decision_id=decision.id))

    def test_advisory_outcome_commits_atomically_on_local_retry_without_reposting(self):
        data,row,decision=self.advised_workout('modify')
        with patch('rackbook.session_advice.record_outcomes',side_effect=RuntimeError('disk')):
            with self.assertLogs('rackbook.workout_saves',level='ERROR'):
                with self.assertRaises(HTTPException):saves.save(data,self.factory)
        self.assertEqual(self.counts(),(0,0,0,0))
        with closing(get_db()) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM advisory_outcomes').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM session_reviews').fetchone()[0],0)
        self.assertEqual(saves.save(data,self.factory)['state'],'complete')
        self.assertEqual(saves.save(data,self.factory)['state'],'complete')
        self.backup()
        self.remote.create_workout.assert_called_once()
        with closing(get_db()) as db:
            rows=db.execute('SELECT outcome FROM advisory_outcomes').fetchall()
        self.assertEqual(len(rows),1)
        outcome=json.loads(rows[0][0])
        self.assertTrue(outcome['matched_intended_sets'])
        self.assertFalse(outcome['matched_intended_reps'])
        self.assertFalse(outcome['matched_intended_rpe'])

    def test_foreign_advice_link_is_durably_rejected_before_remote_io(self):
        data,_,_=self.advised_workout()
        data.client_workout_id=uuid4()
        self.assertEqual(saves.save(data,self.factory)['state'],'rejected')
        self.factory.assert_not_called()

    def test_changed_decision_links_conflict_with_a_frozen_save(self):
        data,_,_=self.advised_workout()
        saves.prepare(data)
        changed=data.model_copy(deep=True)
        changed.advisory_links[0].decision_id=None
        with self.assertRaises(HTTPException) as caught:saves.prepare(changed)
        self.assertEqual(caught.exception.status_code,409)

    def test_review_and_original_prescription_commit_once_with_recovery(self):
        from rackbook.tests.test_session_review import captured_payload
        payload=captured_payload()
        payload['client_workout_id']=str(uuid4())
        data=training.WorkoutEntry(**payload)
        with patch('rackbook.training_max.record',side_effect=RuntimeError('disk')):
            with self.assertLogs('rackbook.workout_saves',level='ERROR'):
                with self.assertRaises(HTTPException):saves.save(data,self.factory)
        self.assertEqual(self.counts(),(0,0,0,0))
        with closing(get_db()) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM session_reviews').fetchone()[0],0)
        self.assertEqual(saves.save(data,self.factory)['state'],'complete')
        self.assertEqual(saves.save(data,self.factory)['state'],'complete')
        self.backup()
        self.remote.create_workout.assert_called_once()
        from rackbook.session_review import read
        review=read(self.key(data))
        self.assertTrue(review['available'])
        self.assertEqual(review['prescription']['plan_revision'],3)
        self.assertEqual(review['review']['movements'][0]['omitted_sets'],1)
        with closing(get_db()) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM session_reviews').fetchone()[0],1)
        changed=data.model_copy(deep=True)
        changed.prescription.exercises[0].sets[0].reps=8
        with self.assertRaises(HTTPException):saves.save(changed,self.factory)

    def test_review_endpoint_is_read_only_and_legacy_history_is_unavailable(self):
        from rackbook.tests.test_session_review import captured_payload
        client=TestClient(training.app)
        self.addCleanup(client.close)
        missing=client.get('/session-reviews/legacy').json()
        self.assertFalse(missing['available'])
        data=training.WorkoutEntry(client_workout_id=uuid4(),**captured_payload())
        saves.save(data,self.factory)
        first=client.get('/session-reviews/'+self.key(data))
        self.assertEqual(first.status_code,200,first.text)
        self.assertEqual(first.json(),client.get('/session-reviews/'+self.key(data)).json())
        self.remote.create_workout.assert_not_called()  # reading a review never touches Hevy

    def test_ambiguous_snapshot_links_rejected_before_remote_io(self):
        from rackbook.tests.test_session_review import captured_payload
        from pydantic import ValidationError
        payload=captured_payload()
        payload['exercises'][0]['sets'][1]['review']['set_id']='a'
        with self.assertRaises(ValidationError):training.WorkoutEntry(**payload)
        self.factory.assert_not_called()

    def test_prescribed_and_actual_rpe_survive_local_recovery(self):
        self.data.exercises[0].sets[0].target_rpe = 7
        self.data.exercises[0].sets[1].target_rpe = 6
        with patch('rackbook.set_log.record', side_effect=RuntimeError('disk')):
            with self.assertLogs('rackbook.workout_saves', level='ERROR'):
                with self.assertRaises(HTTPException):saves.save(self.data, self.factory)
        self.assertEqual(self.counts(), (0, 0, 0, 0))
        self.assertEqual(saves.save(self.data, self.factory)['state'], 'complete')
        self.assertEqual(saves.save(self.data, self.factory)['state'], 'complete')
        self.backup()
        self.remote.create_workout.assert_called_once()
        with closing(get_db()) as db:
            rows = db.execute('SELECT target_rpe, rpe FROM logged_sets ORDER BY id').fetchall()
        self.assertEqual([tuple(r) for r in rows], [(7, 8), (6, 5)])
        remote_sets = self.remote.create_workout.call_args.args[0]['workout']['exercises'][0]['sets']
        self.assertEqual([s['rpe'] for s in remote_sets], [8, None])
        self.assertTrue(all('target_rpe' not in s for s in remote_sets))
        changed = self.data.model_copy(deep=True)
        changed.exercises[0].sets[1].target_rpe = 7
        with self.assertRaises(HTTPException) as caught:
            saves.save(changed, self.factory)
        self.assertEqual(caught.exception.status_code, 409)

    def test_legacy_journal_payload_hash_stays_compatible(self):
        from hashlib import sha256
        saves.prepare(self.data)
        old_payload = self.data.model_dump(mode='json')
        old_payload.pop('client_workout_id')
        old_payload.pop('prescription')
        old_payload.pop('advisory_links')
        old_payload.pop('motivation')
        old_payload.pop('checkin_required')
        old_payload.pop('session_rpe')  # #199: a blank session RPE is omitted from the frozen payload
        for ex in old_payload['exercises']:
            ex.pop('rpe_chart')  # #188: a shared-chart exercise omits its chart from the frozen payload
            for s in ex['sets']:
                s.pop('target_rpe')
                s.pop('review')
        frozen = saves.canonical(old_payload)
        self.assertEqual(saves.read(self.data.client_workout_id)['request_payload'], frozen)
        with closing(get_db()) as db, db:
            db.execute('UPDATE workout_saves SET request_payload=?,payload_hash=? WHERE client_workout_id=?',
                       (frozen, sha256(frozen.encode()).hexdigest(), str(self.data.client_workout_id)))
        self.assertEqual(saves.save(self.data, self.factory)['state'], 'complete')

    def test_target_rpe_migration_preserves_history_without_inventing_targets(self):
        from rackbook.database import init_db
        saves.save(self.data, self.factory)
        with closing(get_db()) as db, db:
            before = [dict(r) for r in db.execute('SELECT * FROM logged_sets ORDER BY id')]
            self.assertIn('target_rpe', {r[1] for r in db.execute('PRAGMA table_info(logged_sets)')})
            db.execute('ALTER TABLE logged_sets DROP COLUMN target_rpe')
        init_db()
        init_db()
        with closing(get_db()) as db:
            after = [dict(r) for r in db.execute('SELECT * FROM logged_sets ORDER BY id')]
        self.assertEqual(after, before)

    def test_target_rpe_validation_rejects_out_of_range_and_nonfinite(self):
        from pydantic import ValidationError
        for value in (-1, 11, float('nan'), float('inf')):
            with self.assertRaises(ValidationError):
                training.EntrySet(target_rpe=value)

    def test_freeform_retry_and_conflicting_payload(self):
        first = saves.save(self.data, self.factory)
        self.assertEqual(first['state'], 'complete')
        self.backup()
        self.assertEqual(saves.save(self.data, self.factory)['id'], 'remote-1')
        self.remote.create_workout.assert_called_once()
        self.assertEqual(self.counts(), (2,1,1,0))
        with closing(get_db()) as db:
            self.assertEqual(db.execute('SELECT rpe FROM logged_sets ORDER BY id DESC').fetchone()[0], 5)
        changed = self.data.model_copy(update={'title': 'Changed'})
        with self.assertRaises(HTTPException) as caught: saves.save(changed, self.factory)
        self.assertEqual(caught.exception.status_code, 409)

    def test_stale_plan_rejection_is_durable_and_can_be_corrected_with_new_identity(self):
        from rackbook.mesocycles import PlanLink
        self.data.planned_session=PlanLink(mesocycle_id='missing',session_id='missing')
        rejected=saves.save(self.data,self.factory)
        self.assertEqual(rejected['state'],'rejected')
        self.assertEqual(saves.status(self.data.client_workout_id)['state'],'rejected')
        self.factory.assert_not_called()
        self.assertEqual(saves.save(self.data,self.factory)['state'],'rejected')
        corrected=self.data.model_copy(update={'planned_session':None})
        with self.assertRaises(HTTPException) as conflict:saves.save(corrected,self.factory)
        self.assertEqual(conflict.exception.status_code,409)
        corrected.client_workout_id=uuid4()
        self.assertEqual(saves.save(corrected,self.factory)['state'],'complete')
        self.backup()
        self.remote.create_workout.assert_called_once()
        self.assertEqual(self.counts(),(2,1,1,0))

    def test_ts_validation_rejection_never_attempts_remote_save(self):
        self.data.exercises[0].sets[0].rpe=None
        result=saves.save(self.data,self.factory)
        self.assertEqual(result['state'],'rejected')
        self.assertIn('TS',result['failure_reason'])
        self.assertEqual(saves.read(self.data.client_workout_id)['state'],'rejected')
        self.factory.assert_not_called()
        self.assertEqual(self.counts(),(0,0,0,0))

    def test_request_model_rejection_precedes_route_and_journal(self):
        from fastapi import FastAPI
        mounted=FastAPI();mounted.mount('/training',training.app)
        client=TestClient(mounted);self.addCleanup(client.close)
        payload=self.data.model_dump(mode='json')
        payload['exercises'][0]['notes']={'invalid':'not a string'}
        with patch('rackbook.hevy_client.HevyClient') as remote:
            response=client.post('/training/hevy/workouts',json=payload)
        self.assertEqual(response.status_code,422)
        self.assertIsInstance(response.json()['detail'],list)
        remote.assert_not_called()
        self.assertEqual(client.get('/training/workout-saves/'+str(self.data.client_workout_id)).status_code,404)

    def test_rejection_reason_preserves_validation_detail_without_credential(self):
        self.remote.api_key='fake-private-key'
        request=httpx.Request('POST','https://example.invalid')
        self.remote.create_workout.side_effect=httpx.HTTPStatusError('rejected',request=request,
            response=httpx.Response(422,request=request,json={'error':'Invalid exercise_template_id; fake-private-key'}))
        self.assertEqual(saves.save(self.data,self.factory)['state'],'complete')  # saved here regardless of Hevy
        self.backup()
        result=saves.status(self.data.client_workout_id)
        self.assertEqual(result['backup_state'],'rejected')
        self.assertIn('Invalid exercise_template_id',result['backup_error'])
        self.assertNotIn('fake-private-key',result['backup_error'])

    def test_disabled_writes_save_here_show_backup_off_and_resume_when_enabled(self):
        from rackbook.hevy_client import HevyClient
        with patch.dict(os.environ,HEVY_WRITES_ENABLED='0'),patch('rackbook.hevy_client.httpx.Client') as http:
            result=saves.save(self.data,lambda:HevyClient(api_key='test-fake'))
            self.assertEqual(result['state'],'complete')
            self.assertEqual(result['backup_state'],'queued')
            self.backup(factory=lambda:HevyClient(api_key='test-fake'))
        http.assert_not_called()
        self.assertEqual(saves.status(self.data.client_workout_id)['backup_state'],'off')
        self.assertEqual(self.counts(),(2,1,1,0))
        frozen=saves.read(self.data.client_workout_id)['hevy_payload']
        self.backup()  # writes enabled again (setUp): the queue resumes with the same frozen payload
        self.remote.create_workout.assert_called_once_with(json.loads(frozen))
        self.assertEqual(saves.status(self.data.client_workout_id)['backup_state'],'backed_up')

    def test_missing_credential_saves_here_and_stays_queued_not_ambiguous(self):
        from rackbook.hevy_client import HevyClient
        client=HevyClient.__new__(HevyClient);client.api_key=None
        with patch.dict(os.environ,HEVY_WRITES_ENABLED='1'),patch('rackbook.hevy_client.httpx.Client') as http:
            self.assertEqual(saves.save(self.data,lambda:client)['state'],'complete')
            self.backup(factory=lambda:client)
        http.assert_not_called()
        status=saves.status(self.data.client_workout_id)
        self.assertEqual(status['backup_state'],'queued')
        self.assertIn('credential',status['backup_error'])
        self.backup(minutes=10)
        self.remote.create_workout.assert_called_once()

    def test_generic_value_error_remains_uncertain_and_cannot_be_reposted(self):
        self.remote.create_workout.side_effect=ValueError('malformed response after POST')
        self.assertEqual(saves.save(self.data,self.factory)['state'],'complete')
        self.backup()
        self.assertEqual(saves.status(self.data.client_workout_id)['backup_state'],'needs_check')
        self.backup(minutes=5)  # a later pass only looks (read-only); it never creates
        self.assertEqual(saves.status(self.data.client_workout_id)['backup_state'],'needs_check')
        self.remote.create_workout.assert_called_once()

    def test_legacy_callers_save_here_whatever_hevy_does_and_get_http_errors_only_for_local_failures(self):
        from fastapi import FastAPI
        mounted=FastAPI();mounted.mount('/training',training.app)
        client=TestClient(mounted);self.addCleanup(client.close)
        payload=self.data.model_dump(mode='json');payload.pop('client_workout_id')
        # Hevy is not called by the save, so no Hevy failure can reach an older logger.
        self.remote.create_workout.side_effect=httpx.ReadTimeout('lost response')
        with patch('rackbook.hevy_client.HevyClient',return_value=self.remote):
            response=client.post('/training/hevy/workouts',json=payload)
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()['state'],'complete')
        self.assertEqual(response.json()['backup_state'],'queued')
        self.remote.create_workout.assert_not_called()
        # A failed local commit is still an HTTP error, so an older logger cannot clear its draft as a success.
        payload['title']='Second'
        with patch('rackbook.set_log.record',side_effect=RuntimeError('disk')),self.assertLogs('rackbook.workout_saves',level='ERROR'):
            response=client.post('/training/hevy/workouts',json=payload)
        self.assertEqual(response.status_code,500)
        self.assertIn('detail',response.json())

    def test_repeated_finalize_releases_lock_before_refresh_status_update(self):
        self.assertEqual(saves.save(self.data,self.factory)['state'],'complete')
        original=saves.get_db
        def short_timeout():
            db=original();db.execute('PRAGMA busy_timeout=50');return db
        with patch.object(saves,'get_db',short_timeout),patch('training_integration.monitoring_visible',return_value=True):
            # The previous implementation silently timed out writing refresh
            # metadata from status() while holding its own BEGIN IMMEDIATE.
            self.assertEqual(saves.finalize(self.data.client_workout_id)['monitoring_refresh'],'complete')
        self.assertEqual(saves.read(self.data.client_workout_id)['monitoring_refresh'],'complete')
        self.assertEqual(self.counts(),(2,1,1,0))
        self.remote.create_workout.assert_not_called()

    def test_concurrent_saves_write_one_set_of_records_and_concurrent_passes_make_one_post(self):
        with ThreadPoolExecutor(2) as pool:
            results=[f.result(10) for f in [pool.submit(saves.save,self.data,self.factory) for _ in range(2)]]
        self.assertEqual([r['state'] for r in results],['complete','complete'])
        self.assertEqual(self.counts(),(2,1,1,0))
        started, release = threading.Event(), threading.Event()
        def slow(body):
            started.set(); self.assertTrue(release.wait(5)); return {'id':'remote-1'}
        self.remote.create_workout.side_effect=slow
        with ThreadPoolExecutor(2) as pool:
            first=pool.submit(self.backup)
            self.assertTrue(started.wait(5))
            second=pool.submit(self.backup)
            release.set(); first.result(5); second.result(5)
        self.remote.create_workout.assert_called_once()
        self.assertEqual(saves.status(self.data.client_workout_id)['backup_state'],'backed_up')

    def test_timeout_and_restart_never_repost(self):
        self.remote.create_workout.side_effect=httpx.ReadTimeout('lost response')
        self.assertEqual(saves.save(self.data,self.factory)['state'],'complete')
        self.backup()
        self.assertEqual(saves.status(self.data.client_workout_id)['backup_state'],'needs_check')
        training.initialize()
        self.assertEqual(saves.save(self.data,self.factory)['backup_state'],'needs_check')
        self.backup(minutes=5)
        self.remote.create_workout.assert_called_once()
        self.assertEqual(self.counts(),(2,1,1,0))  # the server copy is whole even though Hevy never confirmed

    def test_interrupted_sending_needs_a_check_at_restart_and_never_reposts(self):
        # A row left sending by a crash (or a pre-upgrade sending/uncertain row) gets its local records and a check.
        client_id=saves.prepare(self.data)
        with closing(get_db()) as db, db:
            db.execute("UPDATE workout_saves SET state='sending',record_key=NULL WHERE client_workout_id=?",(client_id,))
        training.initialize()
        status=saves.status(client_id)
        self.assertEqual((status['state'],status['backup_state']),('complete','needs_check'))
        self.assertEqual(self.counts(),(2,1,1,0))
        self.backup(minutes=5)
        self.remote.create_workout.assert_not_called()

    def test_local_transaction_failure_saves_nothing_and_a_retry_completes(self):
        with patch('rackbook.training_max.record', side_effect=RuntimeError('disk full')),self.assertLogs('rackbook.workout_saves',level='ERROR'):
            with self.assertRaises(HTTPException):saves.save(self.data,self.factory)
        self.assertEqual(self.counts(),(0,0,0,0))
        self.assertEqual(saves.finalize(self.data.client_workout_id)['state'],'complete')
        saves.finalize(self.data.client_workout_id)
        self.assertEqual(self.counts(),(2,1,1,0))
        self.remote.create_workout.assert_not_called()

    def test_reconcile_normalized_rounding_omitted_rpe_and_mismatch(self):
        self.remote.create_workout.side_effect=httpx.ReadTimeout('lost')
        saves.save(self.data,self.factory)
        self.backup()
        row=saves.read(self.data.client_workout_id)
        actual=json.loads(row['hevy_payload'])['workout']
        actual['id']='verified'
        actual['start_time']='2026-10-29T06:00:00-04:00'
        del actual['exercises'][0]['sets'][1]['rpe']
        bad=copy.deepcopy(actual);bad['exercises'][0]['sets'][0]['reps']=2
        self.remote.get_workout.return_value=bad
        with self.assertRaises(HTTPException) as caught:
            saves.reconcile(self.data.client_workout_id,'verified',self.factory)
        self.assertEqual(caught.exception.status_code,409)
        self.assertIsNone(saves.read(self.data.client_workout_id)['hevy_workout_id'])  # nothing was linked
        self.assertEqual(self.counts(),(2,1,1,0))
        self.remote.get_workout.return_value=actual
        linked=saves.reconcile(self.data.client_workout_id,'verified',self.factory)
        self.assertEqual((linked['state'],linked['backup_state'],linked['hevy_workout_id']),('complete','backed_up','verified'))
        self.remote.create_workout.assert_called_once()
        self.assertEqual(self.counts(),(2,1,1,0))

    def test_rejected_is_retained_and_not_reposted(self):
        request=httpx.Request('POST','https://example.invalid')
        self.remote.create_workout.side_effect=httpx.HTTPStatusError('invalid',request=request,response=httpx.Response(422,request=request))
        self.assertEqual(saves.save(self.data,self.factory)['state'],'complete')
        self.backup()
        self.assertEqual(saves.status(self.data.client_workout_id)['backup_state'],'rejected')
        self.backup(minutes=120)
        self.assertEqual(saves.save(self.data,self.factory)['backup_state'],'rejected')
        self.remote.create_workout.assert_called_once()

    def test_optional_failures_leave_required_records_complete(self):
        with patch('training_integration.record_local_workout',side_effect=RuntimeError('dashboard unavailable')), \
             self.assertLogs('rackbook.workout_saves',level='ERROR'), \
             patch('rackbook.fatigue_trial.complete_workout',side_effect=RuntimeError('trial unavailable')):
            result=saves.save(self.data,self.factory)
        self.assertEqual(result['state'],'complete')
        self.assertEqual(result['monitoring_refresh'],'failed')
        self.assertEqual(self.counts(),(2,1,1,0))

    def test_late_results_and_optional_status_failure_never_reopen_completion(self):
        with patch('training_integration.record_local_workout',side_effect=RuntimeError('dashboard unavailable')), \
             self.assertLogs('rackbook.workout_saves',level='ERROR'), \
             patch('rackbook.workout_saves.monitoring_status',side_effect=RuntimeError('status unavailable')):
            result=saves.save(self.data,self.factory)
        self.assertEqual(result['state'],'complete')
        saves.transition(self.data.client_workout_id,'uncertain','late failure')
        saves.transition(self.data.client_workout_id,'remote_saved')
        self.assertEqual(saves.status(self.data.client_workout_id)['state'],'complete')
        saves.finalize(self.data.client_workout_id)
        self.assertEqual(self.counts(),(2,1,1,0))

    def test_mounted_recovery_api_finalizes_a_save_that_failed_locally(self):
        from fastapi import FastAPI
        mounted=FastAPI();mounted.mount('/training',training.app)
        client=TestClient(mounted)
        self.addCleanup(client.close)
        client_id=str(self.data.client_workout_id)
        self.assertEqual(client.get('/training/workout-saves/'+client_id).status_code,404)
        with patch('rackbook.hevy_client.HevyClient',return_value=self.remote), patch('rackbook.set_log.record',side_effect=RuntimeError('disk full')), \
             self.assertLogs('rackbook.workout_saves',level='ERROR'):
            result=client.post('/training/hevy/workouts',json=self.data.model_dump(mode='json'))
        self.assertEqual(result.status_code,500)
        self.assertEqual(client.get('/training/workout-saves/'+client_id).json()['state'],'prepared')
        self.assertEqual(client.post('/training/workout-saves/'+client_id+'/finalize').json()['state'],'complete')
        self.assertEqual(client.post('/training/workout-saves/'+client_id+'/finalize').json()['state'],'complete')
        self.remote.create_workout.assert_not_called()
        self.assertEqual(self.counts(),(2,1,1,0))

    def test_consistent_wal_backup_and_existing_trial_copy_startup(self):
        from tools.backup_sqlite import backup
        from tools.data_inventory import inventory
        import sqlite3
        # Nonempty frozen payloads are opaque historical records, including
        # unavailable shadows; startup must never regenerate or rewrite them.
        with closing(get_db()) as db, db:
            self.assertTrue(db.execute('PRAGMA table_info(fatigue_trial_shadow)').fetchall())
            db.execute("INSERT INTO fatigue_trial_snapshots VALUES ('trial','session','sq','start','recorded','shared-trial-v0',1,0,?,NULL,NULL)", ('{"frozen":"original"}',))
            db.execute("INSERT INTO fatigue_trial_shadow VALUES ('trial','hf-recovery-shadow-v1',?)", ('{"status":"unavailable","frozen":true}',))
        source=Path(os.environ['RACKBOOK_DB_PATH'])
        with closing(sqlite3.connect(source)) as writer:
            writer.execute('PRAGMA journal_mode=WAL')
            writer.execute("INSERT INTO app_settings(key,value) VALUES ('backup-fixture','committed WAL')")
            writer.commit()
            target=Path(self.tmp.name)/'copy.db'
            backup(source,target)
            before=inventory(target)
        with self.assertRaises(FileExistsError):backup(source,target)
        with patch.dict(os.environ,RACKBOOK_DB_PATH=str(target)):
            training.initialize();training.initialize()
        after=inventory(target)
        self.assertEqual(before,after)
        with closing(sqlite3.connect(target)) as db:
            self.assertEqual(db.execute("SELECT value FROM app_settings WHERE key='backup-fixture'").fetchone()[0],'committed WAL')

    def test_planned_retry_advances_once_and_initialization_preserves_trial(self):
        from rackbook import mesocycles
        plan=mesocycles.save_plan(mesocycles.PlanInput(name='Plan',weeks=[{'name':'Week','sessions':[
            {'id':'one','name':'One','exercises':[{'exercise_template_id':'sq','title':'Squat','sets':[{'reps':1,'rpe':8}]}]},
            {'id':'two','name':'Two','exercises':[]}]}]))
        self.data.planned_session=mesocycles.PlanLink(mesocycle_id=plan['id'],session_id='one')
        self.assertEqual(saves.save(self.data,self.factory)['state'],'complete')
        saves.save(self.data,self.factory)
        self.assertEqual(self.counts(),(2,1,1,1))
        with closing(get_db()) as db:
            tables=[r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'fatigue_trial%'")]
            before={t:[tuple(r) for r in db.execute('SELECT * FROM '+t)] for t in tables}
        training.initialize();training.initialize()
        with closing(get_db()) as db:
            after={t:[tuple(r) for r in db.execute('SELECT * FROM '+t)] for t in tables}
        self.assertEqual(before,after)
        self.assertEqual(self.counts(),(2,1,1,1))

    def test_host_tables_are_absent_and_preview_blocks_client(self):
        from rackbook.hevy_client import HevyClient
        with closing(get_db()) as db:
            names={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertNotIn('daily_readiness',names)
        with patch.dict(os.environ,HEVY_WRITES_ENABLED='0'), patch('rackbook.hevy_client.httpx.Client') as http:
            with self.assertRaises(ValueError): HevyClient(api_key='fake').create_workout({})
            http.assert_not_called()


class CombinedStartupTests(unittest.TestCase):
    def test_mounted_preview_blocks_before_client_or_save_journal(self):
        with tempfile.TemporaryDirectory() as folder:
            env={**os.environ,'PYTHONIOENCODING':'utf-8','DB_PATH':str(Path(folder)/'host.db'),
                 'RACKBOOK_DB_PATH':str(Path(folder)/'rack.db'),
                 'FERNET_KEY_PATH':str(Path(folder)/'app.key'),
                 'HEVY_WRITES_ENABLED':'0','RACKBOOK_READ_ONLY_PREVIEW':'1',
                 'HEVY_FATIGUE_DB_PATH':str(Path(folder)/'host.db')}
            script='''
from fastapi import FastAPI
from fastapi.testclient import TestClient
from unittest.mock import patch
from uuid import uuid4
import main
from rackbook.database import get_db
from rackbook import main as training
body={'client_workout_id':str(uuid4()),'title':'Preview regression',
      'start_time':'2026-10-31T10:00:00Z','end_time':'2026-10-31T11:00:00Z',
      'exercises':[{'exercise_template_id':'sq','sets':[{'type':'normal','weight_kg':100,'reps':5,'rpe':5}]}]}
with TestClient(main.app) as client, patch('rackbook.main.hevy_client.HevyClient') as hevy:
 for method in ('POST','PUT','PATCH','DELETE'):
  for payload in (body, {}):
   response=client.request(method,'/training/hevy/workouts',json=payload)
   assert response.status_code==403,(method,response.status_code)
 hevy.assert_not_called()
 assert client.get('/training/log').status_code==200
 assert client.get('/api/sync/status').status_code==200
 with patch.object(training.hevy_client,'HevyClient') as reader:
  reader.return_value.list_workouts.return_value={'page':1,'page_count':1,'workouts':[]}
  assert client.get('/training/hevy/workouts').status_code==200
  reader.return_value.list_workouts.assert_not_called()  # Recent reads this server's own data (ADR 0003, Phase 3)
 # Match nested mounts as well as /training and standalone logging.
 nested=FastAPI(); nested.mount('/outer',main.app)
 with TestClient(nested) as nested_client:
  assert nested_client.post('/outer/training/hevy/workouts',json=body).status_code==403
 assert TestClient(training.app).post('/hevy/workouts',json=body).status_code==403
 with get_db() as db:
  assert db.execute('SELECT COUNT(*) FROM workout_saves').fetchone()[0]==0
  assert db.execute('SELECT COUNT(*) FROM logged_sets').fetchone()[0]==0
'''
            result=subprocess.run([sys.executable,'-c',script],env=env,capture_output=True,text=True,timeout=30)
            self.assertEqual(result.returncode,0,result.stderr)

    def test_monitoring_sync_guard_and_failure_status_use_existing_pipeline(self):
        import main
        import training_integration
        lock=threading.Lock()
        with patch.object(training_integration,'_host_started',True), patch.object(main,'_sync_lock',lock), patch('training_integration.threading.Thread') as thread:
            lock.acquire()
            try:self.assertEqual(training_integration.request_monitoring_refresh('saved'),'pending')
            finally:lock.release()
            thread.assert_not_called()
        # Each case: this run's own outcome (or an exception), whether the save is visible, expected status.
        # A stale failure left in _sync_status by an earlier run must never decide the result (#148).
        cases=[({'status':'failed','error':'mock failure'},None,False,'failed'),
               ({'status':'complete','result':{'error':'importer error'}},None,False,'failed'),
               ({'status':'complete','result':{}},None,True,'complete'),
               ({'status':'complete','result':{}},None,False,'pending'),
               ({'status':'already_running'},None,True,'pending'),
               (None,HTTPException(409,'running'),False,'pending')]
        for outcome,exception,visible,expected in cases:
            with patch.object(training_integration,'_host_started',True), patch.object(main,'_sync_lock',threading.Lock()), \
                 patch('training_integration.threading.Thread') as thread, \
                 patch.object(main,'run_incremental_sync',return_value=outcome,side_effect=exception), \
                 patch.object(main,'_sync_status',{'last_result':{'error':'stale earlier run'}}), patch('database.SessionLocal') as session, \
                 patch('rackbook.workout_saves.monitoring_status') as update:
                session.return_value.__enter__.return_value.query.return_value.filter_by.return_value.first.return_value=object() if visible else None
                training_integration.request_monitoring_refresh('saved')
                thread.call_args.kwargs['target']()
                update.assert_called_once_with('saved',expected)

    def test_incremental_sync_reports_its_own_outcome(self):
        import main
        lock=threading.Lock()
        with patch.object(main,'_sync_lock',lock), patch.object(main,'_sync_status',{'running':False,'last_result':{'error':'stale'},'last_run':None}):
            lock.acquire()
            try:self.assertEqual(main.run_incremental_sync(None),{'status':'already_running'})
            finally:lock.release()
            with patch.object(main,'_execute_sync_pipeline',side_effect=RuntimeError('mock outage')):
                # The raw error stays in the server log; callers get a fixed message (CodeQL, PR #202).
                failed=main.run_incremental_sync(None)
                self.assertEqual(failed,{'status':'failed','error':main.SYNC_FAILED_MESSAGE})
                self.assertNotIn('mock outage',json.dumps(main._sync_status['last_result']))
                with self.assertRaises(HTTPException) as raised:main.trigger_sync(db=None)
                self.assertEqual((raised.exception.status_code,raised.exception.detail),(500,main.SYNC_FAILED_MESSAGE))
            def pipeline(db):
                main._sync_status['last_result']={'imported':2}
                return {'status':'complete','synced_at':'now'}
            with patch.object(main,'_execute_sync_pipeline',side_effect=pipeline):
                self.assertEqual(main.run_incremental_sync(None),{'status':'complete','synced_at':'now','result':{'imported':2}})
                self.assertEqual(main.trigger_sync(db=None),{'status':'complete','synced_at':'now'})
            def counted(db):
                main._sync_status['last_result']={'new_sets':3,'skipped_workouts_missing_date':0}
                return {'status':'complete','synced_at':'now'}
            with patch.object(main,'_execute_sync_pipeline',side_effect=counted):
                # The page's quiet auto-sync (#195) reads new_sets to decide whether to redraw.
                self.assertEqual(main.trigger_sync(db=None),{'status':'complete','synced_at':'now','new_sets':3})
            def unreachable(db):
                main._sync_status['last_result']={'new_sets':0,'error':'secret connection detail'}
                return {'status':'complete','synced_at':'now'}
            with patch.object(main,'_execute_sync_pipeline',side_effect=unreachable):
                self.assertEqual(main.trigger_sync(db=None),
                                 {'status':'complete','synced_at':'now','new_sets':0,'error':main.HEVY_UNREACHABLE_MESSAGE})
            self.assertFalse(lock.locked())

    def test_daily_and_pattern_fixture_matches_recorded_remote_baseline(self):
        with tempfile.TemporaryDirectory() as folder:
            env={**os.environ,'DB_PATH':str(Path(folder)/'host.db'),'RACKBOOK_DB_PATH':str(Path(folder)/'rack.db'),
                 'TZ':'America/New_York','PYTHONIOENCODING':'utf-8'}
            code=Path('tools/monitoring_fixture.py').read_text(encoding='utf-8')
            result=subprocess.run([sys.executable,'-c',code],env=env,capture_output=True,text=True,encoding='utf-8',timeout=30)
            self.assertEqual(result.returncode,0,result.stderr)
            expected=json.loads(Path('tests/fixtures/monitoring-baseline.json').read_text())
            # The Arms lane (#253) was added after this baseline was recorded. Everything else must
            # still match it exactly, and the fixture has no arm isolation work, so Arms stays empty.
            arms=[]
            def without_arms(value):
                if isinstance(value,dict):
                    if 'arms' in value: arms.append(value['arms'])
                    return {k:without_arms(v) for k,v in value.items() if k!='arms'}
                return [without_arms(v) for v in value] if isinstance(value,list) else value
            self.assertEqual(without_arms(json.loads(result.stdout.splitlines()[-1])),expected)
            self.assertTrue(arms)
            for lane in arms:
                if 'stress' in lane:
                    self.assertEqual(dict(atl=0.0,ctl=0.0,stress=0.0,ton_atl=0.0,tsb=0.0),lane)
                else:
                    self.assertIsNone(lane['combined_signal']); self.assertIsNone(lane['soreness_rating'])

    def test_normal_and_full_sync_cannot_replace_exact_local_rpe(self):
        with tempfile.TemporaryDirectory() as folder:
            env={**os.environ,'DB_PATH':str(Path(folder)/'host.db'),'RACKBOOK_DB_PATH':str(Path(folder)/'rack.db'),
                 'PYTHONIOENCODING':'utf-8','FERNET_KEY_PATH':str(Path(folder)/'key'),
                 'HEVY_WRITES_ENABLED':'1','HEVY_BACKUP_WORKER':'0'}  # a mocked client only; no worker thread
            script='''
from unittest.mock import Mock,patch
from uuid import uuid4
import main
from database import SessionLocal, WorkoutLog
from rackbook import main as training, workout_saves, hevy_backup
from rackbook.database import get_db
main.startup()
remote=Mock();remote.create_workout.return_value={'id':'saved'}
entry=training.WorkoutEntry(client_workout_id=uuid4(),title='ST Test',start_time='2026-10-29T10:00:00Z',end_time='2026-10-29T11:00:00Z',exercises=[dict(exercise_template_id='sq',title='Squat',sets=[dict(weight_kg=80,reps=5,rpe=5)])])
assert workout_saves.save(entry)['state']=='complete'
hevy_backup.run_once(lambda:remote)
assert workout_saves.status(entry.client_workout_id)['backup_state']=='backed_up'
raw={**entry.model_dump(),'id':'saved'}
raw['exercises'][0]['sets'][0]['rpe']=None
client=Mock();client.test_connection.return_value=True
client.get_workouts.return_value={'workouts':[raw],'page_count':1}
client.get_workout_events.return_value={'events':[{'type':'updated','workout':raw}],'page_count':1}
with patch('importer.HevyClient',return_value=client), SessionLocal() as db:
 main.trigger_sync(db=db)
 main.trigger_sync(db=db)
 main.trigger_sync_full(db=db)
 assert db.query(WorkoutLog).count()==1
 assert db.query(WorkoutLog).first().rpe != 5
with get_db() as db:
 assert db.execute('SELECT rpe FROM logged_sets').fetchone()[0]==5
 assert db.execute('SELECT COUNT(*) FROM logged_sets').fetchone()[0]==1
'''
            result=subprocess.run([sys.executable,'-c',script],env=env,capture_output=True,text=True,encoding='utf-8',timeout=30)
            self.assertEqual(result.returncode,0,result.stderr)

    def test_startup_twice_navigation_assets_and_separate_databases(self):
        with tempfile.TemporaryDirectory() as folder:
            env={**os.environ,'PYTHONIOENCODING':'utf-8','DB_PATH':str(Path(folder)/'host.db'),'RACKBOOK_DB_PATH':str(Path(folder)/'rack.db'),
                 'FERNET_KEY_PATH':str(Path(folder)/'app.key'),'HEVY_WRITES_ENABLED':'0','HEVY_FATIGUE_DB_PATH':str(Path(folder)/'host.db')}
            script='''
from fastapi.testclient import TestClient
import main, sqlite3, os
for i in range(2):
 with TestClient(main.app) as c:
  for path in ('/','/training/log','/training/microcycles','/training/mesocycles','/training/progress','/training/rpe-charts','/training/pictures','/training/stress','/training/stress/details','/training/trial'):
   r=c.get(path); assert r.status_code==200,(path,r.status_code)
  for path in ('/training/static/training.js','/training/static/draft-transfer.js','/training/static/save-recovery.js','/training/static/vendor/chart-4.4.0.umd.js','/training/sw.js'):
   assert c.get(path).status_code==200,path
  manifest=c.get('/training/manifest.webmanifest').json()
  assert manifest['scope']=='/' and manifest['start_url']=='/training/log'
  for icon in manifest['icons']: assert c.get(icon['src']).status_code==200
  assert '/training/log' in c.get('/').text and 'Check-in History' in c.get('/').text
  recent=c.get('/training/recent',follow_redirects=False); assert recent.status_code in (302,307) and recent.headers['location']=='/#workouts'
  legacy=c.get('/training/legacy',follow_redirects=False); assert legacy.status_code in (302,307) and legacy.headers['location']=='/#settings'
  home=c.get('/').text; assert 'id="trialEnabled"' in home and '/training/legacy' not in home
  assert '/training/static/app-menu.js' in c.get('/training/log').text
  assert "href: '/#settings'" in c.get('/training/static/app-menu.js').text
with sqlite3.connect(os.environ['DB_PATH']) as db:
 assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='logged_sets'").fetchone()
with sqlite3.connect(os.environ['RACKBOOK_DB_PATH']) as db:
 assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='daily_readiness'").fetchone()
'''
            result=subprocess.run([sys.executable,'-c',script],env=env,capture_output=True,text=True,timeout=30)
            self.assertEqual(result.returncode,0,result.stderr)
            env['RACKBOOK_DB_PATH']=env['DB_PATH']
            result=subprocess.run([sys.executable,'-c','import main; main.startup()'],env=env,capture_output=True,text=True,timeout=30)
            self.assertNotEqual(result.returncode,0)
            self.assertIn('must identify different SQLite files',result.stderr)
