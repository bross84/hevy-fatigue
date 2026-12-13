// A dashboard page left open past midnight must notice the new day (issue 275), otherwise the
// check-in form keeps yesterday's date and saving it reports "entry already exists".
const assert = require('node:assert/strict'), fs = require('node:fs'), vm = require('node:vm');
const html = fs.readFileSync('static/index.html', 'utf8').replace(/\r\n/g, '\n');

function grab(re, what) {
  const m = html.match(re);
  assert.ok(m, what + ' exists in static/index.html');
  return m[0];
}
const todayFn = grab(/function todayStr\(\) \{[\s\S]*?\n\}/, 'todayStr');
const reloadFn = grab(/function _reloadIfNewDay\(\) \{[\s\S]*?\n\}/, '_reloadIfNewDay');
const openFn = grab(/function openCheckinModal\([^)]*\) \{[\s\S]*?\n\}/, 'openCheckinModal');

function page(loadedOn) {
  const state = { reloads: 0, shown: 0, now: new Date(loadedOn) };
  class FakeDate extends Date { constructor(...a) { super(...(a.length ? a : [state.now])); } }
  const ctx = vm.createContext({
    Date: FakeDate,
    location: { reload() { state.reloads++; } },
    document: { activeElement: null, body: { style: {} } },
    checkinDialog: { open: false, showModal() { state.shown++; this.open = true; } },
  });
  vm.runInContext(todayFn + '\nconst _pageLoadedDate = todayStr();\n' + reloadFn + '\n' + openFn, ctx);
  return { state, ctx };
}

// Same day: nothing happens, the modal opens normally.
let p = page('2026-12-12T08:00:00');
p.state.now = new Date('2026-12-12T23:59:00');
assert.equal(p.ctx._reloadIfNewDay(), false);
p.ctx.openCheckinModal();
assert.equal(p.state.reloads, 0);
assert.equal(p.state.shown, 1);

// Past midnight with the window still visible: the periodic/focus check reloads.
p = page('2026-12-12T08:00:00');
p.state.now = new Date('2026-12-13T00:01:00');
assert.equal(p.ctx._reloadIfNewDay(), true);
assert.equal(p.state.reloads, 1);

// Tapping Check in on a stale page reloads instead of opening a form dated yesterday.
p = page('2026-12-12T08:00:00');
p.state.now = new Date('2026-12-13T07:30:00');
p.ctx.openCheckinModal();
assert.equal(p.state.reloads, 1);
assert.equal(p.state.shown, 0);

// A check-in already open is never wiped by a background reload.
p = page('2026-12-12T08:00:00');
p.ctx.openCheckinModal();
p.state.now = new Date('2026-12-13T00:05:00');
assert.equal(p.ctx._reloadIfNewDay(), false);
assert.equal(p.state.reloads, 0);

// The page wires the check to focus, pageshow, visibility and the minute timer.
for (const needle of [
  "window.addEventListener('focus', _reloadIfNewDay)",
  "window.addEventListener('pageshow', _reloadIfNewDay)",
  "if (_reloadIfNewDay()) return;\n    autoSync();",
  "if (_reloadIfNewDay()) return;\n    if (!_autoSyncBusy",
]) assert.ok(html.includes(needle), 'wired: ' + needle.split('\n')[0]);

console.log('Check-in new day: reloads on rollover, never under an open check-in, wired to focus/pageshow/visibility/timer.');
