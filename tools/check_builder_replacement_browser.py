"""Verify the builder against disposable SQLite and mocked Hevy and Coach clients."""
import json
from pathlib import Path
from threading import Thread
from time import monotonic, sleep
from uuid import uuid4

import uvicorn
from playwright.sync_api import expect, sync_playwright

from tools.plan_change_preview import app
from training import plan_changes


def check(browser, origin, width, out):
    context = browser.new_context(viewport={'width': width, 'height': 900},
                                  has_touch=width == 390, service_workers='block')
    context.route('https://**/*', lambda route: route.abort())
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    plans_url = origin + '/training/api/mesocycles'
    squat = dict(exercise_template_id='sq', title='Squat (Barbell)', notes='Use belt', sets=[
        dict(reps=3, rpe=8, weight_kg=100, ts=True),
        dict(reps=5, rpe=7, weight_kg=80, type='dropset')])
    pull = dict(exercise_template_id='face', title='Face Pull (Cable)', sets=[dict(reps=12, rpe=7)])
    document = dict(name='Replacement check', weeks=[dict(name='Week', sessions=[
        dict(id='trained', name='Trained day', exercises=[squat]),
        dict(id='skipped', name='Skipped day', exercises=[squat]),
        dict(id='pending', name='Pending day', exercises=[pull, squat])])],
        rpe_assignments={'sq': dict(group='squat')})

    def create_plan():
        response = page.request.post(plans_url, data=document)
        assert response.ok, response.text()
        url = f"{plans_url}/{response.json()['id']}"
        assert page.request.post(url + '/sessions/trained/complete').ok
        assert page.request.post(url + '/sessions/skipped/skip').ok
        return url, page.request.get(url).json()

    url, original = create_plan()
    _, coach = create_plan()
    change = dict(version='plan-change-v1', plan_id=coach['id'], revision=coach['revision'],
                  title='Default Coach swap', rationale='Test parity with the builder', changes=[
                      dict(op='replace', day=3, exercise_template_id='sq', new_exercise_template_id='rdl')])
    coach_result = plan_changes.accept(f'```plan-change-v1\n{json.dumps(change)}\n```', uuid4(), uuid4())['plan']

    page.goto(f"{origin}/training/microcycles?plan={original['id']}")
    replace = page.get_by_role('button', name='Replace Squat (Barbell)', exact=True)
    expect(replace).to_be_disabled()
    page.get_by_role('button', name='✓ Skipped day', exact=True).click()
    expect(replace).to_be_disabled()
    page.get_by_role('button', name='Pending day', exact=True).click()
    expect(replace).to_be_enabled()
    replace.click()
    picker = page.get_by_role('dialog', name='Replace movement')
    expect(picker).to_contain_text('Clears fixed weights and movement notes.')
    search = picker.get_by_role('searchbox', name='Find an exercise')
    expect(search).to_be_focused()
    candidate = picker.get_by_role('button', name='Romanian Deadlift (Barbell)')
    expect(candidate).to_be_visible()
    expect(picker.get_by_role('button', name='Face Pull (Cable)')).to_have_count(0)
    expect(picker.get_by_role('button', name='Squat (Barbell)')).to_have_count(0)
    page.keyboard.press('Escape')
    expect(picker).to_be_hidden()
    expect(replace).to_be_focused()
    expect(page.locator('#saveState')).to_have_text('Microcycle saved')

    replace.click()
    search.fill('deadlift romanian')
    expect(candidate).to_be_visible()
    page.screenshot(path=out / f'picker-{width}.png')
    candidate.click()
    expect(page.get_by_role('button', name='Replace Romanian Deadlift (Barbell)')).to_be_focused()
    expect(page.get_by_label('RPE chart for Romanian Deadlift (Barbell)')).to_have_value('')
    expect(page.locator('#saveState')).to_have_text('Unsaved changes')
    assert page.request.get(url).json() == original
    page.reload()
    expect(page.locator('#saveState')).to_have_text('Restored unsaved changes')
    expect(page.get_by_role('heading', name='Romanian Deadlift (Barbell)')).to_be_visible()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    page.get_by_role('button', name='Save microcycle', exact=True).click()
    expect(page.locator('#status')).to_have_text('Microcycle saved.')
    saved = page.request.get(url).json()
    assert saved['revision'] == original['revision'] + 1
    assert saved['completed'] == original['completed']
    assert saved['weeks'] == coach_result['weeks']
    old_days = original['weeks'][0]['sessions']
    new_days = saved['weeks'][0]['sessions']
    assert new_days[:2] == old_days[:2]
    assert new_days[2]['exercises'][0] == old_days[2]['exercises'][0]
    replacement = new_days[2]['exercises'][1]
    assert replacement['exercise_template_id'] == 'rdl'
    assert replacement['notes'] == ''
    assert replacement['sets'] == [dict(item, weight_kg=None) for item in old_days[2]['exercises'][1]['sets']]
    assert saved['rpe_assignments']['sq'] == original['rpe_assignments']['sq']
    assert saved['rpe_assignments']['rdl']['group'] is None

    page.goto(f"{origin}/training/microcycles?plan={original['id']}")
    page.get_by_role('button', name='Pending day', exact=True).click()
    page.get_by_role('button', name='+ Movement', exact=True).click()
    add_picker = page.get_by_role('dialog', name='Add movement')
    expect(add_picker.get_by_role('button', name='Romanian Deadlift (Barbell)')).to_be_visible()
    add_picker.get_by_role('button', name='Squat (Barbell)').click()
    expect(page.get_by_role('heading', name='Squat (Barbell)')).to_be_visible()
    page.get_by_role('button', name='Replace Squat (Barbell)', exact=True).click()
    expect(picker).to_contain_text('No matching movements outside this day.')
    page.keyboard.press('Escape')

    race_url, race_plan = create_plan()
    page.once('dialog', lambda dialog: dialog.accept())
    page.locator('#cancelPlan').click()
    page.goto(f"{origin}/training/microcycles?plan={race_plan['id']}")
    page.get_by_role('button', name='Pending day', exact=True).click()
    replace.click()
    candidate.click()
    assert page.request.post(race_url + '/sessions/pending/skip').ok
    page.get_by_role('button', name='Save microcycle', exact=True).click()
    expect(page.locator('#status')).to_contain_text('Completed workouts are kept as planned')
    assert page.request.get(race_url).json()['weeks'] == race_plan['weeks']
    assert not errors, errors
    context.close()


def check_day_preview(browser, origin, width, out):
    context = browser.new_context(viewport={'width': width, 'height': 900},
                                  has_touch=width == 390, service_workers='block')
    context.route('https://**/*', lambda route: route.abort())
    page = context.new_page()
    plans_url = origin + '/training/api/mesocycles'
    active = next(p for p in page.request.get(plans_url).json() if p['active'])
    plan_url = f"{plans_url}/{active['id']}"
    page.goto(origin + '/training/log')
    day = page.get_by_role('combobox', name='Select workout day')
    page.get_by_role('button', name='Preview day', exact=True).click()
    preview = page.get_by_role('list', name='Mock Workout preview')
    swap = preview.get_by_role('button', name='Swap Squat (Barbell)', exact=True)
    def assert_swap_centered():
        offset = preview.locator('.dp-row').evaluate('''row => {
            const box = row.closest('li').getBoundingClientRect();
            const swap = row.querySelector(':scope > button').getBoundingClientRect();
            return Math.abs(box.top + box.height / 2 - swap.top - swap.height / 2);
        }''')
        assert offset < 2, f'Swap is {offset}px off the movement row center'

    assert_swap_centered()
    picker = page.locator('#picker')
    # Escape must close the picker even while the exercise list is still loading (#382).
    held = []
    page.route('**/training/exercises', lambda route: held.append(route))
    swap.click()
    expect(picker).to_contain_text('Loading exercises')
    page.keyboard.press('Escape')
    expect(picker).to_be_hidden()
    expect(swap).to_be_focused()
    assert len(held) == 1, held
    held[0].continue_()
    page.unroute('**/training/exercises')
    swap.click()
    expect(picker).to_contain_text('for this workout')
    expect(picker.get_by_role('button', name='Squat (Barbell)', exact=True)).to_have_count(0)
    expect(picker.get_by_placeholder('Search exercises')).to_be_focused()
    page.keyboard.press('Escape')
    expect(picker).to_be_hidden()
    expect(swap).to_be_focused()
    swap.click()
    picker.get_by_placeholder('Search exercises').fill('deadlift romanian')
    candidate = picker.get_by_role('button', name='Romanian Deadlift (Barbell)', exact=True)
    expect(candidate).to_be_visible()
    candidate.click()
    replacement = preview.get_by_role('button', name='Swap Romanian Deadlift (Barbell)', exact=True)
    expect(replacement).to_be_focused()
    expect(preview).to_contain_text('1x1@8 TS, 1x5@5')
    expect(preview).to_contain_text('Swapped in for Squat (Barbell)')
    assert_swap_centered()
    page.screenshot(path=out / f'day-preview-{width}.png')
    day.select_option('day-two')
    page.get_by_role('button', name='Preview day', exact=True).click()
    expect(page.get_by_role('list', name='Next Workout preview')).not_to_contain_text('Romanian Deadlift')
    day.select_option('day-one')
    page.get_by_role('button', name='Preview day', exact=True).click()
    expect(replacement).to_be_visible()
    preview.get_by_role('button', name='Undo swap for Squat (Barbell)').click()
    expect(swap).to_be_focused()
    swap.click()
    candidate.click()
    assert page.request.get(plan_url).json() == active
    page.get_by_role('button', name='Load selected workout', exact=True).click()
    expect(page.locator('#exercises')).to_contain_text('Romanian Deadlift (Barbell)')
    draft = page.evaluate("JSON.parse(localStorage.getItem('training.logDraft'))")
    assert draft['planned_session'] == {'mesocycle_id': active['id'], 'session_id': 'day-one'}
    assert draft['prescription']['exercises'][0]['exercise_template_id'] == 'sq'
    exercise = draft['exercises'][0]
    assert exercise['template_id'] == 'rdl' and exercise['notes'] == ''
    assert [(s['reps'], s['rpe'], bool(s.get('ts'))) for s in exercise['sets']] == [('1', '8', True), ('5', '5', False)]
    assert all(not s['manual'] and not s['done'] for s in exercise['sets'])
    assert page.request.get(plan_url).json() == active
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    context.close()


def run():
    out = Path('artifacts/builder-replacement')
    out.mkdir(parents=True, exist_ok=True)
    server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=0, log_level='warning'))
    worker = Thread(target=server.run, daemon=True)
    worker.start()
    try:
        deadline = monotonic() + 15
        while worker.is_alive() and not server.started and monotonic() < deadline:
            sleep(.05)
        assert server.started, 'Mocked preview did not start'
        port = server.servers[0].sockets[0].getsockname()[1]
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel='msedge', headless=True)
            for width in (390, 1280):
                origin = f'http://127.0.0.1:{port}'
                check(browser, origin, width, out)
                check_day_preview(browser, origin, width, out)
            browser.close()
    finally:
        server.should_exit = True
        worker.join(timeout=15)
    print('Phone and desktop builder replacement and Log day preview swaps passed.')


if __name__ == '__main__':
    run()
