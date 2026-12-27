// Phase 2 (#145): the exercise dialog saves locally; the picker shows "Not in Hevy yet" / "Hevy needs a check"
// and offers only the athlete's Check Hevy / Send again taps. Static text and behavior checks, no network.
const assert = require('assert'), fs = require('fs'), path = require('path'), vm = require('vm');
const js = fs.readFileSync(path.join(__dirname, '..', 'static', 'exercise-create.js'), 'utf8');
new vm.Script(js);
assert(js.includes('Saves the exercise in this app now, so you can log it right away. A copy is added to Hevy in the background.'));
assert(js.includes("node('button','Save exercise')"));
for (const gone of ['Save and add to Hevy', 'Check creation status', 'Edit and try again', 'disabled in this preview']) assert(!js.includes(gone), gone + ' is gone');
for (const page of ['log.html', 'mesocycles.html']) {
  const html = fs.readFileSync(path.join(__dirname, '..', page), 'utf8');
  assert(html.includes('exercise-create.js?v=4') && html.includes('exercise-create.css?v=4'), page + ' loads the new dialog');
  assert(html.includes('ExerciseCreate.chip(') && html.includes('ExerciseCreate.notice('), page + ' shows the chip and the note');
}
const index = fs.readFileSync(path.join(__dirname, '..', '..', 'static', 'workouts.js'), 'utf8');
assert(index.includes('Waiting for the new exercise'), 'workout detail shows the waiting note');

function element(tag) { return { tag, children: [], text: '', className: '', attrs: {}, listeners: {},
  append(...k) { this.children.push(...k); }, setAttribute(n, v) { this.attrs[n] = v; },
  addEventListener(n, f) { this.listeners[n] = f; }, set textContent(v) { this.text = v; }, get textContent() { return this.text; } }; }
const calls = [];
const ctx = vm.createContext({ document: { createElement: element }, trainingUrl: (p) => '/training' + p,
  fetch: async (url, opts) => { calls.push([url, opts && opts.method]); return { ok: true, json: async () => ({}) }; } });
vm.runInContext(js + '\nthis.EC = ExerciseCreate;', ctx);
const EC = ctx.EC;
const made = (extra) => ({ id: 'k1', local_id: 'k1', title: 'Low Pin Bench', made_here: 1, in_hevy: 0, backup_state: 'queued', ...extra });
assert.equal(EC.chip({ id: 'h', title: 'Squat', made_here: 0, in_hevy: 1 }), null, 'older exercises have no chip');
assert.equal(EC.chip(made({ in_hevy: 1, backup_state: 'backed_up' })), null, 'a backed-up exercise has no chip');
assert.equal(EC.chip(made()).text, 'Not in Hevy yet');
assert.equal(EC.chip(made({ backup_state: 'needs_check' })).text, 'Hevy needs a check');
assert.equal(EC.chip(made({ backup_state: 'rejected' })).text, 'Hevy needs a check');
assert.equal(EC.notice([made()], null), null, 'no note while Hevy is simply behind');
const note = EC.notice([made({ backup_state: 'needs_check' })], async () => calls.push(['refresh']));
const row = note.children[0];
assert.equal(row.children[0].text, 'Hevy needs a check for Low Pin Bench. ');
assert.deepEqual(row.children.slice(1).map((b) => b.text), ['Check Hevy', 'Send again']);
assert.equal(calls.length, 0, 'nothing is sent until the athlete taps');
(async () => {
  await row.children[1].listeners.click();
  await row.children[2].listeners.click();
  assert.deepEqual(calls, [['/training/exercise-creation/k1/reconcile', 'POST'], ['refresh'],
                           ['/training/exercise-creation/k1/send-again', 'POST'], ['refresh']]);
  console.log('Exercise picker UI: local save wording, chips, note and explicit taps passed.');
})().catch((e) => { console.error(e); process.exit(1); });
