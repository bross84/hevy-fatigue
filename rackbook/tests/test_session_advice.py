"""Provisional rules, read-only host bridge and decision provenance; disposable data only."""
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from rackbook import main, session_advice as advice
from rackbook.database import get_db

NOW=datetime(2026,11,5,15,tzinfo=timezone.utc)


class FakeProvider:
    """A #339 volume-status provider standing in for recoverable_volume.py: records every
    call and returns a given result, or raises."""
    def __init__(self,result=None,*,raises=False):
        self.result=result;self.raises=raises;self.calls=[]

    def main_muscle_status(self,title,cutoff):
        self.calls.append((title,cutoff))
        if self.raises:
            raise RuntimeError('boom')
        return self.result


def fake_volume(muscle_status,muscle='Lats'):
    return dict(status='available',model_version='recoverable-volume-status-v1',cutoff='2026-01-01T00:00:00+00:00',
        main_muscles=[muscle],muscle=muscle,muscle_status=muscle_status,statuses={muscle:muscle_status},evidence={muscle:[]})


class AdviceCase(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.host=Path(self.tmp.name)/'host.db'
        env=patch.dict(os.environ,RACKBOOK_DB_PATH=str(Path(self.tmp.name)/'logging.db'),HEVY_FATIGUE_DB_PATH=str(self.host))
        env.start();self.addCleanup(env.stop);main.initialize()
        advice.register_volume_provider(None);self.addCleanup(advice.register_volume_provider,None)
        with closing(sqlite3.connect(self.host)) as db, db:
            db.executescript('''CREATE TABLE daily_readiness(date TEXT PRIMARY KEY,tiredness INTEGER,perceived_recovery INTEGER,
                sore_quad_dom INTEGER,sore_posterior INTEGER,sore_upper_push INTEGER,sore_upper_pull INTEGER,joint_upper INTEGER,joint_lower INTEGER);
                CREATE TABLE workout_sessions(hevy_workout_id TEXT,start_time TEXT,workout_date TEXT);
                CREATE TABLE workout_logs(id INTEGER PRIMARY KEY,workout_id TEXT,set_number INTEGER,weight_lbs REAL,reps INTEGER,rpe REAL,exercise_id TEXT);''')
        self.data=advice.AdviceRequest(session_id=uuid4(),exercise_id='movement',exercise_template_id='sq',title='Squat',
            workout_start=NOW-timedelta(minutes=10),local_date=NOW.date(),sets=[dict(reps=5,rpe=6) for _ in range(3)])

    def checkin(self,tiredness,recovery,offset=0,joint=None):
        with closing(sqlite3.connect(self.host)) as db, db:
            db.execute('INSERT OR REPLACE INTO daily_readiness(date,tiredness,perceived_recovery,joint_upper) VALUES (?,?,?,?)',
                ((NOW.date()+timedelta(days=offset)).isoformat(),tiredness,recovery,joint))

    def seed_history(self,count=3,*,rpe=6,target=6,confirmed=False,future=False,end_offset=1):
        for i in range(count):
            at=NOW+timedelta(days=1) if future else NOW-timedelta(days=end_offset+count-1-i)
            workout_id=f'workout-{i}'
            with closing(get_db()) as db, db:
                for n in range(3):
                    db.execute('''INSERT INTO logged_sets(hevy_workout_id,workout_start,exercise_template_id,
                        exercise_title,set_number,set_type,weight_kg,reps,rpe,target_rpe) VALUES (?,?,?,?,?,?,?,?,?,?)''',
                        (workout_id,at.isoformat(),'sq','Squat',n+1,'normal',100,5,rpe,target))
                if confirmed:
                    actual=[dict(exercise_template_id='sq',sets=[dict(review=dict(rpe_source='entered')) for _ in range(3)])]
                    db.execute('INSERT INTO session_reviews VALUES (?,?,?,?,?)',(workout_id,at.isoformat(),'{}',json.dumps(actual),'{}'))

    def test_sparse_history_can_offer_a_tentative_checkin_based_reduction(self):
        self.checkin(3,2)
        row=advice.create(self.data,now=NOW)
        self.assertEqual((row['action'],row['proposed']['working_sets'],row['confidence']),('reduce_set',2,'tentative'))
        self.assertEqual(row['evidence']['history_workouts'],0)
        self.assertEqual(row['evidence']['checkins'][0]['tiredness'],3)

    def test_missing_stale_and_future_checkins_are_not_zero_or_today(self):
        self.checkin(0,0,offset=-1);self.checkin(4,4,offset=1)
        row=advice.create(self.data,now=NOW)
        self.assertEqual(row['action'],'hold')
        self.assertEqual(len(row['evidence']['checkins']),1)
        self.assertTrue(any('missing or incomplete' in r for r in row['reasons']))

    def test_history_beyond_seven_is_available_and_future_training_excluded(self):
        self.seed_history(9)
        self.seed_history(1,future=True)
        row=advice.create(self.data,now=NOW)
        self.assertEqual(row['evidence']['history_workouts'],9)
        self.assertEqual(row['evidence']['comparable_exposures'],9)

    def test_host_history_pages_are_not_restricted_to_recent_dashboard_cards(self):
        with closing(sqlite3.connect(self.host)) as db, db:
            for i in range(10):
                at=NOW-timedelta(days=i+1)
                db.execute('INSERT INTO workout_sessions VALUES (?,?,?)',(str(i),at.isoformat(),at.date().isoformat()))
                db.execute('INSERT INTO workout_logs(workout_id,set_number,weight_lbs,reps,rpe,exercise_id) VALUES (?,1,200,5,6,?)',(str(i),'sq'))
        before=self.host.read_bytes()
        row=advice.create(self.data,now=NOW)
        self.assertEqual(row['evidence']['history_workouts'],10)
        self.assertEqual(self.host.read_bytes(),before,'Host bridge must never change monitoring storage')

    def test_optional_increase_requires_confirmed_effort_and_good_checkin(self):
        self.checkin(0,1);self.seed_history(3)
        self.assertEqual(advice.create(self.data,now=NOW)['action'],'hold')
        self.data.session_id=uuid4();self.data.exercise_id='another'
        with closing(get_db()) as db, db:
            for i in range(3):
                actual=[dict(exercise_template_id='sq',sets=[dict(review=dict(rpe_source='entered')) for _ in range(3)])]
                db.execute('INSERT INTO session_reviews VALUES (?,?,?,?,?)',(f'workout-{i}',NOW.isoformat(),'{}',json.dumps(actual),'{}'))
        self.assertEqual(advice.create(self.data,now=NOW)['action'],'optional_set')

    def test_overshoot_alone_holds_with_the_lighter_weight_note(self):
        self.seed_history(2,rpe=7)
        row=advice.create(self.data,now=NOW)
        self.assertEqual(row['action'],'hold')
        self.assertEqual(row['proposed']['working_sets'],3)
        self.assertIn('start lighter',row['message'])

    def test_overshoot_with_high_tiredness_still_reduces_a_set(self):
        self.checkin(3,0)
        self.seed_history(2,rpe=7)
        row=advice.create(self.data,now=NOW)
        self.assertEqual(row['action'],'reduce_set')
        self.assertEqual(row['proposed']['working_sets'],2)
        self.assertTrue(any('high-fatigue threshold' in r for r in row['reasons']))
        self.assertTrue(any('RPE above their saved targets' in r for r in row['reasons']))

    def test_break_of_four_days_drops_pre_break_overshoot_evidence(self):
        self.seed_history(2,rpe=7,end_offset=5)
        row=advice.create(self.data,now=NOW)
        self.assertEqual(row['action'],'hold')
        self.assertTrue(row['evidence']['break']['found'])
        self.assertEqual(row['evidence']['break']['rest_days'],4)
        self.assertTrue(any('without training before today' in r for r in row['reasons']))

    def test_break_of_three_days_does_not_clear_overshoot_evidence(self):
        self.seed_history(2,rpe=7,end_offset=4)
        row=advice.create(self.data,now=NOW)
        self.assertFalse(row['evidence']['break']['found'])
        self.assertEqual(row['action'],'hold')
        self.assertEqual(row['proposed']['working_sets'],3)
        self.assertIn('start lighter',row['message'])

    def test_break_does_not_prevent_a_reduce_from_todays_checkin(self):
        self.checkin(3,0)
        self.seed_history(2,rpe=7,end_offset=5)
        row=advice.create(self.data,now=NOW)
        self.assertEqual(row['action'],'reduce_set')
        self.assertEqual(row['proposed']['working_sets'],2)
        self.assertTrue(row['evidence']['break']['found'])

    def test_host_only_workout_prevents_a_break(self):
        self.seed_history(2,rpe=7,end_offset=5)
        at=NOW-timedelta(days=2)
        with closing(sqlite3.connect(self.host)) as db, db:
            db.execute('INSERT INTO workout_sessions VALUES (?,?,?)',('other',at.isoformat(),at.date().isoformat()))
        row=advice.create(self.data,now=NOW)
        self.assertFalse(row['evidence']['break']['found'])

    def test_non_ts_decline_under_five_percent_does_not_reduce(self):
        self.seed_history(3)
        with closing(get_db()) as db, db:
            for i,weight in enumerate((100,98,96)):
                db.execute('UPDATE logged_sets SET weight_kg=? WHERE hevy_workout_id=?',(weight,f'workout-{i}'))
        self.assertEqual(advice.create(self.data,now=NOW)['action'],'hold')

    def test_non_ts_decline_of_six_percent_reduces_a_set(self):
        self.seed_history(3)
        with closing(get_db()) as db, db:
            for i,weight in enumerate((100,97,94)):
                db.execute('UPDATE logged_sets SET weight_kg=? WHERE hevy_workout_id=?',(weight,f'workout-{i}'))
        self.assertEqual(advice.create(self.data,now=NOW)['action'],'reduce_set')

    def test_ts_decline_of_three_percent_reduces_a_set(self):
        self.data.sets[0].ts=True
        for i,e1rm in enumerate((300,295,290)):
            at=NOW-timedelta(days=3-i)
            workout_id=f'ts-{i}'
            with closing(get_db()) as db, db:
                for n in range(3):
                    db.execute('''INSERT INTO logged_sets(hevy_workout_id,workout_start,exercise_template_id,
                        exercise_title,set_number,set_type,weight_kg,reps,rpe,target_rpe,is_ts) VALUES (?,?,?,?,?,?,?,?,?,?,?)''',
                        (workout_id,at.isoformat(),'sq','Squat',n+1,'normal',100,5,6,6,1 if n==0 else 0))
                db.execute('''INSERT INTO training_max_history(exercise_template_id,e1rm_lb,weight_lb,reps,rpe,set_at)
                    VALUES (?,?,?,?,?,?)''',('sq',e1rm,220,5,6,at.isoformat()))
        self.assertEqual(advice.create(self.data,now=NOW)['action'],'reduce_set')

    def test_snapshot_model_version_is_v3(self):
        row=advice.create(self.data,now=NOW)
        self.assertEqual(row['model_version'],'provisional-session-v3')

    def test_near_limit_blocks_an_optional_set(self):
        advice.register_volume_provider(FakeProvider(fake_volume('near_limit')))
        self.checkin(0,1);self.seed_history(3);self.data.exercise_id='another'
        with closing(get_db()) as db, db:
            for i in range(3):
                actual=[dict(exercise_template_id='sq',sets=[dict(review=dict(rpe_source='entered')) for _ in range(3)])]
                db.execute('INSERT INTO session_reviews VALUES (?,?,?,?,?)',(f'workout-{i}',NOW.isoformat(),'{}',json.dumps(actual),'{}'))
        row=advice.create(self.data,now=NOW)
        self.assertEqual((row['action'],row['proposed']['working_sets'],row['cause']),('hold',3,'recoverable_volume'))
        self.assertTrue(any('Lats: Near your limit' in r for r in row['reasons']))

    def test_near_limit_with_an_unaffected_hold_keeps_session_rules_cause(self):
        advice.register_volume_provider(FakeProvider(fake_volume('near_limit')))
        row=advice.create(self.data,now=NOW)
        self.assertEqual(row['action'],'hold')
        self.assertEqual(row['cause'],'session_rules')

    def test_past_limit_reduces_a_set(self):
        advice.register_volume_provider(FakeProvider(fake_volume('past_limit')))
        row=advice.create(self.data,now=NOW)
        self.assertEqual((row['action'],row['proposed']['working_sets'],row['cause']),('reduce_set',2,'recoverable_volume'))
        self.assertTrue(row['message'].endswith('Lats: Past your limit.'))

    def test_past_limit_with_a_single_working_set_reviews_instead(self):
        advice.register_volume_provider(FakeProvider(fake_volume('past_limit')))
        self.data.sets=[advice.PlannedSet(reps=5,rpe=6)]
        row=advice.create(self.data,now=NOW)
        self.assertEqual(row['action'],'review')
        self.assertEqual(row['cause'],'recoverable_volume')

    def test_past_limit_already_reduced_by_tiredness_keeps_session_rules_cause(self):
        advice.register_volume_provider(FakeProvider(fake_volume('past_limit')))
        self.checkin(3,0)
        row=advice.create(self.data,now=NOW)
        self.assertEqual(row['action'],'reduce_set')
        self.assertEqual(row['cause'],'session_rules')

    def test_pain_overrides_past_limit_and_keeps_session_rules_cause(self):
        advice.register_volume_provider(FakeProvider(fake_volume('past_limit')))
        self.data.pain=True
        row=advice.create(self.data,now=NOW)
        self.assertEqual((row['action'],row['cause'],row['proposed']['working_sets']),('review','session_rules',3))

    def test_no_provider_provider_error_and_bad_shapes_behave_like_before_339(self):
        baseline=advice.create(self.data,now=NOW)
        for provider,expected_reason in (
            (None,'no_provider'),
            (FakeProvider(raises=True),'provider_error'),
            (FakeProvider('not a dict'),'invalid_result'),
        ):
            advice.register_volume_provider(provider)
            self.data.session_id=uuid4()
            row=advice.create(self.data,now=NOW)
            self.assertEqual(row['action'],baseline['action'])
            self.assertEqual(row['proposed'],baseline['proposed'])
            self.assertEqual(row['cause'],'session_rules')
            self.assertEqual(row['evidence']['recoverable_volume'],dict(status='unavailable',reason=expected_reason))
        advice.register_volume_provider(FakeProvider(fake_volume('not_enough_data')))
        self.data.session_id=uuid4()
        row=advice.create(self.data,now=NOW)
        self.assertEqual(row['action'],baseline['action'])
        self.assertEqual(row['proposed'],baseline['proposed'])
        self.assertEqual(row['cause'],'session_rules')
        self.assertEqual(row['evidence']['recoverable_volume']['status'],'available')

    def test_volume_status_is_read_as_of_the_advice_cutoff(self):
        fake=FakeProvider(dict(status='no_main_muscle'))
        advice.register_volume_provider(fake)
        advice.create(self.data,now=NOW)
        self.assertEqual(fake.calls,[('Squat',advice.stamp(self.data.workout_start))])

    def test_snapshot_holds_the_volume_evidence_and_normalises_dates(self):
        fake=FakeProvider(dict(status='available',muscle='Lats',muscle_status='recovering_fine',
            main_muscles=['Lats'],statuses={'Lats':'recovering_fine'},cutoff='2026-01-01T00:00:00+00:00',
            evidence={'Lats':[dict(id='s1',date=date(2026,1,1),signs=[])]}))
        advice.register_volume_provider(fake)
        row=advice.create(self.data,now=NOW)
        self.assertEqual(row['model_version'],'provisional-session-v3')
        self.assertEqual(row['evidence']['recoverable_volume']['status'],'available')
        self.assertEqual(row['evidence']['recoverable_volume']['evidence']['Lats'][0]['date'],'2026-01-01')

    def test_old_frozen_snapshot_without_cause_loads_as_none(self):
        old=dict(id='x',model_version='provisional-session-v2',title='Squat',action='hold',
            message='Keep the written session as the starting point; adjust by your usual judgement.',
            proposed=dict(working_sets=3,reps=None,target_rpe=None),confidence='tentative',
            reasons=[],limitations=[],evidence={},suppressed=False,decision=None)
        self.assertIsNone(advice.AdviceView(**old).cause)

    def test_evening_workout_counts_on_its_own_local_day_across_utc_midnight(self):
        with patch.dict(os.environ,TZ='America/New_York'):
            cutoff=datetime(2026,6,10,14,0,tzinfo=timezone.utc)
            evening=datetime(2026,6,5,3,35,tzinfo=timezone.utc)  # 11:35pm Eastern on June 4
            result=advice.break_before(cutoff,[evening])
            self.assertEqual(result['last_workout_local_date'],'2026-06-04')
            self.assertEqual(result['rest_days'],5)
            self.assertTrue(result['found'])

    def test_pain_and_joint_flags_do_not_generate_increases(self):
        self.checkin(0,0,joint=3);self.seed_history(3,confirmed=True)
        self.assertEqual(advice.create(self.data,now=NOW)['action'],'review')

    def test_snapshot_is_immutable_and_no_new_record_after_started(self):
        self.checkin(3,3)
        first=advice.create(self.data,now=NOW)
        self.checkin(0,0);self.data.started=True
        self.assertEqual(first,advice.create(self.data,now=NOW))
        self.data.session_id=uuid4()
        with self.assertRaises(advice.AdviceError):advice.create(self.data,now=NOW)

    def test_decisions_are_append_only_idempotent_and_concurrency_checked(self):
        row=advice.create(self.data,now=NOW)
        decision=advice.DecisionRequest(id=uuid4(),action='accept')
        first=advice.decide(row['id'],decision,now=NOW)
        self.assertEqual(first,advice.decide(row['id'],decision,now=NOW))
        with self.assertRaises(advice.AdviceError):
            advice.decide(row['id'],advice.DecisionRequest(id=uuid4(),action='dismiss'),now=NOW)
        modified=advice.DecisionRequest(id=uuid4(),action='modify',expected_decision_id=decision.id,
                                       modification=dict(working_sets=2,reps=4),reason='Time available')
        result=advice.decide(row['id'],modified,now=NOW)
        self.assertEqual(result['decision']['dose']['reps'],4)
        with closing(get_db()) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM advisory_decisions').fetchone()[0],2)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM advisory_outcomes').fetchone()[0],0)
        self.assertEqual(first['message'],result['message'])
        self.data.session_id=uuid4()
        other=advice.create(self.data,now=NOW)
        with self.assertRaises(advice.AdviceError):advice.decide(other['id'],decision,now=NOW)

    def test_dismissal_suppresses_repetition_but_not_now_is_only_this_session(self):
        self.checkin(3,3)
        row=advice.create(self.data,now=NOW)
        advice.decide(row['id'],advice.DecisionRequest(id=uuid4(),action='dismiss',reason='Not useful'),now=NOW)
        self.data.session_id=uuid4()
        later=advice.create(self.data,now=NOW+timedelta(minutes=1))
        self.assertTrue(later['suppressed'])
        self.assertEqual(later['evidence']['feedback'][0]['reason'],'Not useful')
        self.data.exercise_template_id='pullup';self.data.session_id=uuid4()
        other=advice.create(self.data,now=NOW)
        self.assertFalse(other['suppressed'])
        advice.decide(other['id'],advice.DecisionRequest(id=uuid4(),action='not_now'),now=NOW)
        self.data.session_id=uuid4()
        self.assertFalse(advice.create(self.data,now=NOW)['suppressed'])

    def test_manual_sources_do_not_use_added_weight_as_capacity_trends(self):
        self.data.automatic_weights=False
        self.seed_history(3)
        row=advice.create(self.data,now=NOW)
        self.assertTrue(all(s['capacity'] is None for s in row['evidence']['recent_exposures']))

    def test_three_declining_matched_exposures_can_support_early_advice(self):
        self.seed_history(3)
        with closing(get_db()) as db, db:
            for i in range(3):
                db.execute('UPDATE logged_sets SET weight_kg=? WHERE hevy_workout_id=?',(100-5*i,f'workout-{i}'))
        self.assertEqual(advice.create(self.data,now=NOW)['action'],'reduce_set')
        self.data.session_id=uuid4();self.data.automatic_weights=False
        self.assertEqual(advice.create(self.data,now=NOW)['action'],'hold')

    def test_later_daily_checkins_are_separate_from_the_frozen_snapshot(self):
        self.checkin(3,3);row=advice.create(self.data,now=NOW)
        with closing(get_db()) as db, db:
            db.execute('INSERT INTO advisory_outcomes VALUES (?,?,?,?)',(row['id'],'saved',NOW.date().isoformat(),
                json.dumps(dict(recommendation_id=row['id'],title='Squat',decision=None,intended=None,
                    actual=dict(working_sets=2),matched_intended_sets=None))))
        self.checkin(None,2,offset=1);self.checkin(0,0,offset=3)
        with patch.object(advice,'local_today',return_value=NOW.date()+timedelta(days=2)):
            observed=advice.outcomes('saved')[0]
        self.assertEqual(observed['next_checkin']['date'],(NOW.date()+timedelta(days=1)).isoformat())
        self.assertIsNone(observed['next_checkin']['tiredness'])
        self.assertEqual(row,advice.create(self.data,now=NOW))

    def test_local_exact_history_takes_precedence_over_imported_duplicates(self):
        self.seed_history(3)
        at=NOW-timedelta(days=3)
        with closing(sqlite3.connect(self.host)) as db, db:
            db.execute('INSERT INTO workout_sessions VALUES (?,?,?)',('workout-0',at.isoformat(),at.date().isoformat()))
            db.execute('INSERT INTO workout_logs(workout_id,set_number,weight_lbs,reps,rpe,exercise_id) VALUES (?,1,999,5,6,?)',('workout-0','sq'))
        row=advice.create(self.data,now=NOW)
        self.assertEqual(row['evidence']['history_workouts'],3)
        self.assertEqual(row['evidence']['recent_exposures'][0]['source'],'local_exact')
        self.assertEqual(row['evidence']['recent_exposures'][0]['capacity'],100)

    def test_modify_requires_a_dose_and_other_decisions_reject_it(self):
        from pydantic import ValidationError
        with self.assertRaises(ValidationError):advice.DecisionRequest(id=uuid4(),action='modify')
        with self.assertRaises(ValidationError):advice.DecisionRequest(id=uuid4(),action='dismiss',modification=dict(working_sets=2))
        self.assertEqual(advice.Dose(working_sets=0).working_sets,0,'A deliberate skipped movement can be recorded as modified intent')
