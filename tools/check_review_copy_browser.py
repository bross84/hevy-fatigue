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
OUT=ROOT/'artifacts/review-copy';OUT.mkdir(parents=True,exist_ok=True)
URL='http://127.0.0.1:18249'

with (OUT/'preview.log').open('w',encoding='utf-8') as log:
    server=subprocess.Popen([sys.executable,'-X','utf8','-m','uvicorn','tools.coaching_preview:app','--host','127.0.0.1','--port','18249','--no-access-log'],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
    try:
        for _ in range(150):
            if server.poll() is not None:raise RuntimeError('Preview startup failed')
            try:urllib.request.urlopen(URL+'/api/sync/status',timeout=1).close();break
            except OSError:time.sleep(.1)
        else:raise RuntimeError('Preview did not start')
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='msedge',headless=True)
            context=browser.new_context(viewport=dict(width=390,height=844),service_workers='block')
            context.route('https://**/*',lambda route:route.fulfill(content_type='text/javascript',body="window.marked={parse:s=>s};window.Chart=class {static register(){} constructor(){this.destroy=()=>{};}};"))
            page=context.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
            due=dict(source=dict(id='finished',name='KBR1.2'),call_id='review',next=None)
            view=dict(id='review',turns=[dict(id='turn',status='complete',response='Overall: A steady week, with limited evidence for some movements.\n\nTrends:\n• e1RM: Similar across comparable exposures.\n• Volume: No comparable prior-week total is available.\n• Stress: Recent load is elevated; that alone does not prove poor recovery.\n\nNext week: Keep the plan. There is not enough evidence to justify a change.')])
            mutations=[]
            # /preview posts text to check it, same as plan-proposal preview; it writes nothing (weekly_call.preview).
            page.on('request',lambda request: mutations.append(request.url) if request.method=='POST'
                    and '/training/' in request.url and not request.url.endswith('/preview') else None)
            page.route('**/training/api/weekly-call',lambda route:route.fulfill(json=due))
            page.route('**/api/ai/week-reviews',lambda route:route.fulfill(json=view))
            page.route('**/api/ai/conversations/review',lambda route:route.fulfill(json=view))
            for width in (390,1280):
                page.set_viewport_size(dict(width=width,height=900))
                page.goto(URL+'/training/log')
                card=page.locator('#weeklyCall')
                expect(card).to_contain_text('Overall: A steady week')
                expect(card.get_by_role('button',name='Run it back',exact=True)).to_have_count(0)
                expect(card.get_by_role('link',name='Plan next week in builder')).to_have_attribute('href','/training/microcycles')
                expect(card.get_by_role('link',name='Continue in AI Coach')).to_have_attribute('href','/?coaching_conversation=review#ai')
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                card.screenshot(path=str(OUT/f'review-{width}.png'))
            page.route('**/api/ai/week-reviews',lambda route:route.fulfill(status=400,json=dict(detail='The week is too large for automatic review; discuss it in AI Coach instead.')))
            for width in (390,1280):
                page.set_viewport_size(dict(width=width,height=900))
                page.reload()
                expect(card).to_contain_text('No next week was created.')
                expect(card.get_by_role('link',name='Start a discussion in AI Coach')).to_have_attribute('href','/#ai')
                expect(card.get_by_role('button',name='Run it back',exact=True)).to_have_count(0)
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                card.screenshot(path=str(OUT/f'error-{width}.png'))
            assert not mutations,mutations
            assert not errors,errors
            # Dashboard status lookup is read-only and shows the computed Week in review numbers (no AI).
            review=dict(microcycle=dict(plan_id='finished',name='KBR1.2',first_date='2026-11-18',last_date='2026-11-22',
                planned_sessions=3,completed_sessions=3,skipped_sessions=0,pending_sessions=0,working_sets=61,sets_delta=12),
                microcycles=[dict(name='KBR1.1',working_sets=49,skipped_sessions=0,current=False),
                             dict(name='KBR1.2',working_sets=61,skipped_sessions=0,current=True)],
                checkins=dict(days_with_checkins=5,tiredness=dict(min=0,max=1,word='Low'),
                              joints=dict(min=0,max=1,word='Low',no_flags=True)),
                stress={p:dict(latest=1.0,median=1.0,label='Normal',high_streak=0,provisional=False) for p in ('push','pull','knee','hip')},
                trends=dict(counts=dict(progressing=1,flat=0,declining=0,insufficient_evidence=44),
                            top_progressing=dict(title='Overhead Press',change_pct=7.9)),
                gaps=['44 movements too new to judge'])
            page.route('**/api/weekly-review/finished',lambda route:route.fulfill(json=review))
            page.goto(URL+'/')
            review_card=page.locator('#weekly-review-card')
            expect(review_card).to_contain_text('Week in review')
            expect(review_card).to_contain_text('KBR1.2')
            expect(review_card).to_contain_text('Overhead Press')
            for width in (390,1280):
                page.set_viewport_size(dict(width=width,height=900))
                review_card.screenshot(path=str(OUT/f'dashboard-review-{width}.png'))
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            page.route('**/api/weekly-review/finished',lambda route:route.fulfill(status=422,json=dict(detail='No microcycle finished in the review window.')))
            page.evaluate('WeeklyReview.load(document.getElementById("weekly-review-card"))')
            expect(review_card).to_be_hidden()
            page.route('**/api/weekly-review/finished',lambda route:route.fulfill(json=review))
            page.route('**/api/weekly-call*',lambda route:route.fulfill(content_type='application/json',body='null'))
            page.evaluate('WeeklyReview.load(document.getElementById("weekly-review-card"))')
            expect(review_card).to_be_hidden()
            assert not mutations,mutations

            # STOP 2: Next week (from the weekly coaching call, read here, never started here) in every
            # state from the plan's table, for Brian to see before Accept/Run it back/Undo are wired up.
            page.route('**/api/weekly-review/finished',lambda route:route.fulfill(json=review))
            page.set_viewport_size(dict(width=1280,height=900))
            day_changes=dict(days=[
                dict(day=2,name='Push day',added_day=False,removed_day=False,changes=[
                    dict(op='changed',exercise_template_id='incline-db',title='Incline DB Press',was='1×3 @8',now='1×2 @8')]),
                dict(day=3,name='Squat day',added_day=False,removed_day=False,changes=[
                    dict(op='changed',exercise_template_id='rdl',title='Romanian Deadlift',was='1×8 @7',now='1×6 @7')]),
                dict(day=4,name='Pull day',added_day=False,removed_day=False,changes=[])],
                unchanged_movements=6,unchanged_sets=14)
            no_changes=dict(days=[dict(day=d,name='Day '+str(d),added_day=False,removed_day=False,changes=[]) for d in (1,2,3,4)],
                unchanged_movements=8,unchanged_sets=20)
            summary=dict(version='weekly-summary-v1',verdict='adjust',
                take='A complete week with lifts steady or improving. Push is already running hot, so ease it back rather than add more.',
                watch='Push stress. If still high after this week, next week becomes an easier week.',
                reasons=[dict(day=2,exercise_template_id='incline-db',tag='stress',why='Push has been above normal for 3 weeks.'),
                         dict(day=3,exercise_template_id='rdl',tag='stress',why='Hip is below normal, so there is room to ease elsewhere.')])

            def set_next_week(turn=None,call_next=None,preview=None):
                page.route('**/training/api/weekly-call',lambda route:route.fulfill(
                    json=dict(source=dict(id='finished',name='KBR1.2'),call_id='review',next=call_next)))
                # Real conversations 404 until the first weekly call ever prepares one (coaching.conversation
                # raises LookupError); mirror that here so the inline chat's disabled-input state is genuine.
                if turn:
                    page.route('**/api/ai/conversations/review',lambda route:route.fulfill(json=dict(id='review',turns=[turn])))
                else:
                    page.route('**/api/ai/conversations/review',lambda route:route.fulfill(status=404,json=dict(detail='Review conversation not found.')))
                if preview is not None:
                    page.route('**/training/api/weekly-call/finished/preview',lambda route:route.fulfill(json=preview))

            # Not started: the coach has not been asked yet. The inline chat has no conversation to post
            # to, so its reply box is disabled rather than silently failing.
            set_next_week()
            page.goto(URL+'/')
            expect(review_card).to_contain_text('No conversation for this week yet.')
            expect(review_card.locator('.wr-chat-input')).to_be_disabled()
            review_card.screenshot(path=str(OUT/'next-not-started.png'))

            # Ready: a complete reply with real changes, shown inline in the conversation itself now,
            # not only behind a link to the AI Coach tab.
            set_next_week(turn=dict(id='t1',status='complete',response='(mocked reply)'),
                preview=dict(valid=True,call=dict(next_name='KBR1.5'),day_changes=day_changes,weekly_summary=summary))
            page.goto(URL+'/')
            expect(review_card).to_contain_text('KBR1.5')
            expect(review_card).to_contain_text('(mocked reply)')
            expect(review_card).to_contain_text('Incline DB Press')
            expect(review_card).to_contain_text('Push stress')
            expect(review_card.get_by_role('link',name='Talk it through')).to_have_count(0)
            expect(review_card.locator('.wr-chat-input')).to_be_enabled()
            review_card.screenshot(path=str(OUT/'next-ready.png'))

            # Ready, no changes: a complete reply that keeps the week as it is. The coach's own words
            # (shown inline now) carry that, so there is no separate condensed "no changes" label;
            # the day-changes list itself is simply empty of any change rows.
            set_next_week(turn=dict(id='t2',status='complete',response='(mocked, keep the week as it is)'),
                preview=dict(valid=True,call=dict(next_name='KBR1.5'),day_changes=no_changes,
                             weekly_summary=dict(summary,verdict='keep',reasons=[])))
            page.goto(URL+'/')
            expect(review_card).to_contain_text('(mocked, keep the week as it is)')
            expect(review_card.locator('.wr-change-row')).to_have_count(0)
            review_card.screenshot(path=str(OUT/'next-ready-no-changes.png'))

            # Failed / interrupted.
            set_next_week(turn=dict(id='t3',status='failed',response=None,failure='The model provider timed out.'))
            page.goto(URL+'/')
            expect(review_card).to_contain_text('The model provider timed out.')
            expect(review_card.get_by_role('button',name='Try again')).to_be_visible()
            review_card.screenshot(path=str(OUT/'next-failed.png'))

            # Accepted: the next week is already active; a compact change list plus Undo.
            set_next_week(turn=dict(id='t1',status='complete',response='(mocked reply)'),
                call_next=dict(plan_id='kbr15',name='KBR1.5',origin='coach',can_undo=True,undo_problem=None),
                preview=dict(valid=True,call=dict(next_name='KBR1.5'),day_changes=day_changes,weekly_summary=summary))
            page.goto(URL+'/')
            expect(review_card).to_contain_text('KBR1.5 is set')
            expect(review_card.get_by_role('button',name='Undo')).to_be_visible()
            expect(review_card.get_by_role('link',name="Last week's review")).to_be_visible()
            review_card.screenshot(path=str(OUT/'next-accepted.png'))

            # Run it back used: same as Accepted, by the repeat-without-AI path.
            set_next_week(call_next=dict(plan_id='kbr15b',name='KBR1.5',origin='repeat',can_undo=True,undo_problem=None))
            page.goto(URL+'/')
            expect(review_card).to_contain_text('KBR1.5 is set')
            review_card.screenshot(path=str(OUT/'next-run-it-back.png'))

            assert not mutations,mutations

            # Click-through (Step 4): the buttons are real taps to the existing weekly-call routes, not
            # inert placeholders, and nothing is applied until the tap. Each reloads from the server
            # afterward rather than assuming the new state locally.
            set_next_week(turn=dict(id='t1',status='complete',response='(mocked reply)'),
                preview=dict(valid=True,call=dict(next_name='KBR1.5'),day_changes=day_changes,weekly_summary=summary))
            page.goto(URL+'/')
            assert not mutations,mutations  # Accept must not have posted just by loading the card.
            page.route('**/training/api/weekly-call/finished/next-week',lambda route:route.fulfill(json=dict(already_applied=False)))
            set_next_week(turn=dict(id='t1',status='complete',response='(mocked reply)'),
                call_next=dict(plan_id='kbr15',name='KBR1.5',origin='coach',can_undo=True,undo_problem=None),
                preview=dict(valid=True,call=dict(next_name='KBR1.5'),day_changes=day_changes,weekly_summary=summary))
            review_card.get_by_role('button',name='Accept as next week').click()
            expect(review_card).to_contain_text('KBR1.5 is set')
            expect(review_card.get_by_role('button',name='Undo')).to_be_visible()
            assert len(mutations)==1 and mutations[0].endswith('/next-week'),mutations

            mutations.clear()
            page.route('**/training/api/weekly-call/finished/undo',lambda route:route.fulfill(json=dict()))
            set_next_week()  # the state Undo's reload will see once it succeeds
            review_card.get_by_role('button',name='Undo').click()
            expect(review_card).to_contain_text('No conversation for this week yet.')
            assert len(mutations)==1 and mutations[0].endswith('/undo'),mutations

            mutations.clear()
            set_next_week()  # not started, so Repeat this week is visible before anything has been asked
            page.goto(URL+'/')
            page.route('**/training/api/weekly-call/finished/run-it-back',lambda route:route.fulfill(json=dict(already_applied=False)))
            set_next_week(call_next=dict(plan_id='kbr15b',name='KBR1.5',origin='repeat',can_undo=True,undo_problem=None))  # the reload's end state
            review_card.get_by_role('button',name='Repeat this week').click()
            expect(review_card).to_contain_text('KBR1.5 is set')
            assert len(mutations)==1 and mutations[0].endswith('/run-it-back'),mutations

            # Sending a chat reply: the same send route and SSE stream the AI Coach tab uses, reused
            # here rather than reimplemented; the card reloads to show the recorded second turn.
            mutations.clear()
            page.route('**/api/settings/ai',lambda route:route.fulfill(json=dict(configured=True,model='gpt-test')))
            page.route('**/api/ai/conversations/review/messages',lambda route:route.fulfill(
                content_type='text/event-stream',
                body='data: {"choices":[{"delta":{"content":"Sounds good, holding it as is."}}]}\n\ndata: [DONE]\n\n'))
            set_next_week(turn=dict(id='t1',status='complete',response='(mocked reply)'),
                preview=dict(valid=True,call=dict(next_name='KBR1.5'),day_changes=day_changes,weekly_summary=summary))
            page.goto(URL+'/')
            page.route('**/api/ai/conversations/review',lambda route:route.fulfill(json=dict(id='review',turns=[
                dict(id='t1',message='(the canned call prompt)',status='complete',response='(mocked reply)'),
                dict(id='t2',message='Can we hold hip steady instead?',status='complete',response='Sounds good, holding it as is.')])))
            review_card.locator('.wr-chat-input').fill('Can we hold hip steady instead?')
            review_card.get_by_role('button',name='Send').click()
            expect(review_card).to_contain_text('Sounds good, holding it as is.')
            expect(review_card).to_contain_text('Can we hold hip steady instead?')
            assert not errors,errors

            browser.close()
        print('Review card: phone/desktop, concise fixture, shortcut absent, read-only navigation and context-error recovery passed. Providers mocked; live model concision not tested.')
    finally:
        server.terminate()
        try:server.wait(timeout=10)
        except subprocess.TimeoutExpired:server.kill();server.wait(timeout=5)
