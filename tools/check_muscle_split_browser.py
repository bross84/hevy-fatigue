"""Muscle split mapping card and the microcycle-setup missing-split note (#342), fully mocked.

Uses tools.preview_app (host + training mounted together, Hevy mocked below the routes),
whose seed plan ('Mock preview plan', day 'Mock Workout') plans 'Squat (Barbell)' with a
pattern split but no muscle split, and a cached Hevy primary muscle: the fallback case.
"""
from pathlib import Path
import json
import os
import subprocess
import sys
import time
import urllib.request
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'artifacts/muscle-split'
OUT.mkdir(parents=True, exist_ok=True)
URL = 'http://127.0.0.1:18247'

with (OUT / 'preview.log').open('w', encoding='utf-8') as log:
    server = subprocess.Popen(
        [sys.executable, '-X', 'utf8', '-m', 'uvicorn', 'tools.preview_app:app', '--host', '127.0.0.1', '--port', '18247', '--no-access-log'],
        cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
    )
    try:
        for _ in range(150):
            if server.poll() is not None:
                raise RuntimeError('Preview startup failed')
            try:
                urllib.request.urlopen(URL + '/api/exercises/mappings', timeout=1).close()
                break
            except OSError:
                time.sleep(.1)
        else:
            raise RuntimeError('Preview did not start')

        with sync_playwright() as p:
            browser = p.chromium.launch(channel='msedge', headless=True)
            context = browser.new_context(viewport=dict(width=1280, height=900))
            context.route('https://**/*', lambda route: route.abort())
            errors = []

            plan = next(pl for pl in json.loads(urllib.request.urlopen(URL + '/training/api/mesocycles').read())
                        if pl['name'] == 'Mock preview plan')

            # 1. The Plans builder shows the missing-split note (fallback: Hevy's own primary muscle).
            page = context.new_page()
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.goto(URL + f"/training/microcycles?plan={plan['id']}")
            card = page.locator('.movement', has_text='Squat (Barbell)')
            note = card.locator('.split-note')
            expect(note).to_contain_text("No muscle split — using Hevy's muscle list")
            link = note.get_by_role('link', name="using Hevy's muscle list")
            expect(link).to_have_attribute('target', '_blank')
            page.screenshot(path=str(OUT / 'builder-fallback-note.png'))

            # 2. Tapping it opens that exercise's mapping card on the host, in a new tab, no pop-up.
            with context.expect_page() as new_page_info:
                link.click()
            host_page = new_page_info.value
            host_page.on('pageerror', lambda e: errors.append(str(e)))
            expect(host_page.locator('#edit-modal')).to_have_class('modal-overlay active')
            expect(host_page.locator('#modal-title')).to_have_text('Squat (Barbell)')
            # The mapping table underneath also shows the fallback chip for this exercise.
            row = host_page.locator('tr', has_text='Squat (Barbell)')
            expect(row.locator('.chip-fallback').first).to_contain_text('No split · using Hevy muscles')
            host_page.screenshot(path=str(OUT / 'host-mapping-card-opened.png'))

            # 3. Fill in and save a muscle split; the fallback chip becomes real muscle chips.
            host_page.locator('#mv-m-quads').fill('100')
            save = host_page.locator('#modal-save')
            expect(save).to_be_enabled()
            with host_page.expect_response(lambda r: '/api/exercises/mappings/' in r.url and r.request.method == 'PUT') as resp:
                save.click()
            assert resp.value.ok, resp.value.text()
            expect(host_page.locator('#edit-modal')).not_to_have_class('modal-overlay active')
            row = host_page.locator('tr', has_text='Squat (Barbell)')
            expect(row.locator('.chip-muscle').first).to_contain_text('Quads 100%')
            expect(row.locator('.chip-fallback')).to_have_count(0)
            host_page.screenshot(path=str(OUT / 'host-mapping-card-saved.png'))

            # 4. Back on the Plans builder, the note is gone once the exercise has a real split.
            page.goto(URL + f"/training/microcycles?plan={plan['id']}")
            card = page.locator('.movement', has_text='Squat (Barbell)')
            expect(card.locator('.split-note')).to_have_text('')
            page.screenshot(path=str(OUT / 'builder-note-gone.png'))

            assert not errors, errors
            browser.close()

        print(json.dumps(dict(
            builder_note='fallback wording and link shown for an unsplit, Hevy-cached exercise',
            deep_link='opens the exercise\'s mapping card on the host in a new tab, no pop-up',
            save='muscle split saves and the chip switches from fallback to the saved split',
            note_after_save='missing-split note no longer shown once a split is saved',
        )))
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()
