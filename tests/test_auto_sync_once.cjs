// Auto-sync starts one sync at a time, and every way a run ends clears its running flag (#328).
// HEVY_SYNC_JS lets a check run this test against a changed copy of the script.
const assert = require('node:assert/strict'), fs = require('node:fs'), vm = require('node:vm'), path = require('node:path');
const code = fs.readFileSync(process.env.HEVY_SYNC_JS || path.join(__dirname, '..', 'static', 'hevy-sync.js'), 'utf8');

// settings: what the key check does ('key', 'nokey', 'throw'); sync: what the sync does ('ok', 'throw', 'fail').
function load({ settings = 'key', sync = 'ok', settingsWait = null } = {}) {
  const calls = [];
  const state = { settings, sync };
  const ctx = {
    console, Date, JSON, Promise, setTimeout, clearTimeout, setInterval: () => 0, clearInterval() {},
    localStorage: { getItem: () => null, setItem() {} },
    document: { getElementById: () => null, querySelectorAll: () => [], addEventListener() {} },
    window: { addEventListener() {} },
    invalidateTodayCaches() {}, loadTrainingLoadCard() {}, loadWorkouts() {}, workoutsLoaded: false,
    fetch: async (url) => {
      calls.push(url);
      if (url === '/api/settings') {
        if (settingsWait) await settingsWait;
        if (state.settings === 'throw') throw new Error('network down');
        return { json: async () => ({ api_key_set: state.settings === 'key' }) };
      }
      if (state.sync === 'throw') throw new Error('network down');
      if (state.sync === 'fail') return { ok: false, json: async () => ({ error: 'Hevy said no' }) };
      return { ok: true, json: async () => ({ status: 'ok', new_sets: 0, synced_at: new Date().toISOString() }) };
    },
  };
  vm.createContext(ctx);
  vm.runInContext(code, ctx);
  const busy = () => vm.runInContext('_autoSyncBusy', ctx);
  const syncs = () => calls.filter(u => u === '/api/sync').length;
  // The next trigger sees a working key and a working Hevy.
  const recover = () => { state.settings = 'key'; state.sync = 'ok'; vm.runInContext('_autoSyncKeyChecked = null', ctx); };
  return { ctx, calls, busy, syncs, recover };
}

async function endsClean(name, opts) {
  const t = load(opts);
  await t.ctx.autoSync({ force: true });
  assert.equal(t.busy(), false, name + ': running flag left on');
  t.recover();
  const before = t.syncs();
  await t.ctx.autoSync({ force: true });
  assert.equal(t.syncs(), before + 1, name + ': a later trigger did not sync');
}

(async () => {
  // Two triggers during the key check start only one sync.
  let release;
  const wait = new Promise(r => { release = r; });
  const t = load({ settingsWait: wait });
  const first = t.ctx.autoSync({ first: true }), second = t.ctx.autoSync();
  release();
  await Promise.all([first, second]);
  assert.equal(t.syncs(), 1, 'only one sync starts: ' + t.calls.join(', '));

  await endsClean('no saved Hevy key', { settings: 'nokey' });
  await endsClean('key check throws', { settings: 'throw' });
  await endsClean('sync throws', { sync: 'throw' });
  await endsClean('sync fails', { sync: 'fail' });
  console.log('auto-sync once: ok');
})().catch(e => { console.error(e.message); process.exit(1); });
