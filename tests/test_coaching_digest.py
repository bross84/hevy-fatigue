"""The short digest the lookup-capable coach starts from (coach tools step 4); mocked providers, temporary SQLite."""
from copy import deepcopy
from datetime import timedelta
import json
import os
from unittest import TestCase
from unittest.mock import MagicMock, patch
from uuid import uuid4

import coaching
import coaching_digest as digest
import main
import test_coaching as base
from database import DailyReadiness
from training import mesocycles, storage as logger


class SetTextTests(TestCase):
    def test_sets_read_the_way_the_athlete_writes_them(self):
        self.assertEqual('120x3@8', digest.set_text(120.0, 3, 8.0))
        self.assertEqual('52.5x12@8.5', digest.set_text(52.5, 12, 8.5))
        self.assertEqual('11.3x12@8', digest.set_text(11.339809249993703, 12, 8))
        self.assertEqual('100x5', digest.set_text(100, 5, None))
        self.assertEqual('?x5@7 TS', digest.set_text(None, 5, 7, ' TS'))
        self.assertEqual('100x?', digest.set_text(100, None, None))

    def test_planned_sets_are_grouped_like_the_app_shows_them(self):
        sets = [dict(reps=4, rpe=8)] * 5
        self.assertEqual('5x4 @8', digest._planned_text(sets))
        ramp = [dict(reps=3, rpe=7), dict(reps=3, rpe=8), dict(reps=3, rpe=9, ts=True)]
        self.assertEqual('1x3 @7, 1x3 @8, 1x3 @9 TS', digest._planned_text(ramp))
        self.assertEqual('2x10-12 @8, 1x10-12 @8.5', digest._planned_text(
            [dict(reps=10, reps_max=12, rpe=8)] * 2 + [dict(reps=10, reps_max=12, rpe=8.5)]))
        self.assertEqual('', digest._planned_text(None))


def plan(plan_id, name, days, *, active=False, archived=False):
    sessions = [dict(id=f'{plan_id}-d{i}', name=f'Day {i}', exercises=[
        dict(exercise_template_id=f'ex{i}', title=f'Lift {i}', sets=[dict(reps=5, rpe=8)] * 3)]) for i in range(1, days + 1)]
    return dict(id=plan_id, active=active, archived=archived, revision=2,
                document=dict(name=name, cycle=1, week=5, weeks=[dict(name='Week', sessions=sessions)]))


class OutlineTests(TestCase):
    def test_plans_are_outlined_with_day_states_and_the_athletes_skip_note(self):
        plans = [plan('p5', 'KBR1.5', 3, active=True), plan('old', 'Old', 1, archived=True), plan('p6', 'KBR1.6', 2)]
        completions = [
            dict(mesocycle_id='p5', session_id='p5-d1', hevy_workout_id='w1', workout_start='2026-12-08T20:00:00Z', outcome='completed', note=None),
            dict(mesocycle_id='p5', session_id='p5-d2', hevy_workout_id=None, workout_start='2026-12-09T20:00:00Z', outcome='skipped', note='Gym  closed\nso I did arms'),
            dict(mesocycle_id='p5', session_id='p5-d3', hevy_workout_id=None, workout_start='2026-12-10T20:00:00Z', outcome='completed', note=None)]
        outline = digest.plan_outline(plans, completions)
        self.assertEqual(['KBR1.5', 'KBR1.6'], [p['name'] for p in outline], 'archived plans are left out, order kept')
        first = outline[0]
        self.assertEqual((True, 'p5'), (first['active'], first['plan_id']))
        self.assertEqual(['trained', 'skipped', 'marked'], [d['state'] for d in first['days']])
        self.assertEqual('Gym closed so I did arms', first['days'][1]['athlete_note'])
        self.assertNotIn('athlete_note', first['days'][0])
        self.assertEqual([dict(exercise_template_id='ex1', title='Lift 1', sets='3x5 @8')], first['days'][0]['planned'])
        self.assertEqual(['pending', 'pending'], [d['state'] for d in outline[1]['days']])

    def test_the_athletes_movement_and_microcycle_notes_reach_the_outline_cut_at_their_caps(self):
        noted = plan('p5', 'KBR1.5', 2, active=True)
        noted['document']['notes'] = 'Cycle 1 micro 5:  squat RE. ' + 'z' * 2000
        noted['document']['weeks'][0]['sessions'][0]['exercises'][0]['notes'] = 'Squat  DE\n8x2'
        noted['document']['weeks'][0]['sessions'][1]['exercises'][0]['notes'] = 'w' * 900
        outline = digest.plan_outline([noted], [])[0]
        self.assertTrue(outline['athlete_note'].startswith('Cycle 1 micro 5: squat RE. z'))
        self.assertEqual(digest.PLAN_NOTE_CHARS, len(outline['athlete_note']))
        self.assertEqual('Squat DE 8x2', outline['days'][0]['planned'][0]['athlete_note'])
        self.assertEqual(digest.NOTE_CHARS, len(outline['days'][1]['planned'][0]['athlete_note']))
        self.assertNotIn('athlete_note', digest.plan_outline([plan('p6', 'KBR1.6', 1)], [])[0])

    def test_a_note_typed_while_logging_reaches_the_session_lines(self):
        session = dict(id='s1', date='2026-12-13', title='KBR1.5.3', source='local_exact',
                       athlete_notes={'sq': 'ME single'}, sets=[
            dict(exercise_id='sq', title='Squat', weight_kg=150.0, reps=1, actual_rpe=9, role='top_set', conditioning=False),
            dict(exercise_id='row', title='Row', weight_kg=60.0, reps=8, actual_rpe=8, role='working', conditioning=False)])
        squat, row = digest.session_lines(session)['movements']
        self.assertEqual('ME single', squat['athlete_note'])
        self.assertNotIn('athlete_note', row)

    def test_the_outline_is_limited(self):
        plans = [plan(f'p{i}', f'Plan {i}', 1) for i in range(10)]
        self.assertEqual(digest.PLANS, len(digest.plan_outline(plans, [])))
        self.assertEqual(2, len(digest.plan_outline(plans, [], limit=2)))

    def test_sessions_list_working_sets_and_count_the_rest(self):
        session = dict(id='s1', date='2026-12-13', title='KBR1.5.3', source='local_exact', sets=[
            dict(exercise_id='sq', title='Squat', weight_kg=60, reps=5, actual_rpe=3, role='warmup', conditioning=False),
            dict(exercise_id='sq', title='Squat', weight_kg=115.0, reps=3, actual_rpe=6, role='working', conditioning=False),
            dict(exercise_id='sq', title='Squat', weight_kg=120.0, reps=3, actual_rpe=8, role='top_set', conditioning=False),
            dict(exercise_id='bike', title='Bike', weight_kg=None, reps=None, actual_rpe=None, role='working', conditioning=True)])
        out = digest.session_lines(session)
        self.assertEqual([dict(exercise_id='sq', title='Squat', sets=['115x3@6', '120x3@8 TS'])], out['movements'])
        self.assertEqual(2, out['warmup_or_conditioning_sets_not_listed'])

    def test_only_recently_trained_movements_get_a_trend_line(self):
        def exercise(key, days):
            return dict(exercise_id=key, title=key.title(), exposure_count=4, last_date='2026-12-01', days_since_last=days,
                        progress=dict(status='flat'), microcycles=dict(same_load_streak=2, load_trend=dict(status='rising', change_pct=2.5)),
                        stress=dict(status='scored', latest_session=dict(status='usual', total=10), typical_session=dict(usual_low=5, usual_high=15),
                                    rolling_7_day=dict(total=22.0)))
        lines = digest.movement_trends([exercise('old', 90), exercise('later', 20), exercise('soon', 3)])
        self.assertEqual(['soon', 'later'], [t['exercise_id'] for t in lines])
        self.assertEqual(dict(status='scored', latest_session='usual', latest_total=10, usual_low=5, usual_high=15, rolling_7_day_total=22.0),
                         lines[0]['stress'])
        self.assertEqual(('flat', 'rising'), (lines[0]['progress'], lines[0]['load_trend']))
        self.assertNotIn('mean_rpe_error', lines[0], 'unknown values are left off, not shown as null')


def full_report():
    return dict(
        version=coaching.VERSION, captured_at='2026-12-14T12:00:00+00:00', window=dict(start='2026-06-14', end='2026-12-14'),
        monitoring_context=dict(score=3), stress_model='model', coverage=dict(sessions=40), available_equipment=dict(status='not_set'),
        saved_plans=[plan('p5', 'KBR1.5', 2, active=True)], plan_completions=[],
        recent_sessions=[dict(id=f's{i}', date=f'2026-12-{i:02d}', title='S', source='local_exact', sets=[]) for i in range(1, 11)],
        exercises=[dict(exercise_id='sq', title='Squat', days_since_last=2, exposure_count=9, last_date='2026-12-12')],
        pattern_stress_index=dict(status='ok', windows=[dict(n=i) for i in range(10)]),
        progress_summary=dict(movements=dict(flat=1)), microcycle_summary=dict(microcycles=[dict(n=i) for i in range(20)]),
        workload_windows=[dict(n=i) for i in range(10)], daily_checkins=[dict(date=str(i)) for i in range(30)],
        pretraining_checkins=[dict(i=i) for i in range(10)], motivation_checkins=[dict(i=i) for i in range(10)],
        confirmed_session_checkins=[dict(i=i) for i in range(10)], proposal_outcomes=[],
        known_movements=[dict(exercise_template_id=f'm{i}') for i in range(80)],
        prior_review_excerpts=[dict(id=str(i), evidence_date='2026-12-0%d' % i, turns=[
            dict(message='m' * 5000, response='r' * 5000) for _ in range(4)]) for i in range(3)],
        references=[dict(id='ACSM2009', url='https://example.test')],
        limitations=['Keep this.', 'Detail caps: latest 12 sessions.', 'Prior review excerpts: latest three.',
                     'known_movements lists up to 80 movements.'],
        # Sections the digest must not carry.
        preserved_sessions=[dict(big='x' * 1000)], recommendation_feedback=[dict(big='x' * 1000)])


class CondenseTests(TestCase):
    def test_the_digest_keeps_what_the_screens_and_the_coach_need_and_drops_the_heavy_sections(self):
        report = full_report()
        before = deepcopy(report)
        out = digest.condense(report)
        self.assertEqual(before, report, 'the full report is not changed')
        self.assertEqual(('digest', coaching.VERSION), (out['mode'], out['version']))
        for key in ('captured_at', 'window', 'coverage', 'references', 'monitoring_context'):
            self.assertEqual(report[key], out[key], key)
        for gone in ('exercises', 'saved_plans', 'preserved_sessions', 'recommendation_feedback', 'plan_completions'):
            self.assertNotIn(gone, out)
        self.assertEqual(digest.RECENT_SESSIONS, len(out['recent_sessions']))
        self.assertEqual('s10', out['recent_sessions'][-1]['id'], 'the newest sessions are kept')
        self.assertEqual(digest.RECENT_WINDOWS, len(out['pattern_stress_index']['windows']))
        self.assertEqual(digest.RECENT_WINDOWS, len(out['workload_windows']))
        self.assertEqual(digest.RECENT_MICROCYCLES, len(out['microcycle_summary']['microcycles']))
        self.assertEqual(digest.RECENT_CHECKINS, len(out['daily_checkins']))
        self.assertEqual(digest.RECENT_RECORDS, len(out['motivation_checkins']))
        self.assertEqual(digest.KNOWN_MOVEMENTS, len(out['known_movements']))
        self.assertEqual(['KBR1.5'], [p['name'] for p in out['plans']])
        self.assertEqual(['sq'], [t['exercise_id'] for t in out['movement_trends']])

    def test_earlier_conversations_are_kept_short(self):
        out = digest.condense(full_report())
        self.assertEqual(digest.PRIOR_CONVERSATIONS, len(out['prior_review_excerpts']))
        turns = out['prior_review_excerpts'][0]['turns']
        self.assertEqual(digest.PRIOR_TURNS, len(turns))
        self.assertTrue(all(len(t['message']) <= digest.PRIOR_CHARS and len(t['response']) <= digest.PRIOR_CHARS for t in turns))

    def test_limitations_describe_the_digest_not_the_sections_it_dropped(self):
        notes = digest.condense(full_report())['limitations']
        self.assertIn('Keep this.', notes)
        self.assertFalse(any(n.startswith(('Detail caps:', 'Prior review excerpts:')) for n in notes))
        self.assertFalse(any('lists up to 80' in n for n in notes))
        self.assertTrue(any('lists up to 40' in n for n in notes))
        self.assertIn(digest.DIGEST_LIMITATION, notes)

    def test_is_digest_only_for_a_digest(self):
        self.assertTrue(digest.is_digest(digest.condense(full_report())))
        for other in (None, {}, 'x', dict(version=coaching.VERSION), dict(mode='full')):
            self.assertFalse(digest.is_digest(other))


def week_context():
    sessions = [dict(id='d1', name='Day 1', exercises=[
        dict(exercise_template_id='sq', title='Squat', sets=[dict(reps=4, rpe=8)] * 2),
        dict(exercise_template_id='curl', title='EZ Curl', sets=[dict(reps=12, rpe=8)] * 3)]),
        dict(id='d2', name='Day 2', exercises=[dict(exercise_template_id='dl', title='Deadlift', sets=[dict(reps=4, rpe=8)])]),
        dict(id='d3', name='Day 3', exercises=[dict(exercise_template_id='ohp', title='Press', sets=[dict(reps=4, rpe=8)])])]
    return dict(
        plan_id='p5', kind='call', label='KBR1.5 · Weekly coaching call', plan_revision=3, current_checkin=None,
        plan=dict(name='KBR1.5', weeks=[dict(name='Week', sessions=sessions)]),
        completions=[dict(session_id='d1', hevy_workout_id='w1', workout_start='2026-12-08T20:00:00Z', outcome='completed', note=None),
                     dict(session_id='d2', hevy_workout_id=None, workout_start='2026-12-09T20:00:00Z', outcome='skipped', note='Sick'),
                     dict(session_id='d3', hevy_workout_id=None, workout_start='2026-12-10T20:00:00Z', outcome='completed', note=None)],
        saved_workout_count=1, manually_marked_count=1, skipped_count=1,
        skipped_sessions=[dict(session_id='d2', name='Day 2', note='Sick', skipped_at='2026-12-09T20:00:00Z')],
        actual_workouts=[dict(workout_id='w1', session_id='d1', prescription=dict(big='x' * 5000), review=dict(big='y' * 5000), motivation=None, sets=[
            dict(exercise_template_id='sq', exercise_title='Squat', set_number=1, set_type='warmup', weight_kg=60, reps=5, rpe=None, target_rpe=None),
            dict(exercise_template_id='sq', exercise_title='Squat', set_number=2, set_type='normal', weight_kg=100, reps=4, rpe=7.5, target_rpe=8),
            dict(exercise_template_id='sq', exercise_title='Squat', set_number=3, set_type='normal', weight_kg=102.5, reps=4, rpe=8, target_rpe=8),
            dict(exercise_template_id='bayes', exercise_title='Bayesian Curl', set_number=1, set_type='failure', weight_kg=17.5, reps=15, rpe=10, target_rpe=None)])],
        opening_review_id='x', opening_discussion=[dict(sequence=i, message='m' * 4000, response='r' * 4000) for i in range(1, 7)],
        next_week=None, limitations=['One.'])


class WeekDigestTests(TestCase):
    def test_each_day_shows_the_plan_beside_what_was_logged(self):
        out = digest.week_digest(week_context())
        self.assertEqual(('p5', 'call', 3), (out['plan_id'], out['kind'], out['plan_revision']))
        first, second, third = out['days']
        self.assertEqual(('trained', 'skipped', 'marked'), (first['state'], second['state'], third['state']))
        self.assertEqual('Sick', second['athlete_note'])
        self.assertEqual(['2x4 @8', '3x12 @8'], [p['sets'] for p in first['planned']])
        squat, swapped = first['logged']
        self.assertEqual(['100x4@7.5', '102.5x4@8'], squat['sets'], 'warm-ups are left out')
        self.assertEqual(('Bayesian Curl', ['17.5x15@10 failure']), (swapped['title'], swapped['sets']),
                         'a movement swapped on the day shows up as logged with no planned twin')
        self.assertNotIn('logged', second)
        self.assertNotIn('logged', third, 'a day marked done with no sets has nothing to list')
        self.assertEqual('2026-12-08T20:00:00Z', first['started_at'])

    def test_the_big_documents_are_not_carried_and_the_opening_talk_is_short(self):
        text = json.dumps(digest.week_digest(week_context()))
        for gone in ('"plan"', 'actual_workouts', 'compact_details', 'x' * 100, 'y' * 100):
            self.assertNotIn(gone, text)
        out = digest.week_digest(week_context())
        self.assertEqual([5, 6], [t['sequence'] for t in out['opening_discussion']])
        self.assertTrue(all(len(t['message']) <= digest.OPENING_CHARS for t in out['opening_discussion']))
        self.assertEqual(1, out['saved_workout_count'])
        self.assertEqual(['One.'], out['limitations'][:1])
        self.assertEqual('d2', out['skipped_sessions'][0]['session_id'])


class DigestBuildTests(TestCase):
    """Through the real build paths, on temporary databases."""
    setUp = base.CoachingTests.setUp
    tearDown = base.CoachingTests.tearDown
    imported = base.CoachingTests.imported
    exact = base.CoachingTests.exact
    lifted = base.CoachingTests.lifted
    long_history = base.CoachingTests.long_history
    provider = base.CoachingTests.provider
    send = base.CoachingTests.send
    sent_system = base.CoachingTests.sent_system

    def snapshot(self, today):
        return dict(date=str(today), score_source=None, recommendation_v2=None, combined_score=None, training_load=None, joint_advisory=None)

    def test_the_digest_keeps_every_summary_the_full_report_has_and_is_far_smaller(self):
        today = coaching.local_day.local_today()
        self.long_history(today)
        full = coaching.build_report(self.db, today=today, context_limit=10 ** 8)
        short = coaching.build_report(self.db, today=today, digest=True)
        self.assertTrue(digest.is_digest(short))
        for key in ('progress_summary', 'coverage', 'window', 'stress_model', 'available_equipment', 'proposal_outcomes'):
            self.assertEqual(full[key], short[key], key)
        self.assertEqual(full['recent_sessions'][-1]['id'], short['recent_sessions'][-1]['id'])
        self.assertEqual(['p'], [p['plan_id'] for p in short['plans']])
        self.assertLess(len(coaching.encode(short)) * 3, len(coaching.encode(full)))

    def test_a_new_ai_coach_conversation_is_a_digest_only_when_lookups_are_switched_on(self):
        today = coaching.local_day.local_today()
        self.long_history(today)
        with patch.object(main, '_build_diagnostics_snapshot', return_value=self.snapshot(today)):
            with patch.dict(os.environ, COACH_TOOLS_ENABLED='0'):
                plain = self.client.post('/api/ai/conversations', json=dict(id=str(uuid4()))).json()
            with patch.dict(os.environ):
                os.environ.pop('COACH_TOOLS_ENABLED', None)
                short = self.client.post('/api/ai/conversations', json=dict(id=str(uuid4())))
        self.assertNotIn('mode', plain['evidence'])
        self.assertIn('exercises', plain['evidence'])
        self.assertEqual(200, short.status_code, short.text)
        self.assertEqual('digest', short.json()['evidence']['mode'])
        self.assertNotIn('exercises', short.json()['evidence'])
        self.assertLess(short.json()['context_usage']['used'], plain['context_usage']['used'])
        self.assertEqual('ok', short.json()['context_usage']['status'])

    def test_a_digest_conversation_is_told_what_it_holds_and_keeps_its_lookups_if_the_switch_goes_off(self):
        today = coaching.local_day.local_today()
        self.long_history(today)
        with patch.object(main, '_build_diagnostics_snapshot', return_value=self.snapshot(today)), \
                patch.dict(os.environ, COACH_TOOLS_ENABLED='1'):
            identity = self.client.post('/api/ai/conversations', json=dict(id=str(uuid4()))).json()['id']
        provider, remote = self.provider(['data: {"choices":[{"delta":{"content":"Keep."}}]}\n\ndata: [DONE]\n\n'])
        with patch.object(main, '_get_ai_api_key', return_value='mock-only'), provider:
            self.assertEqual(200, self.send(identity).status_code)
        body = remote.build_request.call_args.kwargs['json']
        self.assertEqual(5, len(body['tools']), 'a digest conversation has nothing else to go on')
        system = body['messages'][0]['content']
        self.assertIn('DIGEST:', system)
        self.assertIn('LOOKUPS:', system)

    def test_a_full_report_conversation_is_not_told_it_is_a_digest(self):
        view = dict(evidence=dict(captured_at='x'), turns=[])
        self.assertNotIn('DIGEST:', coaching.messages(view, 'hi', lookups=True)[0]['content'])
        view = dict(evidence=digest.condense(full_report()), turns=[])
        self.assertIn('DIGEST:', coaching.messages(view, 'hi', lookups=True)[0]['content'])

    def test_the_weekly_call_digest_lists_the_finished_week_and_leaves_the_documents_to_lookups(self):
        import weekly_coaching
        plan = base.CoachingTests.large_completed_week(self)
        data = weekly_coaching.WeekReviewInput(plan_id=plan['id'], kind='call')
        before = self.path.read_bytes()
        view = weekly_coaching.prepare(self.db, data, None, digest=True)
        evidence = view['evidence']
        self.assertEqual(before, self.path.read_bytes(), 'the logger is only read')
        self.assertEqual('digest', evidence['mode'])
        self.assertNotIn('compact_details', evidence)
        week = evidence['week_context']
        self.assertEqual(('call', plan['id']), (week['kind'], week['plan_id']))
        self.assertEqual(3, len(week['days']))
        day = week['days'][0]
        self.assertEqual('trained', day['state'])
        self.assertEqual(6, len(day['planned']))
        self.assertEqual(6, len(day['logged']))
        self.assertEqual(['102.5x5@7', '102.5x5@7', '102.5x5'], day['logged'][0]['sets'], 'warm-up left out, an unknown RPE left off')
        self.assertLess(len(coaching.encode(evidence)), 60_000)
        self.assertEqual(plan['name'], week['label'].split(' · ')[0])
        # The same week through the full path carries the documents and is far larger.
        again = coaching.conversation(self.db, view['id'])
        self.assertEqual(evidence, again['evidence'])
        self.assertEqual('digest', weekly_coaching.prepare(self.db, data, None, digest=False)['evidence']['mode'],
                         'an existing conversation is returned as it was frozen')

    def test_the_weekly_call_still_builds_the_full_report_when_lookups_are_off(self):
        import weekly_coaching
        plan = base.CoachingTests.large_completed_week(self)
        view = weekly_coaching.prepare(self.db, weekly_coaching.WeekReviewInput(plan_id=plan['id'], kind='call'), None)
        self.assertNotIn('mode', view['evidence'])
        self.assertIn('compact_details', view['evidence'])

    def test_the_weekly_route_follows_the_switch(self):
        plan = base.CoachingTests.large_completed_week(self)
        body = dict(plan_id=plan['id'], kind='call')
        with patch.object(main, '_build_diagnostics_snapshot', return_value=self.snapshot(coaching.local_day.local_today())), \
                patch.object(main.joint_baseline, 'call_context', return_value=None), \
                patch.object(main.srpe_modifier, 'recent_summary', return_value=None), \
                patch.dict(os.environ, COACH_TOOLS_ENABLED='1'):
            response = self.client.post('/api/ai/week-reviews', json=body)
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual('digest', response.json()['evidence']['mode'])

    def daily_check_in(self):
        today = coaching.local_day.local_today()
        self.long_history(today)
        self.db.add(DailyReadiness(date=today, **{k: 1 for k in coaching.RATINGS}))
        self.db.commit()
        history = [dict(date=str(today - timedelta(days=i)), smoothed_score=8.0, combined_score=8.0, data_sufficient=True,
                        workout_dates=40, insufficient_data_reasons=[], recommendation='hold') for i in range(20, -1, -1)]
        return today, history

    def test_the_daily_check_in_is_built_like_the_weekly_call_when_lookups_are_on(self):
        import daily_coaching
        today, history = self.daily_check_in()
        plain = daily_coaching.prepare(self.db, today, history)['evidence']
        self.assertNotIn('mode', plain)
        self.assertIn('exercises', plain)
        self.db.query(base.CoachingConversation).delete()
        self.db.commit()
        view = daily_coaching.prepare(self.db, today, history, digest=True)
        evidence = view['evidence']
        self.assertEqual('digest', evidence['mode'])
        self.assertEqual(coaching.DAILY_RECOMMENDATION_VERSION, evidence['version'])
        self.assertTrue(coaching.needs_daily_recommendation(view), 'the first answer is still the daily note')
        self.assertNotIn('exercises', evidence)
        self.assertTrue(evidence['movement_trends'], 'every recent movement has a line')
        self.assertEqual(['p'], [p['plan_id'] for p in evidence['plans']])
        self.assertEqual('pending', evidence['plans'][0]['days'][0]['state'])
        self.assertTrue(all(s['date'] < str(today) for s in evidence['recent_sessions']), 'training ends the day before')
        context = evidence['daily_context']
        self.assertEqual((str(today), True), (context['training_cutoff'], context['training_cutoff_exclusive']))
        self.assertEqual(1, context['observation']['tiredness'])
        self.assertEqual(str(today), context['scores']['date'])
        self.assertIn('workout_dates', context['scores'], 'the current day keeps its whole row')
        self.assertNotIn('recommendation', context['scores'])
        self.assertEqual(14, len(context['recent_daily_scores']))
        self.assertEqual(set(daily_coaching.SCORE_HISTORY_FIELDS), set(context['recent_daily_scores'][0]))
        self.assertIn('SAW2016', {r['id'] for r in evidence['references']})
        self.assertIn(daily_coaching.MISSING_LIMITATION, evidence['limitations'])
        self.assertIn(digest.DIGEST_LIMITATION, evidence['limitations'])
        self.assertLessEqual(len(coaching.encode(evidence)), daily_coaching.DAILY_DIGEST_CHARS)

    def test_the_daily_digest_cuts_older_history_before_it_gives_up(self):
        import daily_coaching
        today, history = self.daily_check_in()
        whole = daily_coaching.prepare(self.db, today, history, digest=True)['evidence']
        self.db.query(base.CoachingConversation).delete()
        self.db.commit()
        tight = len(coaching.encode(whole)) - 200
        with patch.object(daily_coaching, 'DAILY_DIGEST_CHARS', tight):
            cut = daily_coaching.prepare(self.db, today, history, digest=True)['evidence']
        self.assertLessEqual(len(coaching.encode(cut)), tight)
        self.assertTrue(any('omitted for daily context budget' in n for n in cut['limitations']))
        self.assertEqual(whole['plans'], cut['plans'])
        self.assertEqual(whole['movement_trends'], cut['movement_trends'])
        self.assertEqual(whole['daily_context']['observation'], cut['daily_context']['observation'])
        self.db.query(base.CoachingConversation).delete()
        self.db.commit()
        with patch.object(daily_coaching, 'DAILY_DIGEST_CHARS', 1000), self.assertRaisesRegex(ValueError, 'too large'):
            daily_coaching.prepare(self.db, today, history, digest=True)
        self.assertEqual(0, self.db.query(base.CoachingConversation).count(), 'nothing is saved when it cannot fit')

    def test_the_joint_call_digest_keeps_its_joint_context(self):
        import joint_baseline, joint_coaching
        today = coaching.local_day.local_today()
        self.long_history(today)
        with patch.object(joint_baseline, 'call_context', return_value=dict(call_id=str(uuid4()), regions=['upper'])):
            evidence = joint_coaching.prepare(self.db, {}, today, digest=True)['evidence']
        self.assertEqual('digest', evidence['mode'])
        self.assertEqual(['upper'], evidence['joint_context']['regions'])

    # A finished week of main lifts and accessories, and a next microcycle holding only the main lifts (#288).
    FINISHED = [('sq', 'Squat'), ('bench', 'Bench Press'), ('curl', 'EZ Curl'), ('row', 'Cable Row')]

    def check_in_after_a_finished_week(self):
        """Today's check-in chat with the switch left unset; returns (conversation id, its frozen evidence)."""
        today = coaching.local_day.local_today()

        def week(plan_id, name, movements, active):
            document = dict(name=name, weeks=[dict(name='Week', sessions=[dict(id=plan_id + '-d1', name='Day 1', exercises=[
                dict(exercise_template_id=key, title=title, sets=[dict(reps=5, rpe=8)] * 3) for key, title in movements])])])
            with logger.get_db() as conn:
                conn.execute('INSERT INTO mesocycles(id,document,active) VALUES (?,?,?)', (plan_id, json.dumps(document), active))

        week('p5', 'KBR1.5', self.FINISHED, 0)
        week('p6', 'KBR1.6', self.FINISHED[:2], 1)
        mesocycles.mark_completed('p5', 'p5-d1')
        self.db.add(DailyReadiness(date=today, **{k: 1 for k in coaching.RATINGS}))
        self.db.commit()
        os.environ.pop('COACH_TOOLS_ENABLED', None)  # setUp's patch.dict puts the environment back
        response = self.client.post('/api/ai/daily-reviews', json=dict(date=str(today)))
        self.assertEqual(200, response.status_code, response.text)
        return response.json()['id'], response.json()['evidence']

    def test_a_check_in_chat_holds_every_movement_of_the_finished_week(self):
        _, evidence = self.check_in_after_a_finished_week()
        finished = next(p for p in evidence['plans'] if p['plan_id'] == 'p5')
        self.assertEqual([title for _, title in self.FINISHED], [m['title'] for d in finished['days'] for m in d['planned']])

    def test_a_follow_up_in_a_check_in_chat_can_look_up_the_finished_week(self):
        identity, _ = self.check_in_after_a_finished_week()

        def streamed(**delta):
            response = MagicMock(status_code=200)
            response.iter_text.return_value = iter(['data: ' + json.dumps(dict(choices=[dict(delta=delta)])) + '\n\ndata: [DONE]\n\n'])
            return response

        client = MagicMock()
        client.send.side_effect = [
            streamed(content=json.dumps(dict(action='continue', reason='Steady.'))),
            streamed(tool_calls=[dict(index=0, id='c1', function=dict(name='plan_document', arguments=json.dumps(dict(plan_id='p5'))))]),
            streamed(content='Same week again.')]
        with patch.object(main, '_get_ai_api_key', return_value='mock-only'), patch.object(main.httpx, 'Client', return_value=client):
            self.assertEqual(200, self.send(identity).status_code)
            self.assertEqual(200, self.send(identity, 1, message='What should next week look like?').status_code)
        note, asked, answered = [call.kwargs['json'] for call in client.build_request.call_args_list]
        self.assertNotIn('PLANNING NEXT WEEK IN ANY CHAT', note['messages'][0]['content'], 'the daily note has its own format')
        self.assertIn('plan_document', [t['function']['name'] for t in asked['tools']])
        self.assertIn('PLANNING NEXT WEEK IN ANY CHAT', asked['messages'][0]['content'])
        found = json.loads(answered['messages'][-1]['content'])
        self.assertEqual([title for _, title in self.FINISHED], [e['title'] for d in found['sessions'] for e in d['exercises']])

    def test_every_normal_chat_is_told_to_carry_the_finished_week_forward(self):
        for switch in ('0', '1'):
            with self.subTest(switch=switch), patch.dict(os.environ, COACH_TOOLS_ENABLED=switch):
                view = dict(evidence=dict(captured_at='x'), turns=[])
                system = coaching.messages(view, 'next week?', lookups=main._coach_tools_enabled())[0]['content']
                self.assertIn(coaching.CARRY_FORWARD, system)
