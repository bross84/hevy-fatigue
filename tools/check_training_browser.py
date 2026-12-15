"""Phone-width acceptance against tools.preview_app only; never a live account."""
import json
import os
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

URL=os.environ.get('TRAINING_PREVIEW_URL','http://127.0.0.1:18127')
out=Path('artifacts/phase1');out.mkdir(parents=True,exist_ok=True)
with sync_playwright() as p:
    browser=p.chromium.launch(channel='msedge',headless=True)
    context=browser.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
    # Third-party host chart CDN is unnecessary for this isolated acceptance.
    context.route('https://**/*',lambda route: route.abort())
    page=context.new_page();errors=[]
    page.on('pageerror',lambda error:errors.append(str(error)))
    page.goto(URL+'/')
    # Repeated browser checks may reuse the same disposable server after
    # today's check-in is already saved.
    current=page.request.get(URL+'/api/readiness/today')
    if current.status == 404:
        page.get_by_role('button',name='Check in',exact=True).click()
        with page.expect_response(lambda r:r.url.endswith('/api/readiness') and r.request.method=='POST') as checkin:
            page.locator('#ci-submit').click()
        assert checkin.value.ok,checkin.value.text()
    else:
        assert current.ok,current.text()
    page.goto(URL+'/training/microcycles')
    page.get_by_role('link',name='Start next workout',exact=True).click()
    expect(page.locator('#title')).to_have_value('Mock Workout')
    expect(page.locator('#motivation-level')).to_have_value('')
    first_set=page.locator('.next-working-set').first
    first_tick=first_set.get_by_role('button',name='Mark set done',exact=True)
    gate=first_set.locator('.mobile-set-gate')
    expect(first_tick).to_be_disabled()
    expect(gate).to_contain_text("Do today's check-in at the top before working sets.")
    # One pattern soreness check-in for the day; 'Squat (Barbell)' is not a tracked main-lift title.
    assert page.locator('.movement-soreness').count()==0
    checkin_home=page.locator('#sessionMotivationHome')
    expect(checkin_home).to_have_attribute('open','')
    soreness_panel=checkin_home.locator('#sessionSoreness')
    expect(soreness_panel.locator('legend')).to_have_text(['Squat','Press','Hinge'])
    # Soreness comes before motivation, so Confirm check-in is the last control in the box.
    assert checkin_home.evaluate("(home) => !!(home.querySelector('#sessionSoreness').compareDocumentPosition(home.querySelector('#confirmMotivation')) & Node.DOCUMENT_POSITION_FOLLOWING)")
    for width in (320, 390, 599):
        page.set_viewport_size({'width':width,'height':844})
        # Measure all three boxes in one frame so late-loading content above cannot shift them apart.
        bounds,weight_box,gate_box=first_set.evaluate('''(row) => [row.querySelector('.tick'), row.querySelector('input'),
          row.querySelector('.mobile-set-gate')].map(e => { const r=e.getBoundingClientRect(); return {x:r.x,y:r.y,width:r.width,height:r.height}; })''')
        # The done tick is a square at the end of the set's own line, with the reminder below it.
        assert bounds['height']==48 and bounds['width']==48, (width,bounds)
        assert abs((bounds['y']+24)-(weight_box['y']+weight_box['height']/2))<4, (width,bounds,weight_box)
        assert bounds['x']>weight_box['x'] and gate_box['y']>=bounds['y']+bounds['height'], (width,bounds,gate_box)
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'), width
    page.set_viewport_size({'width':600,'height':844})
    expect(gate).to_be_hidden()
    expect(first_tick).to_be_enabled()
    page.set_viewport_size({'width':390,'height':844})
    expect(first_tick).to_be_disabled()
    first_set.evaluate("(row) => row.scrollIntoView({block:'center'})")
    page.screenshot(path=str(out/'logger-blocked-set-phone.png'),animations='disabled')
    page.locator('#exercises .card[data-selected="true"] .ex-chip',has_text='Warm-up').tap()
    warmups=page.locator('.set:not([data-working]) .tick')
    assert warmups.count()>0
    timer_before=page.evaluate("localStorage.getItem('training.restEnd')")
    for remaining in reversed(range(warmups.count())):
        warmups.first.tap()
        expect(warmups).to_have_count(remaining)
    assert page.evaluate("localStorage.getItem('training.restEnd')")==timer_before
    expect(first_tick).to_be_disabled()
    assert not page.evaluate("JSON.parse(localStorage.getItem('training.logDraft')).exercises[0].sets[0].done")
    before_motivation=page.evaluate("JSON.parse(localStorage.getItem('training.logDraft')).exercises")
    gate.get_by_role('button',name='Go to check-in',exact=True).tap()
    expect(checkin_home.locator('#motivation-level')).to_be_focused()
    assert first_set.locator('#motivation-level').count()==0
    page.locator('#motivation-level').select_option('3')
    page.locator('#motivation-note').fill('Same movements since August')
    page.evaluate('refreshCard(draft.exercises[0])')
    expect(checkin_home.locator('#motivation-note')).to_have_value('Same movements since August')
    expect(checkin_home.locator('#motivation-note')).to_be_focused()
    soreness_panel.get_by_role('button',name='Squat soreness: Moderate',exact=True).tap()
    expect(soreness_panel.get_by_role('button',name='Squat soreness: Moderate',exact=True)).to_have_attribute('aria-pressed','true')
    soreness_panel.get_by_role('checkbox',name='Hinge: pain or injury',exact=True).check()
    assert page.evaluate("JSON.parse(localStorage.getItem('training.logDraft')).soreness")=={'squat':{'level':2,'pain':False},'deadlift':{'level':None,'pain':True}}
    with page.expect_response(lambda r:r.url.endswith('/session-checkins') and r.request.method=='POST') as confirmed:
        page.locator('#confirmMotivation').click()
    assert confirmed.value.ok,confirmed.value.text()
    expect(first_tick).to_be_enabled()
    expect(gate).to_be_hidden()
    expect(checkin_home.locator('#motivation-level')).to_have_value('3')
    # Confirming folds the check-in; reopening it and tapping the confirmed button folds it again.
    expect(checkin_home).not_to_have_attribute('open','')
    checkin_home.locator(':scope > summary').click()
    expect(checkin_home).to_have_attribute('open','')
    expect(page.locator('#confirmMotivation')).to_have_text('Check-in confirmed')
    page.locator('#confirmMotivation').click()
    expect(checkin_home).not_to_have_attribute('open','')
    page.screenshot(path=str(out/'logger-ready-set-phone.png'),animations='disabled')
    assert page.evaluate("JSON.parse(localStorage.getItem('training.logDraft')).exercises")==before_motivation
    page.reload()
    expect(page.locator('#motivation-level')).to_have_value('3')
    assert page.locator('#motivation-reason').count()==0
    expect(page.locator('#motivation-note')).to_have_value('Same movements since August')
    motivation=page.evaluate("JSON.parse(localStorage.getItem('training.logDraft')).motivation")
    assert motivation['timing']=='before_working_sets'
    original_prescription=page.evaluate("JSON.parse(localStorage.getItem('training.logDraft')).prescription")
    assert original_prescription['source']=='plan'
    assert original_prescription['exercises'][0]['sets'][1]['reps']==5
    advice_box=page.locator('[data-session-advice]').first
    expect(advice_box).to_be_hidden()
    page.locator('#exercises .card[data-selected="true"] .ex-chip',has_text='Info').click()
    expect(advice_box).to_be_visible()
    expect(advice_box.locator('summary').first).to_contain_text('Provisional session advice')
    if advice_box.locator('details').first.get_attribute('open') is None:
        advice_box.locator('summary').first.click()
    original_sets=page.evaluate("JSON.parse(localStorage.getItem('training.logDraft')).exercises[0].sets.map(s=>[s.kg,s.reps,s.rpe])")
    with page.expect_response(lambda r:r.url.endswith('/decisions') and r.request.method=='POST') as deferred:
        advice_box.get_by_role('button',name='Not now',exact=True).click()
    assert deferred.value.ok,deferred.value.text()
    expect(advice_box.locator('summary').first).to_contain_text('not now')
    advice_box.locator('summary').first.click()
    advice_box.get_by_role('button',name='Modify',exact=True).click()
    advice_box.get_by_role('spinbutton',name='Intended working sets for Squat (Barbell)',exact=True).fill('1')
    with page.expect_response(lambda r:r.url.endswith('/decisions') and r.request.method=='POST') as modified:
        advice_box.get_by_role('button',name='Record modification',exact=True).click()
    assert modified.value.ok,modified.value.text()
    modification=modified.value.json()['decision']
    assert modification['action']=='modify' and modification['dose']['working_sets']==1
    assert page.evaluate("JSON.parse(localStorage.getItem('training.logDraft')).exercises[0].sets.map(s=>[s.kg,s.reps,s.rpe])")==original_sets
    if advice_box.locator('details').first.get_attribute('open') is None:
        advice_box.locator('summary').first.click()
    page.screenshot(path=str(out/'session-advice-phone.png'),full_page=True)
    page.locator('#exercises .card[data-panel] .panel-close:visible').click()
    expect(advice_box).to_be_hidden()
    page.evaluate('navigator.serviceWorker.ready')
    scopes=page.evaluate('(async()=> (await navigator.serviceWorker.getRegistrations()).map(r=>r.scope))()')
    assert scopes==[URL+'/training/'],scopes
    weight=page.get_by_role('textbox',name='Weight in kilograms').first
    weight.tap();expect(page.locator('#numberpad')).to_be_visible()
    for digit in '100': page.locator('[data-pad-key="'+digit+'"]').tap()
    page.locator('[data-pad-key="next"]').tap()
    page.locator('[data-pad-key="1"]').tap()
    page.locator('[data-pad-key="done"]').tap()
    page.locator('#exercises .card[data-selected="true"] .ex-chip',has_text='Targets').tap()
    page.get_by_role('button',name='RPErx 8. Change RPErx',exact=True).tap()
    page.get_by_role('button',name='8',exact=True).tap()
    page.locator('#exercises .card[data-panel] .panel-close:visible').tap()
    first_row=page.locator('.set[data-working]').first
    before_tap=first_row.locator('.tick').evaluate('(button) => { window.tappedSet = button; return button.offsetTop; }')
    first_row.get_by_role('button',name='Mark set done',exact=True).tap()
    undo=first_row.get_by_role('button',name='Undo set',exact=True)
    expect(undo).to_be_visible()
    assert undo.bounding_box()['height']==48
    assert undo.evaluate('(button, top) => button === window.tappedSet && button.offsetTop === top', before_tap)
    expect(page.locator('.set[data-working]').nth(1)).to_have_class('set next-working-set')
    # A ticked set's blank actual RPE stays blank (never copied from RPErx) until it is chosen.
    # On a phone the RPE part of the reps box opens the number pad with its RPE row, not the RPE sheet.
    page.wait_for_function('Date.now() >= ghostUntil')   # taps where the Targets sheet just was are ignored for 0.45 s
    first_row.get_by_role('button',name='Reps and RPE performed. RPE not set',exact=True).tap()
    expect(page.locator('#numberpad')).to_be_visible()
    expect(page.locator('.sheet')).to_have_count(0)
    picks = page.locator('#padRpe [data-rpe]')
    expect(picks).to_have_count(13)
    assert picks.evaluate_all('''buttons => buttons.every(b =>
        b.offsetWidth >= 44 && b.scrollWidth <= b.clientWidth)'''), 'RPE labels must fit their tap targets'
    picks.last.scroll_into_view_if_needed()
    expect(picks.last).to_be_in_viewport()
    page.locator('#padRpe [data-rpe="7"]').tap()
    # Choosing an RPE for a logged set replans the later sets and redraws the card, which closes the pad.
    if page.locator('#numberpad').is_visible(): page.locator('[data-pad-key="done"]').tap()
    expect(page.locator('#exercises .card[data-selected="true"] .ex-targets .rpebtn[aria-label="RPErx 8. Change RPErx"]')).to_have_count(1)
    page.wait_for_timeout(500)
    page.get_by_role('button',name='Mark set done',exact=True).last.tap()
    draft=page.evaluate("JSON.parse(localStorage.getItem('training.logDraft'))")
    assert all(s['done'] for s in draft['exercises'][0]['sets'])
    assert draft['exercises'][0]['sets'][0]['ts']
    assert draft['exercises'][0]['sets'][0]['rpe']=='8'
    assert draft['exercises'][0]['sets'][0]['arpe']=='7'
    assert draft['client_workout_id']
    kg=[s['kg'] for s in draft['exercises'][0]['sets']]
    page.locator('#unitLb').tap()
    assert page.evaluate("JSON.parse(localStorage.getItem('training.logDraft')).exercises[0].sets.map(s=>s.kg)")==kg
    timer=page.evaluate("localStorage.getItem('training.restEnd')")
    assert timer and float(timer)>0
    page.screenshot(path=str(out/'logger-phone.png'),full_page=True)
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'Horizontal overflow'
    page.goto(URL+'/training/progress')
    expect(page.locator('h1')).to_contain_text('Progress')
    page.goto(URL+'/training/log')
    expect(page.locator('#title')).to_have_value('Mock Workout')
    assert page.evaluate("JSON.parse(localStorage.getItem('training.logDraft')).client_workout_id")==draft['client_workout_id']
    assert page.evaluate("localStorage.getItem('training.restEnd')")==timer
    # Desktop direct typing keeps Rx separate and only changes later weights.
    desktop=browser.new_context(viewport={'width':1280,'height':900})
    desktop.route('https://**/*',lambda route:route.abort())
    desk=desktop.new_page();desk.on('pageerror',lambda error:errors.append(str(error)))
    desk.goto(URL+'/training/log')
    desk.evaluate('(d)=>localStorage.setItem("training.logDraft",JSON.stringify(d))',draft)
    desk.reload()
    desk.get_by_role('textbox',name='RPEact',exact=True).first.fill('6.5')
    desk.locator('#exercises .card[data-selected="true"] .ex-chip',has_text='Targets').click()
    expect(desk.get_by_role('textbox',name='RPErx',exact=True).first).to_have_value('8')
    desk.locator('#exercises .card[data-panel] .panel-close:visible').click()
    updated=desk.evaluate("JSON.parse(localStorage.getItem('training.logDraft'))")
    assert updated['exercises'][0]['sets'][0]['arpe']=='6.5'
    assert updated['exercises'][0]['sets'][0]['kg']==draft['exercises'][0]['sets'][0]['kg']
    assert desk.evaluate('document.documentElement.scrollWidth <= innerWidth')
    desk.screenshot(path=str(out/'logger-desktop.png'),full_page=True)
    desk.locator('#exercises .card[data-selected="true"] .ex-chip',has_text='Info').click()
    with desk.expect_response(lambda r:r.url.endswith('/exercise-refs/sq') and r.request.method=='PUT') as preference:
        desk.get_by_role('button',name='Use e1RM for weights',exact=True).click()
    assert preference.value.ok,preference.value.text()
    expect(desk.get_by_role('button',name='Use e1RM for weights',exact=True)).to_have_attribute('aria-pressed','false')
    expect(desk.get_by_role('button',name='Use TM for weights',exact=True)).to_have_attribute('aria-pressed','false')
    expect(desk.get_by_role('button',name='LSe1RM',exact=True)).to_be_disabled()
    desk.locator('#exercises .card[data-panel] .panel-close:visible').click()
    desk.get_by_role('button',name='+ Add set',exact=True).click()
    manual_before=desk.get_by_role('textbox',name='Weight in kilograms',exact=True).last.input_value()
    desk.locator('#exercises .card[data-selected="true"] .ex-chip',has_text='Targets').click()
    desk.get_by_role('textbox',name='RPErx',exact=True).last.fill('7')
    desk.locator('#exercises .card[data-panel] .panel-close:visible').click()
    expect(desk.get_by_role('textbox',name='Weight in kilograms',exact=True).last).to_have_value(manual_before)
    desk.reload()
    desk.locator('#exercises .card[data-selected="true"] .ex-chip',has_text='Info').click()
    expect(desk.get_by_role('button',name='Use e1RM for weights',exact=True)).to_have_attribute('aria-pressed','false')
    expect(desk.get_by_role('button',name='Use TM for weights',exact=True)).to_have_attribute('aria-pressed','false')
    desk.locator('#exercises .card[data-panel] .panel-close:visible').click()
    expect(desk.get_by_role('textbox',name='Weight in kilograms',exact=True).last).to_have_value(manual_before)
    stored=next(r for r in desk.request.get(URL+'/training/exercise-refs').json() if r['exercise_template_id']=='sq')
    assert stored['auto_weights'] is False and stored['ls'] is True,stored
    # Computer width: every page keeps the shared menu open down the left side, like Log and the dashboard.
    for path,current in (('/training/microcycles','Microcycles'),('/training/progress','Progress'),
                         ('/training/stress','Stress'),('/training/rpe-charts','RPE Charts'),('/training/trial',None),
                         ('/static/docs.html','Docs'),('/static/diagnostic.html',None)):
        desk.goto(URL+path)
        expect(desk.locator('#appNav')).to_be_visible()
        expect(desk.get_by_role('button',name='Menu',exact=True)).to_be_hidden()
        if current: expect(desk.locator('#appNav a[aria-current="page"]')).to_have_text(current)
        else: expect(desk.locator('#appNav a[aria-current="page"]')).to_have_count(0)
        content_left=desk.evaluate("document.querySelector('main, [data-app-main]').getBoundingClientRect().left")
        assert content_left>=224,(path,content_left)
        assert desk.evaluate('document.documentElement.scrollWidth <= innerWidth'),path
    desk.screenshot(path=str(out/'logger-no-source-desktop.png'),full_page=True)
    fresh=browser.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
    fresh.route('https://**/*',lambda route:route.abort())
    fresh_page=fresh.new_page();fresh_page.goto(URL+'/training/log')
    fresh_page.get_by_role('button',name='Load selected workout',exact=True).click()
    # On a phone the weight-source tiles sit in the exercise's Info sheet until it is opened.
    numbers_line=fresh_page.locator('.numbers > summary').first
    expect(numbers_line).to_contain_text('weights manual')
    expect(fresh_page.get_by_role('button',name='Use e1RM for weights',exact=True)).to_be_hidden()
    fresh_page.locator('#exercises .card[data-selected="true"] .ex-chip',has_text='Info').click()
    expect(fresh_page.get_by_role('button',name='Use e1RM for weights',exact=True)).to_have_attribute('aria-pressed','false')
    expect(fresh_page.get_by_role('button',name='Use TM for weights',exact=True)).to_have_attribute('aria-pressed','false')
    assert fresh_page.get_by_role('textbox',name='Weight in kilograms',exact=True).first.input_value()=='100'
    fresh.close()
    assert desk.request.put(URL+'/training/exercise-refs/sq',data={**stored,'auto_weights':True}).ok
    desktop.close()
    page.reload();expect(page.locator('#title')).to_have_value('Mock Workout')
    expect(page.locator('#exercises .card[data-selected="true"] .ex-targets .rpebtn[aria-label="RPErx 8. Change RPErx"]')).to_have_count(1)
    expect(page.get_by_role('button',name='Reps and RPE performed. RPE 7',exact=True)).to_be_visible()
    page.locator('#finish').tap()
    # The Finish sheet: one line per exercise, and See more compares with last time.
    expect(page.locator('#saveSummary .finish-row')).to_have_count(1)
    expect(page.locator('#saveSummary')).to_contain_text('2/2')
    page.locator('#saveMore').tap()
    expect(page.locator('#saveMoreBox .finish-trow:not(.finish-thead)')).to_have_count(1)
    expect(page.get_by_role('heading',name='Going into tomorrow')).to_be_visible()
    expect(page.locator('#saveMoreBox .finish-next-day')).to_contain_text('seven-day window')
    page.screenshot(path=str(out/'finish-tomorrow-phone.png'),full_page=True)
    review_requests=[]
    page.on('request',lambda request: review_requests.append(request.url) if '/training/session-reviews/' in request.url else None)
    with page.expect_response(lambda r:'/training/hevy/workouts' in r.url and r.request.method=='POST') as saved:
        page.locator('#confirmSave').tap()
    saved_result=saved.value.json()
    posted=saved.value.request.post_data_json['exercises'][0]['sets'][0]
    assert posted['target_rpe']==8 and posted['rpe']==7,posted
    assert saved.value.request.post_data_json['soreness']=={'squat':{'level':2,'pain':False},'deadlift':{'level':None,'pain':True}}
    assert saved_result['state']=='complete',saved_result
    expect(page.locator('#done')).to_be_visible()
    expect(page.locator('#done')).to_contain_text('Workout saved.')
    expect(page.locator('#done').get_by_role('button',name='Log another workout')).to_be_visible()
    expect(page.locator('#sessionReview')).to_have_count(0)
    assert not review_requests, review_requests
    review=page.request.get(URL+'/training/session-reviews/'+saved_result['id']).json()
    assert review['available'],review
    stored_soreness=page.request.get(URL+'/training/workout-soreness/'+saved_result['id']).json()
    assert stored_soreness=={'squat':{'level':2,'pain':False},'bench_press':{'level':None,'pain':False},'deadlift':{'level':None,'pain':True}},stored_soreness
    assert review['prescription']==original_prescription
    assert review['motivation']['level']==3 and review['motivation']['reason'] is None
    assert review['motivation']['timing']=='before_working_sets'
    # Creating evidence alone does not call a provider and must expose the saved context.
    from uuid import uuid4
    training_review=page.request.post(URL+'/api/ai/conversations',data={'id':str(uuid4())})
    assert training_review.ok,training_review.text()
    motivation_rows=training_review.json()['evidence']['motivation_checkins']
    assert len(motivation_rows)==1 and motivation_rows[0]['level']==3 and motivation_rows[0]['note']=='Same movements since August'
    follow=review['advisory_outcomes'][0]
    assert follow['decision']['id']==modification['id']
    assert follow['intended']['working_sets']==1 and follow['actual']['working_sets']==2,follow
    assert follow['matched_intended_sets'] is False
    evidence=review['review']['movements'][0]['sets']
    # A blank actual RPE is saved as unrated; RPErx is never copied in.
    assert evidence[0]['rpe_source']=='entered' and evidence[1]['rpe_source']=='unrated' and evidence[1]['actual_rpe'] is None,evidence
    page.screenshot(path=str(out/'save-confirmation-phone.png'),full_page=True)
    assert page.evaluate("localStorage.getItem('training.logDraft')")==None
    expect(page.get_by_role('link',name='See it in Workouts',exact=True)).to_have_attribute('href','/#workouts')
    history=page.request.get(URL+'/training/hevy/workouts').json()['workouts'][0]
    assert history['exercises'][0]['sets'][0]['target_rpe']==8 and history['exercises'][0]['sets'][0]['rpe']==7,history
    # Recent merged into the dashboard's Session Log (#198): the record it reads, and the old link's new home.
    record=page.request.get(URL+'/training/workout-record/'+history['id']).json()
    first=[s for s in record['exercises'][0]['sets'] if s['set_type']!='warmup'][0]
    assert record['recorded'] and first['target_rpe']==8 and first['rpe']==7,record
    recent=page.request.get(URL+'/training/recent',max_redirects=0)
    assert recent.status in (302,307) and recent.headers['location']=='/#workouts',recent.status
    plans=page.request.get(URL+'/training/api/mesocycles').json()
    assert len(plans[0]['completed'])==1
    page.get_by_role('button',name='Log another workout',exact=True).click()
    expect(page.locator('#plannedStart')).to_contain_text('Next Workout')
    page.goto(URL+'/training/rpe-charts');expect(page.locator('h1')).to_contain_text('RPE')
    page.screenshot(path=str(out/'rpe-phone.png'),full_page=True)
    # Phone: the page links sit behind the shared Menu button, which opens the same list as Log.
    menu=page.get_by_role('button',name='Menu',exact=True)
    expect(menu).to_have_attribute('aria-expanded','false')
    expect(page.locator('#appNav')).to_be_hidden()
    menu.click()
    expect(menu).to_have_attribute('aria-expanded','true')
    expect(page.locator('#appNav a[aria-current="page"]')).to_have_text('RPE Charts')
    page.locator('#appNav').get_by_role('button',name='Close',exact=True).click()
    expect(page.locator('#appNav')).to_be_hidden()
    expect(menu).to_be_focused()
    menu.click()
    page.locator('#appNav').get_by_role('link',name='Settings',exact=True).click()
    expect(page.locator('#tab-settings')).to_have_class('tab-content active')
    assert page.url.endswith('/#settings')
    # The trial switch lives on Settings; the retired /training/legacy page sends old bookmarks there.
    expect(page.locator('#tab-settings #trialEnabled')).to_be_enabled()
    expect(page.locator('#trialSettingState')).to_have_text('Off · optional')
    expect(page.locator('#tab-settings').get_by_role('link',name='View trial results →')).to_have_attribute('href','/training/trial')
    page.goto(URL+'/training/legacy')
    expect(page.locator('#tab-settings')).to_have_class('tab-content active')
    assert page.url.endswith('/#settings'),page.url
    # Unknown hashes cannot hide or break the host dashboard.
    page.goto(URL+'/#not-a-tab');expect(page.locator('#tab-settings')).to_have_class('tab-content active')
    page.reload();expect(page.locator('#tab-dashboard')).to_have_class('tab-content active')
    page.screenshot(path=str(out/'today-phone.png'),full_page=True)
    assert page.evaluate('navigator.serviceWorker.controller===null'), 'Training worker controls root dashboard'
    # The host uses remote CDN scripts, intentionally blocked above. Report those
    # separately from imported logger errors.
    unexpected=[e for e in errors if not any(x in e for x in ('Chart is not defined','marked is not defined'))]
    assert not unexpected,unexpected
    print(json.dumps({'viewport':'390x844 touch','mocked_save':saved_result['state'],
                      'completion_count':len(plans[0]['completed']),'browser_errors':unexpected,
                      'worker_scope':'/training/',
                      'screenshots':str(out),'physical_device':'not performed'}))
    browser.close()
