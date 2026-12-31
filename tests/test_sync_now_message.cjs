// Sync Now shows a failed sync as a failure, never as "Sync complete" (#381).
// HEVY_SYNC_JS lets a check run this test against a changed copy of the script.
const assert = require('node:assert/strict'), fs = require('node:fs'), vm = require('node:vm'), path = require('node:path');
const code = fs.readFileSync(process.env.HEVY_SYNC_JS || path.join(__dirname, '..', 'static', 'hevy-sync.js'), 'utf8');

async function run(reply, options) {
  const stored = [], calls = [], redraws = [];
  const elements = {
    'sync-status': { innerHTML: 'before' },
    'sync-btn': { disabled: false, textContent: '' }, 'sync-full-btn': { disabled: false, textContent: '' },
    'tab-exercises': { classList: { contains: () => false } },
  };
  const ctx = {
    console, Date, JSON, Math, Promise,
    localStorage: { getItem: () => null, setItem: (key) => stored.push(key) },
    document: { getElementById: (id) => elements[id] || null },
    invalidateTodayCaches() { redraws.push('caches'); }, loadTrainingLoadCard() { redraws.push('load'); },
    loadExercises() {}, loadWorkouts() {}, exercises: [], workoutsLoaded: false,
    fetch: async (url) => {
      calls.push(url);
      if (reply === 'throw') throw new Error('network down');
      return { ok: reply.ok, json: async () => reply.body };
    },
  };
  vm.createContext(ctx);
  vm.runInContext(code, ctx);
  await ctx.runSync(options);
  return { html: elements['sync-status'].innerHTML, stored, calls, redraws, button: elements['sync-btn'] };
}

const synced_at = '2026-12-30T12:00:00Z';
const UNREACHABLE = 'Could not reach Hevy. Check the API key in Settings.';

(async () => {
  // Hevy unreachable: the server answers 200 with an error field.
  let t = await run({ ok: true, body: { status: 'complete', synced_at, new_sets: 0, error: UNREACHABLE } });
  assert.equal(t.html, `<div class="alert alert-error">Sync failed: ${UNREACHABLE}</div>`);
  assert.deepEqual(t.stored, [], 'a failed sync must not record a sync time');
  assert.deepEqual(t.redraws, [], 'a failed sync must not redraw the dashboard');
  assert.equal(t.button.disabled, false, 'the button must be usable again');
  assert.equal(t.button.textContent, '⟳ Sync Now');

  // Success is unchanged.
  t = await run({ ok: true, body: { status: 'complete', synced_at, new_sets: 3 } });
  assert.match(t.html, /alert-success.*Sync complete/);
  assert.deepEqual(t.stored, ['hevy_last_sync_iso']);
  assert.deepEqual(t.redraws, ['caches', 'load']);

  // The other answers keep their own messages.
  t = await run({ ok: false, body: { detail: 'Check the server log for details.' } });
  assert.match(t.html, /alert-error.*Sync failed: Check the server log for details\./);
  t = await run({ ok: true, body: { status: 'already_running' } });
  assert.match(t.html, /alert-info.*already in progress/);
  t = await run({ ok: true, body: { status: 'paused', synced_at: null } });
  assert.match(t.html, /alert-info.*Hevy backup is paused/);
  t = await run('throw');
  assert.match(t.html, /alert-error.*Network error/);

  // The check-in's silent sync still never touches the Settings message.
  t = await run({ ok: true, body: { status: 'complete', synced_at, error: UNREACHABLE } }, { silent: true });
  assert.equal(t.html, 'before');
  assert.deepEqual(t.stored, []);
  assert.deepEqual(t.calls, ['/api/sync?force=true']);
  console.log('sync now message: ok');
})().catch(e => { console.error(e.message); process.exit(1); });
