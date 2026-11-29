"""Check ranged plan editing and logging against tools.preview_app only."""
import os
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright


URL = os.environ.get('TRAINING_PREVIEW_URL', 'http://127.0.0.1:8135')
OUT = Path('artifacts/phase1')
assert urlsplit(URL).hostname in ('127.0.0.1', 'localhost', '::1'), 'Use the disposable preview on localhost'


with sync_playwright() as p:
    browser = p.chromium.launch(channel='msedge', headless=True)
    context = browser.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True)
    context.route('https://**/*', lambda route: route.abort())
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    plans_url = URL + '/training/api/mesocycles'
    session_id = str(uuid4())
    response = page.request.post(plans_url, data=dict(name='Rep range browser fixture', weeks=[
        dict(name='Week', sessions=[dict(id=session_id, name='Rep range workout', exercises=[
            dict(exercise_template_id='sq', title='Squat (Barbell)', sets=[
                dict(reps=8, rpe=8, weight_kg=60, ts=True)
            ])
        ])])
    ]))
    assert response.ok, response.text()
    plan_id = response.json()['id']
    page.goto(URL + '/training/microcycles?plan=' + plan_id)
    max_reps = page.get_by_label('Maximum reps, set 1', exact=True)
    expect(max_reps).to_be_visible()
    max_reps.fill('8')
    assert not max_reps.evaluate('(input) => input.validity.valid')
    max_reps.fill('10')
    expect(page.get_by_role('button', name='Copy reps', exact=False)).to_have_count(0)
    page.get_by_role('button', name='+ Set', exact=True).click()
    expect(page.get_by_label('Reps, set 2', exact=True)).to_have_value('8')
    expect(page.get_by_label('Maximum reps, set 2', exact=True)).to_have_value('10')
    rpe_targets = page.get_by_label('Target RPE', exact=True)
    fixed_weights = page.get_by_label('Fixed weight in kg', exact=True)
    top_sets = page.get_by_label('Mark as TS', exact=True)
    expect(rpe_targets.nth(1)).to_have_value('8')
    expect(fixed_weights.nth(1)).to_have_value('60')
    expect(top_sets.nth(0)).to_be_checked()
    expect(top_sets.nth(1)).not_to_be_checked()
    top_sets.nth(0).uncheck()
    fixed_weights.nth(0).fill('')
    rpe_targets.nth(1).fill('7')
    expect(rpe_targets.nth(0)).to_have_value('8')
    for width in (320, 390, 1280):
        page.set_viewport_size({'width': width, 'height': 844})
        assert page.locator('.set-scroll').evaluate('(el) => el.scrollWidth <= el.clientWidth')
    page.set_viewport_size({'width': 390, 'height': 844})
    OUT.mkdir(parents=True, exist_ok=True)
    page.locator('.movement').screenshot(path=OUT / 'rep-range-builder-phone.png')
    with page.expect_response(lambda r: r.url == plans_url + '/' + plan_id and r.request.method == 'PUT') as saved:
        page.locator('#savePlan').click()
    assert saved.value.ok, saved.value.text()
    saved_sets = saved.value.json()['weeks'][0]['sessions'][0]['exercises'][0]['sets']
    assert [(s['reps'], s['reps_max'], s['rpe'], s['weight_kg']) for s in saved_sets] == [
        (8, 10, 8, None), (8, 10, 7, 60)
    ]
    page.goto(f'{URL}/training/log?microcycle={plan_id}&session={session_id}')
    first_set = page.locator('.set[data-working]').first
    expect(first_set.locator('.target')).to_have_text('8–10 @ 8')
    reps = first_set.get_by_label('Reps', exact=True)
    expect(reps).to_have_value('')
    page.wait_for_function("pctFor(8, 10) && draft.exercises[0].ref.state")
    # Supply a recent reference in the disposable draft, keeping the real chart and loading formula.
    page.evaluate("""() => {
        const ex = draft.exercises[0];
        ex.ref.state = {found:true, workout_start_time:new Date(Date.now()-86400000).toISOString(),
            e1rm_lb:220.462262185};
        ex.ref.ts = {found:false};
        ex.ref.basis = 'e1rm';
        ex.ref.autoWeights = true;
        applyAuto(ex);
    }""")
    weight, upper_weight, lower_weight = page.evaluate("""() => {
        const ex = draft.exercises[0], s = ex.sets[0];
        return [Number(s.kg), plannedKg(220.462262185 * pctFor(8, 10), ex.ref),
            plannedKg(220.462262185 * pctFor(8, 8), ex.ref)];
    }""")
    assert weight == upper_weight and weight != lower_weight, (weight, upper_weight, lower_weight)
    expect(first_set.locator('input[aria-label^="Weight"]')).not_to_have_value('')
    reps.fill('9')
    expect(first_set.locator('.target')).to_have_text('8–10 @ 8')
    assert page.evaluate("stressBody('sq').preview_sets[0].reps") == 10
    first_set.screenshot(path=OUT / 'rep-range-log-phone.png')
    page.reload()
    expect(first_set.locator('.target')).to_have_text('8–10 @ 8')
    expect(reps).to_have_value('9')
    assert page.evaluate("draft.prescription.exercises[0].sets[0].reps_max") == 10
    page.locator('#motivation-level').select_option('3')
    page.locator('#confirmMotivation').click()
    tick = first_set.get_by_role('button', name='Mark set done', exact=True)
    expect(tick).to_be_enabled()
    tick.click()
    assert page.evaluate("stressBody('sq').preview_sets.map(set => set.reps)") == [9, 10]
    assert page.evaluate("stressBody('sq').sets.map(set => set.reps)") == [9]
    page.locator('#finish').click()
    with page.expect_response(lambda r: r.url.endswith('/training/hevy/workouts') and r.request.method == 'POST') as saved:
        page.locator('#confirmSave').click()
    assert saved.value.ok, saved.value.text()
    saved_workout = saved.value.json()
    assert saved_workout['state'] == 'complete', saved_workout
    posted = saved.value.request.post_data_json
    assert posted['exercises'][0]['sets'][0]['reps'] == 9
    response = page.request.get(URL + '/training/session-reviews/' + saved_workout['id'])
    assert response.ok, response.text()
    review = response.json()['review']['movements'][0]
    assert (review['planned_reps'], review['planned_reps_max'], review['completed_reps']) == (16, 20, 9)
    assert review['hit_rep_range_top'] is False
    assert not errors, errors
    print('Builder, phone/desktop layout, reload, load, planned/actual stress and mocked workout save passed.')
    browser.close()
