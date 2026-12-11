"""Mandatory check-in and the weekly coaching call (ADR 0002), all providers mocked."""
from pathlib import Path
import json
import os
import subprocess
import sys
import time
import urllib.request
from playwright.sync_api import sync_playwright,expect

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/weekly-coaching';OUT.mkdir(parents=True,exist_ok=True)
URL='http://127.0.0.1:18239'

with (OUT/'preview.log').open('w',encoding='utf-8') as log:
    server=subprocess.Popen([sys.executable,'-X','utf8','-m','uvicorn','tools.coaching_preview:app','--host','127.0.0.1','--port','18239','--no-access-log'],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
    try:
        for _ in range(150):
            if server.poll() is not None:raise RuntimeError('Preview startup failed')
            try:urllib.request.urlopen(URL+'/api/sync/status',timeout=1).close();break
            except OSError:time.sleep(.1)
        else:raise RuntimeError('Preview did not start')
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='msedge',headless=True)
            context=browser.new_context(viewport=dict(width=390,height=844))
            context.route('https://**/*',lambda route:route.fulfill(content_type='text/javascript',body="window.marked={parse:s=>s};window.Chart=class {static register(){} constructor(){this.destroy=()=>{};}};"))
            page=context.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
            def calls():return page.request.get(URL+'/mock/ai-calls').json()['calls']
            def plans():return page.request.get(URL+'/training/api/mesocycles').json()
            def load():
                page.goto(URL+'/training/microcycles')
                page.get_by_role('link',name='Start next workout',exact=True).click()
            def checkin(level,note=''):
                page.locator('.mobile-set-gate button').first.click()
                page.locator('#motivation-level').select_option(str(level));page.locator('#motivation-note').fill(note)
                with page.expect_response(lambda r:r.url.endswith('/session-checkins') and r.request.method=='POST') as response:
                    page.locator('#confirmMotivation').click()
                assert response.value.ok,response.value.text()
            def save():
                # A TS set needs a performed RPE: a blank one saves as unrated and blocks the save (#127, #169).
                for row in page.locator('.set').filter(has=page.locator('.kind.ts')).all():
                    # At phone width the RPE part of the reps box opens the number pad and its RPE row (#258).
                    row.locator('.rpebtn').click();page.locator('#padRpe [data-rpe="8"]').click()
                    page.locator('[data-pad-key="done"]').click()
                for button in page.locator('.set .tick').all():button.click()
                page.locator('#finish').click()
                with page.expect_response(lambda r:r.url.endswith('/training/hevy/workouts') and r.request.method=='POST') as response:
                    page.locator('#confirmSave').click()
                result=response.value.json();assert result['state']=='complete',result
                expect(page.locator('#done')).to_be_visible()
                return result
            load()
            plan=plans()[0]
            initial_weeks=plan['weeks']
            before=page.request.get(URL+'/api/diagnostics/snapshot').json()
            expect(page.get_by_role('button',name='Mark set done',exact=True).first).to_be_disabled()
            expect(page.locator('.mobile-set-gate').first).to_contain_text("Do today's check-in at the top")
            # Day 1 of a microcycle no longer has its own opening review: one weekly call per week instead.
            checkin(0,'Tired but excited for pull-ups')
            page.wait_for_timeout(300)
            assert calls()==0
            assert page.locator('#weeklyOpeningReview').count()==0
            assert page.request.get(URL+'/api/diagnostics/snapshot').json()==before
            save()
            load();expect(page.locator('#title')).to_have_value('Next Workout')
            checkin(2)
            assert calls()==0
            save()
            # The week is finished: the Log page holds the weekly coaching call by itself, once.
            page.goto(URL+'/training/log')
            call=page.locator('#weeklyCall')
            expect(call).to_contain_text('Weekly coaching call')
            expect(call).to_contain_text('Mock preview plan · Weekly coaching call. Recorded sessions')
            expect(call.get_by_role('button',name='Run it back',exact=True)).to_have_count(0)
            expect(call.get_by_role('link',name='Plan next week in builder')).to_have_attribute('href','/training/microcycles')
            assert calls()==1
            due=page.request.get(URL+'/training/api/weekly-call').json()
            assert due['source']['id']==plan['id'] and due['next'] is None
            page.reload();expect(call).to_contain_text('Recorded sessions')
            assert calls()==1  # a reload never resends
            page.screenshot(path=str(OUT/'weekly-call-phone.png'),full_page=True)
            # Legacy repeat records retain Undo; the removed shortcut is exercised only through the compatibility API.
            assert page.request.post(URL+'/training/api/weekly-call/'+plan['id']+'/run-it-back').ok
            page.reload()
            active=[p for p in plans() if p['active']]
            assert len(active)==1 and active[0]['id']!=plan['id'] and active[0]['completed']==[]
            assert [s['exercises'] for s in active[0]['weeks'][0]['sessions']]==[s['exercises'] for s in initial_weeks[0]['sessions']]
            assert page.request.post(URL+'/training/api/weekly-call/'+plan['id']+'/undo').ok
            page.reload()
            expect(call).to_contain_text('Recorded sessions')
            expect(call.get_by_role('button',name='Run it back',exact=True)).to_have_count(0)
            assert not any(p['active'] for p in plans()) and calls()==1
            assert page.request.post(URL+'/training/api/weekly-call/'+plan['id']+'/run-it-back').ok
            repeat=next(p for p in plans() if p['active'])
            page.reload();expect(call).to_be_hidden()
            # Day 1 of the new week: the check-in shows the call already held, without asking the AI again.
            load();expect(page.locator('#title')).to_have_value('Mock Workout')
            checkin(1)
            expect(page.locator('#microcycleClosingReview')).to_contain_text('Weekly coaching call · complete')
            assert calls()==1
            draft=page.evaluate("JSON.parse(localStorage.getItem('training.logDraft'))")
            call_id=draft['closing_review_id'];assert call_id==due['call_id']
            page.screenshot(path=str(OUT/'checkin-call-phone.png'),full_page=True)
            save()
            page.goto(URL+'/training/microcycles');page.locator('#completedPlans').evaluate('(el)=>el.open=true')
            review=page.locator('a[href*="coaching_week='+plan['id']+'"]')
            expect(review).to_have_text('Weekly coaching call with AI Coach');assert calls()==1
            review.click()
            expect(page.locator('#ai-chat-messages')).to_contain_text('Weekly coaching call')
            expect(page.locator('#ai-chat-send')).to_be_enabled()
            assert calls()==1 and page.locator('#ai-conversation-select').input_value()==call_id
            week=page.request.get(URL+'/api/ai/conversations/'+call_id).json()['evidence']['week_context']
            assert week['kind']=='call' and week['saved_workout_count']==2 and week['manually_marked_count']==0
            assert len(week['actual_workouts'])==2
            page.locator('#ai-chat-input').fill('Can we discuss changing accessories for next week?')
            page.locator('#ai-chat-send').click();expect(page.locator('#ai-chat-send')).to_be_enabled()
            page.reload();expect(page.locator('#ai-chat-messages')).to_contain_text('Can we discuss changing accessories')
            assert calls()==2
            assert len(page.request.get(URL+'/api/ai/conversations/'+call_id).json()['turns'])==2
            final=next(p for p in plans() if p['id']==plan['id'])
            assert final['weeks']==initial_weeks and len(final['completed'])==2
            assert next(p for p in plans() if p['id']==repeat['id'])['weeks'][0]['sessions'][0]['exercises']==initial_weeks[0]['sessions'][0]['exercises']
            # Skipping a day finishes a microcycle without counting as trained, and the next check-in holds its call.
            def make_plan(name,days):
                made=page.request.post(URL+'/training/api/mesocycles',data=dict(name=name,weeks=[dict(name='Week',sessions=[
                    dict(id=d,name=d.replace('-',' ').title(),exercises=[dict(exercise_template_id='sq',title='Squat (Barbell)',sets=[dict(reps=5,rpe=7)])]) for d in days])]))
                assert made.ok,made.text();return made.json()
            skip_plan=make_plan('Skip microcycle',['skip-one','skip-two'])
            after_plan=make_plan('After skip microcycle',['after-one'])
            assert page.request.post(URL+'/training/api/mesocycles/'+skip_plan['id']+'/sessions/skip-one/complete').ok
            page.goto(URL+'/training/log')
            page.get_by_label('Select microcycle').select_option(skip_plan['id'])
            expect(page.get_by_label('Select workout day')).to_have_value('skip-two')
            page.once('dialog',lambda dialog:dialog.accept('Pull-ups after day 1 of the next microcycle'))
            page.get_by_role('button',name='Skip this day',exact=True).click()
            expect(page.locator('#plannedStart')).to_contain_text('Microcycle complete')
            skipped=next(p for p in plans() if p['id']==skip_plan['id'])
            outcomes={c['session_id']:(c['outcome'],c['note'],c['hevy_workout_id']) for c in skipped['completed']}
            assert outcomes['skip-two']==('skipped','Pull-ups after day 1 of the next microcycle',None),outcomes
            assert outcomes['skip-one'][0]=='completed' and not skipped['active']
            assert calls()==2  # skipping alone starts no AI call (the repeated week is still active with days left)
            page.get_by_label('Select microcycle').select_option(after_plan['id'])
            page.get_by_role('button',name='Load selected workout',exact=True).click()
            checkin(1)
            expect(page.locator('#microcycleClosingReview')).to_contain_text('Weekly coaching call · complete')
            assert calls()==3  # one call for the skipped microcycle, no separate opening review
            skip_call=page.evaluate("JSON.parse(localStorage.getItem('training.logDraft'))")['closing_review_id']
            context=page.request.get(URL+'/api/ai/conversations/'+skip_call).json()['evidence']['week_context']
            assert context['kind']=='call' and context['plan_id']==skip_plan['id'] and context['skipped_count']==1 and context['manually_marked_count']==1
            assert context['skipped_sessions'][0]['note']=='Pull-ups after day 1 of the next microcycle'
            page.screenshot(path=str(OUT/'skip-day-phone.png'),full_page=True)
            page.set_viewport_size(dict(width=1280,height=900))
            page.screenshot(path=str(OUT/'call-desktop.png'),full_page=True)
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            # A context-size failure offers a fresh discussion, not the missing conversation or repeat action.
            # Context routes also catch requests the training service worker makes; page routes do not.
            page.context.route('**/training/api/weekly-call',lambda route:route.fulfill(json=due))
            page.context.route('**/api/ai/week-reviews',lambda route:route.fulfill(status=400,json=dict(detail='The week is too large for automatic review; discuss it in AI Coach instead.')))
            # The call card shows on the Log start screen; drop the workout the previous step left open.
            page.evaluate("localStorage.removeItem('training.logDraft')")
            page.goto(URL+'/training/log')
            expect(call).to_contain_text('No next week was created.')
            expect(call.get_by_role('link',name='Start a discussion in AI Coach')).to_have_attribute('href','/#ai')
            expect(call.get_by_role('button',name='Run it back',exact=True)).to_have_count(0)
            assert calls()==3
            page.screenshot(path=str(OUT/'review-error-desktop.png'),full_page=True)
            page.set_viewport_size(dict(width=390,height=844))
            page.screenshot(path=str(OUT/'review-error-phone.png'),full_page=True)
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            assert not errors,errors
            browser.close()
        print(json.dumps(dict(mandatory_checkin='passed',weekly_call='automatic on the Log page once a week finishes, once, never resent',
                              repeat_shortcut='absent; legacy repeat and undo remain compatible',checkin='shows the held call without a new request',
                              skip_day='finishes a microcycle without counting as trained',ai_calls=3,fatigue='unchanged by check-in',
                              finished_week='unchanged',providers='fully mocked')))
    finally:
        server.terminate()
        try:server.wait(timeout=10)
        except subprocess.TimeoutExpired:server.kill();server.wait(timeout=5)
