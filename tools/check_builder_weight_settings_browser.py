"""Exercise issue #217 against the disposable Docker preview at 127.0.0.1:8135."""
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


ORIGIN = 'http://127.0.0.1:8135'
PLANS = f'{ORIGIN}/training/api/mesocycles'
OUT = Path(__file__).resolve().parents[1] / 'artifacts/builder-e1rm'


def check(browser, width):
    context = browser.new_context(viewport={'width': width, 'height': 900},
                                  has_touch=width == 390, service_workers='block')
    context.route('https://**/*', lambda route: route.abort())
    context.route('**/training/exercises', lambda route: route.fulfill(json=[
        {'id': 'sq', 'title': 'Squat (Barbell)'}, {'id': 'source', 'title': 'Old Squat'},
    ]))
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    requested = []
    available = True

    def history(route):
        movement = route.request.url.rsplit('/', 1)[-1]
        requested.append(movement)
        route.fulfill(json={
            'found': movement == 'sq' or available,
            'e1rm_lb': 400 if movement == 'sq' else 200,
            'workout_start_time': datetime.now(timezone.utc).isoformat(),
            'previous': [],
        })

    context.route('**/training/hevy/exercise-state/*', history)
    context.route('**/training/training-max/*', lambda route: route.fulfill(json={'found': False}))
    movement = dict(exercise_template_id='sq', title='Squat (Barbell)',
                    sets=[dict(reps=3, reps_max=5, rpe=8, ts=True)])
    response = page.request.post(PLANS, data=dict(name='Builder check',
        weeks=[dict(name='Week 1', sessions=[dict(id='day', name='Day', exercises=[movement])])]))
    assert response.ok, response.text()
    plan_id = response.json()['id']
    builder = f'{ORIGIN}/training/microcycles?plan={plan_id}'
    page.goto(builder)
    # The current e1RM (#244), in the page's unit; showing it leaves the microcycle unchanged.
    current = page.locator('.current-e1rm')
    expect(current).to_contain_text('e1RM 181 kg · 400 lb')
    expect(page.locator('#saveState')).to_have_text('Microcycle saved')

    add_one = page.get_by_role('button', name='+ Set', exact=True)
    page.get_by_label('Additional sets').fill('7')
    add_many = page.get_by_role('button', name='Add sets', exact=True)
    add_many.scroll_into_view_if_needed()
    position = "(button) => button.getBoundingClientRect().y - button.closest('.movement').getBoundingClientRect().y"
    original_top = add_one.evaluate(position)
    add_many.click()
    expect(page.get_by_role('spinbutton', name='Reps, set 8', exact=True)).to_have_value('3')
    expect(page.get_by_label('Maximum reps, set 8')).to_have_value('5')
    expect(page.locator('input[aria-label="Mark as TS"]:checked')).to_have_count(1)
    assert abs(add_one.evaluate(position) - original_top) <= 1
    add_one.click()
    expect(page.get_by_role('spinbutton', name='Reps, set 9', exact=True)).to_have_value('3')
    page.get_by_role('button', name='Remove set 9').click()
    assert 'source' not in requested

    pick = page.get_by_role('button', name='Choose e1RM source for Squat (Barbell)')
    pick.click()
    dialog = page.get_by_role('dialog', name='Choose e1RM source')
    expect(dialog.get_by_role('button', name='Squat (Barbell)', exact=True)).to_have_count(0)
    dialog.get_by_role('button', name='Old Squat', exact=True).click()
    expect(pick).to_have_text('Old Squat')
    expect(current).to_contain_text('e1RM 91 kg · 200 lb · from Old Squat')
    page.evaluate("localStorage.setItem('training.unit', 'lb')")
    page.reload()
    expect(current).to_contain_text('e1RM 200 lb · 91 kg · from Old Squat')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    current.evaluate("e => e.scrollIntoView({block: 'center'})")
    page.screenshot(path=str(OUT / f'current-e1rm-{width}.png'))
    page.evaluate("localStorage.removeItem('training.unit')")
    basis = page.get_by_label('Weight basis for Squat (Barbell)')
    ls = page.get_by_label('LSe1RM for Squat (Barbell)')
    basis.select_option('tm')
    ls.select_option('false')
    page.reload()
    expect(pick).to_have_text('Old Squat')
    expect(basis).to_have_value('tm')
    expect(ls).to_have_value('false')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    page.get_by_role('button', name='Save microcycle', exact=True).click()
    expect(page.locator('#status')).to_have_text('Microcycle saved.')
    saved = page.request.get(f'{PLANS}/{plan_id}').json()['weeks'][0]['sessions'][0]['exercises'][0]
    assert len(saved['sets']) == 8 and saved['e1rm_source']['exercise_template_id'] == 'source'
    assert saved['weight_basis'] == 'tm' and saved['ls_e1rm'] is False

    log_url = f'{ORIGIN}/training/log?microcycle={plan_id}&session=day'
    page.goto(log_url)
    notice = page.locator('.reference-notice')
    expect(notice).to_contain_text('Selected e1RM source: Old Squat')
    page.wait_for_function("draft.exercises[0].sourceState?.found")
    assert set(requested) == {'sq', 'source'}
    assert page.evaluate('tmValue(draft.exercises[0])') == 190
    assert page.evaluate('Number(draft.exercises[0].sets[0].kg) > 0')
    assert page.evaluate('draft.exercises[0].ref.state.e1rm_lb') == 400
    assert page.evaluate('draft.prescription.exercises[0].e1rm_source.exercise_template_id') == 'source'
    assert page.evaluate('draft.exercises[0].template_id') == 'sq'
    assert not page.evaluate('draft.exercises[0].ref.ls')
    off, on, last = page.evaluate("""() => {
      const ex = draft.exercises[0], set = ex.sets[0];
      const before = {...set}, prevLs = ex.ref.ls;
      Object.assign(set, {done:true, ts:false, kg:'100', reps:'3', arpe:'8'});
      const off = baseFor(ex, 1);
      ex.ref.ls = true;
      const on = baseFor(ex, 1), last = setE1rm(set);
      for (const key of Object.keys(set)) delete set[key];
      Object.assign(set, before);
      ex.ref.ls = prevLs;
      return [off, on, last];
    }""")
    assert off == 190 and on == last and on != off

    available = False
    page.reload()
    expect(notice).to_contain_text('Enter a starting weight')
    assert page.evaluate('draft.exercises[0].sets[0].kg') == ''

    page.goto(builder)
    expect(current).to_have_text('No recent e1RM · Old Squat has none in the last 90 days, choose another movement below')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    current.evaluate("e => e.scrollIntoView({block: 'center'})")
    page.screenshot(path=str(OUT / f'no-e1rm-{width}.png'))
    page.get_by_role('button', name='Use own history', exact=True).click()
    expect(current).to_contain_text('e1RM 181 kg · 400 lb')
    basis.select_option('manual')
    ls.select_option('true')
    page.get_by_role('button', name='Save microcycle', exact=True).click()
    expect(page.locator('#status')).to_have_text('Microcycle saved.')
    page.evaluate("localStorage.removeItem('training.logDraft')")
    requested.clear()
    page.goto(log_url)
    page.wait_for_function('draft?.exercises[0]?.ref.state?.found')
    assert requested == ['sq']
    assert page.evaluate('draft.exercises[0].ref.autoWeights') is False
    assert page.evaluate('draft.exercises[0].ref.ls') is True
    assert not errors, errors
    context.close()


if __name__ == '__main__':
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel='msedge', headless=True)
        for width in (390, 1280):
            check(browser, width)
        browser.close()
    print('Builder set entry, manual e1RM source, planned overrides and Log passed at 390 and 1280 px.')
